"""Tests for the counterpart-recovery backfill job platform (P5).

Covers the durable job snapshot/priority ordering, fetch- vs OCR-phase
behaviour, concurrency/import pause/retry/sweeper/finalizer, and the command
lock.  External Celery enqueues and the heavy extraction task are stubbed at
the module seam.
"""

from __future__ import annotations

import csv
import json
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from conftest import (
    AFMEntityFactory,
    DecisionEntityRelationshipFactory,
    DecisionFactory,
    DocumentExtractionFactory,
    ImportJobFactory,
    OrganizationFactory,
)
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from core.models.counterpart_recovery import CounterpartRecoveryAttempt
from core.models.counterpart_recovery_job import (
    CounterpartRecoveryJob,
    CounterpartRecoveryJobResult,
    RecoveryJobMode,
    RecoveryJobOrderBy,
    RecoveryJobPauseReason,
    RecoveryJobResultStatus,
    RecoveryJobStatus,
)
from core.models.document_analysis import TextProcessRun, TextSpan
from core.services import counterpart_recovery_pool as pool_service
from core.tasks import tasks_counterpart_recovery as tasks
from core.tasks.tasks_counterpart_recovery import JOB_LOCK_KEY

pytestmark = pytest.mark.django_db

SELF_AFM = "090064864"
REAL_AFM = "899972873"
OCR_TEXT = (
    "ΕΛΛΗΝΙΚΗ ΔΗΜΟΚΡΑΤΙΑ — ΙΦΕΤ Μ.Α.Ε.\n"
    "Ο προμηθευτής της υπηρεσίας, με ΑΦΜ 899 972 873, "
    "θα παράσχει συμβουλευτικές υπηρεσίες ISO.\n"
    "Η συνολική αξία της ανάθεσης ανέρχεται σε 30.000,00 ευρώ.\n"
    "Στοιχεία αναδόχου: ΑΦΜ 899 972 873, ΔΟΥ Αθηνών.\n"
)

LOCMEM_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "counterpart-recovery-job-tests",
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
    """Capture ``_enqueue_task`` calls instead of publishing to a broker."""
    calls = []

    def fake(task, *args, countdown=0, **kwargs):
        calls.append(
            SimpleNamespace(
                task=getattr(task, "name", str(task)),
                args=args,
                kwargs=kwargs,
                countdown=countdown,
            )
        )

    monkeypatch.setattr(tasks, "_enqueue_task", fake)
    return calls


def _org(uid="ORG-1", vat=SELF_AFM):
    return OrganizationFactory(uid=uid, vat_number=vat, label="Org")


def _decision(
    org,
    ada,
    *,
    amount=None,
    publish_timestamp=None,
    role="person",
    counterpart_afm=None,
    decision_type=None,
):
    kwargs = {"organization": org, "ada": ada}
    if amount is not None:
        kwargs["amount"] = amount
    if publish_timestamp is not None:
        kwargs["publish_timestamp"] = publish_timestamp
    if decision_type is not None:
        kwargs["decision_type"] = decision_type
    decision = DecisionFactory(**kwargs)
    entity = AFMEntityFactory(afm=counterpart_afm or org.vat_number, name="Self")
    relationship = DecisionEntityRelationshipFactory(
        decision=decision,
        entity=entity,
        role=role,
        parent_key_path="self[0]",
    )
    return decision, relationship


def _seed_recoverable(
    org,
    ada,
    *,
    text=OCR_TEXT,
    is_scanned=False,
    page_count=1,
    ocr_applied=False,
    amount=None,
):
    decision, relationship = _decision(org, ada, amount=amount)
    AFMEntityFactory(afm=REAL_AFM, total_appearances=3)
    extraction = DocumentExtractionFactory(
        decision=decision,
        extraction_status="COMPLETED",
        extraction_provider="TESSERACT",
        raw_text=text,
        page_count=page_count,
        is_scanned_document=is_scanned,
        ocr_applied=ocr_applied,
        character_count=len(text or ""),
        ocr_metadata={"provider": "TESSERACT", "dpi": 300, "lang": "ell+eng"},
    )
    return decision, relationship, extraction


def _job(org=None, **overrides):
    defaults = {
        "mode": RecoveryJobMode.APPLY,
        "allow_ocr": False,
        "order_by": RecoveryJobOrderBy.VALUE_RECENT,
        "cooldown_seconds": 0,
        "max_inflight": 1,
        "status": RecoveryJobStatus.RUNNING,
    }
    if org is not None:
        defaults["org_uid"] = org.uid
        defaults["org_uids"] = [org.uid]
    defaults.update(overrides)
    return CounterpartRecoveryJob.objects.create(**defaults)


def _result(job, decision, **overrides):
    defaults = {
        "status": RecoveryJobResultStatus.PENDING,
        "priority_value": Decimal("100.00"),
        "priority_date": timezone.now(),
    }
    defaults.update(overrides)
    return CounterpartRecoveryJobResult.objects.create(
        job=job, decision=decision, **defaults
    )


def _dispatch(job, callbacks):
    with callbacks(execute=True):
        return tasks._dispatch_job(str(job.job_id))


def _run_captured_decision(call):
    decision_id, result_id, dry_run, apply, allow_ocr = call.args
    return tasks._run_decision_core(
        decision_id,
        result_id,
        dry_run=dry_run,
        apply=apply,
        allow_ocr=allow_ocr,
    )


# ----------------------------------------------------------------------
# Dispatcher: one-in-flight, fetch concurrency, import pause
# ----------------------------------------------------------------------


