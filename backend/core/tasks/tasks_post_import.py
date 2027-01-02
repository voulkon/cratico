"""
Post-Import Task Orchestrator

Single entry point for all work that should run after a GLOBAL daily import
completes.  Each piece of work is a separate @shared_task with its own feature
flag, and the orchestrator chains them in the right order.

To add new post-import work:
  1. Create your @shared_task (in its own module if large, or here if small)
  2. Add it to the TAIL in _post_verification_tail_chain() — never to the
     orchestrator chain (see "DISPATCHED EXACTLY ONCE" below)
  3. Add a feature flag key to KNOWN_FLAGS in feature_flag_service.py

Execution order (via Celery chord — sequential, fail-fast):
  verify_high_value_amounts
      └─ chord: [verify_correct_decision_batch × N]  →  finalize_amount_verification
      └─ chord body continues: recover_self_counterparts
         →  compute_entity_rankings  →  invalidate_browse_cache
         →  warm_analytics_cache  →  trigger_check_all_subscriptions
  (amount correction)       (counterpart repair)       (DB snapshots)             (Redis cache)             (Notifications)

DISPATCHED EXACTLY ONCE (2026-09-15 incident): the orchestrator queues ONLY
``verify_high_value_amounts``, and that task owns the tail
(rankings → invalidate → warm → notifications) — it dispatches it inline when
there is nothing to verify (flag off / no candidates / candidate query failed)
and from the chord body otherwise.  Previously the orchestrator chain carried
the tail as well, so every tail task ran TWICE per import; the two concurrent
notification fan-outs then created a duplicate NotificationBatch per
subscription (see issues/2026-09-15-duplicate-notification-batches.md).

Amount verification runs FIRST: it is the only step that mutates monetary values
(``verified_amount`` + the invalid-amount marker), and the steps that read
amounts through the facet layer (entity rankings, analytics cache warming) must
therefore run after it — otherwise they publish pre-correction figures.

WHY FAN-OUT (2026-09-12 incident): the previous implementation ran up to 500
sequential document downloads inside ONE task.  A single 6h task (a) grows
worker memory unchecked — Celery's ``max_tasks_per_child`` /
``max_memory_per_child`` only take effect BETWEEN tasks — and (b) holds one
persistent DB connection for hours, which eventually dies with
"server closed the connection unexpectedly" (CONN_MAX_AGE staleness), losing
the whole batch.  One child task per decision bounds memory per child, makes
the memory limits effective, isolates failures to a single decision, and gives
per-decision progress in the logs.  The chord body guarantees the rest of the
post-import chain still runs only after ALL children complete.

FAILURE RESILIENCE: the tail dispatch can never be silently skipped —
  * if a chord child dies permanently (killed past ``max_retries``, broker
    loss), Celery marks the chord failed and the body never runs, so the
    ``link_error`` errback on the body (``amount_verification_chord_error_tail``)
    queues the tail instead;
  * if the chord cannot even be dispatched (broker down at queue time), the
    parent queues the tail itself before re-raising;
  * inside ``finalize_amount_verification`` every pre-tail step is individually
    wrapped, so a failure there cannot block the tail dispatch.

Views warmed (all DashboardGrid sections):
  explore_orgs               → OrganizationsSection
  da_top_pairs               → TopRelationshipPairs (featured)
  top_payments               → TopPaymentsSection
  top_direct_assignments     → TopDirectAssignmentsSection
"""

from datetime import date, datetime, timedelta
import calendar
import functools
import time

from celery import chain, chord, shared_task
from core.services.feature_flag_service import feature_flags
from core.services.operational_day import operational_date
from django.utils import timezone
from loguru import logger


# ---------------------------------------------------------------------------
# Task-run logging decorator
# ---------------------------------------------------------------------------
#
# Celery's own task-lifecycle signals are DISABLED in this project (see the
# commented-out ``task_prerun`` / ``task_postrun`` / ``task_failure`` handlers
# in ``diavgeia_project/celery.py``), and ``CELERY_TASK_EVENT_LOG_LEVEL``
# defaults to WARNING — so the "Task … received/succeeded" lines are hidden and
# a task that logs nothing of its own appears to vanish.  This decorator gives
# every post-import task a guaranteed start / finish line with its duration and
# a one-line summary of what it did.
#
# Apply it UNDER ``@shared_task`` so the wrapper is the task body:
#
#     @shared_task
#     @log_task_run
#     def my_task(...): ...
#
# ``functools.wraps`` preserves ``__name__``/signature, so the Celery task name
# is unchanged.

# Result-dict keys surfaced in the finish line (counts an operator cares about).
_SUMMARY_KEYS = (
    "reference_date",
    "windows_processed",
    "keys_warmed",
    "keys_invalidated",
    "task_id",
    "verified",
    "discrepancies",
    "corrected",
    "consistent",
    "no_text",
    "errors",
    "candidates",
    "recovered",
    "needs_review",
    "no_candidate",
    "already_recovered",
    "skipped",
    "ai_calls",
    "days_refreshed",
    "rows_written",
)


def _summarize_result(result) -> str:
    """Render a task's return value as a short, log-safe one-liner."""
    if not isinstance(result, dict):
        return f"result={result!r}"

    parts: list[str] = []
    if result.get("status") is not None:
        parts.append(f"status={result['status']}")
    for key in _SUMMARY_KEYS:
        value = result.get(key)
        if value is not None:
            parts.append(f"{key}={value}")
    # Nested phase summaries (verify_high_value_amounts returns three dicts).
    for phase in ("verification", "correction", "discovery"):
        sub = result.get(phase)
        if isinstance(sub, dict):
            for key, value in sub.items():
                if key == "results":
                    continue  # per-decision payload — never log it
                if isinstance(value, (str, int, float, bool)):
                    parts.append(f"{phase}.{key}={value}")
    return ", ".join(parts) or "no result"


def log_task_run(func=None, *, swallow_errors: bool = False):
    """
    Log ``started`` / ``finished`` (+ duration and result summary) around a task.

    Args:
        swallow_errors: When True, an exception is logged (at ERROR, with
            traceback) and converted into ``{"status": "error", "error": …}``
            so a Celery **chain keeps going** instead of fail-stopping on this
            task.  The failure is still visible: the ERROR log, the returned
            result, and the ``finished … status=error`` line.  Default False
            re-raises, preserving normal Celery failure/retry semantics.

    Usable bare (``@log_task_run``) or with arguments
    (``@log_task_run(swallow_errors=True)``).
    """
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            started = time.perf_counter()
            logger.bind(task_name=fn.__name__, task_status="started").info(
                f"[task] {fn.__name__} started"
            )
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                duration_s = round(time.perf_counter() - started, 3)
                logger.bind(
                    task_name=fn.__name__,
                    duration_s=duration_s,
                    task_status="error",
                ).exception(
                    f"[task] {fn.__name__} FAILED after "
                    f"{time.perf_counter() - started:.1f}s"
                )
                if swallow_errors:
                    logger.bind(
                        task_name=fn.__name__,
                        duration_s=duration_s,
                        task_status="error",
                    ).error(
                        f"[task] {fn.__name__} — failure swallowed so the "
                        f"post-import chain continues"
                    )
                    return {"status": "error", "error": str(exc)}
                raise
            duration_s = round(time.perf_counter() - started, 3)
            summary = _summarize_result(result)
            logger.bind(
                task_name=fn.__name__,
                duration_s=duration_s,
                task_status="ok",
                result_summary=summary,
            ).info(
                f"[task] {fn.__name__} finished in "
                f"{time.perf_counter() - started:.1f}s — "
                f"{summary}"
            )
            return result

        return wrapper

    if func is not None:  # used bare: @log_task_run
        return decorator(func)
    return decorator  # used with args: @log_task_run(...)


# ---------------------------------------------------------------------------
# Calendar-aware window helpers
# ---------------------------------------------------------------------------

