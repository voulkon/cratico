"""
Celery tasks for the counterpart-recovery backfill job.

Flow
----
``run_counterpart_recovery_job`` snapshots the repairable pool (ordered by
value/recency) into ``CounterpartRecoveryJobResult`` rows, then calls the
dispatcher.

``dispatch_counterpart_recovery_job`` keeps up to ``job.max_inflight`` results
in flight (1 for OCR/audit, a configurable higher value for the fetch-heavy
no-OCR pass), honours the import-pause guard and retry backoff, times out
stuck dispatches, and finalizes the job once every result is terminal.

``recover_counterpart_decision[_no_ocr]`` handles one result.  For an OCR/audit
job the service ``recover_decision(allow_ocr=...)`` owns extraction/OCR.  For
an ``apply --no-ocr`` job the task explicitly fetches + parses native text
first (because the service's ``allow_ocr=False`` contract never fetches) and
marks scanned documents ``needs_ocr`` instead of writing dead-end review
attempts; a follow-up OCR job can target those via ``parent_job``.

No new OCR semaphore is introduced: OCR still goes through the service and
``OcrAdmission``.  The only concurrency change is that plain fetch/parse
results do not hold the single OCR slot.
"""

from __future__ import annotations

import os
from datetime import timedelta

from celery import shared_task
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from loguru import logger

from core.models.counterpart_recovery_job import (
    TERMINAL_RESULT_STATUSES,
    CounterpartRecoveryJob,
    CounterpartRecoveryJobResult,
    RecoveryJobMode,
    RecoveryJobPauseReason,
    RecoveryJobResultStatus,
    RecoveryJobStatus,
)

JOB_LOCK_KEY = "counterpart_recovery_job_lock"
IMPORT_PAUSE_RETRY_SECONDS_FALLBACK = 300
INFLIGHT_TIMEOUT_FALLBACK_SECONDS = 1800
OCR_FOLLOWUP_COOLDOWN_SECONDS = 30
SNAPSHOT_LOCK_TIMEOUT_SECONDS = 3600

OCR_RETRY_BACKOFF = (900, 3600, 21600)
EXTRACTION_RETRY_BACKOFF = (300, 1800, 7200)

# Import phases that actually consume worker/DB capacity and therefore pause
# counterpart recovery.  A ``pending`` import is only queued and must not
# pause a running job; with continuous backfill/hourly jobs a pending import
# is almost always present.
_ACTIVE_IMPORT_STATUSES = (
    "running",
    "fetching",
    "splitting",
    "processing",
)

_RESULT_COUNTER_FIELDS = {
    RecoveryJobResultStatus.WOULD_APPLY: "would_apply",
    RecoveryJobResultStatus.RECOVERED: "recovered",
    RecoveryJobResultStatus.NEEDS_REVIEW: "needs_review",
    RecoveryJobResultStatus.NEEDS_OCR: "needs_ocr",
    RecoveryJobResultStatus.NO_CANDIDATE: "no_candidate",
    RecoveryJobResultStatus.NO_TEXT: "no_text",
    RecoveryJobResultStatus.ALREADY_RECOVERED: "already_recovered",
    RecoveryJobResultStatus.SKIPPED: "skipped",
    RecoveryJobResultStatus.ERROR: "errors",
}


# ----------------------------------------------------------------------
# Configuration helpers (read at call time so tests/ops can override)
# ----------------------------------------------------------------------


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _pause_during_import() -> bool:
    value = os.environ.get("COUNTERPART_RECOVERY_PAUSE_DURING_IMPORT", "true")
    return str(value).strip().lower() not in ("0", "false", "no", "off")


def _inflight_timeout_seconds() -> int:
    return _env_int(
        "COUNTERPART_RECOVERY_INFLIGHT_TIMEOUT_SECONDS",
        INFLIGHT_TIMEOUT_FALLBACK_SECONDS,
    )


def _import_pause_seconds() -> int:
    return _env_int(
        "COUNTERPART_RECOVERY_IMPORT_PAUSE_SECONDS",
        IMPORT_PAUSE_RETRY_SECONDS_FALLBACK,
    )


def _task_rate_limit() -> str | None:
    value = os.environ.get("COUNTERPART_RECOVERY_TASK_RATE_LIMIT", "6/m")
    return value or None


def release_job_lock(job_id=None) -> None:
    """Release the creation lock when it belongs to *job_id* (or always)."""
    try:
        if job_id is not None:
            current = cache.get(JOB_LOCK_KEY)
            if current is not None and current != str(job_id):
                return
        cache.delete(JOB_LOCK_KEY)
    except Exception:
        logger.warning("Counterpart recovery: failed to release job lock")


def _pause_phases() -> tuple[str, ...]:
    """Import statuses that pause counterpart recovery (env-overridable)."""
    raw = os.environ.get("COUNTERPART_RECOVERY_PAUSE_PHASES")
    if raw is None:
        return _ACTIVE_IMPORT_STATUSES
    return tuple(phase.strip() for phase in raw.split(",") if phase.strip())


