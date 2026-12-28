"""
Counterpart recovery regression tests.

The canonical case is decision ``6ΧΩΜ469ΗΣΥ-ΒΗ4``: Diavgeia recorded the
issuing organization's own VAT number (``090064864``) as the counterpart,
while the document names the real contractor ``899972873``.  Recovery must
repoint the SAME relationship row, preserve the awardAmount link, archive the
old state in ``CounterpartRecoveryAttempt``, hide the self-counterpart warning,
and never recreate the self row on re-import.
"""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from core.models.ai_interaction_log import AIInteractionLog
from core.models.counterpart_recovery import (
    CounterpartRecoveryAttempt,
    RecoveryStatus,
)
from core.models.document_analysis import (
    TextProcessRun,
    TextProcessStatus,
    TextSpan,
)
from core.models.entities import AFMEntity, DecisionEntityRelationship
from core.services.counterpart_recovery_service import CounterpartRecoveryService
from core.services.feature_flag_service import feature_flags
from core.services.financial_calculation_service import FinancialCalculationService
from core.services.non_monetary_value_guard import collect_self_counterparts
from conftest import (
    AFMEntityFactory,
    DecisionAmountFieldFactory,
    DecisionEntityRelationshipFactory,
    DecisionFactory,
    DocumentExtractionFactory,
    OrganizationFactory,
)

pytestmark = pytest.mark.django_db

FIXTURE = Path(__file__).parent.parent / "data" / "decisions" / "6ΧΩΜ469ΗΣΥ-ΒΗ4.json"

SELF_AFM = "090064864"
REAL_AFM = "899972873"

OCR_TEXT = (
    "ΕΛΛΗΝΙΚΗ ΔΗΜΟΚΡΑΤΙΑ — ΙΦΕΤ Μ.Α.Ε.\n"
    "Ο προμηθευτής της υπηρεσίας, με ΑΦΜ 899 972 873, "
    "θα παράσχει συμβουλευτικές υπηρεσίες ISO.\n"
    "Η συνολική αξία της ανάθεσης ανέρχεται σε 30.000,00 ευρώ.\n"
    "Στοιχεία αναδόχου: ΑΦΜ 899 972 873, ΔΟΥ Αθηνών.\n"
)


def _seed_decision(*, with_target_entity: bool = True):
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    org = OrganizationFactory(
        vat_number=SELF_AFM,
        label="ΙΝΣΤΙΤΟΥΤΟ ΦΑΡΜΑΚΕΥΤΙΚΗΣ ΕΡΕΥΝΑΣ ΚΑΙ ΤΕΧΝΟΛΟΓΙΑΣ Μ.Α.Ε.",
    )
    decision = DecisionFactory(
        ada=payload["ada"],
        organization=org,
        subject=payload["subject"],
        extra_field_values_json=payload["extraFieldValues"],
    )

    self_entity = AFMEntityFactory(
        afm=SELF_AFM,
        name="ΙΝΣΤΙΤΟΥΤΟ ΦΑΡΜΑΚΕΥΤΙΚΗΣ ΕΡΕΥΝΑΣ ΚΑΙ ΤΕΧΝΟΛΟΓΙΑΣ Μ.Α.Ε.",
    )
    relationship = DecisionEntityRelationshipFactory(
        decision=decision,
        entity=self_entity,
        role="person",
        parent_key_path="person[0]",
        source_field_name="person",
        raw_context={"afm": SELF_AFM, "afmType": "EL"},
        confidence_score=1.0,
    )
    amount = DecisionAmountFieldFactory(
        decision=decision,
        parent_key_path="",
        source_field_name="awardAmount",
        amount=Decimal("30000.00"),
        associated_relationship=relationship,
    )

    if with_target_entity:
        # Known entity + multiple appearances boosts the regex score enough to
        # auto-apply without the AI.
        AFMEntityFactory(
            afm=REAL_AFM,
            name="ΠΡΑΓΜΑΤΙΚΟΣ ΑΝΑΔΟΧΟΣ Α.Ε.",
            total_appearances=3,
        )

    extraction = DocumentExtractionFactory(
        decision=decision,
        raw_text=OCR_TEXT,
        extraction_provider="TESSERACT",
        is_scanned_document=True,
        character_count=len(OCR_TEXT),
        ocr_applied=True,
        ocr_confidence=0.91,
        ocr_metadata={"provider": "TESSERACT", "dpi": 300, "lang": "ell+eng"},
    )

    return decision, relationship, amount, extraction


