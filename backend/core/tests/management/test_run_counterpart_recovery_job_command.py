"""Command-level tests for run_counterpart_recovery_job defaults and guards."""

from io import StringIO
from types import SimpleNamespace

import pytest
from conftest import OrganizationFactory
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from core.models.counterpart_recovery_job import (
    CounterpartRecoveryJob,
    RecoveryJobMode,
    RecoveryJobStatus,
)
from core.models.types import ActType

pytestmark = pytest.mark.django_db

LOCMEM_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "counterpart-recovery-command-tests",
    }
}


@pytest.fixture(autouse=True)
def _locmem_cache():
    with override_settings(CACHES=LOCMEM_CACHES):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture
def enqueued(monkeypatch):
    calls = []

    def fake_delay(job_id):
        calls.append(job_id)
        return SimpleNamespace(id="task-cmd")

    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.run_counterpart_recovery_job",
        SimpleNamespace(delay=fake_delay),
    )
    return calls


def _org(uid="ORG-CMD-DEFAULTS", vat="090064864"):
    return OrganizationFactory(uid=uid, vat_number=vat, label="Org")


def test_apply_no_ocr_uses_fetch_concurrency_env_default(monkeypatch, enqueued):
    org = _org()
    monkeypatch.setenv("COUNTERPART_RECOVERY_FETCH_CONCURRENCY", "7")

    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "apply",
        "--no-ocr",
        "--org-uid",
        org.uid,
        "--force",
        stdout=StringIO(),
    )

    job = CounterpartRecoveryJob.objects.get()
    assert job.mode == RecoveryJobMode.APPLY
    assert job.allow_ocr is False
    assert job.max_inflight == 7
    assert job.cooldown_seconds == 0


def test_apply_ocr_default_cooldown_and_single_inflight(monkeypatch, enqueued):
    org = _org()
    monkeypatch.delenv("COUNTERPART_RECOVERY_OCR_CONCURRENCY", raising=False)
    monkeypatch.delenv("COUNTERPART_RECOVERY_OCR_COOLDOWN_SECONDS", raising=False)

    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "apply",
        "--ocr",
        "--org-uid",
        org.uid,
        "--force",
        stdout=StringIO(),
    )

    job = CounterpartRecoveryJob.objects.get()
    assert job.allow_ocr is True
    assert job.max_inflight == 1
    assert job.cooldown_seconds == 30


def test_ocr_concurrency_and_cooldown_env_override(monkeypatch, enqueued):
    org = _org()
    monkeypatch.setenv("COUNTERPART_RECOVERY_OCR_CONCURRENCY", "2")
    monkeypatch.setenv("COUNTERPART_RECOVERY_OCR_COOLDOWN_SECONDS", "45")

    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "apply",
        "--ocr",
        "--org-uid",
        org.uid,
        "--force",
        stdout=StringIO(),
    )

    job = CounterpartRecoveryJob.objects.get()
    assert job.max_inflight == 2
    assert job.cooldown_seconds == 45


def test_concurrency_above_one_rejected_for_ocr_and_audit(enqueued):
    org = _org()
    with pytest.raises(CommandError, match="only supported for apply --no-ocr"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "apply",
            "--ocr",
            "--concurrency",
            "2",
            "--org-uid",
            org.uid,
            "--force",
            stdout=StringIO(),
        )
    with pytest.raises(CommandError, match="only supported for apply --no-ocr"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "audit",
            "--concurrency",
            "2",
            "--org-uid",
            org.uid,
            stdout=StringIO(),
        )


def test_decision_type_filters_persist_on_job(enqueued):
    org = _org("ORG-CMD-TYPES")
    ActType.objects.create(uid="Β.2.2", label="Payment")
    ActType.objects.create(uid="Β.1.3", label="Other")

    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "apply",
        "--no-ocr",
        "--org-uid",
        org.uid,
        "--decision-type",
        "Β.2.2",
        "--exclude-decision-type",
        "Β.1.3",
        "--force",
        stdout=StringIO(),
    )

    job = CounterpartRecoveryJob.objects.get()
    assert job.decision_type_uids == ["Β.2.2"]
    assert job.exclude_decision_type_uids == ["Β.1.3"]


def test_decision_type_filters_reject_unknown_and_overlapping(enqueued):
    org = _org("ORG-CMD-TYPES-BAD")

    with pytest.raises(CommandError, match="Unknown decision type"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "audit",
            "--org-uid",
            org.uid,
            "--decision-type",
            "Β.9.9",
            stdout=StringIO(),
        )

    ActType.objects.create(uid="Β.2.2", label="Payment")
    with pytest.raises(CommandError, match="both included and excluded"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "audit",
            "--org-uid",
            org.uid,
            "--decision-type",
            "Β.2.2",
            "--exclude-decision-type",
            "Β.2.2",
            stdout=StringIO(),
        )


def test_window_chaining_parameters_persist_on_child_job(enqueued):
    org = _org()
    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "apply",
        "--no-ocr",
        "--org-uid",
        org.uid,
        "--imported-since",
        "2026-12-01T00:00:00Z",
        "--imported-until",
        "2026-12-05T00:00:00Z",
        "--window-days",
        "1",
        "--chain-ocr",
        "--force",
        stdout=StringIO(),
    )

    job = CounterpartRecoveryJob.objects.get()
    assert job.imported_since.isoformat() == "2026-12-04T00:00:00+00:00"
    assert job.imported_until.isoformat() == "2026-12-05T00:00:00+00:00"
    assert job.chain_floor.isoformat() == "2026-12-01T00:00:00+00:00"
    assert job.chain_window_days == 1
    assert job.chain_ocr is True
    assert not CounterpartRecoveryJob.objects.exclude(pk=job.pk).exists()
    job.status = RecoveryJobStatus.CANCELLED
    job.save(update_fields=["status"])
