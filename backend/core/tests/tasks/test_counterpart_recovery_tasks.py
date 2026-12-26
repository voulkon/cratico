"""
``recover_self_counterparts`` post-import task.

The task is a thin orchestrator: flag/hourly short-circuits, per-decision
isolation, counts, and targeted stats/cache refresh.  The recovery service
itself is covered by test_counterpart_recovery.py.
"""

from unittest.mock import patch

import pytest
from conftest import (
    DecisionEntityRelationshipFactory,
    DecisionFactory,
    DocumentExtractionFactory,
)

pytestmark = pytest.mark.django_db


def _enable_recovery(name):
    return name == "COUNTERPART_RECOVERY_ENABLED"


def test_skips_when_flag_disabled():
    from core.tasks.tasks_post_import import recover_self_counterparts

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        return_value=False,
    ):
        result = recover_self_counterparts(reference_date_str="2026-11-08")

    assert result == {"status": "skipped", "reason": "feature_flag_disabled"}


def test_counts_isolates_errors_and_refreshes(monkeypatch):
    from core.tasks import tasks_post_import

    # The task closes stale persistent connections; inside a test transaction
    # that would close the connection pytest-django is using.
    monkeypatch.setattr("django.db.close_old_connections", lambda: None)

    recovered = DecisionFactory(ada="RECOVERED")
    review = DecisionFactory(ada="REVIEW")
    broken = DecisionFactory(ada="BROKEN")

    # A real relationship makes the task collect an affected entity id.
    relationship = DecisionEntityRelationshipFactory(decision=recovered)
    original_entity_id = relationship.entity_id
    chosen_entity_id = original_entity_id + 1

    class FakeService:
        def get_candidates(self, **kwargs):
            return [recovered, review, broken]

        def recover_decision(self, decision, **kwargs):
            if decision.id == broken.id:
                raise RuntimeError("boom")
            if decision.id == recovered.id:
                return {
                    "status": "recovered",
                    "method": "AI_TEXT",
                    "chosen_afm": "899972873",
                    "entity_ids": {
                        "original": original_entity_id,
                        "chosen": chosen_entity_id,
                    },
                }
            return {"status": "needs_review"}

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService",
        FakeService,
    )

    recomputed = []
    monkeypatch.setattr(
        "core.services.afm_entity_stats_service.AFMEntityStatsService.compute_entities",
        lambda self, ids: recomputed.extend(ids),
    )
    invalidated = []
    # Patch the class, not the singleton: restoring an instance attribute
    # would shadow the class method for later tests.
    monkeypatch.setattr(
        "core.services.response_cache_service.ResponseCacheService.invalidate_prefix",
        staticmethod(lambda prefix, **kwargs: invalidated.append(prefix) or 0),
    )

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        side_effect=_enable_recovery,
    ):
        result = tasks_post_import.recover_self_counterparts(
            reference_date_str="2026-11-08"
        )

    assert result["candidates"] == 3
    assert result["recovered"] == 1
    assert result["needs_review"] == 1
    assert result["errors"] == 1
    assert result["ai_calls"] == 1

    assert recomputed  # affected entity ids were refreshed
    assert original_entity_id in recomputed
    assert chosen_entity_id in recomputed
    assert "top_" in invalidated
    assert "browse" in invalidated


def test_hourly_only_invalidates_browse(monkeypatch):
    from core.tasks import tasks_post_import

    monkeypatch.setattr("django.db.close_old_connections", lambda: None)

    decision = DecisionFactory(ada="HR-RECOVERED")
    DecisionEntityRelationshipFactory(decision=decision)

    class FakeService:
        def get_candidates(self, **kwargs):
            return [decision]

        def recover_decision(self, decision, **kwargs):
            return {"status": "recovered", "method": "REGEX_OCR"}

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService",
        FakeService,
    )
    monkeypatch.setattr(
        "core.services.afm_entity_stats_service.AFMEntityStatsService.compute_entities",
        lambda self, ids: None,
    )

    invalidated = []
    monkeypatch.setattr(
        "core.services.response_cache_service.ResponseCacheService.invalidate_prefix",
        staticmethod(lambda prefix, **kwargs: invalidated.append(prefix) or 0),
    )

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        side_effect=_enable_recovery,
    ):
        result = tasks_post_import.recover_self_counterparts(
            reference_date_str="2026-11-08", tail_kind="hourly"
        )

    assert result["recovered"] == 1
    # Hourly re-warms only today; dropping weekly/monthly/yearly analytics
    # keys would leave them cold until the nightly run.
    assert invalidated == ["browse"]