class TestCounterpartRecovery:
    def test_recovers_in_place(self):
        decision, relationship, amount, extraction = _seed_decision()

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        relationship.refresh_from_db()
        amount.refresh_from_db()

        assert relationship.entity.afm == REAL_AFM
        assert relationship.is_inferred is True
        assert relationship.metadata_source == "OCR_AFM"
        assert relationship.source_extraction_id == extraction.id
        assert relationship.role == "person"
        assert relationship.parent_key_path == "person[0]"

        # The awardAmount row is untouched and still linked to the same row.
        assert amount.associated_relationship_id == relationship.id
        assert amount.amount == Decimal("30000.00")

        # No duplicate relationship row.
        assert DecisionEntityRelationship.objects.filter(decision=decision).count() == 1

        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.APPLIED
        assert attempt.original_afm == SELF_AFM
        assert attempt.original_entity_name
        assert attempt.chosen_afm == REAL_AFM
        assert attempt.new_relationship_id == relationship.id
        assert attempt.span_text

        # The warning is suppressed once recovery is applied.
        assert collect_self_counterparts(decision) == set()

        new_entity = AFMEntity.objects.get(afm=REAL_AFM)
        old_entity = AFMEntity.objects.get(afm=SELF_AFM)
        assert result["entity_ids"] == {
            "original": old_entity.id,
            "chosen": new_entity.id,
        }
        financial = FinancialCalculationService()
        assert financial.get_entity_total_received(new_entity) == Decimal("30000.00")
        assert financial.get_entity_total_received(old_entity) == Decimal("0.00")

    def test_rerun_is_idempotent(self):
        decision, relationship, _, _ = _seed_decision()
        service = CounterpartRecoveryService()

        first = service.recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )
        assert first["status"] == "recovered"

        second = service.recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )
        assert second["status"] == "already_recovered"
        assert DecisionEntityRelationship.objects.filter(decision=decision).count() == 1

    def test_reimport_does_not_recreate_self_relationship(self):
        decision, _, _, _ = _seed_decision()
        CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        from core.services.entity_amount_extraction_service import (
            EntityAmountExtractionService,
        )

        service = EntityAmountExtractionService()
        service._save_entities(
            decision,
            [
                {
                    "afm": SELF_AFM,
                    "name": "SELF",
                    "role": "person",
                    "parent_key_path": "person[0]",
                    "raw_context": {"afm": SELF_AFM, "afmType": "EL"},
                }
            ],
        )

        afms = set(
            DecisionEntityRelationship.objects.filter(decision=decision).values_list(
                "entity__afm", flat=True
            )
        )
        assert SELF_AFM not in afms
        assert REAL_AFM in afms

    def test_merges_into_existing_target_relationship(self):
        decision, self_rel, amount, _ = _seed_decision()
        target = AFMEntity.objects.get(afm=REAL_AFM)
        existing = DecisionEntityRelationship.objects.create(
            decision=decision,
            entity=target,
            role="person",
            parent_key_path="person[0]",
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        amount.refresh_from_db()
        assert amount.associated_relationship_id == existing.id
        assert not DecisionEntityRelationship.objects.filter(pk=self_rel.pk).exists()
        existing.refresh_from_db()
        assert existing.is_inferred is True

        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.original_afm == SELF_AFM
        assert attempt.original_role == "person"

    def test_single_candidate_near_afm_auto_applies_without_ai(self):
        """The final-boss shape: one non-org AFM, introduced by "επωνυμία/ΑΦΜ".

        No DB history, no AI key — the uniqueness signal must be enough to
        clear the auto-apply threshold.
        """
        decision, relationship, _, extraction = _seed_decision(with_target_entity=False)
        extraction.raw_text = (
            "Η υπηρεσία ανατέθηκε στην εταιρεία με την επωνυμία "
            "«EKVASIS Μ.Ι.Κ.Ε.», με ΑΦΜ: 899972873 και έδρα την Αττική. "
            "Η αξία της ανάθεσης είναι 30.000,00 ευρώ."
        )
        extraction.save(update_fields=["raw_text"])

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        relationship.refresh_from_db()
        assert relationship.entity.afm == REAL_AFM
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert "only_candidate" in (attempt.candidate_afms[0]["signals"] or [])

    def test_same_inputs_are_skipped(self):
        decision, _, _, _ = _seed_decision(with_target_entity=False)
        extraction = decision.text_extraction
        extraction.raw_text = (
            "ΑΦΜ 899972873 και ΑΦΜ 167375970 εμφανίζονται στο έγγραφο. "
            "Η αξία της ανάθεσης είναι 30.000,00 ευρώ."
        )
        extraction.save(update_fields=["raw_text"])

        service = CounterpartRecoveryService()
        first = service.recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )
        assert first["status"] == "needs_review"
        attempts_after_first = CounterpartRecoveryAttempt.objects.filter(
            decision=decision
        ).count()

        # Same text/provider/flags: nothing new to learn, no new attempt.
        second = service.recover_decision(
            decision, force=False, apply=True, allow_ai=False
        )
        assert second["status"] == "skipped"
        assert second["reason"] == "same_inputs"
        assert (
            CounterpartRecoveryAttempt.objects.filter(decision=decision).count()
            == attempts_after_first
        )

        # --force explicitly opts into a retry.
        third = service.recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )
        assert third["status"] == "needs_review"

    def test_changed_text_or_provider_retries(self):
        decision, relationship, _, extraction = _seed_decision(with_target_entity=False)
        extraction.raw_text = (
            "ΑΦΜ 899972873 και ΑΦΜ 167375970 εμφανίζονται στο έγγραφο. "
            "Η αξία της ανάθεσης είναι 30.000,00 ευρώ."
        )
        extraction.save(update_fields=["raw_text"])

        service = CounterpartRecoveryService()
        first = service.recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )
        assert first["status"] == "needs_review"

        # A new OCR provider run (same text, different provider metadata) is a
        # different input and must be eligible again.
        extraction.ocr_metadata = {
            "provider": "TESSERACT_V2",
            "dpi": 300,
            "lang": "ell+eng",
        }
        extraction.save(update_fields=["ocr_metadata"])
        second = service.recover_decision(
            decision, force=False, apply=True, allow_ai=False
        )
        assert second["status"] != "skipped"

        # Changed text is also a new signature.
        extraction.raw_text = (
            "Ο ανάδοχος με ΑΦΜ 899972873 είναι ο μοναδικός αντισυμβαλλόμενος. "
            "Η αξία της ανάθεσης είναι 30.000,00 ευρώ."
        )
        extraction.save(update_fields=["raw_text"])
        AFMEntityFactory(afm=REAL_AFM, name="ΠΡΑΓΜΑΤΙΚΟΣ ΑΝΑΔΟΧΟΣ", total_appearances=3)
        third = service.recover_decision(
            decision, force=False, apply=True, allow_ai=False
        )
        assert third["status"] == "recovered"
        relationship.refresh_from_db()
        assert relationship.entity.afm == REAL_AFM

    def test_ai_fallback_validates_and_logs_system_cost(self, monkeypatch):
        from django.conf import settings

        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
        decision, relationship, _, _ = _seed_decision(with_target_entity=False)
        # Two equally-scored candidates make the regex decision ambiguous.
        extraction = decision.text_extraction
        extraction.raw_text = (
            "ΑΦΜ 899972873 και ΑΦΜ 167375970 εμφανίζονται στο έγγραφο. "
            "Η αξία της ανάθεσης είναι 30.000,00 ευρώ."
        )
        extraction.save(update_fields=["raw_text"])

        class _FakeProvider:
            def invoke(self, **kwargs):
                return {
                    "success": True,
                    "text": json.dumps(
                        {
                            "counterpart_afm": REAL_AFM,
                            "role": "person",
                            "confidence": 0.93,
                            "evidence": "ΑΦΜ 899972873",
                        }
                    ),
                    "input_tokens": 120,
                    "output_tokens": 40,
                    "actual_cost_usd": Decimal("0.000123"),
                }

        monkeypatch.setattr(
            "core.services.ai_counterpart_resolver.get_provider",
            lambda *a, **k: _FakeProvider(),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=True
        )

        assert result["status"] == "recovered"
        assert result["method"] == "AI_TEXT"
        relationship.refresh_from_db()
        assert relationship.entity.afm == REAL_AFM
        assert relationship.metadata_source == "AI_TEXT"

        log = AIInteractionLog.objects.get(trigger="counterpart_recovery")
        assert log.billed_to == "SYSTEM"
        assert log.input_tokens == 120
        assert log.output_tokens == 40

        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.original_afm == SELF_AFM
        assert attempt.confidence <= 0.90

    def test_invalid_ai_answer_changes_nothing(self, monkeypatch):
        from django.conf import settings

        monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "test-key")
        decision, relationship, _, _ = _seed_decision(with_target_entity=False)
        extraction = decision.text_extraction
        extraction.raw_text = (
            "ΑΦΜ 899972873 και ΑΦΜ 167375970 εμφανίζονται στο έγγραφο. "
            "Η αξία της ανάθεσης είναι 30.000,00 ευρώ."
        )
        extraction.save(update_fields=["raw_text"])

        class _FakeProvider:
            def invoke(self, **kwargs):
                return {
                    "success": True,
                    "text": json.dumps(
                        {
                            "counterpart_afm": "123456789",  # not in the text
                            "confidence": 0.99,
                            "evidence": "invented",
                        }
                    ),
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "actual_cost_usd": Decimal("0.00001"),
                }

        monkeypatch.setattr(
            "core.services.ai_counterpart_resolver.get_provider",
            lambda *a, **k: _FakeProvider(),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=True
        )

        assert result["status"] == "needs_review"
        relationship.refresh_from_db()
        assert relationship.entity.afm == SELF_AFM
        assert relationship.is_inferred is False
        assert (
            CounterpartRecoveryAttempt.objects.get(decision=decision).status
            == RecoveryStatus.NEEDS_REVIEW
        )


