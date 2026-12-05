"""Task 10: counterpart aggregates read the relationship summary."""

from datetime import datetime, timezone

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models.feature_flags import FeatureFlag
from core.services.decision_projections import build_entity_relationships_by_decision
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY
from core.services.financial_calculation_service import financial_service

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 9, 30, 23, 59, tzinfo=timezone.utc)
ISSUE_DATE = datetime(2026, 2, 15, 12, tzinfo=timezone.utc)


def _clear_flag_cache():
    cache.delete(f"feature_flag:{AMOUNT_SUMMARY_FLAG_KEY}")
    cache.delete("feature_flags:all")


def _enable_summary_flag():
    _clear_flag_cache()
    return FeatureFlag.objects.create(
        key=AMOUNT_SUMMARY_FLAG_KEY,
        name="Use Amount Summary Tables",
        description="",
        value_type="list",
        list_value=["counterparts"],
        category="system",
    )


def _seed(organization, decision_type):
    from conftest import (
        AFMEntityFactory,
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    entity = AFMEntityFactory(afm="999999999", name="Vendor")
    decision = DecisionFactory(
        ada="COUNTERPART-1",
        organization=organization,
        decision_type=decision_type,
        issue_date=ISSUE_DATE,
    )
    first = DecisionEntityRelationshipFactory(
        decision=decision,
        entity=entity,
        role="grantee",
        parent_key_path="grantee[0]",
    )
    second = DecisionEntityRelationshipFactory(
        decision=decision,
        entity=entity,
        role="sponsorAFMName",
        parent_key_path="sponsor[0]",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=first,
        amount=100,
        parent_key_path="grantee[0].expenseAmount",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=second,
        amount=50,
        parent_key_path="sponsor[0].expenseAmount",
    )
    # Unlinked amount must not leak into counterpart totals.
    DecisionAmountFieldFactory(
        decision=decision,
        amount=999,
        parent_key_path="other.expenseAmount",
    )
    # KAE rows are budget values, not money, and must not be summed either.
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=first,
        amount=9999,
        parent_key_path="amountWithKae[0].amount",
    )
    return decision, entity


def _sql(ctx):
    return "\n".join(query["sql"] for query in ctx.captured_queries)


class TestTopCounterpartsSummaryRead:
    def test_no_amount_table_and_totals_match_live(self, organization, decision_type):
        _seed(organization, decision_type)

        live = financial_service.get_top_counterparts_for_organization(
            organization, START, END, limit=10
        )
        feature_flag = _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                summary = financial_service.get_top_counterparts_for_organization(
                    organization, START, END, limit=10
                )
        finally:
            feature_flag.delete()
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql

        live_rows = [(r.entity_afm, r.total_amount, r.decision_count) for r in live.results]
        summary_rows = [
            (r.entity_afm, r.total_amount, r.decision_count) for r in summary.results
        ]
        assert summary_rows == live_rows == [("999999999", 150, 1)]
        assert summary.total_count == 1


class TestTopOrganizationsSummaryRead:
    def test_no_amount_table_and_totals_match_live(self, organization, decision_type):
        _, entity = _seed(organization, decision_type)

        live = financial_service.get_top_organizations_for_entity(
            entity, START, END, limit=10
        )
        feature_flag = _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                summary = financial_service.get_top_organizations_for_entity(
                    entity, START, END, limit=10
                )
        finally:
            feature_flag.delete()
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql

        live_rows = [
            (r.organization_uid, r.total_amount, r.decision_count)
            for r in live.results
        ]
        summary_rows = [
            (r.organization_uid, r.total_amount, r.decision_count)
            for r in summary.results
        ]
        assert summary_rows == live_rows
        assert summary_rows[0][0] == organization.uid
        assert summary_rows[0][1] == 150
        assert summary_rows[0][2] == 1


class TestDecisionCardCounterpartsSummaryRead:
    def test_no_amount_table_and_totals_match_live(self, organization, decision_type):
        decision, _ = _seed(organization, decision_type)

        live = build_entity_relationships_by_decision([decision.id])
        feature_flag = _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                summary = build_entity_relationships_by_decision([decision.id])
        finally:
            feature_flag.delete()
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql

        live_totals = sorted(r["total_amount"] for r in live[decision.id])
        summary_totals = sorted(r["total_amount"] for r in summary[decision.id])
        assert summary_totals == live_totals == [50.0, 100.0]
