"""Task 09: the decision list reads amount from the 1:1 summary."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.db import connection
from django.db.models import Value
from django.test.utils import CaptureQueriesContext

from core.models.decisions import Decision
from core.models.feature_flags import FeatureFlag
from core.services.decision_facets import apply_decision_facets
from core.services.decision_projections import (
    build_calculated_amounts_by_decision,
    paginate_decisions,
)
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 9, 30, tzinfo=timezone.utc)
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
        list_value=["decision_list"],
        category="system",
    )


def _seed(amounts):
    from conftest import DecisionAmountFieldFactory, DecisionFactory

    decisions = []
    for index, amount in enumerate(amounts):
        decision = DecisionFactory(
            ada=f"LIST-SUMMARY-{index}",
            issue_date=ISSUE_DATE,
        )
        if amount is not None:
            DecisionAmountFieldFactory(
                decision=decision,
                amount=amount,
                parent_key_path=f"sponsor[{index}].expenseAmount",
            )
        decisions.append(decision)
    return decisions


def _facets(**overrides):
    params = {"start_dt": START, "end_dt": END, "sort_by": "amount_desc"}
    params.update(overrides)
    return apply_decision_facets(Decision.objects.all(), **params)


def _ids(payload):
    return [item["id"] for item in payload["results"]]


def _page_sql(ctx):
    sql = [
        q["sql"]
        for q in ctx.captured_queries
        if 'FROM "core_decision"' in q["sql"] and "LIMIT" in q["sql"]
    ]
    assert len(sql) == 1, sql
    return sql[0]


def _count_sql(ctx):
    sql = [
        q["sql"]
        for q in ctx.captured_queries
        if q["sql"].lstrip().upper().startswith("SELECT COUNT(")
    ]
    assert len(sql) == 1, sql
    return sql[0]


class TestDecisionListSummaryRead:
    def test_page_uses_one_to_one_summary_not_amount_sum(self):
        _seed([100, 200])
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                payload = paginate_decisions(
                    _facets(),
                    page_size=10,
                    count_qs=_facets(count_only=True),
                )
        finally:
            _clear_flag_cache()

        sql = _page_sql(ctx)
        assert "core_decisionamountsummary" in sql
        assert "core_decisionamountfield" not in sql
        assert "SUM(" not in sql
        assert payload["pagination"]["total_count"] == 2
        assert sorted(item["amount"] for item in payload["results"]) == [100.0, 200.0]

    def test_count_has_no_amount_or_summary_join(self):
        _seed([100, 200])
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                count = _facets(count_only=True).count()
        finally:
            _clear_flag_cache()

        sql = _count_sql(ctx)
        assert count == 2
        assert "core_decisionamountfield" not in sql
        assert "core_decisionamountsummary" not in sql
        assert "GROUP BY" not in sql

    def test_amount_filter_count_uses_summary_not_amount_table(self):
        _seed([100, 200, 300])
        _enable_summary_flag()
        try:
            count_qs = _facets(min_amount=150, count_only=True)
            with CaptureQueriesContext(connection) as ctx:
                count = count_qs.count()
        finally:
            _clear_flag_cache()

        sql = _count_sql(ctx)
        assert count == 2
        assert "core_decisionamountsummary" in sql
        assert "core_decisionamountfield" not in sql

    def test_amount_sort_matches_live_order(self):
        _seed([100, 300, 200])

        live = paginate_decisions(_facets(), page_size=10)
        _enable_summary_flag()
        try:
            summary = paginate_decisions(_facets(), page_size=10)
        finally:
            _clear_flag_cache()

        assert _ids(summary) == _ids(live)
        assert [item["amount"] for item in summary["results"]] == [300.0, 200.0, 100.0]

    def test_amount_range_filter_matches_live_membership(self):
        decisions = _seed([100, 200, 300])

        live = paginate_decisions(_facets(min_amount=150, max_amount=250), page_size=10)
        _enable_summary_flag()
        try:
            summary = paginate_decisions(
                _facets(min_amount=150, max_amount=250), page_size=10
            )
        finally:
            _clear_flag_cache()

        assert _ids(summary) == _ids(live) == [decisions[1].id]

    def test_zero_amount_decision_reads_as_zero(self):
        decisions = _seed([None])
        Decision.objects.filter(pk=decisions[0].pk).update(amount=Decimal("123"))

        _enable_summary_flag()
        try:
            payload = paginate_decisions(_facets(), page_size=10)
        finally:
            _clear_flag_cache()

        assert payload["results"][0]["amount"] == 0.0

    def test_preannotated_amount_is_not_double_annotated(self):
        _seed([100])
        _enable_summary_flag()
        try:
            preannotated = Decision.objects.annotate(
                calculated_amount=Value(Decimal("7"))
            )
            result = apply_decision_facets(
                preannotated, start_dt=START, end_dt=END, sort_by="amount_desc"
            )
            assert "amount_summary" not in str(result.query)
        finally:
            _clear_flag_cache()

    def test_batch_amount_helper_uses_summary(self):
        decisions = _seed([100, 200])
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                amounts = build_calculated_amounts_by_decision(
                    [decision.id for decision in decisions]
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert "core_decisionamountsummary" in sql
        assert "core_decisionamountfield" not in sql
        assert amounts[decisions[0].id] == 100.0
        assert amounts[decisions[1].id] == 200.0
