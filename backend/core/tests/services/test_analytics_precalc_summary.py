"""Task 12: precalc direct-assignment/explore queries read summaries."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models.decision_classification import DecisionClassification
from core.models.feature_flags import FeatureFlag
from core.services.analytics_precalc.da_top_entities import compute_da_top_entities
from core.services.analytics_precalc.da_top_orgs import compute_da_top_orgs
from core.services.analytics_precalc.da_top_pairs import compute_da_top_pairs
from core.services.analytics_precalc.explore_decisions import (
    compute_explore_decisions,
)
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY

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

    entity = AFMEntityFactory(afm="444444444", name="Vendor")
    decision = DecisionFactory(
        ada="PRECALC-1",
        organization=organization,
        decision_type=decision_type,
        issue_date=ISSUE_DATE,
    )
    DecisionClassification.objects.create(
        decision=decision, is_direct_assignment=True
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


def _no_amount_table(ctx):
    sql = "\n".join(query["sql"] for query in ctx.captured_queries)
    assert "core_decisionamountfield" not in sql
    assert "core_relationshipamountsummary" in sql


class TestDirectAssignmentPrecalcSummary:
    def test_top_entities(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_da_top_entities(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        _no_amount_table(ctx)
        row = data["results"][0]
        assert Decimal(row["total_amount"]) == Decimal("100")
        assert "avg_amount" not in row
        assert "max_amount" not in row
        assert "min_amount" not in row

    def test_top_orgs(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_da_top_orgs(START, END, "2026-01-01", "2026-09-30")
        finally:
            _clear_flag_cache()

        _no_amount_table(ctx)
        row = data["results"][0]
        assert Decimal(row["total_amount"]) == Decimal("100")
        assert "avg_amount" not in row

    def test_top_pairs(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_da_top_pairs(START, END, "2026-01-01", "2026-09-30")
        finally:
            _clear_flag_cache()

        _no_amount_table(ctx)
        row = data["results"][0]
        assert Decimal(row["total_amount"]) == Decimal("100")
        assert "avg_amount" not in row


class TestExploreDecisionsPrecalcSummary:
    def test_entity_total_amount_uses_summary(self, organization, decision_type):
        decision, _ = _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_explore_decisions(
                    START,
                    END,
                    "2026-01-01",
                    "2026-09-30",
                    page=1,
                    page_size=20,
                    sort_by="entity_amount_desc",
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql
        assert data["results"][0]["id"] == decision.id