def _subtract_calendar_months(d: date, n: int) -> date:
    """
    Subtract *n* calendar months from *d*, clamping the day if the target
    month is shorter (e.g. 31 Mar → 28 Feb).

    Matches JavaScript's ``d.setMonth(d.getMonth() - n)`` behaviour.
    """
    month = d.month - n
    year = d.year
    while month <= 0:
        month += 12
        year -= 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _calendar_windows(ref: date) -> list[tuple[str, date, date]]:
    """
    Return the 4 standard time windows using **calendar arithmetic**
    (matching the frontend's ``DateRangeContext.calculateDateRange``).

    Frontend reference (``DateRangeContext.js``)::
        yesterday: ref → ref                               # the reference date itself
        week:     start.setDate(end.getDate() - 7)         # pure days
        month:    start.setMonth(end.getMonth() - 1)        # calendar month
        year:     start.setFullYear(end.getFullYear() - 1)  # calendar year
    """
    return [
        ("daily",   ref,   ref),
        ("weekly",  ref - timedelta(days=7),   ref),
        ("monthly", _subtract_calendar_months(ref, 1),  ref),
        ("yearly",  date(ref.year - 1, ref.month,
                         min(ref.day, calendar.monthrange(ref.year - 1, ref.month)[1])),
                     ref),
    ]


def _parse_import_window(
    reference_date_str: str | None,
    imported_since_str: str | None,
    imported_until_str: str | None,
) -> tuple[date, datetime, datetime]:
    """
    Resolve the import-time window the verification / discovery path runs on.

    When both ISO strings are given they win: this is the import-time window
    (``fetch_started_at`` → completion) and is **never** derived from
    submission time.  When absent, fall back to the reference calendar day
    ``[ref 00:00, ref+1 00:00)`` so the daily behaviour is byte-for-byte
    unchanged.

    Aware ISO datetimes are the norm (``timezone.now().isoformat()``); naive
    input is made aware defensively so ORM comparisons do not crash under
    ``USE_TZ=True``.
    """
    ref = (
        date.fromisoformat(reference_date_str)
        if reference_date_str
        else date.today()
    )

    if imported_since_str and imported_until_str:
        imported_since = datetime.fromisoformat(imported_since_str)
        imported_until = datetime.fromisoformat(imported_until_str)
        if timezone.is_naive(imported_since):
            imported_since = timezone.make_aware(imported_since)
        if timezone.is_naive(imported_until):
            imported_until = timezone.make_aware(imported_until)
        return ref, imported_since, imported_until

    imported_since = timezone.make_aware(
        datetime.combine(ref, datetime.min.time())
    )
    imported_until = imported_since + timedelta(days=1)
    return ref, imported_since, imported_until