def _active_import_exists() -> bool:
    from core.models.import_jobs import ImportJob

    phases = _pause_phases()
    if not phases:
        return False
    return ImportJob.objects.filter(status__in=phases).exists()


def _enqueue_task(task, *args, countdown: int = 0, **kwargs) -> None:
    """Enqueue a Celery task (single seam for tests)."""
    task.apply_async(
        args=list(args), kwargs=kwargs or None, countdown=max(0, int(countdown))
    )


def _enqueue_dispatch(job_id, countdown: int = 0) -> None:
    _enqueue_task(dispatch_counterpart_recovery_job, str(job_id), countdown=countdown)


def _snapshot_lock_key(job_id) -> str:
    return f"{JOB_LOCK_KEY}:snapshot:{job_id}"


# ----------------------------------------------------------------------
# Job start / candidate resolution
# ----------------------------------------------------------------------


def _bulk_create_results(job, rows) -> int:
    """Create pending result rows in the given (already priority-ordered) order."""
    objects = [
        CounterpartRecoveryJobResult(
            job=job,
            decision_id=decision_id,
            status=RecoveryJobResultStatus.PENDING,
            priority_value=priority_value,
            priority_date=priority_date,
        )
        for decision_id, priority_value, priority_date in rows
    ]
    for start in range(0, len(objects), 1000):
        CounterpartRecoveryJobResult.objects.bulk_create(
            objects[start : start + 1000], batch_size=1000
        )
    return len(objects)


def _candidates_from_parent(job) -> list[tuple]:
    parent = job.parent_job
    if parent is None:
        return []
    return list(
        parent.results.filter(status=RecoveryJobResultStatus.NEEDS_OCR)
        .order_by("id")
        .values_list("decision_id", "priority_value", "priority_date")
    )


def _run_job(job_id, task_id=None):
    from core.services.counterpart_recovery_pool import (
        resolve_priority_candidates,
    )

    try:
        job = CounterpartRecoveryJob.objects.select_related("parent_job").get(
            job_id=job_id
        )
    except CounterpartRecoveryJob.DoesNotExist:
        logger.error(f"CounterpartRecoveryJob {job_id} not found")
        return {"status": "error", "reason": "job_not_found"}

    if job.status in (
        RecoveryJobStatus.COMPLETED,
        RecoveryJobStatus.CANCELLED,
        RecoveryJobStatus.FAILED,
    ):
        return {"status": "skipped", "reason": job.status}

    if job.results.exists():
        job.mark_started(celery_task_id=task_id)
        _enqueue_dispatch(job.job_id)
        return {"status": "ok", "job_id": str(job.job_id), "resolved": "existing"}

    snapshot_lock_key = _snapshot_lock_key(job_id)
    snapshot_token = task_id or str(job.job_id)
    if not cache.add(
        snapshot_lock_key,
        snapshot_token,
        SNAPSHOT_LOCK_TIMEOUT_SECONDS,
    ):
        return {"status": "skipped", "reason": "snapshot_in_progress"}

    try:
        try:
            if job.parent_job_id:
                rows = _candidates_from_parent(job)
            else:
                org_uids = job.effective_org_uids()
                candidates = resolve_priority_candidates(
                    imported_since=job.imported_since,
                    imported_until=job.imported_until,
                    org_uids=org_uids or None,
                    since_id=job.last_decision_id,
                    order_by=job.order_by,
                    limit=job.limit,
                    min_amount=job.min_amount,
                    decision_type_uids=job.decision_type_uids or None,
                    exclude_decision_type_uids=job.exclude_decision_type_uids or None,
                )
                rows = [
                    (item.decision_id, item.priority_value, item.priority_date)
                    for item in candidates
                ]

            total = _bulk_create_results(job, rows)
            with transaction.atomic():
                locked = CounterpartRecoveryJob.objects.select_for_update().get(
                    pk=job.pk
                )
                locked.total_candidates = total
                locked.status = RecoveryJobStatus.RUNNING
                locked.started_at = locked.started_at or timezone.now()
                if task_id:
                    locked.celery_task_id = task_id
                locked.save(
                    update_fields=[
                        "total_candidates",
                        "status",
                        "started_at",
                        "celery_task_id",
                        "updated_at",
                    ]
                )
            _enqueue_dispatch(job.job_id)
            return {
                "status": "ok",
                "job_id": str(job.job_id),
                "total_candidates": total,
            }
        except Exception as exc:  # noqa: BLE001 - surface on the job row
            logger.exception(f"CounterpartRecoveryJob {job_id} failed to start")
            job.mark_failed(str(exc))
            release_job_lock(job.job_id)
            raise
    finally:
        try:
            if cache.get(snapshot_lock_key) == snapshot_token:
                cache.delete(snapshot_lock_key)
        except Exception:
            logger.warning("Counterpart recovery: failed to release snapshot lock")


@shared_task(
    bind=True,
    name="core.tasks.tasks_counterpart_recovery.run_counterpart_recovery_job",
    task_soft_time_limit=1500,
    task_time_limit=1740,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)
