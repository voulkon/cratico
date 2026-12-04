"""Task 08: aggregate projections read the amount summary, not the amount table."""

from datetime import datetime, timezone

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models.decisions import Decision
from core.models.feature_flags import FeatureFlag
from core.services.decision_projections import (
    aggregate_decision_types,
    compute_date_range,
    compute_statistics,
)
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 9, 30, tzinfo=timezone.utc)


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
        list_value=["date_range"],
        category="system",
    )


def _seed(organization, decision_type):
    from conftest import DecisionAmountFieldFactory, DecisionFactory

    d1 = DecisionFactory(
        ada="SUMMARY-1",
        organization=organization,
        decision_type=decision_type,
        issue_date=datetime(2026, 1, 15, 12, tzinfo=timezone.utc),
    )
    d2 = DecisionFactory(
        ada="SUMMARY-2",
        organization=organization,
        decision_type=decision_type,
        issue_date=datetime(2026, 3, 15, 12, tzinfo=timezone.utc),
    )
    DecisionAmountFieldFactory(
        decision=d1, amount=100, parent_key_path="a.expenseAmount"
    )
    DecisionAmountFieldFactory(
        decision=d1, amount=50, parent_key_path="b.expenseAmount"
    )
    DecisionAmountFieldFactory(
        decision=d2, amount=25, parent_key_path="c.expenseAmount"
    )
    return d1, d2


def _sql(ctx):
    return "\n".join(query["sql"] for query in ctx.captured_queries)


class TestDateRangeSummaryRead:
    def test_org_date_scope_drives_from_summary(self, organization, decision_type):
        _seed(organization, decision_type)
        qs = Decision.objects.filter(
            organization__uid=organization.uid
        ).filter_by_date_range(START, END)

        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                result = compute_date_range(qs)
        finally:
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert "core_decisionamountsummary" in sql
        assert result["summary"]["total_decisions"] == 2
        assert result["summary"]["total_amount"] == 175.0

    def test_filtered_scope_joins_summary_by_pk(self, organization, decision_type):
        _seed(organization, decision_type)
        qs = Decision.objects.filter(
            organization__uid=organization.uid, status="PUBLISHED"
        )

        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                result = compute_date_range(qs)
        finally:
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert "core_decisionamountsummary" in sql
        assert result["summary"]["total_amount"] == 175.0

    def test_flag_on_matches_live_response(self, organization, decision_type):
        _seed(organization, decision_type)
        qs = Decision.objects.filter(
            organization__uid=organization.uid
        ).filter_by_date_range(START, END)

        live = compute_date_range(qs)
        feature_flag = _enable_summary_flag()
        try:
            assert compute_date_range(qs) == live
        finally:
            feature_flag.delete()
            _clear_flag_cache()


class TestDecisionTypesSummaryRead:
    def test_no_amount_table_and_no_unrendered_max(self, organization, decision_type):
        _seed(organization, decision_type)
        qs = Decision.objects.all()

        live = aggregate_decision_types(qs)
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                summary = aggregate_decision_types(qs)
        finally:
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert summary == live
        row = summary["decision_types"][0]
        assert row["count"] == 2
        assert row["total_amount"] == 175.0
        assert row["avg_amount"] == 87.5
        assert "max_amount" not in row


class TestStatisticsSummaryRead:
    def test_no_amount_table_and_same_totals(self, organization, decision_type):
        _seed(organization, decision_type)
        qs = Decision.objects.all()

        live = compute_statistics(qs)
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                summary = compute_statistics(qs)
        finally:
            _clear_flag_cache()

        sql = _sql(ctx)
        assert "core_decisionamountfield" not in sql
        assert summary == live
        assert summary["summary"]["decisions"]["total_amount"] == 175.0
        assert summary["summary"]["decisions"]["avg_amount"] == 87.5
