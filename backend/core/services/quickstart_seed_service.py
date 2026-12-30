"""Shared helpers for seeding a development database with real import data.

Used by ``manage.py seed_quickstart`` and the ImportJob admin helper page.
The daily path picks a recent low-volume day; the hourly path queues a small
rolling window for today so developers get fresh data without the full day.
"""

from datetime import datetime, timedelta

from core.constants.decision_import_constants import (
    HOURLY_IMPORT_MAX_WINDOW_HOURS,
    HOURLY_IMPORT_OVERLAP_MINUTES,
)
from core.models.import_jobs import ImportJobType
from core.models.sync_status import SyncStatus
from core.services.import_job_queue import ImportJobQueue
from django.utils import timezone

# The default hourly window is deliberately small: enough decisions to exercise
# the pipeline and post-import chain without waiting for a full hour.
DEFAULT_HOURLY_WINDOW_MINUTES = 15

# The default profile keeps the import fast: decisions and organizations are
# imported and analytics caches are warmed, while the per-decision work that
# downloads/extracts PDFs, queues GEMI lookups, and verifies amounts is off.
# Those stages fan out to every imported decision, so a full run on a fresh
# stack can leave the UI waiting several minutes for the warmup.
LIGHT_PROFILE = {
    "POST_IMPORT_ORCHESTRATOR_ENABLED": True,
    "ANALYTICS_WARMUP_ENABLED": True,
    "POST_IMPORT_AMOUNT_VERIFICATION_ENABLED": False,
    "EXTRACT_THE_DOCS_FROM_PDFS": False,
    "HAVE_AFM_FETCH_JOB": False,
    "COUNTERPART_RECOVERY_ENABLED": False,
}

FULL_PROFILE = {key: True for key in LIGHT_PROFILE}


def apply_feature_profile(profile: dict[str, bool]) -> dict[str, list[str]]:
    """Apply flag values and return the keys that changed, split by value."""
    from core.models.feature_flags import FeatureFlag
    from core.services.feature_flag_service import feature_flags

    feature_flags.initialize_flags_in_db()

    changed: dict[str, list[str]] = {"enabled": [], "disabled": []}
    for key, desired in profile.items():
        flag = FeatureFlag.objects.filter(key=key).first()
        if flag is None or flag.enabled == desired:
            continue
        flag.enabled = desired
        flag.save(update_fields=["enabled"])
        changed["enabled" if desired else "disabled"].append(key)

    feature_flags.clear_cache()
    return changed


def compute_hourly_watermark(
    window_minutes: int,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Return ``(watermark, window_from)`` for an hourly fetch window.

    The hourly task fetches from ``watermark - overlap`` to now, so the
    watermark is placed ``window_minutes - overlap`` in the past to make the
    effective fetch span exactly ``window_minutes``.
    """
    if window_minutes < HOURLY_IMPORT_OVERLAP_MINUTES:
        raise ValueError(
            f"window_minutes must be at least {HOURLY_IMPORT_OVERLAP_MINUTES}"
        )
    max_window_minutes = HOURLY_IMPORT_MAX_WINDOW_HOURS * 60
    if window_minutes > max_window_minutes:
        raise ValueError(
            f"window_minutes must not exceed {max_window_minutes}"
        )

    now = now or timezone.now()
    window_from = now - timedelta(minutes=window_minutes)
    watermark = window_from + timedelta(minutes=HOURLY_IMPORT_OVERLAP_MINUTES)
    return watermark, window_from


def enqueue_hourly_import(
    *,
    window_minutes: int = DEFAULT_HOURLY_WINDOW_MINUTES,
    created_by=None,
    now: datetime | None = None,
    queue: ImportJobQueue | None = None,
):
    """Set the hourly watermark and queue a small HOURLY import for today.

    The HOURLY job's fetch window is recomputed at execution time from the
    watermark (T06), so moving the watermark back makes the job fetch exactly
    the requested span ending at ``now``.  ``skip_duplicates`` still applies:
    an active HOURLY job for today is returned instead of creating a second.
    """
    now = now or timezone.now()
    target_date = timezone.localdate()
    watermark, window_from = compute_hourly_watermark(window_minutes, now)

    SyncStatus.update_hourly_sync(watermark, 0)

    queue = queue or ImportJobQueue()
    job = queue.enqueue_job(
        target_date=target_date,
        search_params={
            "force": False,
            "window_from_estimate": window_from.isoformat(),
        },
        created_by=created_by,
        auto_dispatch=True,
        skip_duplicates=True,
        import_type=ImportJobType.HOURLY,
    )
    # dispatch_next_job updates a different instance, so read the status that
    # was actually persisted before reporting it.
    job.refresh_from_db()
    return job