def _build_warmup_sentinel_keys(
    view_name: str,
    start_str: str,
    end_str: str,
    kwargs: dict,
) -> list[str]:
    """
    Build the first-page cache key(s) for a view so L3 can set warmup
    status before calling the warm function.  This lets L2 (defer_on_miss)
    detect that L3 is already working and avoid dispatching a duplicate.

    Returns a list because some views (da_top_entities, da_top_orgs) warm
    two sort variants in one call.
    """
    from core.services.response_cache_service import response_cache

    page_size = str(kwargs.get("page_size", 20))

    if view_name == "explore_orgs":
        return [response_cache.build_key(
            "explore_orgs",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    if view_name == "da_top_pairs":
        return [response_cache.build_key(
            "da_top_pairs",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    if view_name == "top_payments":
        return [response_cache.build_key(
            "top_payments",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    if view_name == "top_direct_assignments":
        return [response_cache.build_key(
            "top_direct_assignments",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    if view_name == "top_by_amount":
        return [response_cache.build_key(
            "top_by_amount",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    if view_name == "top_banded_da_receivers":
        return [response_cache.build_key(
            "top_banded_da_receivers",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    if view_name == "top_banded_da_givers":
        return [response_cache.build_key(
            "top_banded_da_givers",
            start_date=start_str, end_date=end_str,
            limit=page_size, offset="0",
        )]

    # Fallback for unknown views
    return []


# ---------------------------------------------------------------------------
# The post-verification tail — dispatched exactly ONCE per post-import run
# ---------------------------------------------------------------------------


def _post_verification_tail_chain(
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
    tail_kind: str = "daily",
):
    """
    Build the chain of everything that runs AFTER amount verification.

    This is the ONE place the tail is defined, and it is dispatched from the
    ONE place below — so no tail task can be queued twice (see the module
    docstring: a duplicated ``trigger_check_all_subscriptions`` is what created
    the duplicate notification batches on 2026-09-15).

    Two shapes:
      * ``"daily"`` — recovery + rankings + browse invalidation + all-window
        warming + notifications.
      * ``"hourly"`` — recovery (scoped to the hourly import window) + warm
        today's window + notifications.  Rankings are a stub and
        weekly/monthly/yearly warming is pointless intra-day (those frontend
        windows end at yesterday), but today's cached totals must include any
        counterpart recovered from a decision imported this hour.
    """
    if tail_kind == "hourly":
        return chain(
            recover_self_counterparts.si(
                reference_date_str=reference_date_str,
                imported_since_str=imported_since_str,
                imported_until_str=imported_until_str,
                tail_kind="hourly",
            ),
            refresh_payment_summaries_after_import.si(
                reference_date_str=reference_date_str,
                imported_since_str=imported_since_str,
                imported_until_str=imported_until_str,
            ),
            warm_today_window.si(reference_date_str=reference_date_str),
            trigger_check_all_subscriptions.si(
                reference_date_str=reference_date_str
            ),
        )
    return chain(
        # Recover self-as-counterpart decisions from the document text BEFORE
        # any statistics read the relationships (amounts were corrected by the
        # preceding verification phase, on the same text).
        recover_self_counterparts.si(
            reference_date_str=reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
        ),
        # Refresh the daily Β.2.2 payment rollups after recovery re-points
        # relationships and before cache warming reads them.
        refresh_payment_summaries_after_import.si(
            reference_date_str=reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
        ),
        # Track 2: Compute entity rankings (DB snapshots) from corrected amounts
        compute_entity_rankings.si(reference_date_str=reference_date_str),
        # Invalidate browse caches so fresh entity data appears after import
        # (runs before warming; it touches the disjoint "browse" prefix)
        invalidate_browse_cache.si(),
        # Track 1: Warm the response cache for heavy views with fresh amounts.
        # No reference date: the task warms the active operational day at run
        # time, so a tail that crosses the day-start boundary still warms the
        # windows the frontend is anchored to.
        warm_analytics_cache.si(),
        # Notifications: Check all active subscriptions against the new data
        trigger_check_all_subscriptions.si(reference_date_str=reference_date_str),
    )


def _dispatch_post_verification_tail(
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
    tail_kind: str = "daily",
    *,
    reason: str,
) -> str | None:
    """
    Dispatch the post-verification tail exactly once and return its task id.

    Called from ``verify_high_value_amounts`` when verification is skipped
    (flag off / nothing to verify / candidate query failed) and from
    ``finalize_amount_verification`` when the chord has finished — never from
    both for the same run.

    Args:
        reason: Short label for the log line (why the tail runs now).
        tail_kind: ``"daily"`` (full chain) or ``"hourly"`` (warm today +
            notifications).

    The import-time window strings travel with every dispatch site so the
    hourly tail (T07c) can consume them; the chains built here do not take
    them, so the chain calls are unchanged.
    """
    result = _post_verification_tail_chain(
        reference_date_str,
        imported_since_str=imported_since_str,
        imported_until_str=imported_until_str,
        tail_kind=tail_kind,
    ).apply_async()
    logger.info(
        f"Post-import tail dispatched (chain task id: {result.id}, reason: {reason})"
    )
    return str(result.id)


# ---------------------------------------------------------------------------
# Orchestrator — the single place to wire post-import work
# ---------------------------------------------------------------------------


@shared_task
@log_task_run
def post_daily_import_orchestrator(
    job_id: int,
    reference_date_str: str,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
):
    """
    Orchestrate all post-daily-import tasks in order.

    Called from ImportJobQueue.on_job_completed() ONLY when the completed
    job is a global daily import (no org/unit/signer filter).

    Tasks are chained so each runs only after the previous succeeds.
    If a task fails, the chain stops (fail-fast).  Each task is idempotent
    so re-running the orchestrator is safe.

    Args:
        job_id: The completed ImportJob's ID (for logging).
        reference_date_str: ISO-format date string for the "as-of" date.
        imported_since_str: Optional aware-ISO start of the job's own import
            window.  Verification uses it instead of the reference calendar
            day, so the day's own inserts are verified by the same run
            (§4.2).  Optional so tasks queued before a deploy keep working.
        imported_until_str: Optional aware-ISO end (exclusive) of the window.
    """
    if not feature_flags.is_enabled("POST_IMPORT_ORCHESTRATOR_ENABLED"):
        logger.warning(
            "POST_IMPORT_ORCHESTRATOR_ENABLED is disabled, skipping — "
            "imported data will not be verified, warmed or notified"
        )
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    logger.info(
        f"Post-import orchestrator starting for job #{job_id} "
        f"(reference date: {reference_date_str})"
    )

    # Validate the ISO date early (also raises on a malformed value).
    date.fromisoformat(reference_date_str)

    # Amount verification is the ONLY thing queued here — it owns the rest of
    # the post-import work and dispatches the tail exactly once:
    #   * inline, when the flag is off or there is nothing to verify, or
    #   * from the chord body, once every verification child finished (so the
    #     tail never reads amounts that are about to be corrected).
    # Queuing the tail here as well made each of its tasks run twice per
    # import — two concurrent notification fan-outs, one duplicate
    # NotificationBatch per subscription (2026-09-15).
    verify_kwargs = {"reference_date_str": reference_date_str}
    if imported_since_str is not None and imported_until_str is not None:
        verify_kwargs["imported_since_str"] = imported_since_str
        verify_kwargs["imported_until_str"] = imported_until_str

    result = verify_high_value_amounts.si(**verify_kwargs).apply_async()
    logger.info(
        f"Post-import chain dispatched (verification task id: {result.id}) "
        f"for job #{job_id}"
    )

    return {
        "status": "dispatched",
        "job_id": job_id,
        "chain_task_id": str(result.id),
        "reference_date": reference_date_str,
    }


@shared_task
@log_task_run
def post_hourly_import_orchestrator(
    job_id: int,
    reference_date_str: str,
    imported_since_str: str,
    imported_until_str: str,
):
    """
    Orchestrate the post-hourly-import work.

    Called from ImportJobQueue.on_job_completed() when the completed job is a
    global HOURLY import.  Hourly imports carry an explicit import-time window
    (``fetch_started_at`` → completion), which verification uses instead of the
    reference calendar day.

    Like the daily orchestrator, this queues ONLY ``verify_high_value_amounts``
    — verification owns the tail and dispatches it exactly once (2026-09-15
    incident).  The hourly run uses ``tail_kind="hourly"``: warm today's window
    + notifications only (rankings are a stub; browse invalidation and
    weekly/monthly/yearly warming are pointless intra-day).

    Args:
        job_id: The completed ImportJob's ID (for logging).
        reference_date_str: ISO-format date string for the "as-of" date.
        imported_since_str: Aware-ISO start of the import window
            (``fetch_started_at``).
        imported_until_str: Aware-ISO end of the import window.
    """
    if not feature_flags.is_enabled("POST_IMPORT_ORCHESTRATOR_ENABLED"):
        logger.warning(
            "POST_IMPORT_ORCHESTRATOR_ENABLED is disabled, skipping — "
            "imported data will not be verified, warmed or notified"
        )
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    logger.info(
        f"Post-import hourly orchestrator starting for job #{job_id} "
        f"(reference date: {reference_date_str}, window: "
        f"{imported_since_str} → {imported_until_str})"
    )

    # Verification is the ONLY thing queued here — it owns the tail and
    # dispatches it exactly once.  Queuing tail tasks here as well would make
    # them run twice per import (2026-09-15 duplicate NotificationBatch).
    result = verify_high_value_amounts.si(
        reference_date_str=reference_date_str,
        imported_since_str=imported_since_str,
        imported_until_str=imported_until_str,
        tail_kind="hourly",
    ).apply_async()
    logger.info(
        f"Post-import hourly chain dispatched (verification task id: "
        f"{result.id}) for job #{job_id}"
    )

    return {
        "status": "dispatched",
        "job_id": job_id,
        "chain_task_id": str(result.id),
        "reference_date": reference_date_str,
    }


# ---------------------------------------------------------------------------
# Track 2 — Persistent Entity Rankings (DB snapshots)
# ---------------------------------------------------------------------------

@shared_task
@log_task_run(swallow_errors=True)
def compute_entity_rankings(reference_date_str: str | None = None):
    """
    Pre-compute per-entity statistics for the 4 standard time windows.

    See: backend/notes/02.precalculate/02. Global Stats

    Computes total_amount, decision_count, unique_org_count, avg_amount,
    median_amount, mode_amount, rank_by_amount, rank_by_frequency for each
    AFMEntity across daily/weekly/monthly/yearly windows.

    Stores results in AnalyticsSnapshotRun + EntityAnalyticsSnapshot models.

    Args:
        reference_date_str: ISO-format date string. Defaults to today.
    """
    if not feature_flags.is_enabled("ANALYTICS_PRECALC_ENABLED"):
        logger.debug("ANALYTICS_PRECALC_ENABLED is disabled, skipping entity rankings")
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    ref = (
        date.fromisoformat(reference_date_str)
        if reference_date_str
        else date.today()
    )

    windows = _calendar_windows(ref)

    logger.info(f"Computing entity rankings for {len(windows)} windows (ref={ref})")

    # TODO: Implement _compute_and_store per window
    # for label, start, end in windows:
    #     _compute_and_store(label, ref, start, end)

    return {
        "status": "stub",
        "reference_date": str(ref),
        "windows_processed": len(windows),
    }


# ---------------------------------------------------------------------------
# Track 1 — Redis Cache Warming (view-level, ephemeral)
# ---------------------------------------------------------------------------

# The 7 (view, warm_fn, kwargs) entries warmed for a window.  page_size MUST
# match what the frontend actually sends: the cache key embeds limit/page_size,
# so a mismatch means the warmed key never matches the real request →
# defer_on_miss → 202 polling loop on the first request after every import.
def _warm_window(label: str, start: date, end: date) -> dict:
    """
    Warm the 7 registered views for one window.

    Shared by ``warm_analytics_cache`` (4 calendar windows) and
    ``warm_today_window`` (the single intra-day window).  Sentinel-key lifecycle
    is identical to the historical inline loop: ``in_progress`` before the warm,
    ``ready`` on success, cleared on failure, with per-view errors collected.

    Returns ``{"keys_warmed": n, "errors": [...]}``.
    """
    from core.services.analytics_precalc._helpers import (
        extended_statement_timeout,
    )
    from core.services.analytics_precalc_service import (
        warm_da_top_pairs_window,
        warm_explore_orgs_window,
        warm_top_banded_da_givers_window,
        warm_top_banded_da_receivers_window,
        warm_top_by_amount_window,
        warm_top_direct_assignments_window,
        warm_top_payments_window,
    )
    from core.services.response_cache_service import response_cache

    start_str = start.isoformat()
    end_str = end.isoformat()

    warmed = 0
    errors: list[dict] = []

    # ── page_size values MUST match what the frontend actually sends, ─
    #    because the cache key includes limit/page_size.  A mismatch
    #    means the warmed key never matches the request → defer_on_miss
    #    → 202 polling loop on the first request after every import.
    #
    #    Frontend reference:
    #      explore_orgs  → OrganizationsSection  PAGE_SIZE=6
    #      da_top_pairs  → HomePage             limit={6}
    #      unified       → DecisionsSection      PAGE_SIZE=5 (view=decisions,
    #                       statistics, decision_types, date_range)
    #
    #    Removed (frontend no longer calls these directly):
    #      explore_decisions  → frontend uses unified?view=decisions (not cached)
    #      da_top_entities    → frontend uses /entities/{afm}/top-organizations/
    #      da_top_orgs        → same as above
    #      explore_decision_types → frontend uses unified?view=decision_types
    #      explore_statistics    → frontend uses unified?view=statistics
    for view_name, warm_fn, kwargs in [
        ("explore_orgs", warm_explore_orgs_window, {"max_limit": 200, "page_size": 6}),
        ("da_top_pairs", warm_da_top_pairs_window, {"max_limit": 50, "page_size": 6}),
        ("top_payments", warm_top_payments_window, {"max_limit": 100, "page_size": 5}),
        ("top_direct_assignments", warm_top_direct_assignments_window, {"max_limit": 100, "page_size": 5}),
        ("top_by_amount", warm_top_by_amount_window, {"max_limit": 100, "page_size": 5}),
        ("top_banded_da_receivers", warm_top_banded_da_receivers_window, {"max_limit": 100, "page_size": 5}),
        ("top_banded_da_givers", warm_top_banded_da_givers_window, {"max_limit": 100, "page_size": 5}),
    ]:
        # ── Build sentinel warmup keys so L2 (defer_on_miss) can
        #     detect that L3 is already working on this view ──────
        sentinel_keys = _build_warmup_sentinel_keys(
            view_name, start_str, end_str, kwargs
        )
        for key in sentinel_keys:
            response_cache.set_warmup_status(key, "in_progress")

        try:
            # Yearly windows exceed the role's 30s statement_timeout; raise it
            # only for this query (transaction-scoped, PgBouncer-safe).
            with extended_statement_timeout():
                warm_fn(
                    start_date_str=start_str,
                    end_date_str=end_str,
                    end_date=end,
                    **kwargs,
                )
            for key in sentinel_keys:
                response_cache.set_warmup_status(key, "ready")
            warmed += 1
        except Exception as exc:
            for key in sentinel_keys:
                response_cache.clear_warmup_status(key)
            logger.warning(
                f"[warm_analytics_cache] Failed to warm {view_name} "
                f"for window {label} ({start_str} → {end_str}): {exc}"
            )
            errors.append(
                {"window": label, "view": view_name, "error": str(exc)}
            )

    return {"keys_warmed": warmed, "errors": errors}


@shared_task
@log_task_run(swallow_errors=True)
def warm_analytics_cache(reference_date_str: str | None = None):
    """
    Pre-populate ResponseCacheService keys for the 4 standard time windows.

    See: backend/notes/02.precalculate/01. Cache heavy views

    Ensures the first real user request to heavy analytics views is always a
    cache hit.  Uses the SAME key format as the cached_view decorator so the
    cache keys match exactly.

    Views warmed:
      - explore_orgs              (explore/organizations/)          page_size=6, max_limit=200
      - da_top_pairs              (direct-assignments/top-pairs/)   page_size=6, max_limit=50
      - top_payments              (decisions/top-payments/)         page_size=5, max_limit=100
      - top_direct_assignments    (decisions/top-direct-assignments/) page_size=5, max_limit=100
      - top_by_amount             (decisions/top-by-amount/)        page_size=5, max_limit=100
      - top_banded_da_receivers   (decisions/top-banded-da-receivers/) page_size=5, max_limit=100
      - top_banded_da_givers      (decisions/top-banded-da-givers/) page_size=5, max_limit=100

    Views NOT warmed (frontend no longer calls these directly):
      - explore_decisions      frontend uses unified?view=decisions (not cached)
      - da_top_entities        frontend uses /entities/{afm}/top-organizations/
      - da_top_orgs            same as above
      - explore_decision_types frontend uses unified?view=decision_types
      - explore_statistics     frontend uses unified?view=statistics

    Args:
        reference_date_str: ISO-format date string. Defaults to the active
            operational data day (see ``operational_day``).
    """
    if not feature_flags.is_enabled("ANALYTICS_WARMUP_ENABLED"):
        logger.debug("ANALYTICS_WARMUP_ENABLED is disabled, skipping cache warmup")
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    ref = (
        date.fromisoformat(reference_date_str)
        if reference_date_str
        else operational_date()
    )

    windows = _calendar_windows(ref)

    logger.info(f"Warming analytics cache for {len(windows)} windows (ref={ref})")

    warmed = 0
    errors = []

    for label, start, end in windows:
        outcome = _warm_window(label, start, end)
        warmed += outcome["keys_warmed"]
        errors.extend(outcome["errors"])

    # The @log_task_run wrapper already logs the task outcome summary.
    logger.debug(
        f"Analytics cache warming complete: {warmed} keys warmed, "
        f"{len(errors)} errors (ref={ref})"
    )

    return {
        "status": "completed",
        "reference_date": str(ref),
        "windows_warmed": len(windows),
        "keys_warmed": warmed,
        "errors": errors,
    }


@shared_task
@log_task_run(swallow_errors=True)
def warm_today_window(reference_date_str: str | None = None):
    """
    Warm ONLY the ``(today, today)`` window — the hourly post-import warm.

    Intra-day freshness is needed only by the frontend's "today" preset: the
    week/month/year presets all end at the active day, so re-warming them
    hourly is pointless.  ``reference_date_str`` is accepted for
    chain-signature compatibility but deliberately ignored — the active day
    is the point (``operational_date()``, which stays on the previous calendar
    day until the operational day-start hour).

    Args:
        reference_date_str: Ignored; present so the tail chain can pass it
            uniformly to every task.
    """
    if not feature_flags.is_enabled("ANALYTICS_WARMUP_ENABLED"):
        logger.debug("ANALYTICS_WARMUP_ENABLED is disabled, skipping cache warmup")
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    ref = operational_date()

    logger.info(f"Warming today's analytics cache window (ref={ref})")

    outcome = _warm_window("daily", ref, ref)

    # The @log_task_run wrapper already logs the task outcome summary.
    logger.debug(
        f"Today-window cache warming complete: {outcome['keys_warmed']} keys "
        f"warmed, {len(outcome['errors'])} errors (ref={ref})"
    )

    return {
        "status": "completed",
        "reference_date": str(ref),
        "windows_warmed": 1,
        "keys_warmed": outcome["keys_warmed"],
        "errors": outcome["errors"],
    }


# ── On-demand single-window warmup (defer_on_miss) ──────────────────────

@shared_task
@log_task_run
def warm_single_window(
    view_name: str,
    params: dict,
    cache_key: str,
):
    """
    On-demand warmup for a single (view, date-range) pair.

    Dispatched by cached_view on defer_on_miss cache miss when no custom
    defer_warmup_task is provided.

    Args:
        view_name: The cache_prefix from @cached_view (e.g. "explore_orgs")
        params: Dict of query params from the original request
        cache_key: The exact Redis cache key the frontend is polling for

    The task:
    1. Looks up the warm function from WARMUP_REGISTRY
    2. Calls it with the date range from params
    3. On success, marks warmup_status as "ready"
    4. On failure, clears the "in_progress" status so the next request retries
    """
    from core.services.analytics_precalc_service import WARMUP_REGISTRY
    from core.services.response_cache_service import response_cache

    warm_fn = WARMUP_REGISTRY.get(view_name)
    if not warm_fn:
        logger.warning(
            f"[warm_single_window] No warmup registered for view={view_name}"
        )
        return {"status": "unknown_view", "view_name": view_name}

    # Extract date params
    start_date_str = params.get("start_date", "")
    end_date_str = params.get("end_date", "")

    if not start_date_str or not end_date_str:
        logger.warning(
            f"[warm_single_window] Missing date params for view={view_name}, "
            f"params={params}"
        )
        response_cache.clear_warmup_status(cache_key)
        return {"status": "missing_date_params", "view_name": view_name}

    try:
        from datetime import date as date_type

        from core.services.analytics_precalc._helpers import (
            extended_statement_timeout,
        )

        end_date = date_type.fromisoformat(end_date_str)

        # Call the warm function; the same heavy-query timeout as the scheduled
        # warmups (the defer fallback can be asked for a yearly window too).
        with extended_statement_timeout():
            warm_fn(
                start_date_str=start_date_str,
                end_date_str=end_date_str,
                end_date=end_date,
            )

        # Mark warmup as ready
        response_cache.set_warmup_status(cache_key, "ready")
        logger.info(
            f"[warm_single_window] Successfully warmed view={view_name} "
            f"[{start_date_str} → {end_date_str}]"
        )
        return {
            "status": "warmed",
            "view_name": view_name,
            "start_date": start_date_str,
            "end_date": end_date_str,
        }

    except Exception as exc:
        logger.error(
            f"[warm_single_window] Failed to warm view={view_name} "
            f"[{start_date_str} → {end_date_str}]: {exc}"
        )
        # Clear the in_progress status so the next user request can retry
        response_cache.clear_warmup_status(cache_key)
        return {
            "status": "failed",
            "view_name": view_name,
            "error": str(exc),
        }


# ── Payment timeline rollups ──────────────────────────────────────────

@shared_task
@log_task_run(swallow_errors=True)
def refresh_payment_summaries_after_import(
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
):
    """Refresh daily Β.2.2 payment rollups for the imported issue days.

    The payment issue days come from decisions created inside the import
    window, so corrections and recovered counterparts on those decisions are
    reflected in the slider overview before the cache warming step runs.
    """
    from django.db import close_old_connections

    from core.services.payment_summary_service import (
        issue_days_for_import_window,
        refresh_payment_summaries_for_days,
    )

    close_old_connections()
    _, imported_since, imported_until = _parse_import_window(
        reference_date_str,
        imported_since_str,
        imported_until_str,
    )
    days = issue_days_for_import_window(imported_since, imported_until)
    result = refresh_payment_summaries_for_days(days)
    logger.info(
        f"[refresh_payment_summaries_after_import] Refreshed "
        f"{result['days_refreshed']} day(s), wrote {result['rows_written']} "
        f"rollup row(s) for {len(days)} affected issue day(s)"
    )
    return {"status": "completed", **result}


# ── Browse cache invalidation ──────────────────────────────────────────

@shared_task
@log_task_run(swallow_errors=True)
def invalidate_browse_cache():
    """
    Invalidate all browse API response caches after daily import.

    Browse views show the current state of entities.  Since entities may be
    added/updated during import, we flush cached pages so the next user
    request picks up fresh data.

    Uses a simple invalidation rather than warmup because:
      - Browse queries are cheap (functional indexes)
      - The cache key space is large (type × letter × offset × limit)
      - Warming every combination is wasteful
    """
    from core.services.response_cache_service import response_cache

    count = response_cache.invalidate_prefix("browse")
    letters_count = response_cache.invalidate_browse_available_letters()
    logger.info(
        f"[invalidate_browse_cache] Invalidated {count} browse cache keys "
        f"and {letters_count} available_letters keys"
    )
    return {"status": "completed", "keys_invalidated": count + letters_count}

# ── Notifications — Bulk check all active subscriptions ──────────────────

@shared_task
@log_task_run(swallow_errors=True)
def trigger_check_all_subscriptions(reference_date_str: str | None = None):
    """
    Trigger a check of all active notification subscriptions against
    yesterday's new decisions.

    Delegates to notifications.tasks.check_all_active_subscriptions which
    fans out to individual check_single_subscription tasks so each
    subscription is checked independently (and can be retried individually).

    Args:
        reference_date_str: ISO-format date string. Defaults to today.
    """
    if not feature_flags.is_enabled("POST_IMPORT_NOTIFICATIONS_ENABLED"):
        logger.debug(
            "POST_IMPORT_NOTIFICATIONS_ENABLED is disabled, "
            "skipping notification checks"
        )
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    from notifications.tasks.notification_tasks import check_all_active_subscriptions

    ref = (
        date.fromisoformat(reference_date_str)
        if reference_date_str
        else date.today()
    )

    logger.info(f"Triggering bulk notification check for reference date {ref}")

    result = check_all_active_subscriptions.delay()

    return {
        "status": "dispatched",
        "reference_date": str(ref),
        "task_id": str(result.id),
    }


# ── Amount Verification — AI-based validation of high-value decisions ─────
#
# FAN-OUT ARCHITECTURE (see module docstring for the why):
#   verify_high_value_amounts        — parent: resolve candidates, dispatch chord
#   verify_correct_decision_batch    — child: one BATCH of decisions through
#                                      verify+correct
#   finalize_amount_verification     — chord body: aggregate, invalidate caches,
#                                      run discovery, CONTINUE the post-import
#                                      chain (rankings → invalidate → warm →
#                                      notifications) via a nested chain.

# Per-decision work is dispatched in batches of this size so the parent's
# candidate query result is chunked into manageable child tasks.
# Tunable via VERIFY_AMOUNT_BATCH_SIZE (default 50).  Each child does at most
# ``batch_size`` document reads, so per-child memory stays bounded and
# Celery's max_memory_per_child remains effective.
import os

VERIFY_BATCH_SIZE = int(os.environ.get("VERIFY_AMOUNT_BATCH_SIZE", 30))

# Hard cap on candidates per run (cost control; matches the previous
# monolithic limit=500).
VERIFY_CANDIDATE_LIMIT = 500


@shared_task(
    task_soft_time_limit=1200,
    task_time_limit=1500,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)
@log_task_run(swallow_errors=True)
def verify_high_value_amounts(
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
    tail_kind: str = "daily",
):
    """
    Verify AND correct monetary amounts for decisions exceeding the
    high-value threshold by reading the actual document text.

    This is the PARENT task: it resolves the candidate pool (fast, indexed
    query) and fans out one child task per batch of decisions via a Celery
    chord.  The chord body (``finalize_amount_verification``) runs the
    discovery sweep, invalidates amount-dependent caches, and dispatches the
    REST of the post-import chain — so rankings/warm/notifications still run
    only after every child has finished.

    Per-decision work (in ``verify_correct_decision_batch``):
      1. Verification (AmountVerificationService.verify_decision): regex/AI
         detection, persists TextProcessRun + TextProcessResolution.
      2. Correction (AmountCorrectionService.correct_decision): cents-based
         ×100/÷100 detector, writes ``DecisionAmountField.verified_amount``
         and the invalid-amount marker for non-monetary values.

    Catches data-entry errors where decimal separators are misplaced
    (e.g. €30,000.00 recorded as €3,000,000 in Diavgeia).

    Idempotent — children skip decisions that already have a COMPLETED
    verification resolution.

    Args:
        reference_date_str: ISO-format date string of the import day.  Only
            decisions *imported* on that day (``Decision.created_at`` within
            [ref 00:00, ref+1 00:00)) are processed — so a daily post-import
            run never fans out over the entire historical backlog.  Pass a
            past date to backfill a specific import day.  If omitted,
            defaults to today.
        imported_since_str: Optional aware-ISO start of the **import-time**
            window (the hourly path passes ``fetch_started_at``).  Together
            with ``imported_until_str`` it overrides the reference calendar
            day for candidate selection; never derived from submission time.
        imported_until_str: Optional aware-ISO end (exclusive) of the
            import-time window.
        tail_kind: Tail shape to dispatch once verification finishes —
            ``"daily"`` (full rankings/invalidate/warm/notifications chain) or
            ``"hourly"`` (warm today's window + notifications).

    Returns:
        Dict with dispatch summary (candidate count, batch count).
    """
    if not feature_flags.is_enabled("POST_IMPORT_AMOUNT_VERIFICATION_ENABLED"):
        logger.debug(
            "POST_IMPORT_AMOUNT_VERIFICATION_ENABLED is disabled, skipping "
            "verification — dispatching the rest of the post-import work"
        )
        # Verification owns the tail: with the flag off, nothing else will
        # queue it, so rankings / cache warming / notifications would silently
        # stop running if we returned here.
        tail_task_id = _dispatch_post_verification_tail(
            reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
            tail_kind=tail_kind,
            reason="amount_verification_disabled",
        )
        return {
            "status": "skipped",
            "reason": "feature_flag_disabled",
            "tail_task_id": tail_task_id,
        }

    from core.services.amount_verification_service import AmountVerificationService

    # Scope to decisions IMPORTED in the window — not issue_date, so old
    # decisions (e.g. 2021) that were only imported today are included, while
    # the historical backlog is never re-scanned.  With no explicit window the
    # reference calendar day is used, preserving daily behaviour byte-for-byte.
    ref, imported_since, imported_until = _parse_import_window(
        reference_date_str, imported_since_str, imported_until_str
    )

    logger.info(
        f"Starting amount verification + correction batch "
        f"(decisions imported {imported_since} → {imported_until})"
    )

    # Resolve the candidate pool ONCE (the heavy aggregate query — now
    # index-backed on created_at).  The service's batch method materialises
    # the limited candidate set; we reuse its query shape via the same
    # service so the candidate selection stays in ONE place.
    verify_service = AmountVerificationService()
    try:
        decisions = verify_service.get_high_value_candidates(
            imported_since=imported_since,
            imported_until=imported_until,
            limit=VERIFY_CANDIDATE_LIMIT,
        )
    except Exception:
        # No amount was touched, so the tail is still safe — and this task is
        # the only thing that queues it, so a failed candidate query must not
        # skip rankings / cache warming / notifications.
        logger.exception(
            "Amount verification candidate query failed — running the "
            "post-import tail anyway"
        )
        _dispatch_post_verification_tail(
            reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
            tail_kind=tail_kind,
            reason="amount_verification_error",
        )
        raise

    total = len(decisions)
    logger.info(
        f"Amount verification: {total} decisions above threshold "
        f"(imported on {ref})"
    )

    if not decisions:
        # Nothing to do — run the finalize path inline (no chord needed) so
        # the rest of the post-import chain still executes.
        finalize_amount_verification.run(
            [],
            reference_date_str=reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
            tail_kind=tail_kind,
        )
        return {
            "status": "completed",
            "reference_date": str(ref),
            "total_candidates": 0,
            "batches_dispatched": 0,
        }

    # Fan out: one child per batch, chord body = finalize + chain continuation.
    decision_ids = [d.id for d in decisions]
    batches = [
        decision_ids[i : i + VERIFY_BATCH_SIZE]
        for i in range(0, len(decision_ids), VERIFY_BATCH_SIZE)
    ]

    header = [
        verify_correct_decision_batch.si(batch)
        for batch in batches
    ]
    # NOTE: the body MUST be a mutable signature (.s) — a chord passes the
    # header results as the body's first positional argument, and .si would
    # silently discard them (batch_summaries would arrive empty).
    body = finalize_amount_verification.s(
        reference_date_str=reference_date_str,
        imported_since_str=imported_since_str,
        imported_until_str=imported_until_str,
        tail_kind=tail_kind,
    )
    # If a header child fails permanently (killed past max_retries, broker
    # loss), Celery marks the chord failed and the body NEVER runs — without
    # this errback, rankings / cache warming / notifications would silently
    # skip that import.  No further amounts will be corrected this run, so
    # dispatching the tail is safe.
    body.link_error(
        amount_verification_chord_error_tail.s(
            reference_date_str=reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
            tail_kind=tail_kind,
        )
    )
    try:
        task_chord = chord(header)(body)
    except Exception:
        # The chord never got dispatched (broker down, serialisation error):
        # no amount was touched, so the tail is still safe — and this task is
        # the only thing that queues it.  Re-raise so the failure surfaces
        # (log_task_run records it as status=error).
        logger.exception(
            "Amount verification chord dispatch failed — running the "
            "post-import tail anyway"
        )
        _dispatch_post_verification_tail(
            reference_date_str,
            imported_since_str=imported_since_str,
            imported_until_str=imported_until_str,
            tail_kind=tail_kind,
            reason="amount_verification_dispatch_error",
        )
        raise

    logger.info(
        f"Amount verification fan-out: {len(batches)} batch(es) of up to "
        f"{VERIFY_BATCH_SIZE} decisions dispatched (chord id {task_chord.id})"
    )

    return {
        "status": "dispatched",
        "reference_date": str(ref),
        "total_candidates": total,
        "batches_dispatched": len(batches),
        "batch_size": VERIFY_BATCH_SIZE,
    }


@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    task_soft_time_limit=1200,
    task_time_limit=1500,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)
def verify_correct_decision_batch(self, decision_ids: list[int]) -> dict:
    """
    Child task: verify AND correct ONE BATCH of decisions (up to
    ``VERIFY_BATCH_SIZE``, passed as an explicit ID list by the parent).

    Runs the per-decision verify (audit trail) + correct (mutates
    verified_amount / invalid marker) paths.  Bounded work per task: at most
    ``VERIFY_BATCH_SIZE`` document reads, so Celery's per-child memory limits
    are effective and one poisoned decision cannot lose the batch
    (per-decision errors are counted, never raised).

    DB hygiene: closes stale persistent connections up front — a child lives
    minutes, not hours, but CONN_MAX_AGE connections can still be stale if
    the worker was idle.
    """
    from django.db import close_old_connections

    from core.models.decisions import Decision
    from core.services.amount_verification_service import AmountVerificationService
    from core.services.data_quality import resolve_detectors, run_detectors, summarize

    close_old_connections()

    verify_service = AmountVerificationService()
    # The registry owns which detectors run here — this task does not name an
    # algorithm.  Post-import Phase 2 is the decimal-shift correction; the
    # non-monetary sweep is Phase 3 (its own flag).
    detectors = resolve_detectors("decimal_shift")

    summary = {
        "verified": 0,
        "discrepancies": 0,
        "corrected": 0,
        "consistent": 0,
        "no_text": 0,
        "skipped": 0,
        "flagged": 0,
        "errors": 0,
    }

    for decision_id in decision_ids:
        try:
            decision = Decision.objects.get(id=decision_id)

            # Phase 1: verification (audit trail + discrepancy detection).
            # Skips decisions that already have a COMPLETED resolution.
            verify_result = verify_service.verify_decision(decision)
            if verify_result["status"] == "completed":
                summary["verified"] += 1
                if verify_result.get("has_discrepancy"):
                    summary["discrepancies"] += 1

            # Phase 2: correction — mutates ``verified_amount`` through the
            # detector selected by the registry (Phase 2 = decimal-shift;
            # the non-monetary sweep is Phase 3, behind its own flag).
            correct_result = summarize(
                run_detectors(
                    decision,
                    detectors,
                    dry_run=False,
                    read_if_missing=True,
                )
            )
            status = correct_result["status"]
            if status in ("corrected", "would_correct"):
                summary["corrected"] += 1
            elif status == "consistent":
                summary["consistent"] += 1
            elif status == "no_text_amounts_found":
                summary["no_text"] += 1
            elif status == "amount_not_in_text":
                summary["flagged"] += 1
            elif status == "flagged" or status.endswith("_as_amount"):
                summary["flagged"] += 1
            else:
                summary["skipped"] += 1
        except Exception as exc:
            logger.error(
                f"verify_correct_decision_batch: decision {decision_id} "
                f"failed: {exc}",
                exc_info=True,
            )
            summary["errors"] += 1

    logger.info(
        f"verify_correct_decision_batch done: {summary} "
        f"({len(decision_ids)} decisions)"
    )
    return summary


@shared_task
@log_task_run(swallow_errors=True)
def amount_verification_chord_error_tail(
    request,
    exc,
    tb,
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
    tail_kind: str = "daily",
):
    """
    Celery errback for the verification chord body.

    Attached via ``link_error`` in ``verify_high_value_amounts``: if a header
    child fails permanently (killed past ``max_retries``, broker loss), Celery
    marks the chord failed and ``finalize_amount_verification`` never runs —
    so without this errback, rankings / cache warming / notifications would
    silently skip that import.

    Celery invokes errbacks as ``(request, exc, traceback)``; the reference
    date, import-time window and tail shape arrive as partial kwargs bound when
    the chord is built.  Running the tail here is safe: the amounts the dead
    child never corrected simply stay uncorrected until the next import.
    """
    logger.error(
        f"Amount verification chord FAILED ({exc!r}) — dispatching the "
        f"post-import tail anyway"
    )
    tail_task_id = _dispatch_post_verification_tail(
        reference_date_str,
        imported_since_str=imported_since_str,
        imported_until_str=imported_until_str,
        tail_kind=tail_kind,
        reason="amount_verification_chord_error",
    )
    return {
        "status": "tail_dispatched",
        "reason": "amount_verification_chord_error",
        "chord_error": str(exc),
        "tail_task_id": tail_task_id,
    }


@shared_task
@log_task_run(swallow_errors=True)
def finalize_amount_verification(
    batch_summaries: list[dict],
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
    tail_kind: str = "daily",
):
    """
    Chord body: aggregate child results, invalidate caches, run discovery,
    and dispatch the post-verification tail
    (see ``_dispatch_post_verification_tail``).

    Receives the list of per-batch summary dicts from the chord header.
    This is the single dispatch point of the tail on the chord path — the
    orchestrator queued only ``verify_high_value_amounts`` — so the ordering
    guarantee (amounts corrected BEFORE anything reads them) still holds,
    without any tail task ever being queued twice.

    The import-time window strings (``imported_since_str``/``imported_until_str``)
    are threaded from ``verify_high_value_amounts`` so the discovery sweep runs
    on the same window the candidates were selected from; with neither string
    the reference calendar day is used.  ``tail_kind`` selects the tail shape
    (``"daily"`` or ``"hourly"``) and does not affect the discovery sweep.
    """
    # Same window resolution as the parent, so candidate selection and the
    # discovery sweep cannot drift apart.
    ref, imported_since, imported_until = _parse_import_window(
        reference_date_str, imported_since_str, imported_until_str
    )

    # ── Aggregate child summaries ─────────────────────────────────────
    totals = {
        "verified": 0,
        "discrepancies": 0,
        "corrected": 0,
        "consistent": 0,
        "no_text": 0,
        "skipped": 0,
        "flagged": 0,
        "errors": 0,
    }
    for s in batch_summaries or []:
        if not isinstance(s, dict):
            continue
        for key in totals:
            totals[key] += s.get(key, 0) or 0

    logger.info(
        f"Amount verification + correction complete: {totals} "
        f"({len(batch_summaries or [])} batch(es))"
    )

    # ── Amounts changed → drop the analytics caches that encode them ──
    # The warm step later in this chain repopulates only the exact
    # (view, window, limit) keys it knows, so any OTHER cached range would
    # keep serving pre-correction figures.  These prefixes cover the views
    # that read amounts via the facet layer (explore_orgs / da_top_pairs are
    # NOT matched by the "top_" prefix).
    #
    # DAILY ONLY: the hourly tail re-warms just the (today, today) window
    # (see _post_verification_tail_chain).  Invalidating on an hourly run
    # would delete the nightly daily tail's weekly/monthly/yearly keys and
    # leave them cold until the next daily run — every dashboard section then
    # eats a cache miss + defer_on_miss warm.  Hourly runs already accept
    # larger-window staleness until the nightly tail
    # (docs/en/AUTO_IMPORT_FLAG_MATRIX.md §4.4), so keep that same contract
    # instead of dropping caches this tail cannot rebuild.  Today's window is
    # unaffected: warm_today_window writes over its keys right after this task.
    amounts_changed = bool(
        totals["corrected"] or totals["discrepancies"] or totals.get("flagged")
    )
    if amounts_changed and tail_kind != "hourly":
        try:
            from core.services.response_cache_service import response_cache

            invalidated = sum(
                response_cache.invalidate_prefix(prefix, keep_stale=True)
                for prefix in ("top_", "da_top_pairs", "explore_orgs")
            )
            logger.info(
                f"Amount correction changed values — invalidated {invalidated} "
                f"amount-dependent analytics cache key(s)"
            )
        except Exception:
            # Stale caches are self-healing (TTL + next import's warmup);
            # a Redis hiccup here must not block the tail dispatch below.
            logger.exception(
                "Cache invalidation after amount verification failed — "
                "stale analytics caches may persist until the next import"
            )

    # ── Discovery / treatment (non-monetary values recorded as amounts) ──
    # DB-only sweep (no document read).  Reporting is always on; writing the
    # invalid-amount marker is opt-in behind
    # POST_IMPORT_AMOUNT_ANOMALY_TREATMENT_ENABLED, because it drops the row
    # out of every monetary aggregation.  See _discover_non_monetary_values.
    try:
        anomaly_treatment = feature_flags.is_enabled(
            "POST_IMPORT_AMOUNT_ANOMALY_TREATMENT_ENABLED"
        )
        discovery_result = _discover_non_monetary_values(
            imported_since=imported_since,
            imported_until=imported_until,
            apply=anomaly_treatment,
        )
        if anomaly_treatment and discovery_result.get("applied_fields"):
            totals["flagged"] = totals.get("flagged", 0) + discovery_result[
                "applied_fields"
            ]
    except Exception as exc:
        # This sweep must not skip the tail: a failure here is reported, not
        # fatal (the tail is what keeps rankings/caches/notifications fresh).
        logger.exception("Non-monetary-value discovery failed")
        discovery_result = {"status": "error", "error": str(exc)}

    # ── Continue the post-import chain ────────────────────────────────
    # The orchestrator queued ONLY ``verify_high_value_amounts``, so this is
    # the single dispatch point of the tail for this run — amount correction
    # (the chord children) has finished by the time we get here.  Everything
    # above is individually wrapped so a failure there cannot keep this
    # dispatch from running.
    continuation_task_id = _dispatch_post_verification_tail(
        reference_date_str,
        imported_since_str=imported_since_str,
        imported_until_str=imported_until_str,
        tail_kind=tail_kind,
        reason="amount_verification_complete",
    )

    return {
        "status": "completed",
        "reference_date": str(ref),
        "totals": totals,
        "discovery": discovery_result,
        "continuation_task_id": continuation_task_id,
    }


def _discover_non_monetary_values(
    imported_since=None,
    imported_until=None,
    apply: bool = False,
) -> dict:
    """
    Find decisions imported in the window whose recorded amount is actually a
    non-monetary value (AFM/KAE), and (optionally) flag them.

    Reporting is always safe: the sweep reads only the database, never a
    document, and it never writes ``verified_amount`` — the guard refuses to
    write such a value there, because the real amount is unknown.

    ``apply=True`` additionally writes the **invalid-amount marker**
    (``invalid_amount_reason`` / ``_value`` / ``_flagged_at``) so the decision
    leaves every monetary aggregation and enters the feedback pool.  That is
    the treatment half of the guard; it is opt-in because it is a write.
    Callers must gate it on
    ``POST_IMPORT_AMOUNT_ANOMALY_TREATMENT_ENABLED``.

    The detector (``data_quality.NonMonetaryValueDetector``) owns the
    detection *and* the write, so this sweep cannot drift from the CLI/admin
    path that runs the same detector.
    """
    from core.models.decisions import Decision
    from core.services.data_quality import NonMonetaryValueDetector
    from core.services.non_monetary_value_guard import KIND_AFM, KIND_KAE

    detector = NonMonetaryValueDetector()

    decisions = (
        Decision.objects.filter(
            amount_fields__isnull=False,
        )
        .prefetch_related("entity_relationships__entity", "amount_fields")
        .distinct()
    )
    if imported_since is not None:
        decisions = decisions.filter(created_at__gte=imported_since)
    if imported_until is not None:
        decisions = decisions.filter(created_at__lt=imported_until)

    afm_count = 0
    kae_count = 0
    applied_decisions = 0
    applied_fields = 0
    flagged: list[dict] = []

    for decision in decisions.iterator(chunk_size=500):
        outcome = detector.scan(decision)
        if not outcome.detected:
            continue

        if apply:
            # ``apply`` re-detects (the detector is DB-only and idempotent);
            # going through it keeps a single write path.
            written = detector.apply(decision, outcome)
            if written:
                applied_decisions += 1
                applied_fields += written

        for finding in outcome.findings:
            if finding.kind == KIND_AFM:
                afm_count += 1
            elif finding.kind == KIND_KAE:
                kae_count += 1
            flagged.append(
                {
                    "ada": decision.ada,
                    "kind": finding.kind,
                    "source_field": finding.source_field,
                    "amount": finding.recorded,
                    "matched_value": finding.payload.get("matched_value", ""),
                }
            )
            logger.warning(
                f"Non-monetary-value-as-amount: decision {decision.id} "
                f"({decision.ada}) {finding.source_field}={finding.recorded} "
                f"equals {finding.kind} {finding.payload.get('matched_value', '')}"
                f"{' [flagged]' if apply else ' [report only]'}"
            )

    result = {
        "afm_anomalies": afm_count,
        "kae_anomalies": kae_count,
        "total_anomalies": afm_count + kae_count,
        "applied_decisions": applied_decisions,
        "applied_fields": applied_fields,
        "sample": flagged[:50],
    }
    logger.info(f"Non-monetary-value discovery: {result}")
    return result


# ---------------------------------------------------------------------------
# Counterpart recovery — self-as-counterpart decisions
# ---------------------------------------------------------------------------
# Runs in both the daily and hourly tails.  Hourly scopes candidates to the
# import window (``imported_since`` → ``imported_until``), so each decision is
# examined once, not once per hour; recovery runs before ``warm_today_window``
# so intra-day cached totals include the repaired relationship.

COUNTERPART_RECOVERY_CANDIDATE_LIMIT = int(
    os.environ.get("COUNTERPART_RECOVERY_LIMIT", "200")
)


def run_counterpart_recovery_maintenance(
    entity_ids: set[int], *, tail_kind: str = "daily"
) -> None:
    """Refresh stats and caches after counterpart relationships changed.

    Shared by the post-import tail, the manual ``recover_counterparts``
    command, and the backfill job finalizer.  ``entity_ids`` should cover both
    the old (self) and new (recovered) entities.  Errors are logged and
    swallowed: maintenance must never fail the caller that already applied a
    repair.
    """
    entity_ids = {eid for eid in (entity_ids or set()) if eid is not None}
    if not entity_ids:
        return

    try:
        from core.services.afm_entity_stats_service import (
            AFMEntityStatsService,
        )

        AFMEntityStatsService().compute_entities(entity_ids)
    except Exception:
        logger.exception(
            "Counterpart recovery: AFMEntityStats recomputation failed"
        )

    try:
        from core.services.response_cache_service import response_cache

        # Same contract as finalize_amount_verification: the hourly tail
        # re-warms ONLY the (today, today) window, so dropping the
        # weekly/monthly/yearly analytics keys would leave them cold until
        # the nightly run.  Today's keys are overwritten by
        # warm_today_window right after this task; the larger windows
        # cannot contain a decision imported today unless its issue date is
        # historical, which is the daily tail's job.
        prefixes = ["browse"]
        if tail_kind != "hourly":
            prefixes = [
                "top_",
                "da_top_pairs",
                "explore_orgs",
                "browse",
            ]
        invalidated = sum(
            response_cache.invalidate_prefix(
                prefix, keep_stale=prefix != "browse"
            )
            for prefix in prefixes
        )
        logger.info(
            f"Counterpart recovery changed entities — invalidated "
            f"{invalidated} cache key(s) for {prefixes}"
        )
    except Exception:
        logger.exception(
            "Counterpart recovery: cache invalidation failed"
        )


EXTRACTION_PROCESSING_STALL_MINUTES = 30


@shared_task
@log_task_run(swallow_errors=True)
def reap_stale_document_extractions(batch_size: int = 200):
    """Reset DocumentExtraction rows stuck in PROCESSING by a dead worker.

    A worker killed mid-extraction leaves ``extraction_status=PROCESSING`` with
    no reaper.  ``process_document`` only detects this lazily when it is called
    again, so rows whose decisions never get re-processed stay stuck forever
    (and callers see phantom "still processing" rows from days ago).  Reset old
    PROCESSING rows to PENDING so the next extraction attempt can re-run them.
    """
    from django.db.models import F
    from django.utils import timezone

    from core.models.document_analysis import DocumentExtraction, ProcessingStatus

    cutoff = timezone.now() - timedelta(
        minutes=EXTRACTION_PROCESSING_STALL_MINUTES
    )
    stale_ids = list(
        DocumentExtraction.objects.filter(
            extraction_status=ProcessingStatus.PROCESSING,
            updated_at__lt=cutoff,
        )
        .order_by("updated_at")
        .values_list("id", flat=True)[:batch_size]
    )
    if not stale_ids:
        return {"status": "ok", "reset": 0}

    updated = DocumentExtraction.objects.filter(
        id__in=stale_ids,
        extraction_status=ProcessingStatus.PROCESSING,
        updated_at__lt=cutoff,
    ).update(
        extraction_status=ProcessingStatus.PENDING,
        error_message="Reset from stale PROCESSING after 30 minutes without progress",
        retry_count=F("retry_count") + 1,
        updated_at=timezone.now(),
    )
    logger.warning(
        f"[reap_stale_document_extractions] Reset {updated} extraction(s) "
        f"stuck in PROCESSING for >{EXTRACTION_PROCESSING_STALL_MINUTES}m"
    )
    return {"status": "ok", "reset": updated, "extraction_ids": stale_ids}


@shared_task(
    task_soft_time_limit=1200,
    task_time_limit=1500,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)
def recover_self_counterparts(
    reference_date_str: str | None = None,
    imported_since_str: str | None = None,
    imported_until_str: str | None = None,
    limit: int | None = None,
    tail_kind: str = "daily",
    ada: str | None = None,
    allow_ocr: bool = False,
):
    """
    Recover the real counterpart for decisions whose counterpart AFM equals
    the issuing org's own VAT number.

    Runs after amount verification (so ``verified_amount`` reflects the same
    text) and before entity rankings/cache warming/notifications.  Each
    decision is isolated: one failure is counted, never raised.  When the
    feature flag is off this returns a ``skipped`` dict — the tail keeps going.

    ``tail_kind`` is accepted for chain-signature compatibility; hourly runs
    are window-scoped by the caller and intentionally behave the same here.

    ``ada`` restricts the run to a single decision (used by the late-OCR hook)
    and ignores the import window.  OCR is enabled by default for import tails
    (``COUNTERPART_RECOVERY_TAIL_OCR_ENABLED=true``); operators can disable it
    with ``COUNTERPART_RECOVERY_TAIL_OCR_ENABLED=false`` to keep the tail
    native-text-only and defer scanned decisions to an OCR backfill job.

    Returns counts: candidates, recovered, needs_review, no_candidate,
    already_recovered, ai_calls, errors.
    """
    if not feature_flags.is_enabled("COUNTERPART_RECOVERY_ENABLED"):
        logger.debug(
            "COUNTERPART_RECOVERY_ENABLED is disabled, skipping counterpart "
            "recovery"
        )
        return {"status": "skipped", "reason": "feature_flag_disabled"}

    from django.db import close_old_connections

    from core.services.counterpart_recovery_service import (
        CounterpartRecoveryService,
    )

    # Children/batch tasks must not reuse stale CONN_MAX_AGE connections.
    close_old_connections()

    allow_ocr = allow_ocr or os.environ.get(
        "COUNTERPART_RECOVERY_TAIL_OCR_ENABLED", "true"
    ).lower() == "true"

    ref, imported_since, imported_until = _parse_import_window(
        reference_date_str, imported_since_str, imported_until_str
    )

    service = CounterpartRecoveryService()
    try:
        if ada:
            candidates = service.get_candidates(ada=ada, limit=1)
        else:
            candidates = service.get_candidates(
                imported_since=imported_since,
                imported_until=imported_until,
                limit=limit or COUNTERPART_RECOVERY_CANDIDATE_LIMIT,
            )
    except Exception as exc:
        logger.exception("Counterpart recovery candidate query failed")
        return {"status": "error", "error": str(exc)}

    summary = {
        "status": "completed",
        "reference_date": str(ref),
        "candidates": len(candidates),
        "recovered": 0,
        "needs_review": 0,
        "no_candidate": 0,
        "already_recovered": 0,
        "skipped": 0,
        "ai_calls": 0,
        "errors": 0,
    }

    affected_entity_ids: set[int] = set()

    for decision in candidates:
        try:
            before_ids = set(
                decision.entity_relationships.values_list("entity_id", flat=True)
            )
            result = service.recover_decision(decision, allow_ocr=allow_ocr)
            status = result.get("status")

            if status == "recovered":
                summary["recovered"] += 1
            elif status == "needs_review":
                summary["needs_review"] += 1
            elif status == "no_candidate":
                summary["no_candidate"] += 1
            elif status == "already_recovered":
                summary["already_recovered"] += 1
            elif status == "skipped":
                summary["skipped"] += 1

            if result.get("method") == "AI_TEXT":
                summary["ai_calls"] += 1

            after_ids = set(
                decision.entity_relationships.values_list("entity_id", flat=True)
            )
            affected_entity_ids |= before_ids | after_ids
            result_ids = result.get("entity_ids") or {}
            for key in ("original", "chosen"):
                entity_id = result_ids.get(key)
                if entity_id is not None:
                    affected_entity_ids.add(entity_id)
        except Exception as exc:
            logger.error(
                f"Counterpart recovery failed for decision {decision.id} "
                f"({decision.ada}): {exc}",
                exc_info=True,
            )
            summary["errors"] += 1

    run_counterpart_recovery_maintenance(
        affected_entity_ids, tail_kind=tail_kind
    )

    logger.info(
        f"Self-counterpart check (post-import) complete: "
        f"{summary['candidates']} candidate(s), "
        f"{summary['recovered']} recovered, {summary['needs_review']} "
        f"needs_review, {summary['errors']} error(s)"
    )
    return summary
