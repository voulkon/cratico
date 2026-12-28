"""Read-only ops status snapshot for dashboards and admin visibility."""

import json
import os
from datetime import date, timedelta

from celery import shared_task
from django.core.cache import cache
from django.utils import timezone
from loguru import logger

RECENT_RATE_WINDOW_MINUTES = 15
SNAPSHOT_ACTIVE_IMPORT_LIMIT = 20
SNAPSHOT_ACTIVE_COUNTERPART_LIMIT = 20
NEXT_BACKFILL_TARGET_CACHE_KEY = "ops_status:next_backfill_target"
NEXT_BACKFILL_LOCK_TTL_SECONDS = 120
DEFAULT_NEXT_BACKFILL_TTL_SECONDS = 3600


def _import_goal(job) -> str:
    from core.models.import_jobs import ImportJobType

    if job.import_type == ImportJobType.HOURLY:
        return f"Hourly {job.start_date} window"
    if job.import_type == ImportJobType.BACKFILL:
        return f"Backfill {job.start_date}"
    return f"Daily {job.start_date}"


def _rate_and_eta(remaining: int, recent_finished: int, window_minutes: int):
    per_minute = recent_finished / float(window_minutes) if window_minutes else 0.0
    if per_minute <= 0:
        return 0.0, None
    return round(per_minute, 3), round(remaining / per_minute, 1)


def _next_backfill_target():
    """Cached next-backfill lookup; the scan can take tens of seconds."""
    from core.tasks.tasks_auto_import import find_next_oldest_missing_day

    try:
        ttl = int(
            os.environ.get(
                "OPS_STATUS_NEXT_BACKFILL_TTL_SECONDS",
                DEFAULT_NEXT_BACKFILL_TTL_SECONDS,
            )
        )
    except (TypeError, ValueError):
        ttl = DEFAULT_NEXT_BACKFILL_TTL_SECONDS

    lock_key = f"{NEXT_BACKFILL_TARGET_CACHE_KEY}:lock"
    if ttl > 0:
        try:
            cached = cache.get(NEXT_BACKFILL_TARGET_CACHE_KEY)
            if cached is not None:
                return date.fromisoformat(cached) if cached else None
            if not cache.add(lock_key, "1", NEXT_BACKFILL_LOCK_TTL_SECONDS):
                return None
        except Exception:
            logger.warning("OPS_STATUS: cache unavailable for next backfill target")

    try:
        target = find_next_oldest_missing_day()
    except Exception:
        logger.exception("OPS_STATUS: next backfill target lookup failed")
        target = None

    if ttl > 0:
        try:
            cache.set(
                NEXT_BACKFILL_TARGET_CACHE_KEY,
                str(target) if target else "",
                ttl,
            )
            cache.delete(lock_key)
        except Exception:
            pass
    return target


def build_ops_status_snapshot(now=None) -> dict:
    from core.models.counterpart_recovery_job import (
        ACTIVE_JOB_STATUSES,
        CounterpartRecoveryJob,
        CounterpartRecoveryJobResult,
    )
    from core.models.import_jobs import ImportJob, ImportJobStatus

    now = now or timezone.now()
    window_minutes = int(
        os.environ.get(
            "OPS_STATUS_RATE_WINDOW_MINUTES", RECENT_RATE_WINDOW_MINUTES
        )
    )

    active_statuses = [
        ImportJobStatus.RUNNING,
        ImportJobStatus.FETCHING,
        ImportJobStatus.SPLITTING,
        ImportJobStatus.PROCESSING,
    ]
    active_jobs = list(
        ImportJob.objects.filter(status__in=active_statuses)
        .order_by("created_at")[:SNAPSHOT_ACTIVE_IMPORT_LIMIT]
    )
    pending_qs = ImportJob.objects.filter(status=ImportJobStatus.PENDING).order_by(
        "created_at"
    )
    pending_count = pending_qs.count()
    oldest_pending = pending_qs.first()

    next_target = _next_backfill_target()

    cutoff = now - timedelta(minutes=window_minutes)
    counterpart_jobs = []
    for job in CounterpartRecoveryJob.objects.filter(
        status__in=ACTIVE_JOB_STATUSES
    ).order_by("created_at")[:SNAPSHOT_ACTIVE_COUNTERPART_LIMIT]:
        remaining = max(job.total_candidates - job.processed_count, 0)
        recent_finished = CounterpartRecoveryJobResult.objects.filter(
            job_id=job.pk, finished_at__gte=cutoff
        ).count()
        rate, eta_minutes = _rate_and_eta(remaining, recent_finished, window_minutes)
        counterpart_jobs.append(
            {
                "job_id": str(job.job_id),
                "mode": job.mode,
                "allow_ocr": bool(job.allow_ocr),
                "window": {
                    "since": job.imported_since.isoformat()
                    if job.imported_since
                    else None,
                    "until": job.imported_until.isoformat()
                    if job.imported_until
                    else None,
                },
                "processed_count": job.processed_count,
                "total_candidates": job.total_candidates,
                "remaining": remaining,
                "status": job.status,
                "paused_reason": job.paused_reason,
                "rate_per_min": rate,
                "eta_minutes": eta_minutes,
            }
        )

    return {
        "collected_at": now.isoformat(),
        "active_imports": [
            {
                "id": job.id,
                "import_type": job.import_type,
                "start_date": str(job.start_date),
                "status": job.status,
                "chunks_completed": job.chunks_completed,
                "total_chunks": job.total_chunks,
                "last_progress_at": job.last_progress_at.isoformat()
                if job.last_progress_at
                else None,
                "goal": _import_goal(job),
            }
            for job in active_jobs
        ],
        "pending_imports": {
            "count": pending_count,
            "oldest_goal": _import_goal(oldest_pending) if oldest_pending else None,
        },
        "next_backfill_target": str(next_target) if next_target else None,
        "counterpart_jobs": counterpart_jobs,
    }


@shared_task(name="core.tasks.tasks_ops_status.ops_status_snapshot_task")
def ops_status_snapshot_task():
    try:
        snapshot = build_ops_status_snapshot()
        logger.bind(ops_snapshot=snapshot).info(
            f"OPS_STATUS {json.dumps(snapshot, default=str)}"
        )
        return {"status": "ok", "snapshot": snapshot}
    except Exception as exc:  # read-only status must never crash the worker
        logger.exception("OPS_STATUS snapshot failed")
        return {"status": "error", "error": str(exc)}
