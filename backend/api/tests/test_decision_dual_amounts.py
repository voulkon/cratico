"""Task 18: list payload carries every counterpart and both amount grains."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from django.core.cache import cache

from core.models.decisions import Decision
from core.models.feature_flags import FeatureFlag
from core.services.decision_facets import apply_decision_facets
from core.services.decision_projections import paginate_decisions
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

ISSUE_DATE = datetime(2026, 2, 15, 12, tzinfo=timezone.utc)


def _clear_flag_cache():
    cache.delete(f"feature_flag:{AMOUNT_SUMMARY_FLAG_KEY}")
    cache.delete("feature_flags:all")


def _enable_summary_flags():
    _clear_flag_cache()
    return FeatureFlag.objects.create(
        key=AMOUNT_SUMMARY_FLAG_KEY,
        name="Use Amount Summary Tables",
        description="",
        value_type="list",
        list_value=["decision_list", "counterparts"],
        category="system",
    )


def _seed_many(decision):
    from conftest import (
        AFMEntityFactory,
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
    )

    entities = [
        AFMEntityFactory(afm=f"{100 + index:09d}", name=f"Entity {index}")
        for index in range(10)
    ]
    # Entity 0 appears in two roles (two groups, one counterpart).
    for role in ("grantee", "sponsorAFMName"):
        rel = DecisionEntityRelationshipFactory(
            decision=decision,
            entity=entities[0],
            role=role,
            parent_key_path=f"{role}[0]",
        )
        DecisionAmountFieldFactory(
            decision=decision,
            associated_relationship=rel,
            amount=Decimal("10"),
            parent_key_path=f"{role}[0].expenseAmount",
        )
    # Entity 1 appears twice on two paths in the same role (one group, x2).
    for path in ("sponsor[1]", "sponsor[2]"):
        rel = DecisionEntityRelationshipFactory(
            decision=decision,
            entity=entities[1],
            role="sponsorAFMName",
            parent_key_path=path,
        )
        DecisionAmountFieldFactory(
            decision=decision,
            associated_relationship=rel,
            amount=Decimal("5"),
            parent_key_path=f"{path}.expenseAmount",
        )
    # Entities 2..9, one row each.
    for index, entity in enumerate(entities[2:], start=2):
        rel = DecisionEntityRelationshipFactory(
            decision=decision,
            entity=entity,
            role="grantee",
            parent_key_path=f"grantee[{index}]",
        )
        DecisionAmountFieldFactory(
            decision=decision,
            associated_relationship=rel,
            amount=Decimal("1"),
            parent_key_path=f"grantee[{index}].expenseAmount",
        )
    # Organization row is returned, never counted as a counterpart.
    org_entity = AFMEntityFactory(afm="999999999", name="Organization")
    DecisionEntityRelationshipFactory(
        decision=decision,
        entity=org_entity,
        role="org",
        parent_key_path="org",
    )
    return entities


def _payload(counterpart_afm=None):
    base = Decision.objects.all()
    page_qs = apply_decision_facets(base)
    return paginate_decisions(
        page_qs,
        page_size=10,
        count_qs=apply_decision_facets(base, count_only=True),
        counterpart_afm=counterpart_afm,
    )


class TestDecisionDualAmounts:
    def test_payload_includes_all_counterparts_and_org_row(self):
        from conftest import DecisionFactory

        decision = DecisionFactory(ada="DUAL-1", issue_date=ISSUE_DATE)
        entities = _seed_many(decision)
        _enable_summary_flags()
        try:
            row = _payload(counterpart_afm=entities[0].afm)["results"][0]
        finally:
            _clear_flag_cache()

        assert {entry["entity"]["afm"] for entry in row["entities"]} >= {
            "999999999",
            entities[0].afm,
        }
        assert any(entry["role"] == "org" for entry in row["entities"])
        assert row["entity_count"] == 10
        assert len(row["entities"]) == 12  # 10 entities -> 11 non-org groups + org

    def test_entities_grouped_by_role_and_path(self):
        from conftest import DecisionFactory

        decision = DecisionFactory(ada="DUAL-2", issue_date=ISSUE_DATE)
        entities = _seed_many(decision)
        _enable_summary_flags()
        try:
            row = _payload(counterpart_afm=entities[0].afm)["results"][0]
        finally:
            _clear_flag_cache()

        first_entity = [
            entry for entry in row["entities"] if entry["entity"]["afm"] == entities[0].afm
        ]
        second_entity = [
            entry for entry in row["entities"] if entry["entity"]["afm"] == entities[1].afm
        ]
        assert len(first_entity) == 2  # two roles
        assert len(second_entity) == 1  # two paths, one group
        assert second_entity[0]["occurrences"] == 2
        assert len(second_entity[0]["parent_key_paths"]) == 2
        assert row["counterpart_amount"] == 20.0  # both roles for entity 0

    def test_dual_amounts_keep_unlinked_out_of_counterpart(self):
        from conftest import (
            DecisionAmountFieldFactory,
            DecisionEntityRelationshipFactory,
            DecisionFactory,
        )

        decision = DecisionFactory(ada="DUAL-3", issue_date=ISSUE_DATE)
        from conftest import AFMEntityFactory

        entity = AFMEntityFactory(afm="123456789", name="Counterpart")
        rel = DecisionEntityRelationshipFactory(
            decision=decision, entity=entity, role="grantee"
        )
        DecisionAmountFieldFactory(
            decision=decision,
            associated_relationship=rel,
            amount=Decimal("100"),
            parent_key_path="grantee[0].expenseAmount",
        )
        DecisionAmountFieldFactory(
            decision=decision,
            amount=Decimal("900"),
            parent_key_path="unlinked.expenseAmount",
        )
        _enable_summary_flags()
        try:
            row = _payload(counterpart_afm=entity.afm)["results"][0]
        finally:
            _clear_flag_cache()

        assert row["decision_total_amount"] == 1000.0
        assert row["counterpart_amount"] == 100.0

    def test_invalid_recorded_amount_keeps_counterpart_amount(self):
        from conftest import (
            DecisionAmountFieldFactory,
            DecisionEntityRelationshipFactory,
            DecisionFactory,
        )
        from conftest import AFMEntityFactory

        decision = DecisionFactory(ada="DUAL-4", issue_date=ISSUE_DATE)
        entity = AFMEntityFactory(afm="223456789", name="Counterpart")
        rel = DecisionEntityRelationshipFactory(
            decision=decision, entity=entity, role="grantee"
        )
        DecisionAmountFieldFactory(
            decision=decision,
            associated_relationship=rel,
            amount=Decimal("100"),
            parent_key_path="grantee[0].expenseAmount",
        )
        DecisionAmountFieldFactory(
            decision=decision,
            amount=Decimal("999"),
            parent_key_path="grantee[1].expenseAmount",
            invalid_amount_reason="not money",
        )
        _enable_summary_flags()
        try:
            row = _payload(counterpart_afm=entity.afm)["results"][0]
        finally:
            _clear_flag_cache()

        assert row["decision_total_amount"] is None
        assert row["has_invalid_amount"] is True
        assert row["counterpart_amount"] == 100.0
