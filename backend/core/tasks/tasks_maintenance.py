"""
Nightly maintenance tasks for the quiet window (local midnight → day start).

The data day starts at ``OPERATIONAL_DAY_START_HOUR`` (06:00 Athens by
default, see ``core.services.operational_day``).  Between midnight and that
hour the dashboard reads the previous day's already-warmed windows and the
application carries no meaningful user traffic, so this is the window for:

- ``warm_day_rollover_task`` — pre-warm the analytics windows of the new
  active data day right after the day-start boundary (scheduled hourly, acts
  only during the day-start hour, once per day).
- ``nightly_maintenance_task`` — bounded cleanup of abandoned import
  artifacts and old failure rows (scheduled hourly, acts only inside the
  quiet window, once per night).

Both tasks are cheap no-ops outside their window, so the beat entries can be
an unconditional hourly crontab and stay correct across DST changes.
"""

from __future__ import annotations

from datetime import timedelta

from api.redis_keys import (
    get_maintenance_nightly_key,
    get_maintenance_rollover_key,
)
from celery import shared_task
from core.services.operational_day import get_day_start_hour, operational_date
from core.tasks.tasks_post_import import log_task_run, warm_analytics_cache
from django.core.cache import cache
from django.utils import timezone
from loguru import logger

ROLLOVER_SENTINEL_TTL = 60 * 60 * 20  # 20 h: one run per operational day
NIGHTLY_SENTINEL_TTL = 60 * 60 * 22  # 22 h: one run per night

# Cleanup bounds: keep every nightly pass small and predictable.
NIGHTLY_CHUNK_CLEANUP_BATCH = 100  # terminal jobs examined per night
NIGHTLY_CHUNK_LEAK_WINDOW_DAYS = 7  # only jobs completed this recently
NIGHTLY_IMPORT_FAILURE_RETENTION_DAYS = 30
NIGHTLY_IMPORT_FAILURE_DELETE_BATCH = 5_000


@shared_task
@log_task_run(swallow_errors=True)
def warm_day_rollover_task():
    """
    Pre-warm the analytics windows of the new operational day.

    Runs during the day-start hour and only once per operational day.  When
    the day rolls over at 06:00 the frontend's week/month/year windows shift
    to end at the new anchor date — key spaces that were never warmed.  This
    task fills them before the morning traffic arrives.
    """
    start_hour = get_day_start_hour()
    local_now = timezone.localtime()

    if (local_now.hour - start_hour) % 24 != 0:
        return {
            "status": "skipped",
            "reason": "outside_rollover_hour",
            "local_hour": local_now.hour,
        }

    anchor = operational_date()
    sentinel = get_maintenance_rollover_key(anchor.isoformat())
    if not cache.add(sentinel, 1, timeout=ROLLOVER_SENTINEL_TTL):
        return {
            "status": "skipped",
            "reason": "already_warmed",
            "anchor_date": anchor.isoformat(),
        }

    logger.info(
        f"[warm_day_rollover] Operational day rolled over to {anchor} — "
        f"pre-warming analytics windows"
    )
    result = warm_analytics_cache(reference_date_str=anchor.isoformat())
    return {
        "status": "completed",
        "anchor_date": anchor.isoformat(),
        "warm_result": result,
    }


@shared_task
@log_task_run(swallow_errors=True)
def nightly_maintenance_task():
    """
    Bounded cleanup inside the quiet window (midnight → day start).

    Runs once per night (sentinel key), on the first beat tick after local
    midnight.  Each cleanup is isolated: one failing step never stops the
    others.
    """
    start_hour = get_day_start_hour()
    local_now = timezone.localtime()

    if not 0 <= local_now.hour < start_hour:
        return {
            "status": "skipped",
            "reason": "outside_quiet_window",
            "local_hour": local_now.hour,
        }

    anchor = operational_date().isoformat()
    sentinel = get_maintenance_nightly_key(anchor)
    if not cache.add(sentinel, 1, timeout=NIGHTLY_SENTINEL_TTL):
        return {"status": "skipped", "reason": "already_ran", "night": anchor}

    logger.info(f"[nightly_maintenance] Starting quiet-window cleanup (night={anchor})")

    results = {}
    for name, step in (
        ("import_chunks", _cleanup_orphaned_import_chunks),
        ("import_failures", _cleanup_old_import_failures),
    ):
        try:
            results[name] = step()
        except Exception as exc:
            logger.exception(f"[nightly_maintenance] {name} failed")
            results[name] = {"status": "error", "error": str(exc)}

    logger.info(f"[nightly_maintenance] Quiet-window cleanup complete: {results}")
    return {"status": "completed", "night": anchor, **results}


def _cleanup_orphaned_import_chunks() -> dict:
    """Delete leftover Redis import-chunk artifacts of recent terminal jobs."""
    from core.models.import_jobs import ImportJob, ImportJobStatus
    from core.services.redis_decision_cache import RedisDecisionCache

    now = timezone.now()
    cutoff = now - timedelta(days=1)
    window_start = now - timedelta(days=NIGHTLY_CHUNK_LEAK_WINDOW_DAYS)

    job_ids = list(
        ImportJob.objects.filter(
            status__in=[
                ImportJobStatus.COMPLETED,
                ImportJobStatus.PARTIALLY_COMPLETED,
                ImportJobStatus.FAILED,
                ImportJobStatus.CANCELLED,
            ],
            completed_at__isnull=False,
            completed_at__lt=cutoff,
            completed_at__gte=window_start,
        )
        .order_by("completed_at")
        .values_list("id", flat=True)[:NIGHTLY_CHUNK_CLEANUP_BATCH]
    )

    if not job_ids:
        return {"jobs_examined": 0, "keys_deleted": 0}

    redis_cache = RedisDecisionCache()
    keys_deleted = 0
    for job_id in job_ids:
        try:
            keys_deleted += redis_cache.cleanup_job(job_id)
        except Exception:
            logger.exception(
                f"[nightly_maintenance] Redis cleanup failed for job #{job_id}"
            )

    return {"jobs_examined": len(job_ids), "keys_deleted": keys_deleted}


def _cleanup_old_import_failures() -> dict:
    """Delete ImportFailure rows of terminal jobs past the retention window."""
    from core.models.import_jobs import ImportFailure, ImportJobStatus

    cutoff = timezone.now() - timedelta(
        days=NIGHTLY_IMPORT_FAILURE_RETENTION_DAYS
    )

    failure_ids = list(
        ImportFailure.objects.filter(
            created_at__lt=cutoff,
            import_job__status__in=[
                ImportJobStatus.COMPLETED,
                ImportJobStatus.PARTIALLY_COMPLETED,
                ImportJobStatus.FAILED,
                ImportJobStatus.CANCELLED,
            ],
        )
        .order_by("id")
        .values_list("id", flat=True)[:NIGHTLY_IMPORT_FAILURE_DELETE_BATCH]
    )

    deleted = 0
    for start in range(0, len(failure_ids), 1000):
        batch = failure_ids[start : start + 1000]
        count, _ = ImportFailure.objects.filter(id__in=batch).delete()
        deleted += count

    return {"failures_deleted": deleted}
