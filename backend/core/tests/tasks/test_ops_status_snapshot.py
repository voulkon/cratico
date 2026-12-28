"""Tests for the read-only OPS_STATUS snapshot task."""

import json
from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from conftest import DecisionFactory
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from core.models.counterpart_recovery_job import (
    CounterpartRecoveryJob,
    CounterpartRecoveryJobResult,
    RecoveryJobMode,
    RecoveryJobPauseReason,
    RecoveryJobResultStatus,
    RecoveryJobStatus,
)
from core.models.import_jobs import ImportJob, ImportJobStatus, ImportJobType
from core.tasks.tasks_ops_status import (
    NEXT_BACKFILL_TARGET_CACHE_KEY,
    build_ops_status_snapshot,
    ops_status_snapshot_task,
)

pytestmark = pytest.mark.django_db

LOCMEM_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "ops-status-snapshot-tests",
    }
}


@pytest.fixture(autouse=True)
def _locmem_cache():
    with override_settings(CACHES=LOCMEM_CACHES):
        cache.clear()
        yield
        cache.clear()


def _import_job(import_type, status, start_date, **kwargs):
    return ImportJob.objects.create(
        start_date=start_date,
        end_date=start_date,
        status=status,
        import_type=import_type,
        total_chunks=10,
        chunks_completed=4,
        **kwargs,
    )


def test_snapshot_includes_active_import_goals_and_pending_queue(monkeypatch):
    monkeypatch.setattr(
        "core.tasks.tasks_auto_import.find_next_oldest_missing_day",
        lambda **kwargs: date(2020, 12, 31),
    )
    _import_job(
        ImportJobType.BACKFILL,
        ImportJobStatus.PROCESSING,
        date(2020, 12, 30),
    )
    _import_job(
        ImportJobType.HOURLY,
        ImportJobStatus.FETCHING,
        date(2026, 12, 27),
    )
    _import_job(
        ImportJobType.DAILY,
        ImportJobStatus.PROCESSING,
        date(2026, 12, 26),
    )
    _import_job(
        ImportJobType.BACKFILL,
        ImportJobStatus.PENDING,
        date(2020, 12, 29),
    )

    snapshot = build_ops_status_snapshot()

    goals = {job["goal"] for job in snapshot["active_imports"]}
    assert goals == {
        "Backfill 2020-12-30",
        "Hourly 2026-12-27 window",
        "Daily 2026-12-26",
    }
    assert snapshot["pending_imports"] == {
        "count": 1,
        "oldest_goal": "Backfill 2020-12-29",
    }
    assert snapshot["next_backfill_target"] == "2020-12-31"


def test_next_backfill_target_is_cached(monkeypatch):
    lookup = Mock(return_value=date(2020, 12, 31))
    monkeypatch.setattr(
        "core.tasks.tasks_auto_import.find_next_oldest_missing_day", lookup
    )

    first = build_ops_status_snapshot()
    second = build_ops_status_snapshot()

    assert first["next_backfill_target"] == "2020-12-31"
    assert second["next_backfill_target"] == "2020-12-31"
    assert lookup.call_count == 1
    assert cache.get(NEXT_BACKFILL_TARGET_CACHE_KEY) == "2020-12-31"


def test_snapshot_for_pending_only_queue(monkeypatch):
    monkeypatch.setattr(
        "core.tasks.tasks_auto_import.find_next_oldest_missing_day",
        lambda **kwargs: None,
    )
    _import_job(
        ImportJobType.DAILY,
        ImportJobStatus.PENDING,
        date(2026, 12, 27),
    )

    snapshot = build_ops_status_snapshot()

    assert snapshot["active_imports"] == []
    assert snapshot["pending_imports"]["count"] == 1
    assert snapshot["next_backfill_target"] is None


def test_counterpart_snapshot_window_rate_eta_and_paused_reason(monkeypatch):
    monkeypatch.setattr(
        "core.tasks.tasks_auto_import.find_next_oldest_missing_day",
        lambda **kwargs: None,
    )
    now = timezone.now()
    since = now - timedelta(days=1)
    until = now
    job = CounterpartRecoveryJob.objects.create(
        mode=RecoveryJobMode.APPLY,
        allow_ocr=False,
        imported_since=since,
        imported_until=until,
        total_candidates=10,
        processed_count=2,
        status=RecoveryJobStatus.PAUSED,
        paused_reason=RecoveryJobPauseReason.IMPORT,
    )
    for _ in range(3):
        CounterpartRecoveryJobResult.objects.create(
            job=job,
            decision=DecisionFactory(),
            status=RecoveryJobResultStatus.RECOVERED,
            finished_at=now,
        )

    snapshot = build_ops_status_snapshot(now=now)

    assert len(snapshot["counterpart_jobs"]) == 1
    entry = snapshot["counterpart_jobs"][0]
    assert entry["job_id"] == str(job.job_id)
    assert entry["window"] == {
        "since": since.isoformat(),
        "until": until.isoformat(),
    }
    assert entry["remaining"] == 8
    assert entry["paused_reason"] == RecoveryJobPauseReason.IMPORT
    assert entry["rate_per_min"] == pytest.approx(0.2)
    assert entry["eta_minutes"] == pytest.approx(40.0)


def test_zero_rate_eta_is_none(monkeypatch):
    monkeypatch.setattr(
        "core.tasks.tasks_auto_import.find_next_oldest_missing_day",
        lambda **kwargs: None,
    )
    CounterpartRecoveryJob.objects.create(
        mode=RecoveryJobMode.APPLY,
        total_candidates=5,
        processed_count=0,
        status=RecoveryJobStatus.RUNNING,
    )

    snapshot = build_ops_status_snapshot()

    entry = snapshot["counterpart_jobs"][0]
    assert entry["rate_per_min"] == 0.0
    assert entry["eta_minutes"] is None


def test_task_emits_ops_status_json_log(monkeypatch):
    from loguru import logger

    monkeypatch.setattr(
        "core.tasks.tasks_auto_import.find_next_oldest_missing_day",
        lambda **kwargs: None,
    )
    _import_job(
        ImportJobType.BACKFILL,
        ImportJobStatus.PROCESSING,
        date(2020, 12, 30),
    )
    records = []
    handler_id = logger.add(
        lambda message: records.append(message.record), level="DEBUG"
    )
    try:
        result = ops_status_snapshot_task()
    finally:
        logger.remove(handler_id)

    assert result["status"] == "ok"
    ops_lines = [
        record["message"]
        for record in records
        if record["message"].startswith("OPS_STATUS ")
    ]
    assert ops_lines
    payload = json.loads(ops_lines[0].split(" ", 1)[1])
    assert payload["active_imports"][0]["goal"] == "Backfill 2020-12-30"
