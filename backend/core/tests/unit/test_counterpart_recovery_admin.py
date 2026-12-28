"""Admin display columns for counterpart recovery and import goals."""

from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from admin_custom.admin_classes.analytics import ImportJobAdmin
from admin_custom.admin_classes.counterpart_recovery_job import (
    CounterpartRecoveryJobAdmin,
)
from conftest import DecisionFactory
from django.contrib import admin
from django.utils import timezone

from core.models.counterpart_recovery_job import (
    CounterpartRecoveryJob,
    CounterpartRecoveryJobResult,
    RecoveryJobMode,
    RecoveryJobResultStatus,
    RecoveryJobStatus,
)
from core.models.import_jobs import ImportJob, ImportJobType

pytestmark = pytest.mark.django_db


def test_counterpart_admin_display_methods_compute_values():
    now = timezone.now()
    job = CounterpartRecoveryJob.objects.create(
        mode=RecoveryJobMode.APPLY,
        imported_since=now - timedelta(days=1),
        imported_until=now,
        total_candidates=10,
        processed_count=4,
        status=RecoveryJobStatus.RUNNING,
    )
    for _ in range(3):
        CounterpartRecoveryJobResult.objects.create(
            job=job,
            decision=DecisionFactory(),
            status=RecoveryJobResultStatus.RECOVERED,
            finished_at=now,
        )
    model_admin = CounterpartRecoveryJobAdmin(CounterpartRecoveryJob, admin.site)

    assert "→" in model_admin.window_display(job)
    assert model_admin.remaining_display(job) == 6
    assert model_admin.rate_display(job) == "0.20/min"
    etas = model_admin.eta_display(job)
    assert etas.endswith("m") or etas.endswith("h")

    # Missing annotation and missing times are handled without errors.
    no_windows = CounterpartRecoveryJob.objects.create(
        mode=RecoveryJobMode.AUDIT,
        total_candidates=1,
        processed_count=0,
        status=RecoveryJobStatus.PENDING,
    )
    assert model_admin.window_display(no_windows) == "all time"
    assert model_admin.rate_display(no_windows) == "0.00/min"
    assert model_admin.eta_display(no_windows) == "unknown"


def test_counterpart_admin_queryset_annotates_recent_finished():
    now = timezone.now()
    job = CounterpartRecoveryJob.objects.create(
        mode=RecoveryJobMode.APPLY,
        total_candidates=1,
        status=RecoveryJobStatus.RUNNING,
    )
    CounterpartRecoveryJobResult.objects.create(
        job=job,
        decision=DecisionFactory(),
        status=RecoveryJobResultStatus.RECOVERED,
        finished_at=now,
    )
    model_admin = CounterpartRecoveryJobAdmin(CounterpartRecoveryJob, admin.site)
    request = Mock()

    queryset = model_admin.get_queryset(request)

    assert queryset.first().recent_finished_15m == 1


def test_import_admin_goal_label_mapping():
    model_admin = ImportJobAdmin(ImportJob, admin.site)
    backfill = ImportJob(
        start_date=date(2020, 12, 31),
        end_date=date(2020, 12, 31),
        import_type=ImportJobType.BACKFILL,
    )
    hourly = ImportJob(
        start_date=date(2026, 12, 27),
        end_date=date(2026, 12, 27),
        import_type=ImportJobType.HOURLY,
    )
    daily = ImportJob(
        start_date=date(2026, 12, 26),
        end_date=date(2026, 12, 26),
        import_type=ImportJobType.DAILY,
    )

    assert model_admin.goal_display(backfill) == "Backfill 2020-12-31"
    assert model_admin.goal_display(hourly) == "Hourly 2026-12-27 window"
    assert model_admin.goal_display(daily) == "Daily 2026-12-26"