def test_one_in_flight_dispatches_one_result(
    django_capture_on_commit_callbacks, enqueued
):
    org = _org()
    job = _job(allow_ocr=True, max_inflight=1)
    d1, _ = _decision(org, "JOB-1")
    d2, _ = _decision(org, "JOB-2")
    r1 = _result(job, d1)
    r2 = _result(job, d2)

    result = _dispatch(job, django_capture_on_commit_callbacks)
    assert result["dispatched"] == 1
    assert len(enqueued) == 1
    assert enqueued[0].task.endswith(".recover_counterpart_decision")
    r1.refresh_from_db()
    r2.refresh_from_db()
    assert r1.status == RecoveryJobResultStatus.DISPATCHED
    assert r2.status == RecoveryJobResultStatus.PENDING

    enqueued.clear()
    second = _dispatch(job, django_capture_on_commit_callbacks)
    assert second["dispatched"] == 0
    assert enqueued == []

    # Finish the in-flight result → the next call dispatches the second one.
    tasks._finish_result(
        r1.id,
        status=RecoveryJobResultStatus.NEEDS_REVIEW,
        reason="test",
    )
    enqueued.clear()
    third = _dispatch(job, django_capture_on_commit_callbacks)
    assert third["dispatched"] == 1
    r2.refresh_from_db()
    assert r2.status == RecoveryJobResultStatus.DISPATCHED


def test_fetch_job_respects_higher_concurrency(
    django_capture_on_commit_callbacks, enqueued
):
    org = _org()
    job = _job(allow_ocr=False, max_inflight=2)
    decisions = [_decision(org, f"JOB-FETCH-{i}")[0] for i in range(3)]
    results = [_result(job, decision) for decision in decisions]

    first = _dispatch(job, django_capture_on_commit_callbacks)
    assert first["dispatched"] == 2
    assert [call.task for call in enqueued] == [
        "core.tasks.tasks_counterpart_recovery.recover_counterpart_decision_no_ocr",
        "core.tasks.tasks_counterpart_recovery.recover_counterpart_decision_no_ocr",
    ]
    for result in results:
        result.refresh_from_db()
    assert results[0].status == RecoveryJobResultStatus.DISPATCHED
    assert results[1].status == RecoveryJobResultStatus.DISPATCHED
    assert results[2].status == RecoveryJobResultStatus.PENDING

    enqueued.clear()
    assert _dispatch(job, django_capture_on_commit_callbacks)["dispatched"] == 0

    tasks._finish_result(
        results[0].id,
        status=RecoveryJobResultStatus.NO_CANDIDATE,
        reason="test",
    )
    enqueued.clear()
    assert _dispatch(job, django_capture_on_commit_callbacks)["dispatched"] == 1
    results[2].refresh_from_db()
    assert results[2].status == RecoveryJobResultStatus.DISPATCHED