def run_counterpart_recovery_job(self, job_id):
    task_id = getattr(getattr(self, "request", None), "id", None)
    return _run_job(job_id, task_id=task_id)


# ----------------------------------------------------------------------
# Dispatcher
# ----------------------------------------------------------------------


def _record_stale_inflight(job) -> int:
    now = timezone.now()
    cutoff = now - timedelta(seconds=_inflight_timeout_seconds())
    stale = list(
        job.results.select_for_update(skip_locked=True)
        .filter(
            status__in=(
                RecoveryJobResultStatus.DISPATCHED,
                RecoveryJobResultStatus.RUNNING,
            ),
            dispatched_at__lt=cutoff,
        )
        .order_by("id")
    )
    for result in stale:
        _mark_terminal_locked(
            result,
            status=RecoveryJobResultStatus.ERROR,
            reason="inflight_timeout",
            error=(
                "In-flight timeout: no completion after "
                f"{_inflight_timeout_seconds()}s"
            ),
        )
    return len(stale)


def _create_chained_job_locked(job):
    """Create the follow-up job row (if any) in the same transaction.

    Two independent chain steps:

    1. A no-OCR apply job with ``chain_ocr`` whose results include
       ``needs_ocr`` gets a child OCR follow-up targeting those results.
    2. A window job (``chain_window_days``) gets the next older import window
       once it completes.  An OCR follow-up job advances the window using its
       parent's window/config; the next window job is never a ``parent_job``
       (that field select's the parent's needs_ocr results).
    """
    base = job
    if job.parent_job_id:
        base = CounterpartRecoveryJob.objects.get(pk=job.parent_job_id)

    if (
        not job.parent_job_id
        and job.chain_ocr
        and job.mode == RecoveryJobMode.APPLY
        and not job.allow_ocr
        and job.results.filter(status=RecoveryJobResultStatus.NEEDS_OCR).exists()
    ):
        return CounterpartRecoveryJob.objects.create(
            created_by=job.created_by,
            mode=RecoveryJobMode.APPLY,
            allow_ocr=True,
            parent_job=job,
            org_uid=job.org_uid,
            org_uids=list(job.org_uids or []),
            decision_type_uids=list(job.decision_type_uids or []),
            exclude_decision_type_uids=list(job.exclude_decision_type_uids or []),
            order_by=job.order_by,
            cooldown_seconds=OCR_FOLLOWUP_COOLDOWN_SECONDS,
            max_inflight=1,
            imported_since=job.imported_since,
            imported_until=job.imported_until,
            min_amount=job.min_amount,
            chain_window_days=job.chain_window_days,
            chain_floor=job.chain_floor,
            chain_ocr=job.chain_ocr,
        )

    if (
        not base.chain_window_days
        or base.imported_since is None
        or base.chain_floor is None
    ):
        return None
    next_until = base.imported_since
    floor = base.chain_floor
    if next_until <= floor:
        return None
    next_since = max(floor, next_until - timedelta(days=base.chain_window_days))
    if next_since >= next_until:
        return None
    return CounterpartRecoveryJob.objects.create(
        created_by=base.created_by,
        mode=base.mode,
        allow_ocr=base.allow_ocr,
        limit=base.limit,
        min_amount=base.min_amount,
        imported_since=next_since,
        imported_until=next_until,
        org_uid=base.org_uid,
        org_uids=list(base.org_uids or []),
        decision_type_uids=list(base.decision_type_uids or []),
        exclude_decision_type_uids=list(base.exclude_decision_type_uids or []),
        order_by=base.order_by,
        cooldown_seconds=base.cooldown_seconds,
        max_inflight=base.max_inflight,
        last_decision_id=base.last_decision_id,
        chain_window_days=base.chain_window_days,
        chain_floor=base.chain_floor,
        chain_ocr=base.chain_ocr,
    )


def _start_chained_job(previous_job_id, next_job_id) -> None:
    release_job_lock(previous_job_id)
    try:
        cache.set(JOB_LOCK_KEY, str(next_job_id), 86400)
    except Exception:
        logger.warning("Counterpart recovery: failed to move job lock to child")
    try:
        _enqueue_task(run_counterpart_recovery_job, str(next_job_id))
    except Exception:
        logger.exception(
            f"Counterpart recovery: failed to enqueue chained job {next_job_id}"
        )