# ----------------------------------------------------------------------
# Candidate-selection scan
# ----------------------------------------------------------------------


def _seed_relationship(decision, afm, *, role="person", parent="person[0]"):
    entity = AFMEntityFactory(afm=afm)
    return DecisionEntityRelationshipFactory(
        decision=decision,
        entity=entity,
        role=role,
        parent_key_path=parent,
    )


def _seed_org_decision(org_vat=SELF_AFM, org_uid=None, amount=Decimal("500.00")):
    kwargs = {"vat_number": org_vat}
    if org_uid is not None:
        kwargs["uid"] = org_uid
    org = OrganizationFactory(**kwargs)
    return DecisionFactory(organization=org, amount=amount)


def _seed_self_decision(org_vat=SELF_AFM, org_uid=None):
    decision = _seed_org_decision(org_vat=org_vat, org_uid=org_uid)
    _seed_relationship(decision, org_vat)
    return decision


def _seed_decoy_decision(org_vat=SELF_AFM, counterpart="123456789"):
    decision = _seed_org_decision(org_vat=org_vat)
    _seed_relationship(decision, counterpart)
    return decision


class TestCandidateSelection:
    def test_decoy_before_self_does_not_consume_limit(self):
        _seed_decoy_decision()
        self_decision = _seed_self_decision()

        result = CounterpartRecoveryService().get_candidates(limit=1)

        assert [d.id for d in result] == [self_decision.id]

    def test_max_scan_rows_cap_logs_and_stops(self, monkeypatch):
        _seed_decoy_decision()
        _seed_self_decision()
        warnings: list[str] = []
        monkeypatch.setattr(
            "core.services.counterpart_recovery_service.logger.warning",
            lambda message, *args, **kwargs: warnings.append(str(message)),
        )

        result = CounterpartRecoveryService().get_candidates(max_scan_rows=1)

        assert result == []
        assert warnings
        assert "max_scan_rows=1" in warnings[0]

    def test_limit_zero_is_bounded_by_scan_cap(self, monkeypatch):
        _seed_decoy_decision()
        _seed_self_decision()
        monkeypatch.setattr(
            "core.services.counterpart_recovery_service.logger.warning",
            lambda *args, **kwargs: None,
        )

        assert (
            CounterpartRecoveryService().get_candidates(limit=0, max_scan_rows=1) == []
        )

    def test_since_decision_id_resumes_strictly_after_cursor(self):
        first = _seed_self_decision()
        second = _seed_self_decision()

        result = CounterpartRecoveryService().get_candidates(since_decision_id=first.id)

        assert [d.id for d in result] == [second.id]

    def test_org_uid_filters_in_sql(self):
        wanted = _seed_self_decision(org_uid="ORG-WANTED")
        _seed_self_decision(org_uid="ORG-OTHER")

        result = CounterpartRecoveryService().get_candidates(org_uid="ORG-WANTED")

        assert [d.id for d in result] == [wanted.id]

    def test_min_amount_filters_tiny_decisions(self, monkeypatch):
        tiny = _seed_org_decision(amount=Decimal("40.00"))
        _seed_relationship(tiny, SELF_AFM)
        normal = _seed_self_decision()

        service = CounterpartRecoveryService()
        assert [d.id for d in service.get_candidates()] == [normal.id]

        monkeypatch.setenv("COUNTERPART_RECOVERY_MIN_AMOUNT", "0")
        assert {d.id for d in service.get_candidates()} == {tiny.id, normal.id}

        monkeypatch.setenv("COUNTERPART_RECOVERY_MIN_AMOUNT", "1000")
        assert service.get_candidates() == []

        assert service.get_candidates(min_amount=Decimal("0"))

    def test_ada_path_applies_min_amount(self):
        tiny = _seed_org_decision(amount=Decimal("40.00"))
        _seed_relationship(tiny, SELF_AFM)
        service = CounterpartRecoveryService()

        assert service.get_candidates(ada=tiny.ada) == []
        assert service.get_candidates(ada=tiny.ada, min_amount=Decimal("0")) == [tiny]

    def test_ada_path_requires_self_counterpart(self):
        self_decision = _seed_self_decision()
        decoy = _seed_decoy_decision()
        service = CounterpartRecoveryService()

        assert service.get_candidates(ada=self_decision.ada)[0].id == self_decision.id
        assert service.get_candidates(ada=decoy.ada) == []

    def test_ada_path_is_case_tolerant_and_avoids_iexact(self):
        self_decision = _seed_self_decision()
        service = CounterpartRecoveryService()

        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            result = service.get_candidates(ada=self_decision.ada.lower())

        assert [d.id for d in result] == [self_decision.id]
        assert all(
            "UPPER(" not in query["sql"].upper()
            for query in queries.captured_queries
            if '"core_decision"' in query["sql"]
        )