def test_import_pauses_and_then_resumes_job(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    monkeypatch.setenv("COUNTERPART_RECOVERY_IMPORT_PAUSE_SECONDS", "300")
    import_job = ImportJobFactory(status="running")
    org = _org()
    job = _job()
    decision, _ = _decision(org, "JOB-IMPORT")
    result = _result(job, decision)

    paused = _dispatch(job, django_capture_on_commit_callbacks)
    assert paused["status"] == "paused"
    assert paused["reason"] == "import"
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.PAUSED
    assert job.paused_reason == RecoveryJobPauseReason.IMPORT
    assert enqueued and enqueued[-1].task.endswith(".dispatch_counterpart_recovery_job")
    assert enqueued[-1].countdown == 300
    result.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.PENDING

    import_job.status = "completed"
    import_job.save(update_fields=["status"])
    enqueued.clear()
    resumed = _dispatch(job, django_capture_on_commit_callbacks)
    assert resumed["dispatched"] == 1
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.RUNNING
    assert job.paused_reason is None
    result.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.DISPATCHED


def test_pending_import_does_not_pause_recovery_job(
    django_capture_on_commit_callbacks, enqueued
):
    ImportJobFactory(status="pending")
    org = _org()
    job = _job()
    decision, _ = _decision(org, "JOB-PEND-IMP")
    _result(job, decision)

    result = _dispatch(job, django_capture_on_commit_callbacks)

    assert result["dispatched"] == 1
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.RUNNING
    assert job.paused_reason is None


def test_running_import_pauses_and_reenqueues_dispatch(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    monkeypatch.setenv("COUNTERPART_RECOVERY_IMPORT_PAUSE_SECONDS", "123")
    ImportJobFactory(status="processing")
    org = _org()
    job = _job()
    decision, _ = _decision(org, "JOB-RUN-IMP")
    _result(job, decision)

    result = _dispatch(job, django_capture_on_commit_callbacks)

    assert result["status"] == "paused"
    assert result["reason"] == "import"
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.PAUSED
    assert job.paused_reason == RecoveryJobPauseReason.IMPORT
    assert enqueued[-1].task.endswith(".dispatch_counterpart_recovery_job")
    assert enqueued[-1].countdown == 123


def test_pause_guard_disabled_env_behavior(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    monkeypatch.setenv("COUNTERPART_RECOVERY_PAUSE_DURING_IMPORT", "false")
    ImportJobFactory(status="running")
    org = _org()
    job = _job()
    decision, _ = _decision(org, "JOB-GUARD-OFF")
    _result(job, decision)

    result = _dispatch(job, django_capture_on_commit_callbacks)

    assert result["dispatched"] == 1
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.RUNNING


def test_sweeper_resumes_import_paused_job_when_no_active_import(
    django_capture_on_commit_callbacks, enqueued
):
    org = _org("ORG-SWEEP-RESUME")
    job = _job(
        org,
        status=RecoveryJobStatus.PAUSED,
        paused_reason=RecoveryJobPauseReason.IMPORT,
    )
    decision, _ = _decision(org, "SWEEP-RESUME")
    result = _result(job, decision)

    with django_capture_on_commit_callbacks(execute=True):
        summary = tasks.sweep_counterpart_recovery_jobs()

    assert summary == {"status": "ok", "jobs": 1}
    job.refresh_from_db()
    result.refresh_from_db()
    assert job.status == RecoveryJobStatus.RUNNING
    assert job.paused_reason is None
    assert result.status == RecoveryJobResultStatus.DISPATCHED


def test_sweeper_keeps_operator_paused_job_paused(
    django_capture_on_commit_callbacks, enqueued
):
    org = _org("ORG-SWEEP-OPERATOR")
    job = _job(
        org,
        status=RecoveryJobStatus.PAUSED,
        paused_reason=RecoveryJobPauseReason.MANUAL,
    )
    decision, _ = _decision(org, "SWEEP-OPERATOR")
    _result(job, decision)

    summary = tasks.sweep_counterpart_recovery_jobs()

    assert summary == {"status": "ok", "jobs": 0}
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.PAUSED
    assert job.paused_reason == RecoveryJobPauseReason.MANUAL
    assert enqueued == []


# ----------------------------------------------------------------------
# Audit vs apply and the explicit fetch phase
# ----------------------------------------------------------------------


def test_audit_mode_writes_progress_but_no_attempts_or_spans(enqueued):
    org = _org()
    decision, _relationship, _extraction = _seed_recoverable(
        org, "JOB-AUDIT", amount=Decimal("150.00")
    )
    job = _job(
        org,
        mode=RecoveryJobMode.AUDIT,
        allow_ocr=False,
    )

    tasks._run_job(str(job.job_id))
    job.refresh_from_db()
    assert job.total_candidates == 1
    result = CounterpartRecoveryJobResult.objects.get(job=job)
    assert result.status == RecoveryJobResultStatus.PENDING
    assert enqueued and enqueued[0].task.endswith(".dispatch_counterpart_recovery_job")

    outcome = tasks._run_decision_core(
        decision.id,
        result.id,
        dry_run=True,
        apply=False,
        allow_ocr=False,
    )
    assert outcome["status"] == RecoveryJobResultStatus.WOULD_APPLY.value
    result.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.WOULD_APPLY
    assert result.chosen_afm == REAL_AFM
    assert CounterpartRecoveryAttempt.objects.count() == 0
    assert TextProcessRun.objects.count() == 0
    assert TextSpan.objects.count() == 0


def test_apply_no_ocr_fetches_native_text_and_recovers(enqueued, monkeypatch):
    org = _org()
    decision, relationship = _decision(org, "JOB-FETCH-OK")
    AFMEntityFactory(afm=REAL_AFM, total_appearances=3)
    calls = []

    def fake_extract(decision_id, force=False, allow_ocr=True, trigger_recovery=False):
        calls.append(
            {
                "decision_id": decision_id,
                "force": force,
                "allow_ocr": allow_ocr,
                "trigger_recovery": trigger_recovery,
            }
        )
        DocumentExtractionFactory(
            decision=decision,
            extraction_status="COMPLETED",
            extraction_provider="TESSERACT",
            raw_text=OCR_TEXT,
            page_count=1,
            is_scanned_document=False,
            ocr_applied=False,
            character_count=len(OCR_TEXT),
        )
        return {"decision_id": decision_id, "status": "extracted"}

    monkeypatch.setattr(
        "core.tasks.tasks_decision_ai.extract_decision_text", fake_extract
    )
    job = _job(allow_ocr=False)
    result = _result(job, decision)

    outcome = tasks._run_decision_core(
        decision.id,
        result.id,
        dry_run=False,
        apply=True,
        allow_ocr=False,
    )

    assert calls == [
        {
            "decision_id": decision.id,
            "force": False,
            "allow_ocr": False,
            "trigger_recovery": False,
        }
    ]
    assert outcome["status"] == RecoveryJobResultStatus.RECOVERED.value
    result.refresh_from_db()
    job.refresh_from_db()
    relationship.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.RECOVERED
    assert result.chosen_afm == REAL_AFM
    assert result.original_entity_id is not None
    assert result.chosen_entity_id is not None
    assert relationship.entity.afm == REAL_AFM
    assert job.fetched == 1
    assert job.recovered == 1
    assert job.processed_count == 1


def test_apply_no_ocr_marks_scanned_needs_ocr_without_attempt(enqueued, monkeypatch):
    org = _org()
    decision, relationship = _decision(org, "JOB-NEEDS-OCR")
    calls = []

    def fake_extract(decision_id, force=False, allow_ocr=True, trigger_recovery=False):
        calls.append(decision_id)
        DocumentExtractionFactory(
            decision=decision,
            extraction_status="COMPLETED",
            raw_text="σύντομο κείμενο",
            page_count=3,
            is_scanned_document=True,
            ocr_applied=False,
            character_count=16,
        )
        return {"decision_id": decision_id, "status": "failed"}

    monkeypatch.setattr(
        "core.tasks.tasks_decision_ai.extract_decision_text", fake_extract
    )

    service_called = []

    def fail_service(*args, **kwargs):
        service_called.append(True)
        raise AssertionError("service must not run for needs_ocr result")

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService.recover_decision",
        fail_service,
    )

    job = _job(allow_ocr=False)
    result = _result(job, decision)

    outcome = tasks._run_decision_core(
        decision.id,
        result.id,
        dry_run=False,
        apply=True,
        allow_ocr=False,
    )

    assert calls == [decision.id]
    assert service_called == []
    assert outcome["status"] == RecoveryJobResultStatus.NEEDS_OCR.value
    result.refresh_from_db()
    job.refresh_from_db()
    relationship.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.NEEDS_OCR
    assert result.needs_ocr is True
    assert job.needs_ocr == 1
    assert job.fetched == 1
    assert job.processed_count == 1
    assert CounterpartRecoveryAttempt.objects.count() == 0
    assert relationship.entity.afm == SELF_AFM


def test_existing_scanned_extraction_is_not_refetched_no_ocr(enqueued, monkeypatch):
    org = _org()
    decision, _relationship, _extraction = _seed_recoverable(
        org,
        "JOB-EXIST-OCR",
        text="σύντομο κείμενο",
        is_scanned=True,
        page_count=3,
        ocr_applied=False,
    )

    def fail_extract(*args, **kwargs):
        raise AssertionError("existing scanned extraction must not be re-fetched")

    monkeypatch.setattr(
        "core.tasks.tasks_decision_ai.extract_decision_text", fail_extract
    )
    job = _job(allow_ocr=False)
    result = _result(job, decision)

    outcome = tasks._run_decision_core(
        decision.id,
        result.id,
        dry_run=False,
        apply=True,
        allow_ocr=False,
    )
    assert outcome["status"] == RecoveryJobResultStatus.NEEDS_OCR.value
    job.refresh_from_db()
    assert job.fetched == 0
    assert job.needs_ocr == 1


def test_existing_ocr_exhausted_extraction_is_no_text_no_ocr(enqueued):
    org = _org()
    decision, _relationship, _extraction = _seed_recoverable(
        org,
        "JOB-OCR-EXH",
        text="σύντομο κείμενο",
        is_scanned=True,
        page_count=3,
        ocr_applied=True,
    )
    job = _job(allow_ocr=False)
    result = _result(job, decision)

    outcome = tasks._run_decision_core(
        decision.id,
        result.id,
        dry_run=False,
        apply=True,
        allow_ocr=False,
    )
    assert outcome["status"] == RecoveryJobResultStatus.NO_TEXT.value
    result.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.NO_TEXT
    assert result.reason == "ocr_exhausted"


# ----------------------------------------------------------------------
# OCR busy retry/backoff
# ----------------------------------------------------------------------


def test_ocr_busy_retries_with_backoff_then_no_text(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    org = _org()
    decision, _relationship, _extraction = _seed_recoverable(org, "JOB-OCR-BUSY")
    job = _job(allow_ocr=True)
    result = _result(job, decision)

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService.recover_decision",
        lambda *a, **k: {"status": "ocr_busy", "reason": "ocr_admission_busy"},
    )

    # First busy → retry #1 (+900s)
    tasks._run_decision_core(
        decision.id, result.id, dry_run=False, apply=True, allow_ocr=True
    )
    result.refresh_from_db()
    job.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.RETRY
    assert result.retry_count == 1
    assert result.next_retry_at > timezone.now() + timedelta(seconds=800)
    assert job.retries == 1
    assert job.processed_count == 0

    # Dispatcher skips the not-yet-due retry and schedules a wake-up instead.
    enqueued.clear()
    skipped = _dispatch(job, django_capture_on_commit_callbacks)
    assert skipped["dispatched"] == 0
    assert all(not c.task.endswith(".recover_counterpart_decision") for c in enqueued)
    assert any(c.task.endswith(".dispatch_counterpart_recovery_job") for c in enqueued)

    # Make it due and drive three more busy responses through the cap.
    result.next_retry_at = timezone.now() - timedelta(seconds=1)
    result.save(update_fields=["next_retry_at"])
    tasks._run_decision_core(
        decision.id, result.id, dry_run=False, apply=True, allow_ocr=True
    )
    result.refresh_from_db()
    assert result.retry_count == 2
    tasks._run_decision_core(
        decision.id, result.id, dry_run=False, apply=True, allow_ocr=True
    )
    result.refresh_from_db()
    assert result.retry_count == 3
    tasks._run_decision_core(
        decision.id, result.id, dry_run=False, apply=True, allow_ocr=True
    )
    result.refresh_from_db()
    job.refresh_from_db()
    assert result.status == RecoveryJobResultStatus.NO_TEXT
    assert result.reason == "ocr_admission_busy_after_retries"
    assert job.no_text == 1
    assert job.processed_count == 1
    assert job.retries == 3
    assert CounterpartRecoveryAttempt.objects.count() == 0


# ----------------------------------------------------------------------
# Sweeper, counters, finalizer/maintenance
# ----------------------------------------------------------------------


def test_sweeper_recovers_stuck_dispatched_result(
    django_capture_on_commit_callbacks, enqueued
):
    org = _org()
    job = _job()
    d1, _ = _decision(org, "JOB-STUCK-1")
    d2, _ = _decision(org, "JOB-STUCK-2")
    stuck = _result(
        job,
        d1,
        status=RecoveryJobResultStatus.DISPATCHED,
        dispatched_at=timezone.now() - timedelta(hours=2),
    )
    following = _result(job, d2)

    with django_capture_on_commit_callbacks(execute=True):
        result = tasks.sweep_counterpart_recovery_jobs()

    assert result == {"status": "ok", "jobs": 1}
    stuck.refresh_from_db()
    following.refresh_from_db()
    job.refresh_from_db()
    assert stuck.status == RecoveryJobResultStatus.ERROR
    assert stuck.reason == "inflight_timeout"
    assert job.errors == 1
    assert following.status == RecoveryJobResultStatus.DISPATCHED
    assert any(
        c.task.endswith(".recover_counterpart_decision_no_ocr") for c in enqueued
    )


def test_counters_match_results_and_finalizer_runs_maintenance_once(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    org = _org()
    decision, _relationship, _extraction = _seed_recoverable(org, "JOB-FINALIZE-1")
    other, _ = _decision(org, "JOB-FINALIZE-2")
    job = _job(total_candidates=2)
    result = _result(job, decision)
    other_result = _result(job, other)

    # Recover first result; mark the second needs_review manually.
    tasks._run_decision_core(
        decision.id, result.id, dry_run=False, apply=True, allow_ocr=False
    )
    tasks._finish_result(
        other_result.id,
        status=RecoveryJobResultStatus.NEEDS_REVIEW,
        reason="ambiguous",
    )

    maintenance = MagicMock()
    monkeypatch.setattr(
        "core.tasks.tasks_post_import.run_counterpart_recovery_maintenance",
        maintenance,
    )
    cache.set(JOB_LOCK_KEY, str(job.job_id), 86400)

    _dispatch(job, django_capture_on_commit_callbacks)

    job.refresh_from_db()
    result.refresh_from_db()
    assert job.status == RecoveryJobStatus.COMPLETED
    assert job.completed_at is not None
    assert job.processed_count == 2
    assert job.total_candidates == 2
    assert job.recovered == 1
    assert job.needs_review == 1
    assert job.no_text == 0
    assert result.status == RecoveryJobResultStatus.RECOVERED

    maintenance.assert_called_once()
    args, kwargs = maintenance.call_args
    entity_ids = args[0]
    assert result.original_entity_id in entity_ids
    assert result.chosen_entity_id in entity_ids
    assert kwargs.get("tail_kind") == "daily"
    assert cache.get(JOB_LOCK_KEY) is None

    # A second dispatch on a completed job is a no-op and does not re-run
    # maintenance.
    _dispatch(job, django_capture_on_commit_callbacks)
    maintenance.assert_called_once()


def test_sweeper_requeues_pending_job_without_results(enqueued):
    org = _org("ORG-SWEEP-PENDING")
    job = _job(org, status=RecoveryJobStatus.PENDING)

    result = tasks.sweep_counterpart_recovery_jobs()

    assert result == {"status": "ok", "jobs": 1}
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.PENDING
    assert len(enqueued) == 1
    assert enqueued[0].task.endswith(".run_counterpart_recovery_job")
    assert enqueued[0].args == (str(job.job_id),)


def test_chained_window_job_creates_next_window_and_skips_global_cache_invalidation(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    org = _org("ORG-CHAIN-WINDOW")
    top = timezone.now().replace(microsecond=0)
    window_start = top - timedelta(days=1)
    floor = top - timedelta(days=3)
    decision, _ = _decision(org, "CHAIN-WINDOW")
    job = _job(
        org,
        imported_since=window_start,
        imported_until=top,
        chain_floor=floor,
        chain_window_days=1,
        min_amount=Decimal("250.00"),
        decision_type_uids=["Β.2.2"],
        exclude_decision_type_uids=["Β.1.3"],
        total_candidates=1,
    )
    _result(
        job,
        decision,
        status=RecoveryJobResultStatus.RECOVERED,
        original_entity_id=11,
        chosen_entity_id=22,
    )
    maintenance = MagicMock()
    monkeypatch.setattr(
        "core.tasks.tasks_post_import.run_counterpart_recovery_maintenance",
        maintenance,
    )
    cache.set(JOB_LOCK_KEY, str(job.job_id), 86400)

    result = _dispatch(job, django_capture_on_commit_callbacks)

    assert result["status"] == "completed"
    job.refresh_from_db()
    assert job.status == RecoveryJobStatus.COMPLETED
    nxt = CounterpartRecoveryJob.objects.exclude(pk=job.pk).get()
    assert nxt.status == RecoveryJobStatus.PENDING
    assert nxt.parent_job_id is None
    assert nxt.imported_since == window_start - timedelta(days=1)
    assert nxt.imported_until == window_start
    assert nxt.chain_floor == floor
    assert nxt.chain_window_days == 1
    assert nxt.chain_ocr is False
    assert nxt.min_amount == Decimal("250.00")
    assert nxt.decision_type_uids == ["Β.2.2"]
    assert nxt.exclude_decision_type_uids == ["Β.1.3"]
    assert cache.get(JOB_LOCK_KEY) == str(nxt.job_id)
    assert enqueued[-1].task.endswith(".run_counterpart_recovery_job")
    assert enqueued[-1].args == (str(nxt.job_id),)
    maintenance.assert_called_once()
    assert maintenance.call_args.kwargs.get("tail_kind") == "hourly"


def test_chained_no_ocr_job_creates_ocr_followup_then_advances_window(
    django_capture_on_commit_callbacks, enqueued, monkeypatch
):
    org = _org("ORG-CHAIN-OCR")
    top = timezone.now().replace(microsecond=0)
    window_start = top - timedelta(days=1)
    floor = top - timedelta(days=3)
    decision, _ = _decision(org, "CHAIN-OCR")
    job = _job(
        org,
        allow_ocr=False,
        imported_since=window_start,
        imported_until=top,
        chain_floor=floor,
        chain_window_days=1,
        chain_ocr=True,
        decision_type_uids=["Β.2.2"],
        exclude_decision_type_uids=["Β.1.3"],
        total_candidates=1,
        needs_ocr=1,
    )
    _result(
        job,
        decision,
        status=RecoveryJobResultStatus.NEEDS_OCR,
        needs_ocr=True,
    )
    monkeypatch.setattr(
        "core.tasks.tasks_post_import.run_counterpart_recovery_maintenance",
        MagicMock(),
    )
    cache.set(JOB_LOCK_KEY, str(job.job_id), 86400)

    _dispatch(job, django_capture_on_commit_callbacks)

    child = CounterpartRecoveryJob.objects.exclude(pk=job.pk).get()
    assert child.parent_job_id == job.id
    assert child.allow_ocr is True
    assert child.mode == RecoveryJobMode.APPLY
    assert child.cooldown_seconds == 30
    assert child.max_inflight == 1
    assert child.imported_since == window_start
    assert child.imported_until == top
    assert child.chain_window_days == 1
    assert child.chain_floor == floor
    assert child.chain_ocr is True
    assert child.decision_type_uids == ["Β.2.2"]
    assert child.exclude_decision_type_uids == ["Β.1.3"]
    assert enqueued[-1].task.endswith(".run_counterpart_recovery_job")
    assert enqueued[-1].args == (str(child.job_id),)

    enqueued.clear()
    _dispatch(child, django_capture_on_commit_callbacks)
    child.refresh_from_db()
    assert child.status == RecoveryJobStatus.COMPLETED
    nxt = (
        CounterpartRecoveryJob.objects.exclude(pk__in=[job.pk, child.pk])
        .order_by("-id")
        .first()
    )
    assert nxt is not None
    assert nxt.parent_job_id is None
    assert nxt.allow_ocr is False
    assert nxt.imported_until == window_start
    assert nxt.imported_since == window_start - timedelta(days=1)
    assert nxt.chain_ocr is True
    assert nxt.decision_type_uids == ["Β.2.2"]
    assert nxt.exclude_decision_type_uids == ["Β.1.3"]
    assert enqueued[-1].task.endswith(".run_counterpart_recovery_job")
    assert enqueued[-1].args == (str(nxt.job_id),)


# ----------------------------------------------------------------------
# Priority ordering + multi-org + from-job
# ----------------------------------------------------------------------


def test_priority_ordering_value_then_recent_and_org_roles_excluded():
    now = timezone.now()
    org1 = _org("ORG-P1")
    org2 = _org("ORG-P2")
    low, _ = _decision(
        org1,
        "PRIO-LOW",
        amount=Decimal("150.00"),
        publish_timestamp=now - timedelta(days=1),
    )
    high_old, _ = _decision(
        org1,
        "PRIO-HIGH-OLD",
        amount=Decimal("5000.00"),
        publish_timestamp=now - timedelta(days=10),
    )
    high_new, _ = _decision(
        org2,
        "PRIO-HIGH-NEW",
        amount=Decimal("5000.00"),
        publish_timestamp=now - timedelta(hours=1),
    )
    latest, _ = _decision(
        org1,
        "PRIO-LATEST",
        amount=Decimal("200.00"),
        publish_timestamp=now,
    )
    tiny, _ = _decision(
        org1,
        "PRIO-TINY",
        amount=Decimal("40.00"),
        publish_timestamp=now,
    )
    org_role, _ = _decision(
        org2,
        "PRIO-ORG-ROLE",
        amount=Decimal("999999.00"),
        publish_timestamp=now,
        role="org",
    )

    value_recent = pool_service.resolve_priority_candidates(
        org_uids=[org1.uid, org2.uid], order_by="value_recent"
    )
    assert [item.decision_id for item in value_recent] == [
        high_new.id,
        high_old.id,
        latest.id,
        low.id,
    ]
    assert all(item.decision_id != org_role.id for item in value_recent)
    assert all(item.decision_id != tiny.id for item in value_recent)

    below_zero = pool_service.resolve_priority_candidates(
        org_uids=[org1.uid, org2.uid], order_by="value_recent", min_amount=Decimal("0")
    )
    assert tiny.id in [item.decision_id for item in below_zero]

    recent_value = pool_service.resolve_priority_candidates(
        org_uids=[org1.uid, org2.uid], order_by="recent_value"
    )
    assert [item.decision_id for item in recent_value] == [
        latest.id,
        high_new.id,
        low.id,
        high_old.id,
    ]

    limited = pool_service.resolve_priority_candidates(
        org_uids=[org1.uid, org2.uid], order_by="value_recent", limit=2
    )
    assert [item.decision_id for item in limited] == [high_new.id, high_old.id]

    only_org1 = pool_service.resolve_priority_candidates(org_uid=org1.uid)
    assert {item.decision_id for item in only_org1} == {
        low.id,
        high_old.id,
        latest.id,
    }


def test_priority_resolver_filters_decision_types():
    from conftest import DecisionTypeFactory

    org = _org("ORG-TYPES")
    payment_type = DecisionTypeFactory(uid="Β.2.2")
    other_type = DecisionTypeFactory(uid="Β.1.3")
    payment, _ = _decision(
        org, "TYPE-PAY", amount=Decimal("5000.00"), decision_type=payment_type
    )
    other, _ = _decision(
        org, "TYPE-OTHER", amount=Decimal("5000.00"), decision_type=other_type
    )

    only_payment = pool_service.resolve_priority_candidates(
        org_uid=org.uid, decision_type_uids=["Β.2.2"]
    )
    assert [item.decision_id for item in only_payment] == [payment.id]

    without_payment = pool_service.resolve_priority_candidates(
        org_uid=org.uid, exclude_decision_type_uids="Β.2.2"
    )
    assert [item.decision_id for item in without_payment] == [other.id]

    both = pool_service.resolve_priority_candidates(
        org_uid=org.uid,
        decision_type_uids="Β.1.3,Β.2.2",
        order_by="value",
    )
    assert {item.decision_id for item in both} == {payment.id, other.id}


def test_priority_resolver_supports_truncated_org_vat_prefix():
    org = _org("ORG-PREFIX", vat="09000980")
    decision, _ = _decision(
        org,
        "PRIO-PREFIX",
        amount=Decimal("150.00"),
        counterpart_afm="090009802",
    )
    candidates = pool_service.resolve_priority_candidates(org_uid=org.uid)
    assert [item.decision_id for item in candidates] == [decision.id]


def test_job_snapshot_orders_results_and_from_job_targets_needs_ocr(enqueued):
    org = _org()
    other_org = _org("ORG-SNAP-OTHER")
    low, _ = _decision(org, "SNAP-LOW", amount=Decimal("150.00"))
    high, _ = _decision(org, "SNAP-HIGH", amount=Decimal("900.00"))

    parent = _job(
        org,
        order_by=RecoveryJobOrderBy.VALUE_RECENT,
        status=RecoveryJobStatus.COMPLETED,
    )
    parent_low = _result(
        parent,
        low,
        status=RecoveryJobResultStatus.NEEDS_OCR,
        priority_value=Decimal("150.00"),
        priority_date=timezone.now(),
    )
    parent_high = _result(
        parent,
        high,
        status=RecoveryJobResultStatus.NEEDS_OCR,
        priority_value=Decimal("900.00"),
        priority_date=timezone.now(),
    )
    done_decision, _ = _decision(other_org, "SNAP-DONE")
    _result(
        parent,
        done_decision,
        status=RecoveryJobResultStatus.RECOVERED,
        priority_value=Decimal("5000.00"),
    )

    tasks._run_job(str(parent.job_id))
    parent_results = list(
        parent.results.order_by("id").values_list("decision_id", flat=True)
    )
    # Existing results are preserved; run is a no-op on re-run.
    assert parent_results == [
        parent_low.decision_id,
        parent_high.decision_id,
        done_decision.id,
    ]

    child = _job(
        mode=RecoveryJobMode.APPLY,
        allow_ocr=True,
        parent_job=parent,
        max_inflight=1,
    )
    tasks._run_job(str(child.job_id))
    child_results = list(
        child.results.order_by("id").values_list("decision_id", "priority_value")
    )
    assert child_results == [
        (parent_low.decision_id, Decimal("150.00")),
        (parent_high.decision_id, Decimal("900.00")),
    ]

    # Fresh snapshot job orders by value descending.
    fresh = _job(org, order_by=RecoveryJobOrderBy.VALUE_RECENT)
    tasks._run_job(str(fresh.job_id))
    fresh_ids = list(fresh.results.order_by("id").values_list("decision_id", flat=True))
    assert fresh_ids == [high.id, low.id]


def test_job_snapshot_applies_decision_type_filters(enqueued):
    from conftest import DecisionTypeFactory

    org = _org("ORG-SNAP-TYPES")
    payment_type = DecisionTypeFactory(uid="Β.2.2")
    other_type = DecisionTypeFactory(uid="Β.1.3")
    payment, _ = _decision(
        org, "SNAP-PAY", amount=Decimal("5000.00"), decision_type=payment_type
    )
    _decision(org, "SNAP-OTHER", amount=Decimal("5000.00"), decision_type=other_type)

    included = _job(
        org,
        order_by=RecoveryJobOrderBy.VALUE_RECENT,
        decision_type_uids=["Β.2.2"],
    )
    tasks._run_job(str(included.job_id))
    assert list(included.results.values_list("decision_id", flat=True)) == [payment.id]

    excluded = _job(
        org,
        order_by=RecoveryJobOrderBy.VALUE_RECENT,
        exclude_decision_type_uids=["Β.2.2"],
    )
    tasks._run_job(str(excluded.job_id))
    assert payment.id not in list(
        excluded.results.values_list("decision_id", flat=True)
    )
    assert excluded.results.count() == 1


# ----------------------------------------------------------------------
# Command: lock, flags, scope guard
# ----------------------------------------------------------------------


def _fake_delay(calls):
    def delay(job_id):
        calls.append(job_id)
        return SimpleNamespace(id="task-123")

    return delay


def test_command_creates_job_and_rejects_concurrent_job(monkeypatch):
    org = _org("ORG-CMD", vat="090064864")
    calls = []
    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.run_counterpart_recovery_job",
        SimpleNamespace(delay=_fake_delay(calls)),
    )
    active = _job(org, status=RecoveryJobStatus.RUNNING)

    with pytest.raises(CommandError, match="active"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "audit",
            "--org-uid",
            org.uid,
            stdout=StringIO(),
        )

    active.status = RecoveryJobStatus.CANCELLED
    active.save(update_fields=["status"])

    out = StringIO()
    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "audit",
        "--org-uid",
        org.uid,
        "--order-by",
        "recent_value",
        stdout=out,
    )
    job = CounterpartRecoveryJob.objects.exclude(pk=active.pk).get()
    assert job.mode == RecoveryJobMode.AUDIT
    assert job.allow_ocr is False
    assert job.order_by == RecoveryJobOrderBy.RECENT_VALUE
    assert job.max_inflight == 1
    assert job.cooldown_seconds == 0
    assert job.org_uids == [org.uid]
    assert job.celery_task_id == "task-123"
    assert calls == [str(job.job_id)]
    assert str(job.job_id) in out.getvalue()
    assert cache.get(JOB_LOCK_KEY) == str(job.job_id)


def test_command_scope_guard_and_apply_flag(monkeypatch):
    org = _org("ORG-CMD2", vat="090064864")
    calls = []
    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.run_counterpart_recovery_job",
        SimpleNamespace(delay=_fake_delay(calls)),
    )
    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.feature_flags.is_enabled",
        lambda name: False,
    )

    with pytest.raises(CommandError, match="Bound the job"):
        call_command(
            "run_counterpart_recovery_job", "--mode", "audit", stdout=StringIO()
        )

    with pytest.raises(CommandError, match="COUNTERPART_RECOVERY_APPLY_ENABLED"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "apply",
            "--org-uid",
            org.uid,
            "--no-ocr",
            stdout=StringIO(),
        )

    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "apply",
        "--org-uid",
        org.uid,
        "--no-ocr",
        "--force",
        stdout=StringIO(),
    )
    job = CounterpartRecoveryJob.objects.get(mode=RecoveryJobMode.APPLY)
    assert job.allow_ocr is False
    assert job.max_inflight == 4
    assert job.cooldown_seconds == 0

    with pytest.raises(CommandError, match="audit mode is read-only"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "audit",
            "--org-uid",
            org.uid,
            "--ocr",
            stdout=StringIO(),
        )