def _maybe_finalize_locked(job) -> bool:
    if job.results.exclude(status__in=TERMINAL_RESULT_STATUSES).exists():
        return False
    entity_ids: set[int] = set()
    for original_id, chosen_id in job.results.values_list(
        "original_entity_id", "chosen_entity_id"
    ):
        if original_id:
            entity_ids.add(original_id)
        if chosen_id:
            entity_ids.add(chosen_id)
    next_job = _create_chained_job_locked(job)
    next_job_id = next_job.job_id if next_job is not None else None
    job.status = RecoveryJobStatus.COMPLETED
    job.completed_at = timezone.now()
    job.paused_reason = None
    job.save(update_fields=["status", "completed_at", "paused_reason", "updated_at"])
    job_id = str(job.job_id)
    if next_job_id is not None:
        transaction.on_commit(lambda: _start_chained_job(job_id, next_job_id))
    else:
        transaction.on_commit(lambda: release_job_lock(job_id))
    # Intermediate chain jobs only invalidate the cheap browse cache; global
    # analytics keys are invalidated once when the final job in the chain
    # completes (avoids re-warming heavy windows after every window/OCR job).
    tail_kind = "hourly" if next_job_id is not None else "daily"
    transaction.on_commit(lambda: _run_maintenance(entity_ids, tail_kind=tail_kind))
    return True


def _run_maintenance(entity_ids: set[int], *, tail_kind: str = "daily") -> None:
    if not entity_ids:
        return
    try:
        from core.tasks.tasks_post_import import run_counterpart_recovery_maintenance

        run_counterpart_recovery_maintenance(entity_ids, tail_kind=tail_kind)
    except Exception:
        logger.exception("Counterpart recovery job: maintenance failed")


def _dispatch_job(job_id):
    now = timezone.now()
    dispatched = 0
    with transaction.atomic():
        try:
            job = CounterpartRecoveryJob.objects.select_for_update().get(job_id=job_id)
        except CounterpartRecoveryJob.DoesNotExist:
            return {"status": "error", "reason": "job_not_found"}

        if job.status in (
            RecoveryJobStatus.CANCELLED,
            RecoveryJobStatus.COMPLETED,
            RecoveryJobStatus.FAILED,
        ):
            return {"status": "skipped", "reason": job.status}
        if (
            job.status == RecoveryJobStatus.PAUSED
            and job.paused_reason != RecoveryJobPauseReason.IMPORT
        ):
            return {"status": "paused", "reason": "operator"}

        stale = _record_stale_inflight(job)

        if _pause_during_import() and _active_import_exists():
            if (
                job.status != RecoveryJobStatus.PAUSED
                or job.paused_reason != RecoveryJobPauseReason.IMPORT
            ):
                job.status = RecoveryJobStatus.PAUSED
                job.paused_reason = RecoveryJobPauseReason.IMPORT
                job.save(update_fields=["status", "paused_reason", "updated_at"])
            delay = _import_pause_seconds()
            transaction.on_commit(
                lambda: _enqueue_dispatch(job.job_id, countdown=delay)
            )
            return {"status": "paused", "reason": "import", "delay": delay}

        if (
            job.status == RecoveryJobStatus.PAUSED
            and job.paused_reason == RecoveryJobPauseReason.IMPORT
        ):
            job.status = RecoveryJobStatus.RUNNING
            job.paused_reason = None
            job.save(update_fields=["status", "paused_reason", "updated_at"])

        if job.status == RecoveryJobStatus.PENDING:
            job.status = RecoveryJobStatus.RUNNING
            job.started_at = job.started_at or now
            job.save(update_fields=["status", "started_at", "updated_at"])

        inflight_count = job.results.filter(
            status__in=(
                RecoveryJobResultStatus.DISPATCHED,
                RecoveryJobResultStatus.RUNNING,
            )
        ).count()
        max_inflight = max(1, int(job.max_inflight or 1))
        free_slots = max_inflight - inflight_count

        due_ids: list[int] = []
        if free_slots > 0:
            due_ids = list(
                job.results.select_for_update(skip_locked=True)
                .filter(
                    Q(status=RecoveryJobResultStatus.PENDING)
                    | Q(
                        status=RecoveryJobResultStatus.RETRY,
                        next_retry_at__lte=now,
                    )
                )
                .order_by("id")
                .values_list("id", flat=True)[:free_slots]
            )

        # Only materialize the full rows for the few selected results we dispatch.
        due_rows = (
            list(
                CounterpartRecoveryJobResult.objects.filter(id__in=due_ids)
                .select_related("decision")
                .order_by("id")
            )
            if due_ids
            else []
        )

        # Ready-to-send args are committed via on_commit so a worker never sees
        # a still-pending result row before the status update commits.
        dry_run = job.mode == RecoveryJobMode.AUDIT
        apply = job.mode == RecoveryJobMode.APPLY
        allow_ocr = bool(job.allow_ocr) and not dry_run
        dispatch_job_id = job.job_id
        for result in due_rows:
            result.status = RecoveryJobResultStatus.DISPATCHED
            result.dispatched_at = now
            result.next_retry_at = None
            result.save(update_fields=["status", "dispatched_at", "next_retry_at"])
            dispatched += 1
            decision_id = result.decision_id
            result_id = result.id
            if apply and not allow_ocr:
                task = recover_counterpart_decision_no_ocr
            else:
                task = recover_counterpart_decision
            transaction.on_commit(
                lambda task=task, d=decision_id, r=result_id, dr=dry_run, ap=apply, oc=allow_ocr: _enqueue_task(
                    task, d, r, dr, ap, oc
                )
            )

        if dispatched == 0:
            finalized = _maybe_finalize_locked(job)
            if not finalized:
                # Schedule the next wake-up for future retries so a job never
                # idles after an operator/import pause or retry backoff.
                next_retry = (
                    job.results.filter(status=RecoveryJobResultStatus.RETRY)
                    .order_by("next_retry_at")
                    .values_list("next_retry_at", flat=True)
                    .first()
                )
                if next_retry is not None:
                    delay = max(1, int((next_retry - now).total_seconds()))
                    transaction.on_commit(
                        lambda: _enqueue_dispatch(dispatch_job_id, countdown=delay)
                    )
            status = "completed" if finalized else "waiting"
        else:
            status = "dispatched"

        return {
            "status": status,
            "dispatched": dispatched,
            "stale": stale,
        }


