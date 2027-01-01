"""Tests for the quiet-window maintenance tasks."""

from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from core.tasks import tasks_maintenance as maint
from django.utils import timezone


def _local(y, m, d, hh, mm):
    return timezone.make_aware(datetime(y, m, d, hh, mm))


class TestWarmDayRolloverTask:
    def test_skips_outside_day_start_hour(self):
        with (
            patch.object(maint, "get_day_start_hour", return_value=6),
            patch.object(
                maint.timezone, "localtime", return_value=_local(2027, 1, 1, 7, 5)
            ),
            patch.object(maint, "warm_analytics_cache") as mock_warm,
        ):
            result = maint.warm_day_rollover_task()

        assert result["status"] == "skipped"
        assert result["reason"] == "outside_rollover_hour"
        mock_warm.assert_not_called()

    def test_warms_new_anchor_once_per_day(self):
        warm_result = {"status": "completed", "keys_warmed": 28, "errors": []}

        with (
            patch.object(maint, "get_day_start_hour", return_value=6),
            patch.object(
                maint.timezone, "localtime", return_value=_local(2027, 1, 1, 6, 5)
            ),
            patch.object(maint, "operational_date", return_value=date(2027, 1, 1)),
            patch.object(maint.cache, "add", return_value=True) as mock_add,
            patch.object(
                maint, "warm_analytics_cache", return_value=warm_result
            ) as mock_warm,
        ):
            result = maint.warm_day_rollover_task()

        assert result["status"] == "completed"
        assert result["anchor_date"] == "2027-01-01"
        mock_warm.assert_called_once_with(reference_date_str="2027-01-01")
        assert mock_add.call_args.args[0] == "maintenance:rollover:2027-01-01"

    def test_sentinel_blocks_second_run(self):
        with (
            patch.object(maint, "get_day_start_hour", return_value=6),
            patch.object(
                maint.timezone, "localtime", return_value=_local(2027, 1, 1, 6, 5)
            ),
            patch.object(maint, "operational_date", return_value=date(2027, 1, 1)),
            patch.object(maint.cache, "add", return_value=False),
            patch.object(maint, "warm_analytics_cache") as mock_warm,
        ):
            result = maint.warm_day_rollover_task()

        assert result["status"] == "skipped"
        assert result["reason"] == "already_warmed"
        mock_warm.assert_not_called()


class TestNightlyMaintenanceTask:
    def test_skips_outside_quiet_window(self):
        with (
            patch.object(maint, "get_day_start_hour", return_value=6),
            patch.object(
                maint.timezone, "localtime", return_value=_local(2027, 1, 1, 6, 20)
            ),
            patch.object(maint, "cache") as mock_cache,
            patch.object(maint, "_cleanup_orphaned_import_chunks") as chunks,
            patch.object(maint, "_cleanup_old_import_failures") as failures,
        ):
            result = maint.nightly_maintenance_task()

        assert result["status"] == "skipped"
        assert result["reason"] == "outside_quiet_window"
        mock_cache.add.assert_not_called()
        chunks.assert_not_called()
        failures.assert_not_called()

    def test_runs_both_steps_once_per_night(self):
        mock_cache = MagicMock()
        mock_cache.add.return_value = True

        with (
            patch.object(maint, "get_day_start_hour", return_value=6),
            patch.object(
                maint.timezone, "localtime", return_value=_local(2027, 1, 1, 0, 20)
            ),
            patch.object(maint, "operational_date", return_value=date(2026, 12, 31)),
            patch.object(maint, "cache", mock_cache),
            patch.object(
                maint,
                "_cleanup_orphaned_import_chunks",
                return_value={"jobs_examined": 1, "keys_deleted": 0},
            ),
            patch.object(
                maint,
                "_cleanup_old_import_failures",
                return_value={"failures_deleted": 0},
            ),
        ):
            result = maint.nightly_maintenance_task()

        assert result["status"] == "completed"
        assert result["night"] == "2026-12-31"
        assert result["import_chunks"]["jobs_examined"] == 1
        assert result["import_failures"] == {"failures_deleted": 0}
        assert mock_cache.add.call_args.args[0] == "maintenance:nightly:2026-12-31"

    def test_step_failure_is_isolated(self):
        mock_cache = MagicMock()
        mock_cache.add.return_value = True

        with (
            patch.object(maint, "get_day_start_hour", return_value=6),
            patch.object(
                maint.timezone, "localtime", return_value=_local(2027, 1, 1, 0, 20)
            ),
            patch.object(maint, "operational_date", return_value=date(2026, 12, 31)),
            patch.object(maint, "cache", mock_cache),
            patch.object(
                maint,
                "_cleanup_orphaned_import_chunks",
                side_effect=RuntimeError("redis down"),
            ),
            patch.object(
                maint,
                "_cleanup_old_import_failures",
                return_value={"failures_deleted": 2},
            ),
        ):
            result = maint.nightly_maintenance_task()

        assert result["status"] == "completed"
        assert result["import_chunks"]["status"] == "error"
        assert result["import_failures"] == {"failures_deleted": 2}


@pytest.mark.django_db
class TestNightlyCleanupSteps:
    def test_old_import_failures_are_deleted_after_retention(self):
        from conftest import ImportJobFactory
        from core.models.import_jobs import (
            ImportFailure,
            ImportJobStatus,
        )

        old_job = ImportJobFactory(
            status=ImportJobStatus.COMPLETED,
            completed_at=timezone.now() - timedelta(days=40),
        )
        recent_job = ImportJobFactory(
            status=ImportJobStatus.COMPLETED,
            completed_at=timezone.now() - timedelta(days=2),
        )
        old_failure = ImportFailure.objects.create(
            import_job=old_job,
            task_id="old",
            failure_type="DECISION",
            error_message="old failure",
        )
        recent_failure = ImportFailure.objects.create(
            import_job=recent_job,
            task_id="recent",
            failure_type="DECISION",
            error_message="recent failure",
        )
        ImportFailure.objects.filter(pk=old_failure.pk).update(
            created_at=timezone.now() - timedelta(days=40)
        )

        result = maint._cleanup_old_import_failures()

        assert result["failures_deleted"] == 1
        assert not ImportFailure.objects.filter(pk=old_failure.pk).exists()
        assert ImportFailure.objects.filter(pk=recent_failure.pk).exists()

    def test_recent_terminal_jobs_chunks_are_cleaned(self):
        from conftest import ImportJobFactory
        from core.models.import_jobs import ImportJobStatus

        job = ImportJobFactory(
            status=ImportJobStatus.COMPLETED,
            completed_at=timezone.now() - timedelta(days=2),
        )
        mock_redis_cache = MagicMock()
        mock_redis_cache.cleanup_job.return_value = 4

        with patch(
            "core.services.redis_decision_cache.RedisDecisionCache",
            return_value=mock_redis_cache,
        ):
            result = maint._cleanup_orphaned_import_chunks()

        assert result["jobs_examined"] == 1
        assert result["keys_deleted"] == 4
        mock_redis_cache.cleanup_job.assert_called_once_with(job.id)