def test_command_window_chain_sets_window_and_chain_fields(monkeypatch):
    org = _org("ORG-CMD-CHAIN", vat="090064864")
    calls = []
    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.run_counterpart_recovery_job",
        SimpleNamespace(delay=_fake_delay(calls)),
    )
    out = StringIO()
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
        "2026-12-14T00:00:00Z",
        "--window-days",
        "1",
        "--chain-ocr",
        "--min-amount",
        "500",
        "--force",
        stdout=out,
    )
    job = CounterpartRecoveryJob.objects.get()
    assert job.min_amount == Decimal("500.00")
    assert job.imported_since.isoformat() == "2026-12-13T00:00:00+00:00"
    assert job.imported_until.isoformat() == "2026-12-14T00:00:00+00:00"
    assert job.chain_floor.isoformat() == "2026-12-01T00:00:00+00:00"
    assert job.chain_window_days == 1
    assert job.chain_ocr is True
    assert job.min_amount == Decimal("500.00")
    assert calls == [str(job.job_id)]


def test_command_from_job_requires_ocr(monkeypatch):
    org = _org("ORG-CMD3", vat="090064864")
    calls = []
    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.run_counterpart_recovery_job",
        SimpleNamespace(delay=_fake_delay(calls)),
    )
    decision, _ = _decision(org, "CMD-FROM")
    parent = _job(org, status=RecoveryJobStatus.COMPLETED)
    _result(parent, decision, status=RecoveryJobResultStatus.NEEDS_OCR)

    with pytest.raises(CommandError, match="requires --mode apply --ocr"):
        call_command(
            "run_counterpart_recovery_job",
            "--mode",
            "apply",
            "--from-job",
            str(parent.job_id),
            "--no-ocr",
            "--force",
            stdout=StringIO(),
        )