@shared_task(
    bind=True,
    name="core.tasks.tasks_counterpart_recovery.dispatch_counterpart_recovery_job",
)
def dispatch_counterpart_recovery_job(self, job_id):
    return _dispatch_job(job_id)


@shared_task(
    name="core.tasks.tasks_counterpart_recovery.sweep_counterpart_recovery_jobs",
)
def sweep_counterpart_recovery_jobs():
    """Recover timed-out dispatches / due retries for active jobs."""
    active_statuses = [RecoveryJobStatus.PENDING, RecoveryJobStatus.RUNNING]
    job_ids = list(
        CounterpartRecoveryJob.objects.filter(status__in=active_statuses).values_list(
            "job_id", flat=True
        )
    )
    import_active = _pause_during_import() and _active_import_exists()
    if not import_active:
        job_ids.extend(
            CounterpartRecoveryJob.objects.filter(
                status=RecoveryJobStatus.PAUSED,
                paused_reason=RecoveryJobPauseReason.IMPORT,
            ).values_list("job_id", flat=True)
        )
    swept = 0
    for job_id in job_ids:
        job = CounterpartRecoveryJob.objects.filter(job_id=job_id).first()
        if job is None:
            continue
        if job.status == RecoveryJobStatus.PENDING and not job.results.exists():
            # The snapshot task was never run (e.g. a chained job committed
            # but the broker enqueue failed).  Re-enqueue the snapshot instead
            # of letting ``_dispatch_job`` finalize an empty job.
            if not cache.get(_snapshot_lock_key(job.job_id)):
                _enqueue_task(run_counterpart_recovery_job, str(job.job_id))
            swept += 1
            continue
        _dispatch_job(str(job.job_id))
        swept += 1
    return {"status": "ok", "jobs": swept}


# ----------------------------------------------------------------------
# Per-result transitions
# ----------------------------------------------------------------------


def _mark_terminal_locked(
    result,
    *,
    status,
    reason="",
    error=None,
    chosen_afm=None,
    original_entity_id=None,
    chosen_entity_id=None,
    candidate_afms=None,
    candidate_count=None,
    needs_ocr=False,
    ocr_used=False,
    fetched=False,
):
    """Apply a terminal result state and bump parent counters (locked rows)."""
    if result.status in TERMINAL_RESULT_STATUSES:
        return False

    job = CounterpartRecoveryJob.objects.select_for_update().get(pk=result.job_id)
    now = timezone.now()

    result.status = status
    result.reason = (reason or "")[:255]
    result.error = str(error)[:2000] if error else None
    result.finished_at = now
    result.next_retry_at = None
    result.needs_ocr = bool(needs_ocr)
    result.ocr_used = bool(ocr_used)
    if chosen_afm is not None:
        result.chosen_afm = chosen_afm
    if original_entity_id is not None:
        result.original_entity_id = original_entity_id
    if chosen_entity_id is not None:
        result.chosen_entity_id = chosen_entity_id
    if candidate_afms is not None:
        result.candidate_afms = candidate_afms
    if candidate_count is not None:
        result.candidate_count = candidate_count
    elif candidate_afms is not None:
        result.candidate_count = len(candidate_afms)
    result.save()

    counter_field = _RESULT_COUNTER_FIELDS.get(status)
    update_fields = ["processed_count", "updated_at"]
    job.processed_count += 1
    if counter_field:
        setattr(job, counter_field, getattr(job, counter_field) + 1)
        update_fields.append(counter_field)
    if fetched:
        job.fetched += 1
        update_fields.append("fetched")
    if ocr_used:
        job.ocr_runs += 1
        update_fields.append("ocr_runs")
    job.save(update_fields=list(dict.fromkeys(update_fields)))
    return True


def _finish_result(job_result_id, **kwargs) -> bool:
    with transaction.atomic():
        try:
            result = CounterpartRecoveryJobResult.objects.select_for_update().get(
                pk=job_result_id
            )
        except CounterpartRecoveryJobResult.DoesNotExist:
            return False
        return _mark_terminal_locked(result, **kwargs)