def test_tail_defaults_to_ocr_and_uses_import_window(monkeypatch):
    from core.tasks import tasks_post_import

    monkeypatch.setattr("django.db.close_old_connections", lambda: None)
    monkeypatch.delenv("COUNTERPART_RECOVERY_TAIL_OCR_ENABLED", raising=False)

    decision = DecisionFactory(ada="TAIL-DEFAULT")
    captured = {}

    class FakeService:
        def get_candidates(self, **kwargs):
            captured["get_candidates"] = kwargs
            return [decision]

        def recover_decision(self, decision, **kwargs):
            captured["recover_decision"] = kwargs
            return {"status": "needs_review"}

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService",
        FakeService,
    )

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        side_effect=_enable_recovery,
    ):
        tasks_post_import.recover_self_counterparts(reference_date_str="2026-11-08")

    assert "ada" not in captured["get_candidates"]
    assert "imported_since" in captured["get_candidates"]
    assert "imported_until" in captured["get_candidates"]
    assert captured["recover_decision"] == {"allow_ocr": True}


def test_tail_env_gate_can_disable_ocr(monkeypatch):
    from core.tasks import tasks_post_import

    monkeypatch.setattr("django.db.close_old_connections", lambda: None)
    monkeypatch.setenv("COUNTERPART_RECOVERY_TAIL_OCR_ENABLED", "false")

    decision = DecisionFactory(ada="TAIL-NO-OCR")
    captured = {}

    class FakeService:
        def get_candidates(self, **kwargs):
            return [decision]

        def recover_decision(self, decision, **kwargs):
            captured["recover_decision"] = kwargs
            return {"status": "needs_review"}

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService",
        FakeService,
    )

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        side_effect=_enable_recovery,
    ):
        tasks_post_import.recover_self_counterparts(reference_date_str="2026-11-08")

    assert captured["recover_decision"] == {"allow_ocr": False}


def test_tail_env_gate_enables_ocr(monkeypatch):
    from core.tasks import tasks_post_import

    monkeypatch.setattr("django.db.close_old_connections", lambda: None)
    monkeypatch.setenv("COUNTERPART_RECOVERY_TAIL_OCR_ENABLED", "true")

    decision = DecisionFactory(ada="TAIL-OCR")
    captured = {}

    class FakeService:
        def get_candidates(self, **kwargs):
            return [decision]

        def recover_decision(self, decision, **kwargs):
            captured["recover_decision"] = kwargs
            return {"status": "no_usable_text"}

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService",
        FakeService,
    )

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        side_effect=_enable_recovery,
    ):
        tasks_post_import.recover_self_counterparts(reference_date_str="2026-11-08")

    assert captured["recover_decision"] == {"allow_ocr": True}


def test_ada_restricts_candidates_to_one_decision(monkeypatch):
    from core.tasks import tasks_post_import

    monkeypatch.setattr("django.db.close_old_connections", lambda: None)

    decision = DecisionFactory(ada="TAIL-ADA")
    captured = {}

    class FakeService:
        def get_candidates(self, **kwargs):
            captured["get_candidates"] = kwargs
            return [decision]

        def recover_decision(self, decision, **kwargs):
            return {"status": "needs_review"}

    monkeypatch.setattr(
        "core.services.counterpart_recovery_service.CounterpartRecoveryService",
        FakeService,
    )

    with patch(
        "core.tasks.tasks_post_import.feature_flags.is_enabled",
        side_effect=_enable_recovery,
    ):
        tasks_post_import.recover_self_counterparts(
            reference_date_str="2026-11-08",
            imported_since_str="2026-11-08T00:00:00",
            imported_until_str="2026-11-09T00:00:00",
            ada=decision.ada,
        )

    assert captured["get_candidates"] == {"ada": decision.ada, "limit": 1}


# ---------------------------------------------------------------------------
# Late-OCR re-trigger
# ---------------------------------------------------------------------------


def _self_counterpart_decision(ada="LATE-OCR"):
    from conftest import (
        AFMEntityFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
        OrganizationFactory,
    )

    organization = OrganizationFactory(vat_number="090064864")
    decision = DecisionFactory(ada=ada, organization=organization)
    DecisionEntityRelationshipFactory(
        decision=decision,
        entity=AFMEntityFactory(afm="090064864"),
    )
    return decision


def _capture_recovery_delay(monkeypatch):
    from core.tasks import tasks_post_import

    captured = []

    class FakeTask:
        def delay(self, **kwargs):
            captured.append(kwargs)

    monkeypatch.setattr(tasks_post_import, "recover_self_counterparts", FakeTask())
    return captured


def test_trigger_recovery_enqueues_once_for_self_counterpart(
    monkeypatch, django_capture_on_commit_callbacks
):
    from core.tasks import tasks_decision_ai

    decision = _self_counterpart_decision()
    captured = _capture_recovery_delay(monkeypatch)

    with patch(
        "core.services.feature_flag_service.feature_flags.is_enabled",
        return_value=True,
    ), django_capture_on_commit_callbacks(execute=True):
        tasks_decision_ai._trigger_counterpart_recovery(decision)

    assert captured == [{"ada": decision.ada}]


