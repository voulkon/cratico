"""
Decision detail payload for a recovered counterpart.

Once an APPLIED attempt exists, the detail API must stop reporting the raw
self-counterpart warning, expose the recovery metadata, and carry provenance
(`is_inferred`, `metadata_source`, `confidence_score`, attempt id) on the
entity grouping.
"""

from decimal import Decimal

import pytest

from conftest import (
    AFMEntityFactory,
    DecisionAmountFieldFactory,
    DecisionEntityRelationshipFactory,
    DecisionFactory,
    OrganizationFactory,
)
from core.models.counterpart_recovery import CounterpartRecoveryAttempt
from core.models.entities import AFMEntity

pytestmark = pytest.mark.django_db

SELF_AFM = "090064864"
REAL_AFM = "899972873"
UNKNOWN_AFM = "999999999"


def _seed():
    org = OrganizationFactory(vat_number=SELF_AFM)
    decision = DecisionFactory(
        ada="6ΧΩΜ469ΗΣΥ-ΒΗ4",
        organization=org,
        extra_field_values_json={
            "person": [{"afm": SELF_AFM, "afmType": "EL"}],
            "awardAmount": {"amount": 30000.0, "currency": "EUR"},
        },
    )
    entity = AFMEntityFactory(afm=REAL_AFM, name="REAL CONTRACTOR")
    relationship = DecisionEntityRelationshipFactory(
        decision=decision,
        entity=entity,
        role="person",
        parent_key_path="person[0]",
        is_inferred=True,
        metadata_source="OCR_AFM",
        confidence_score=0.92,
    )
    DecisionAmountFieldFactory(
        decision=decision,
        parent_key_path="",
        source_field_name="awardAmount",
        amount=Decimal("30000.00"),
        associated_relationship=relationship,
    )
    attempt = CounterpartRecoveryAttempt.objects.create(
        decision=decision,
        method="REGEX_OCR",
        status="APPLIED",
        chosen_afm=REAL_AFM,
        confidence=0.92,
        original_afm=SELF_AFM,
        original_role="person",
        original_parent_key_path="person[0]",
        new_relationship=relationship,
        span_text="ΑΦΜ 899972873",
        evidence={"signals": ["near_afm_keyword"]},
    )
    return decision, relationship, attempt


def _seed_needs_review(candidate_afms):
    org = OrganizationFactory(vat_number=SELF_AFM)
    decision = DecisionFactory(
        ada="6ΧΩΜ469ΗΣΥ-ΒΗ5",
        organization=org,
        extra_field_values_json={"person": [{"afm": SELF_AFM, "afmType": "EL"}]},
    )
    known = AFMEntityFactory(afm=REAL_AFM, name="MENERGA HELLAS", entity_type="company")
    AFMEntity.objects.filter(pk=known.pk).update(total_appearances=3)
    attempt = CounterpartRecoveryAttempt.objects.create(
        decision=decision,
        method="REGEX_OCR",
        status="NEEDS_REVIEW",
        original_afm=SELF_AFM,
        candidate_afms=candidate_afms,
        evidence={"ambiguous": bool(candidate_afms)},
        span_text="ΑΦΜ 899972873",
    )
    return decision, attempt


def test_detail_suppresses_warning_and_exposes_recovery(api_client):
    decision, _, attempt = _seed()

    resp = api_client.get(f"/api/decisions/{decision.id}/")
    assert resp.status_code == 200
    data = resp.json()

    assert data["has_self_counterpart"] is False
    recovery = data["counterpart_recovery"]
    assert recovery["id"] == attempt.id
    assert recovery["status"] == "APPLIED"
    assert recovery["recovered_afm"] == REAL_AFM
    assert recovery["original_afm"] == SELF_AFM
    assert recovery["method"] == "REGEX_OCR"
    assert recovery["confidence"] == pytest.approx(0.92)
    assert recovery["evidence"] == "ΑΦΜ 899972873"
    # APPLIED responses keep the backward-compatible candidate shape.
    assert recovery["candidates"] == []
    assert recovery["ambiguous"] is False