def _schedule_or_finish_retry(
    job_result_id,
    *,
    reason: str,
    schedule,
    exhausted_status,
    exhausted_reason: str,
    fetched=False,
) -> str:
    now = timezone.now()
    with transaction.atomic():
        try:
            result = (
                CounterpartRecoveryJobResult.objects.select_for_update()
                .select_related("job")
                .get(pk=job_result_id)
            )
        except CounterpartRecoveryJobResult.DoesNotExist:
            return RecoveryJobResultStatus.ERROR
        if result.status in TERMINAL_RESULT_STATUSES:
            return result.status

        if result.retry_count >= len(schedule):
            _mark_terminal_locked(
                result,
                status=exhausted_status,
                reason=exhausted_reason,
                error=reason,
                fetched=fetched,
            )
            return exhausted_status

        result.retry_count += 1
        result.status = RecoveryJobResultStatus.RETRY
        result.reason = (reason or "")[:255]
        result.error = None
        result.finished_at = None
        result.next_retry_at = now + timedelta(
            seconds=schedule[min(result.retry_count - 1, len(schedule) - 1)]
        )
        result.save(
            update_fields=[
                "retry_count",
                "status",
                "reason",
                "error",
                "finished_at",
                "next_retry_at",
            ]
        )
        job = CounterpartRecoveryJob.objects.select_for_update().get(pk=result.job_id)
        job.retries += 1
        update_fields = ["retries", "updated_at"]
        if fetched:
            job.fetched += 1
            update_fields.append("fetched")
        job.save(update_fields=update_fields)
        return RecoveryJobResultStatus.RETRY


# ----------------------------------------------------------------------
# Extraction + service execution
# ----------------------------------------------------------------------


def _load_decision(decision_id):
    from core.models.decisions import Decision

    return Decision.objects.select_related("organization").get(pk=decision_id)


def _extraction_for(decision_id):
    from core.models.document_analysis import DocumentExtraction

    return DocumentExtraction.objects.filter(decision_id=decision_id).first()


def _extraction_snapshot(decision_id):
    extraction = _extraction_for(decision_id)
    if extraction is None:
        return None
    return (extraction.id, extraction.ocr_applied, extraction.extraction_date)


def _text_too_short(extraction) -> bool:
    from core.models.document_analysis import ProcessingStatus
    from core.services.document_processor import TextExtractionProcessor

    if extraction is None:
        return True
    if extraction.extraction_status != ProcessingStatus.COMPLETED:
        return True
    return TextExtractionProcessor._text_too_short(
        extraction.raw_text, extraction.page_count
    )


def _ensure_native_extraction(decision_id):
    """Fetch + parse native text (no OCR) for an ``apply --no-ocr`` result.

    The service's ``allow_ocr=False`` contract never fetches, so the job does
    the fetch explicitly and returns one of:

    ``("ready", {...})``       usable text exists (or was just extracted)
    ``("needs_ocr", {...})``   extraction is short/scanned/corrupted and OCR
                               is disabled for this job
    ``("no_text", {...})``     OCR was already exhausted / no document URL
    ``("retry", {...})``       extraction in flight or transiently failed
    """
    from core.models.document_analysis import ProcessingStatus

    extraction = _extraction_for(decision_id)
    if extraction is not None:
        if extraction.extraction_status == ProcessingStatus.COMPLETED:
            if not _text_too_short(extraction):
                return "ready", {"reason": ""}
            if extraction.ocr_applied:
                return "no_text", {"reason": "ocr_exhausted"}
            return "needs_ocr", {"reason": "ocr_required"}
        if extraction.extraction_status in (
            ProcessingStatus.PENDING,
            ProcessingStatus.PROCESSING,
        ):
            return "retry", {"reason": "extraction_in_flight"}
        if extraction.extraction_status in (
            ProcessingStatus.NEEDS_VISION,
            ProcessingStatus.CORRUPTED_CONTENT,
        ):
            if extraction.ocr_applied:
                return "no_text", {"reason": "ocr_exhausted"}
            return "needs_ocr", {"reason": "extraction_needs_ocr"}

    try:
        from core.tasks.tasks_decision_ai import extract_decision_text

        result = extract_decision_text(
            decision_id, force=False, allow_ocr=False, trigger_recovery=False
        )
    except Exception as exc:  # noqa: BLE001 - retry transient extraction errors
        return "retry", {"reason": f"extraction_error: {exc}", "fetched": True}

    extraction = _extraction_for(decision_id)
    fetched = True
    if extraction is not None:
        if extraction.extraction_status == ProcessingStatus.COMPLETED:
            if not _text_too_short(extraction):
                return "ready", {"reason": "", "fetched": fetched}
            if extraction.ocr_applied:
                return "no_text", {
                    "reason": "ocr_exhausted",
                    "fetched": fetched,
                }
            return "needs_ocr", {
                "reason": "ocr_required",
                "fetched": fetched,
            }
        if extraction.extraction_status in (
            ProcessingStatus.PENDING,
            ProcessingStatus.PROCESSING,
        ):
            return "retry", {
                "reason": "extraction_in_flight",
                "fetched": fetched,
            }
        if extraction.extraction_status in (
            ProcessingStatus.NEEDS_VISION,
            ProcessingStatus.CORRUPTED_CONTENT,
        ):
            return "needs_ocr", {
                "reason": "extraction_needs_ocr",
                "fetched": fetched,
            }

    result_status = result.get("status") if isinstance(result, dict) else None
    if result_status == "no_document_url":
        return "no_text", {"reason": "no_document_url", "fetched": fetched}
    error = result.get("error") if isinstance(result, dict) else "extraction failed"
    return "retry", {
        "reason": str(error or "extraction_failed"),
        "fetched": fetched,
    }