# ----------------------------------------------------------------------
# Entity provenance
# ----------------------------------------------------------------------


class TestEntityProvenance:
    def test_created_entity_records_recovery_provenance(self):
        decision, _relationship, _amount, _extraction = _seed_decision(
            with_target_entity=False
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        entity = AFMEntity.objects.get(afm=REAL_AFM)
        assert entity.discovery_source == "COUNTERPART_RECOVERY"
        assert entity.first_discovered_decision_id == decision.id
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.evidence["target_entity_created"] is True

    def test_existing_entity_provenance_is_not_overwritten(self):
        decision, _relationship, _amount, _extraction = _seed_decision(
            with_target_entity=True
        )
        entity = AFMEntity.objects.get(afm=REAL_AFM)
        entity.discovery_source = "DIAVGEIA"
        entity.save(update_fields=["discovery_source"])

        CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        entity.refresh_from_db()
        assert entity.discovery_source == "DIAVGEIA"
        assert entity.first_discovered_decision_id is None
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.evidence["target_entity_created"] is False


# ----------------------------------------------------------------------
# Enrichment through the Redis queue
# ----------------------------------------------------------------------


def _set_fetch_flag(monkeypatch, enabled):
    original = feature_flags.is_enabled

    def fake_is_enabled(key, default=None):
        if key == "HAVE_AFM_FETCH_JOB":
            return enabled
        return original(key, default=default)

    monkeypatch.setattr(feature_flags, "is_enabled", fake_is_enabled)


class TestEnrichmentQueue:
    def _recover_with_capture(self, decision, django_capture_on_commit_callbacks):
        with django_capture_on_commit_callbacks(execute=True):
            return CounterpartRecoveryService().recover_decision(
                decision, force=True, apply=True, allow_ai=False
            )

    def test_created_entity_is_enqueued_once(
        self, django_capture_on_commit_callbacks, monkeypatch
    ):
        decision, *_ = _seed_decision(with_target_entity=False)
        _set_fetch_flag(monkeypatch, True)
        fake_queue = MagicMock()
        with patch(
            "core.services.afm_fetch_queue_service.AFMFetchQueueService",
            return_value=fake_queue,
        ):
            result = self._recover_with_capture(
                decision, django_capture_on_commit_callbacks
            )

        assert result["status"] == "recovered"
        fake_queue.add_single_afm.assert_called_once_with(
            REAL_AFM, jump_queue=False, auto_trigger=True
        )

    def test_existing_unfetched_entity_is_enqueued(
        self, django_capture_on_commit_callbacks, monkeypatch
    ):
        decision, *_ = _seed_decision(with_target_entity=True)
        _set_fetch_flag(monkeypatch, True)
        fake_queue = MagicMock()
        with patch(
            "core.services.afm_fetch_queue_service.AFMFetchQueueService",
            return_value=fake_queue,
        ):
            result = self._recover_with_capture(
                decision, django_capture_on_commit_callbacks
            )

        assert result["status"] == "recovered"
        fake_queue.add_single_afm.assert_called_once_with(
            REAL_AFM, jump_queue=False, auto_trigger=True
        )

    def test_already_fetched_entity_is_not_enqueued(
        self, django_capture_on_commit_callbacks
    ):
        decision, *_ = _seed_decision(with_target_entity=True)
        entity = AFMEntity.objects.get(afm=REAL_AFM)
        entity.gemi_lookup_success = True
        entity.save(update_fields=["gemi_lookup_success"])
        fake_queue = MagicMock()
        with patch(
            "core.services.afm_fetch_queue_service.AFMFetchQueueService",
            return_value=fake_queue,
        ):
            self._recover_with_capture(decision, django_capture_on_commit_callbacks)

        fake_queue.add_single_afm.assert_not_called()

    def test_queue_exception_does_not_fail_recovery(
        self, django_capture_on_commit_callbacks
    ):
        decision, _relationship, _amount, _extraction = _seed_decision(
            with_target_entity=False
        )
        fake_queue = MagicMock()
        fake_queue.add_single_afm.side_effect = RuntimeError("redis down")
        with patch(
            "core.services.afm_fetch_queue_service.AFMFetchQueueService",
            return_value=fake_queue,
        ):
            result = self._recover_with_capture(
                decision, django_capture_on_commit_callbacks
            )

        assert result["status"] == "recovered"
        assert AFMEntity.objects.get(afm=REAL_AFM).entity_type == "unknown"

    def test_flag_off_still_adds_without_trigger(
        self, django_capture_on_commit_callbacks, monkeypatch
    ):
        decision, *_ = _seed_decision(with_target_entity=False)
        original = feature_flags.is_enabled

        def fake_is_enabled(key, default=None):
            if key == "HAVE_AFM_FETCH_JOB":
                return False
            return original(key, default=default)

        monkeypatch.setattr(feature_flags, "is_enabled", fake_is_enabled)
        fake_queue = MagicMock()
        with patch(
            "core.services.afm_fetch_queue_service.AFMFetchQueueService",
            return_value=fake_queue,
        ):
            result = self._recover_with_capture(
                decision, django_capture_on_commit_callbacks
            )

        assert result["status"] == "recovered"
        fake_queue.add_single_afm.assert_called_once_with(
            REAL_AFM, jump_queue=False, auto_trigger=False
        )


# ----------------------------------------------------------------------
# Dry-run and span reuse
# ----------------------------------------------------------------------


def _add_afm_run(extraction, afm=REAL_AFM):
    run = TextProcessRun.objects.create(
        extraction=extraction,
        process="afm",
        method="regex",
        provider="REGEX",
        model="afm-v1.0",
        version="1.0",
        status=TextProcessStatus.COMPLETED,
    )
    span = TextSpan.objects.create(
        run=run,
        label="afm",
        start=0,
        end=9,
        text_snippet="899972873",
        value={
            "afm": afm,
            "near_keyword": True,
            "role_keywords": ["ανάδοχος"],
        },
    )
    return run, span


class TestDryRunAndSpanReuse:
    def test_dry_run_writes_no_rows(self):
        decision, _relationship, amount, _extraction = _seed_decision()
        runs_before = TextProcessRun.objects.count()
        spans_before = TextSpan.objects.count()
        attempts_before = CounterpartRecoveryAttempt.objects.count()

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False, dry_run=True
        )

        assert result["dry_run"] is True
        assert result["status"] == "would_apply"
        assert TextProcessRun.objects.count() == runs_before
        assert TextSpan.objects.count() == spans_before
        assert CounterpartRecoveryAttempt.objects.count() == attempts_before
        amount.refresh_from_db()
        assert amount.verified_amount is None

    def test_dry_run_scanned_returns_no_text_without_ocr(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        extraction.raw_text = ""
        extraction.save(update_fields=["raw_text"])
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, allow_ocr=True, dry_run=True
        )

        assert result["status"] == "no_text"
        assert result["reason"] == "text_too_short"
        assert ocr_calls == []

    def test_existing_completed_afm_run_is_reused(self):
        decision, relationship, _amount, extraction = _seed_decision()
        run, span = _add_afm_run(extraction)
        runs_before = TextProcessRun.objects.count()
        spans_before = TextSpan.objects.count()

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        assert TextProcessRun.objects.count() == runs_before
        assert TextSpan.objects.count() == spans_before
        relationship.refresh_from_db()
        assert relationship.source_span_id == span.id
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.span_text == span.text_snippet

    def test_stale_afm_run_is_not_reused(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        run, span = _add_afm_run(extraction, afm="167375970")
        stale = extraction.extraction_date - timedelta(days=1)
        TextProcessRun.objects.filter(pk=run.pk).update(created_at=stale)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        assert not TextSpan.objects.filter(pk=span.pk).exists()

    def test_missing_run_created_in_apply_and_absent_in_dry_run(self):
        decision, _relationship, _amount, extraction = _seed_decision()

        dry = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False, dry_run=True
        )
        assert dry["status"] == "would_apply"
        assert TextProcessRun.objects.count() == 0

        CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )
        assert (
            TextProcessRun.objects.filter(extraction=extraction, process="afm").count()
            == 1
        )