def test_command_wait_writes_csv(monkeypatch, tmp_path):
    org = _org("ORG-CMD-CSV", vat="090064864")
    decision, _ = _decision(org, "CMD-CSV")
    csv_path = tmp_path / "results.csv"

    def fake_delay(job_id):
        job = CounterpartRecoveryJob.objects.get(job_id=job_id)
        CounterpartRecoveryJobResult.objects.create(
            job=job,
            decision=decision,
            status=RecoveryJobResultStatus.WOULD_APPLY,
            chosen_afm=REAL_AFM,
            priority_value=Decimal("120.50"),
            priority_date=timezone.now(),
        )
        job.status = RecoveryJobStatus.COMPLETED
        job.total_candidates = 1
        job.processed_count = 1
        job.would_apply = 1
        job.completed_at = timezone.now()
        job.save(
            update_fields=[
                "status",
                "total_candidates",
                "processed_count",
                "would_apply",
                "completed_at",
                "updated_at",
            ]
        )
        return SimpleNamespace(id="task-csv")

    monkeypatch.setattr(
        "core.management.commands.run_counterpart_recovery_job.run_counterpart_recovery_job",
        SimpleNamespace(delay=fake_delay),
    )
    out = StringIO()
    call_command(
        "run_counterpart_recovery_job",
        "--mode",
        "audit",
        "--org-uid",
        org.uid,
        "--wait",
        "--csv",
        str(csv_path),
        stdout=out,
    )

    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert len(rows) == 1
    assert rows[0]["decision_id"] == str(decision.id)
    assert rows[0]["ada"] == decision.ada
    assert rows[0]["status"] == RecoveryJobResultStatus.WOULD_APPLY
    assert rows[0]["chosen_afm"] == REAL_AFM
    assert "completed" in out.getvalue()