def _map_service_result(result: dict):
    status = result.get("status")
    reason = result.get("reason") or ""
    if status == "ocr_busy":
        return RecoveryJobResultStatus.RETRY, "ocr_admission_busy"
    if status == "recovered":
        return RecoveryJobResultStatus.RECOVERED, ""
    if status == "would_apply":
        return RecoveryJobResultStatus.WOULD_APPLY, ""
    if status == "needs_review":
        if reason == "no_usable_text":
            return RecoveryJobResultStatus.NO_TEXT, "no_usable_text"
        if reason == "apply_disabled":
            return RecoveryJobResultStatus.NEEDS_REVIEW, "apply_disabled"
        return RecoveryJobResultStatus.NEEDS_REVIEW, reason
    if status == "no_text":
        return RecoveryJobResultStatus.NO_TEXT, reason
    if status == "no_usable_text":
        return RecoveryJobResultStatus.NO_TEXT, reason or "no_usable_text"
    if status == "no_candidate":
        return RecoveryJobResultStatus.NO_CANDIDATE, reason
    if status == "already_recovered":
        return RecoveryJobResultStatus.ALREADY_RECOVERED, reason
    if status == "skipped":
        return RecoveryJobResultStatus.SKIPPED, reason
    return RecoveryJobResultStatus.ERROR, f"unexpected_status:{status}"


def _attempt_details(result: dict):
    """Fill candidate / entity fields from the service result or its attempt."""
    from core.models.counterpart_recovery import CounterpartRecoveryAttempt

    candidate_afms = result.get("candidates")
    chosen_afm = result.get("chosen_afm")
    original_entity_id = None
    chosen_entity_id = None
    entity_ids = result.get("entity_ids") or {}
    if entity_ids:
        original_entity_id = entity_ids.get("original")
        chosen_entity_id = entity_ids.get("chosen")

    attempt_id = result.get("attempt_id")
    if attempt_id:
        attempt = (
            CounterpartRecoveryAttempt.objects.select_related("new_relationship")
            .filter(pk=attempt_id)
            .first()
        )
        if attempt is not None:
            if candidate_afms is None:
                candidate_afms = attempt.candidate_afms
            if chosen_afm is None:
                chosen_afm = attempt.chosen_afm
            if original_entity_id is None:
                original_entity_id = attempt.original_entity_id
            if chosen_entity_id is None and attempt.new_relationship_id:
                chosen_entity_id = attempt.new_relationship.entity_id

    if candidate_afms is not None and not isinstance(candidate_afms, list):
        candidate_afms = []
    candidate_count = len(candidate_afms) if candidate_afms is not None else None
    return {
        "chosen_afm": chosen_afm,
        "original_entity_id": original_entity_id,
        "chosen_entity_id": chosen_entity_id,
        "candidate_afms": candidate_afms,
        "candidate_count": candidate_count,
    }