# ----------------------------------------------------------------------
# OCR admission
# ----------------------------------------------------------------------


class TestOcrAdmission:
    def test_ocr_busy_returns_before_attempt(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        extraction.raw_text = ""
        extraction.preprocessing_metadata = {"ocr_skipped": "busy"}
        extraction.save(update_fields=["raw_text", "preprocessing_metadata"])
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: None,
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ocr=True
        )

        assert result["status"] == "ocr_busy"
        assert result["reason"] == "ocr_admission_busy"
        assert CounterpartRecoveryAttempt.objects.filter(decision=decision).count() == 0


# ----------------------------------------------------------------------
# Production shape: org 090064864, amount 215.500,00, role person
# ----------------------------------------------------------------------


class TestProductionShape:
    def test_production_shape(self):
        org = OrganizationFactory(vat_number="090064864")
        decision = DecisionFactory(organization=org)
        self_entity = AFMEntityFactory(afm="090064864")
        relationship = DecisionEntityRelationshipFactory(
            decision=decision,
            entity=self_entity,
            role="person",
            parent_key_path="person[0]",
            source_field_name="person",
            raw_context={"afm": "090064864", "afmType": "EL"},
        )
        amount = DecisionAmountFieldFactory(
            decision=decision,
            parent_key_path="",
            source_field_name="awardAmount",
            amount=Decimal("215500.00"),
            associated_relationship=relationship,
        )
        text = (
            "Ο ανάδοχος της ανάθεσης είναι η εταιρεία με ΑΦΜ 998701519. "
            "Στοιχεία αναδόχου: ΑΦΜ 998701519, ΔΟΥ Αθηνών. "
            "Η συνολική αξία ανέρχεται σε 215.500,00 ευρώ."
        )
        DocumentExtractionFactory(
            decision=decision,
            raw_text=text,
            extraction_provider="TESSERACT",
            is_scanned_document=True,
            character_count=len(text),
            ocr_applied=True,
            ocr_confidence=0.9,
            ocr_metadata={"provider": "TESSERACT", "dpi": 300, "lang": "ell+eng"},
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "recovered"
        assert result["chosen_afm"] == "998701519"
        relationship.refresh_from_db()
        amount.refresh_from_db()
        assert relationship.entity.afm == "998701519"
        assert relationship.role == "person"
        assert amount.amount == Decimal("215500.00")
        assert amount.associated_relationship_id == relationship.id
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.candidate_afms[0]["afm"] == "998701519"
        assert attempt.candidate_afms[0]["signals"]


# ----------------------------------------------------------------------
# Outcome split and OCR gating
# ----------------------------------------------------------------------

NO_AFM_TEXT = (
    "Η παρούσα απόφαση αφορά την ανάθεση προμήθειας σε εταιρεία. "
    "Η σύμβαση εγκρίθηκε από την αρμόδια επιτροπή και καταχωρήθηκε. "
    "Το συνολικό ποσό ανέρχεται σε 1.000,00 ευρώ με ΦΠΑ."
)


def _set_extraction(
    extraction,
    *,
    text=NO_AFM_TEXT,
    status="COMPLETED",
    ocr_applied=False,
    retry_count=0,
    preprocessing_metadata=None,
):
    extraction.raw_text = text
    extraction.extraction_status = status
    extraction.ocr_applied = ocr_applied
    extraction.retry_count = retry_count
    if preprocessing_metadata is not None:
        extraction.preprocessing_metadata = preprocessing_metadata
    extraction.save(
        update_fields=[
            "raw_text",
            "extraction_status",
            "ocr_applied",
            "retry_count",
            "preprocessing_metadata",
        ]
    )


class TestOutcomeSplitAndOcrGating:
    def test_readable_text_without_afm_is_no_candidate_not_no_text(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text=NO_AFM_TEXT, ocr_applied=False)
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "no_candidate"
        assert result["reason"] == "no_candidate_afm"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_CANDIDATE
        assert attempt.evidence["reason"] == "no_candidate_afm"
        assert "text_quality" in attempt.evidence
        assert ocr_calls == []

    def test_readable_text_with_only_self_afm_is_no_candidate(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        text = (
            "Η παρούσα απόφαση αφορά την ανάθεση προμήθειας σε εταιρεία. "
            f"Ο ανάδοχος με ΑΦΜ {SELF_AFM} θα παραδώσει το υλικό. "
            "Το συνολικό ποσό ανέρχεται σε 1.000,00 ευρώ με ΦΠΑ."
        )
        _set_extraction(extraction, text=text, ocr_applied=False)
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["status"] == "no_candidate"
        assert result["reason"] == "only_self_afm"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_CANDIDATE
        assert attempt.evidence["reason"] == "only_self_afm"
        assert ocr_calls == []

    def test_empty_text_reports_no_text_and_allows_ocr(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text="", ocr_applied=False)
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        dry = CounterpartRecoveryService().recover_decision(
            decision,
            force=True,
            allow_ocr=True,
            dry_run=True,
            allow_ai=False,
        )
        assert dry["status"] == "no_text"
        assert dry["reason"] == "text_too_short"
        assert ocr_calls == []

        no_ocr = CounterpartRecoveryService().recover_decision(
            decision,
            force=True,
            allow_ocr=False,
            allow_ai=False,
        )
        assert no_ocr["status"] == "no_text"
        assert no_ocr["reason"] == "text_too_short"
        assert ocr_calls == []

        allowed = CounterpartRecoveryService().recover_decision(
            decision,
            force=True,
            allow_ocr=True,
            allow_ai=False,
        )
        assert allowed["status"] == "no_text"
        assert allowed["reason"] == "text_too_short"
        assert ocr_calls == [1]

    def test_short_text_reports_text_too_short(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(
            extraction, text="Σύντομο κείμενο.", ocr_applied=True
        )
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )

        assert result["status"] == "no_text"
        assert result["reason"] == "text_too_short"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_TEXT
        assert attempt.evidence["reason"] == "text_too_short"
        assert ocr_calls == []

    def test_failed_extraction_reports_extraction_failed(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text="", status="FAILED", ocr_applied=False)
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )

        assert result["status"] == "no_text"
        assert result["reason"] == "extraction_failed"
        assert ocr_calls == [1]
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_TEXT
        assert attempt.evidence["reason"] == "extraction_failed"

    def test_needs_vision_reports_extraction_not_readable(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(
            extraction, text="", status="NEEDS_VISION", ocr_applied=False
        )
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )

        assert result["status"] == "no_text"
        assert result["reason"] == "extraction_not_readable"
        assert ocr_calls == [1]
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_TEXT
        assert attempt.evidence["reason"] == "extraction_not_readable"

    def test_completed_text_with_low_quality_reports_text_low_quality(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text="α" * 80, ocr_applied=True)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )

        assert result["status"] == "no_text"
        assert result["reason"] == "text_low_quality"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_TEXT
        assert attempt.evidence["reason"] == "text_low_quality"

    def test_no_candidate_does_not_force_ocr_on_second_run(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text=NO_AFM_TEXT, ocr_applied=False)
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )
        service = CounterpartRecoveryService()

        first = service.recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )
        second = service.recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )

        assert first["status"] == "no_candidate"
        assert second["status"] == "no_candidate"
        assert ocr_calls == []
        assert (
            CounterpartRecoveryAttempt.objects.filter(
                decision=decision, status=RecoveryStatus.NO_CANDIDATE
            ).count()
            == 2
        )

    def test_ocr_applied_text_is_not_ocr_retried(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(
            extraction, text="Σύντομο κείμενο.", ocr_applied=True
        )
        ocr_calls: list[int] = []
        monkeypatch.setattr(
            "core.tasks.tasks_decision_ai.extract_decision_text",
            lambda *args, **kwargs: ocr_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, allow_ocr=True, allow_ai=False
        )

        assert result["status"] == "no_text"
        assert result["reason"] == "text_too_short"
        assert ocr_calls == []

    def test_error_message_matches_reason(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text=NO_AFM_TEXT, ocr_applied=True)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ai=False
        )

        assert result["reason"] == "no_candidate_afm"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.error_message
        assert "unavailable" not in attempt.error_message.lower()
        assert "candidate afm" in attempt.error_message.lower()