def test_needs_review_lists_candidates_without_creating_entities(api_client):
    decision, _ = _seed_needs_review(
        [
            {
                "afm": REAL_AFM,
                "score": 0.8,
                "signals": ["near_afm_keyword"],
                "occurrences": 2,
                "span_start": 10,
                "span_end": 19,
                "span_text": "ΑΦΜ 899972873",
            },
            {
                "afm": UNKNOWN_AFM,
                "score": 0.6,
                "signals": [],
                "occurrences": 1,
                "span_start": 30,
                "span_end": 39,
                "span_text": "ΑΦΜ 999999999",
            },
        ]
    )
    entity_count_before = AFMEntity.objects.count()

    resp = api_client.get(f"/api/decisions/{decision.id}/")
    assert resp.status_code == 200
    recovery = resp.json()["counterpart_recovery"]

    assert recovery["status"] == "NEEDS_REVIEW"
    assert recovery["ambiguous"] is True
    candidates = {c["afm"]: c for c in recovery["candidates"]}
    assert set(candidates) == {REAL_AFM, UNKNOWN_AFM}

    known = candidates[REAL_AFM]
    assert known["exists_in_db"] is True
    assert known["name"] == "MENERGA HELLAS"
    assert known["entity_type"] == "company"
    assert known["total_appearances"] == 3
    assert known["score"] == pytest.approx(0.8)
    assert known["signals"] == ["near_afm_keyword"]
    # Span internals stay out of the API payload.
    assert "span_start" not in known
    assert "span_text" not in known

    unknown = candidates[UNKNOWN_AFM]
    assert unknown["exists_in_db"] is False
    assert unknown["name"] is None
    assert unknown["entity_type"] is None
    assert unknown["total_appearances"] is None

    # The detail view never creates entities for unknown candidates.
    assert AFMEntity.objects.count() == entity_count_before


def test_needs_review_without_candidates(api_client):
    decision, _ = _seed_needs_review([])

    resp = api_client.get(f"/api/decisions/{decision.id}/")
    assert resp.status_code == 200
    recovery = resp.json()["counterpart_recovery"]

    assert recovery["candidates"] == []
    assert recovery["ambiguous"] is False


def test_entities_include_recovery_provenance(api_client):
    decision, relationship, attempt = _seed()

    resp = api_client.get(f"/api/decisions/{decision.id}/entities/")
    assert resp.status_code == 200
    rows = resp.json()["relationships"]
    assert len(rows) == 1

    row = rows[0]
    assert row["entity"]["afm"] == REAL_AFM
    assert row["is_inferred"] is True
    assert row["metadata_source"] == "OCR_AFM"
    assert row["confidence_score"] == pytest.approx(0.92)
    assert row["recovery_attempt_id"] == attempt.id
    assert row["total_amount"] == 30000.0


def test_no_text_attempt_is_not_shown_as_needs_review(api_client):
    org = OrganizationFactory(vat_number=SELF_AFM)
    decision = DecisionFactory(
        ada="6ΧΩΜ469ΗΣΥ-ΒΗ6",
        organization=org,
        extra_field_values_json={"person": [{"afm": SELF_AFM, "afmType": "EL"}]},
    )
    CounterpartRecoveryAttempt.objects.create(
        decision=decision,
        method="REGEX_OCR",
        status="NO_TEXT",
        original_afm=SELF_AFM,
        evidence={"reason": "text_too_short"},
    )
    # A legacy NEEDS_REVIEW row carrying a no-text reason must also stay hidden.
    CounterpartRecoveryAttempt.objects.create(
        decision=decision,
        method="REGEX_OCR",
        status="NEEDS_REVIEW",
        original_afm=SELF_AFM,
        evidence={"reason": "no_usable_text"},
    )

    resp = api_client.get(f"/api/decisions/{decision.id}/")
    assert resp.status_code == 200
    assert resp.json()["counterpart_recovery"] is None


def test_needs_review_still_renders_candidates(api_client):
    decision, _attempt = _seed_needs_review(
        [
            {
                "afm": REAL_AFM,
                "score": 0.8,
                "signals": ["near_afm_keyword"],
            }
        ]
    )

    resp = api_client.get(f"/api/decisions/{decision.id}/")
    assert resp.status_code == 200
    recovery = resp.json()["counterpart_recovery"]
    assert recovery["status"] == "NEEDS_REVIEW"
    assert [c["afm"] for c in recovery["candidates"]] == [REAL_AFM]