def _run_decision_core(
    decision_id,
    job_result_id,
    *,
    dry_run: bool,
    apply: bool,
    allow_ocr: bool,
):
    from core.services.counterpart_recovery_service import (
        CounterpartRecoveryService,
    )

    try:
        result_row = CounterpartRecoveryJobResult.objects.select_related("job").get(
            pk=job_result_id
        )
    except CounterpartRecoveryJobResult.DoesNotExist:
        return {"status": "error", "reason": "result_not_found"}

    job = result_row.job
    if result_row.status in TERMINAL_RESULT_STATUSES:
        return {"status": "skipped", "reason": "already_terminal"}
    if job.status in (
        RecoveryJobStatus.CANCELLED,
        RecoveryJobStatus.COMPLETED,
        RecoveryJobStatus.FAILED,
    ):
        return {"status": "skipped", "reason": job.status}

    if dry_run:
        # Audit mode is strictly read-only: never fetch, OCR, or apply.
        allow_ocr = False

    CounterpartRecoveryJobResult.objects.filter(pk=job_result_id).update(
        status=RecoveryJobResultStatus.RUNNING
    )

    before_snapshot = _extraction_snapshot(decision_id)
    fetched = False
    needs_ocr = False
    ocr_used = False

    try:
        if dry_run:
            decision = _load_decision(decision_id)
            service_result = CounterpartRecoveryService().recover_decision(
                decision,
                apply=False,
                allow_ocr=False,
                dry_run=True,
                force=True,
            )
        elif not allow_ocr:
            action, info = _ensure_native_extraction(decision_id)
            fetched = bool(info.get("fetched"))
            if action == "needs_ocr":
                needs_ocr = True
                _finish_result(
                    job_result_id,
                    status=RecoveryJobResultStatus.NEEDS_OCR,
                    reason=info.get("reason", "ocr_required"),
                    needs_ocr=True,
                    fetched=fetched,
                )
                return {"status": "needs_ocr"}
            if action == "no_text":
                _finish_result(
                    job_result_id,
                    status=RecoveryJobResultStatus.NO_TEXT,
                    reason=info.get("reason", "no_usable_text"),
                    fetched=fetched,
                )
                return {"status": "no_text"}
            if action == "retry":
                status = _schedule_or_finish_retry(
                    job_result_id,
                    reason=info.get("reason", "extraction_in_flight"),
                    schedule=EXTRACTION_RETRY_BACKOFF,
                    exhausted_status=RecoveryJobResultStatus.ERROR,
                    exhausted_reason="extraction_retry_exhausted",
                    fetched=fetched,
                )
                return {"status": status}
            if action == "error":
                _finish_result(
                    job_result_id,
                    status=RecoveryJobResultStatus.ERROR,
                    reason=info.get("reason", "extraction_failed"),
                    error=info.get("error") or info.get("reason"),
                    fetched=fetched,
                )
                return {"status": "error"}

            decision = _load_decision(decision_id)
            service_result = CounterpartRecoveryService().recover_decision(
                decision,
                apply=apply,
                allow_ocr=False,
                dry_run=False,
                force=True,
            )
        else:
            decision = _load_decision(decision_id)
            service_result = CounterpartRecoveryService().recover_decision(
                decision,
                apply=apply,
                allow_ocr=True,
                dry_run=False,
                force=True,
            )

        mapped_status, mapped_reason = _map_service_result(service_result)
        if mapped_status == RecoveryJobResultStatus.RETRY:
            status = _schedule_or_finish_retry(
                job_result_id,
                reason=mapped_reason,
                schedule=OCR_RETRY_BACKOFF,
                exhausted_status=RecoveryJobResultStatus.NO_TEXT,
                exhausted_reason="ocr_admission_busy_after_retries",
            )
            return {"status": status}

        after_snapshot = _extraction_snapshot(decision_id)
        if allow_ocr and after_snapshot is not None:
            new_extraction = before_snapshot is None or (
                before_snapshot[0] != after_snapshot[0]
            )
            new_ocr = after_snapshot[1] and (
                before_snapshot is None
                or not before_snapshot[1]
                or before_snapshot[2] != after_snapshot[2]
            )
            fetched = fetched or new_extraction
            ocr_used = ocr_used or new_ocr

        details = _attempt_details(service_result)
        _finish_result(
            job_result_id,
            status=mapped_status,
            reason=mapped_reason,
            needs_ocr=False,
            ocr_used=ocr_used,
            fetched=fetched,
            **details,
        )
        return {"status": mapped_status.value}

    except Exception as exc:  # noqa: BLE001 - persist error and keep draining
        logger.exception(
            f"Counterpart recovery job result {job_result_id} failed "
            f"(decision {decision_id})"
        )
        try:
            _finish_result(
                job_result_id,
                status=RecoveryJobResultStatus.ERROR,
                reason="exception",
                error=str(exc),
                needs_ocr=needs_ocr,
                ocr_used=ocr_used,
                fetched=fetched,
            )
        except Exception:
            logger.exception("Counterpart recovery: failed to record error")
        return {"status": "error"}

    finally:
        try:
            cooldown = int(getattr(job, "cooldown_seconds", 0) or 0)
        except (TypeError, ValueError):
            cooldown = 0
        try:
            _enqueue_dispatch(job.job_id, countdown=cooldown)
        except Exception:
            logger.exception("Counterpart recovery: failed to enqueue dispatcher")


@shared_task(
    bind=True,
    name="core.tasks.tasks_counterpart_recovery.recover_counterpart_decision",
    max_retries=0,
    task_soft_time_limit=1200,
    task_time_limit=1500,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    rate_limit=_task_rate_limit(),
)
def recover_counterpart_decision(
    self,
    decision_id,
    job_result_id,
    dry_run=False,
    apply=False,
    allow_ocr=True,
):
    return _run_decision_core(
        decision_id,
        job_result_id,
        dry_run=dry_run,
        apply=apply,
        allow_ocr=allow_ocr,
    )


@shared_task(
    bind=True,
    name="core.tasks.tasks_counterpart_recovery.recover_counterpart_decision_no_ocr",
    max_retries=0,
    task_soft_time_limit=1200,
    task_time_limit=1500,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)
def recover_counterpart_decision_no_ocr(
    self,
    decision_id,
    job_result_id,
    dry_run=False,
    apply=True,
    allow_ocr=False,
):
    """Fetch/native-parse path for ``apply --no-ocr`` jobs (no OCR rate limit)."""
    return _run_decision_core(
        decision_id,
        job_result_id,
        dry_run=dry_run,
        apply=apply,
        allow_ocr=False,
    )