def test_trigger_recovery_skips_non_self_counterpart(
    monkeypatch, django_capture_on_commit_callbacks
):
    from conftest import (
        AFMEntityFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
        OrganizationFactory,
    )
    from core.tasks import tasks_decision_ai

    organization = OrganizationFactory(vat_number="090064864")
    decision = DecisionFactory(ada="LATE-NONSELF", organization=organization)
    DecisionEntityRelationshipFactory(
        decision=decision,
        entity=AFMEntityFactory(afm="998701519"),
    )
    captured = _capture_recovery_delay(monkeypatch)

    with patch(
        "core.services.feature_flag_service.feature_flags.is_enabled",
        return_value=True,
    ), django_capture_on_commit_callbacks(execute=True):
        tasks_decision_ai._trigger_counterpart_recovery(decision)

    assert captured == []


def test_trigger_recovery_skips_when_flag_off(
    monkeypatch, django_capture_on_commit_callbacks
):
    from core.tasks import tasks_decision_ai

    decision = _self_counterpart_decision(ada="LATE-FLAG-OFF")
    captured = _capture_recovery_delay(monkeypatch)

    with patch(
        "core.services.feature_flag_service.feature_flags.is_enabled",
        return_value=False,
    ), django_capture_on_commit_callbacks(execute=True):
        tasks_decision_ai._trigger_counterpart_recovery(decision)

    assert captured == []


def test_extract_decision_text_triggers_only_when_requested(
    monkeypatch, django_capture_on_commit_callbacks
):
    from conftest import DocumentExtractionFactory
    from core.tasks import tasks_decision_ai

    decision = _self_counterpart_decision(ada="LATE-EXTRACT")
    DocumentExtractionFactory(
        decision=decision,
        extraction_status="COMPLETED",
        raw_text="x" * 200,
        character_count=200,
        page_count=1,
    )

    captured = _capture_recovery_delay(monkeypatch)
    with patch(
        "core.services.feature_flag_service.feature_flags.is_enabled",
        return_value=True,
    ), django_capture_on_commit_callbacks(execute=True):
        # The recovery service's own OCR passes the default False.
        default_result = tasks_decision_ai.extract_decision_text(decision.id)

    assert default_result["status"] == "already_extracted"
    assert captured == []

    with patch(
        "core.services.feature_flag_service.feature_flags.is_enabled",
        return_value=True,
    ), django_capture_on_commit_callbacks(execute=True):
        triggered_result = tasks_decision_ai.extract_decision_text(
            decision.id, trigger_recovery=True
        )

    assert triggered_result["status"] == "already_extracted"
    assert captured == [{"ada": decision.ada}]


def test_reap_stale_document_extractions_resets_old_processing_rows():
    from datetime import timedelta

    from django.utils import timezone

    from core.models.document_analysis import DocumentExtraction
    from core.tasks.tasks_post_import import reap_stale_document_extractions

    stale = DocumentExtractionFactory(extraction_status="PROCESSING")
    fresh = DocumentExtractionFactory(extraction_status="PROCESSING")
    DocumentExtraction.objects.filter(pk=stale.pk).update(
        updated_at=timezone.now() - timedelta(minutes=31)
    )

    result = reap_stale_document_extractions()

    assert result["reset"] == 1
    stale.refresh_from_db()
    fresh.refresh_from_db()
    assert stale.extraction_status == "PENDING"
    assert stale.retry_count == 1
    assert fresh.extraction_status == "PROCESSING"


# ---------------------------------------------------------------------------
# Service result mapping
# ---------------------------------------------------------------------------


def test_map_service_result_no_candidate_afm():
    from core.models.counterpart_recovery_job import RecoveryJobResultStatus
    from core.tasks.tasks_counterpart_recovery import _map_service_result

    status, reason = _map_service_result(
        {"status": "no_candidate", "reason": "no_candidate_afm"}
    )
    assert status == RecoveryJobResultStatus.NO_CANDIDATE
    assert reason == "no_candidate_afm"

    status, reason = _map_service_result(
        {"status": "no_candidate", "reason": "only_self_afm"}
    )
    assert status == RecoveryJobResultStatus.NO_CANDIDATE
    assert reason == "only_self_afm"


def test_map_service_result_no_text_reasons():
    from core.models.counterpart_recovery_job import RecoveryJobResultStatus
    from core.tasks.tasks_counterpart_recovery import _map_service_result

    for reason in (
        "no_extraction",
        "extraction_pending",
        "extraction_failed",
        "extraction_not_readable",
        "text_too_short",
        "text_low_quality",
    ):
        status, mapped_reason = _map_service_result(
            {"status": "no_text", "reason": reason}
        )
        assert status == RecoveryJobResultStatus.NO_TEXT
        assert mapped_reason == reason


def test_map_service_result_needs_review_stays_needs_review():
    from core.models.counterpart_recovery_job import RecoveryJobResultStatus
    from core.tasks.tasks_counterpart_recovery import _map_service_result

    status, reason = _map_service_result(
        {"status": "needs_review", "reason": "apply_disabled"}
    )
    assert status == RecoveryJobResultStatus.NEEDS_REVIEW
    assert reason == "apply_disabled"

    status, reason = _map_service_result(
        {"status": "needs_review", "reason": "ambiguous"}
    )
    assert status == RecoveryJobResultStatus.NEEDS_REVIEW
    assert reason == "ambiguous"