# ----------------------------------------------------------------------
# Candidate noise and weak candidate split
# ----------------------------------------------------------------------

WEAK_ONLY_TEXT = (
    "Η παρούσα απόφαση αφορά την παροχή υπηρεσιών. "
    "Το συνολικό κόστος είναι 1.000,00 ευρώ και ο αριθμός 998701519 "
    "βρίσκεται στην πράξη. Το ποσό εγκρίθηκε από την επιτροπή."
)


class TestCandidateNoise:
    def test_near_amount_only_candidate_is_not_needs_review(self, monkeypatch):
        decision, _relationship, _amount, extraction = _seed_decision()
        _set_extraction(extraction, text=WEAK_ONLY_TEXT, ocr_applied=True)
        ai_calls: list[int] = []
        monkeypatch.setattr(
            CounterpartRecoveryService,
            "_resolve_with_ai",
            lambda *args, **kwargs: ai_calls.append(1),
        )

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ocr=False, allow_ai=True
        )

        assert result["status"] == "no_candidate"
        assert result["reason"] == "weak_candidates_only"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert attempt.status == RecoveryStatus.NO_CANDIDATE
        assert attempt.candidate_afms == []
        assert attempt.evidence["reason"] == "weak_candidates_only"
        weak = attempt.evidence["weak_candidates"]
        assert weak and weak[0]["afm"] == "998701519"
        assert weak[0]["signals"] == ["near_amount"]
        assert "weak candidate" in attempt.error_message.lower()
        assert ai_calls == []

    def test_near_keyword_candidate_still_reaches_review(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        text = (
            "Η παρούσα απόφαση αφορά την παροχή υπηρεσιών. "
            "Ο πρώτος φορέας με ΑΦΜ 998701519 θα παραδώσει το υλικό. "
            "Ο δεύτερος φορέας με ΑΦΜ 167375970 θα παραδώσει τα υλικά."
        )
        _set_extraction(extraction, text=text, ocr_applied=True)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ocr=False, allow_ai=False
        )

        assert result["status"] == "needs_review"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        afms = {candidate["afm"] for candidate in attempt.candidate_afms}
        assert afms == {"998701519", "167375970"}

    def test_role_keyword_candidate_still_reaches_review(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        text = (
            "Η παρούσα απόφαση αφορά την παροχή υπηρεσιών. "
            "Ο ανάδοχος 998701519 θα παραδώσει το υλικό και τα μηχανήματα. "
            "Το έργο εγκρίθηκε από την επιτροπή."
        )
        _set_extraction(extraction, text=text, ocr_applied=True)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ocr=False, allow_ai=False
        )

        assert result["status"] == "needs_review"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert [c["afm"] for c in attempt.candidate_afms] == ["998701519"]
        assert "role:ανάδοχος" in attempt.candidate_afms[0]["signals"]

    def test_known_entity_candidate_still_reaches_review(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        AFMEntityFactory(afm="998701519", name="ΕΤΑΙΡΕΙΑ ΔΟΚΙΜΗΣ")
        _set_extraction(extraction, text=WEAK_ONLY_TEXT, ocr_applied=True)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ocr=False, allow_ai=False
        )

        assert result["status"] == "needs_review"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        assert [c["afm"] for c in attempt.candidate_afms] == ["998701519"]
        assert "known_entity" in attempt.candidate_afms[0]["signals"]

    def test_attempt_candidate_afms_excludes_weak_candidates(self):
        decision, _relationship, _amount, extraction = _seed_decision()
        text = (
            "Η παρούσα απόφαση αφορά την παροχή υπηρεσιών και υλικών. "
            "Ο ανάδοχος με ΑΦΜ 998701519 θα παραδώσει το υλικό. "
            "Η επιτροπή εξέτασε τα έγγραφα και διαπίστωσε ότι όλα είναι "
            "πλήρη και ορθά. "
            "Το συνολικό κόστος είναι 1.000,00 ευρώ και ο αριθμός "
            "167375970 στην πράξη."
        )
        _set_extraction(extraction, text=text, ocr_applied=True)

        result = CounterpartRecoveryService().recover_decision(
            decision, force=True, apply=True, allow_ocr=False, allow_ai=False
        )

        assert result["status"] == "needs_review"
        attempt = CounterpartRecoveryAttempt.objects.get(decision=decision)
        afms = [candidate["afm"] for candidate in attempt.candidate_afms]
        assert afms == ["998701519"]
