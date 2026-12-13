"""Task 12: financial-service readers use summaries behind ``remaining``."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models.feature_flags import FeatureFlag
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY
from core.services.financial_calculation_service import financial_service

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 9, 30, 23, 59, tzinfo=timezone.utc)
ISSUE_DATE = datetime(2026, 2, 15, 12, tzinfo=timezone.utc)


def _clear_flag_cache():
    cache.delete(f"feature_flag:{AMOUNT_SUMMARY_FLAG_KEY}")
    cache.delete("feature_flags:all")


def _enable():
    _clear_flag_cache()
    return FeatureFlag.objects.create(
        key=AMOUNT_SUMMARY_FLAG_KEY,
        name="Use Amount Summary Tables",
        description="",
        value_type="list",
        list_value=["remaining"],
        category="system",
    )


def _seed(organization, decision_type):
    from conftest import (
        AFMEntityFactory,
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    entity = AFMEntityFactory(afm="321321321", name="Vendor")
    decision = DecisionFactory(
        ada="FIN-SUMMARY-1",
        organization=organization,
        decision_type=decision_type,
        issue_date=ISSUE_DATE,
    )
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
        associated_relationship=rel,
        amount=Decimal("9999"),
        parent_key_path="amountWithKae[0].amount",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        amount=Decimal("900"),
        parent_key_path="unlinked.expenseAmount",
    )
    return decision, entity


def _all_totals(organization, entity):
    summary = financial_service.get_entity_financial_summary(entity, START, END)
    return {
        "entity_total": financial_service.get_entity_total_received(entity, START, END),
        "summary_total": summary.total_received,
        "summary_org": summary.top_organizations[0].total_amount,
        "summary_role": summary.role_breakdown[0].total_amount,
        "timeline": financial_service.get_entity_timeline_data(entity, START, END)[0].total_amount,
        "org_total": financial_service.get_organization_total_expenditures(
            organization, START, END
        ),
        "org_breakdown": financial_service.get_organization_expenditure_breakdown(
            organization, START, END, "entity"
        )[0]["total_amount"],
        "pairs": financial_service.get_top_relationship_pairs(
            START, END, limit=10
        ).results[0].total_amount,
        "batch": financial_service.get_decisions_entity_amounts_batch(
            [_decision_id(entity)]
        )[_decision_id(entity)][0].total_amount,
    }


def _decision_id(entity):
    return entity.decision_relationships.values_list("decision_id", flat=True).first()


class TestFinancialServiceSummaryRead:
    def test_totals_match_live_and_avoid_amount_table(self, organization, decision_type):
        _, entity = _seed(organization, decision_type)

        live = _all_totals(organization, entity)
        flag = _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                summary = financial_service.get_entity_total_received(
                    entity, START, END
                )
        finally:
            flag.delete()
            _clear_flag_cache()

        assert summary == Decimal("100")
        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql

        # The other readers use the same stored total.
        assert live["entity_total"] == Decimal("100")
        assert live["summary_total"] == Decimal("100")
        assert live["summary_org"] == Decimal("100")
        assert live["summary_role"] == Decimal("100")
        assert live["timeline"] == 100.0
        assert live["org_total"] == Decimal("100")
        assert live["org_breakdown"] == Decimal("100")
        assert live["pairs"] == Decimal("100")

    def test_batch_entity_amounts_use_summary(self, organization, decision_type):
        decision, entity = _seed(organization, decision_type)
        flag = _enable()
        try:
            amounts = financial_service.get_decisions_entity_amounts_batch(
                [decision.id]
            )
        finally:
            flag.delete()
            _clear_flag_cache()

        assert amounts[decision.id][0].total_amount == Decimal("100")

    def test_global_summary_uses_decision_summary(self, organization, decision_type):
        _seed(organization, decision_type)
        flag = _enable()
        try:
            summary = financial_service.get_global_financial_summary()
        finally:
            flag.delete()
            _clear_flag_cache()

        # 100 linked + 900 unlinked; the KAE row is excluded.
        assert summary.total_amount == Decimal("1000")
