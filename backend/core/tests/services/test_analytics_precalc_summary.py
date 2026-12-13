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
from core.services.analytics_precalc.explore_decision_types import (
    compute_explore_decision_types,
)
from core.services.analytics_precalc.explore_decisions import (
    compute_explore_decisions,
)
from core.services.analytics_precalc.explore_orgs import compute_explore_orgs
from core.services.analytics_precalc.explore_statistics import (
    compute_explore_statistics,
)
from core.services.analytics_precalc.top_by_amount import compute_top_by_amount
from core.services.analytics_precalc.top_direct_assignments import (
    compute_top_direct_assignments,
)
from core.services.analytics_precalc.top_payments import compute_top_payments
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
        list_value=["remaining", "counterparts"],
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


class TestFilteredPrecalcSummary:
    def test_explore_orgs(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_explore_orgs("2026-01-01", "2026-09-30")
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql
        # The yearly warm must not go through the multi-valued relationship
        # join (the 6.4M-row hash join that drove it into multi-GB memory).
        assert "core_decisionentityrelationship" not in sql
        row = data["organizations"][0]
        assert row["total_amount"] == 100.0
        assert "max_amount" not in row

    def test_explore_decision_types(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_explore_decision_types(START, END)
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql
        row = data["decision_types"][0]
        assert row["total_amount"] == 100.0
        assert "max_amount" not in row

    def test_explore_statistics(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_explore_statistics(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert "core_decisionamountfield" not in sql
        assert "core_relationshipamountsummary" in sql
        # Linked, non-KAE amounts only: 100 (the 9999 KAE and 900 unlinked
        # rows are excluded by the summary contract).
        assert data["summary"]["decisions"]["total_amount"] == 100.0

    def test_top_by_amount_uses_decision_total(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_top_by_amount(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert 'SUM(COALESCE("core_decisionamountfield".' not in sql
        assert "core_decisionamountsummary" in sql
        assert data["results"][0]["amount"] == 1000.0

    def test_top_payments_uses_linked_total(self, organization, decision_type):
        from core.models.types import ActType

        payment_type = ActType.objects.create(uid="Β.2.2", label="Payment")
        _seed(organization, payment_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_top_payments(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert 'SUM(COALESCE("core_decisionamountfield".' not in sql
        assert "core_relationshipamountsummary" in sql
        assert data["results"][0]["amount"] == 100.0


class TestBandedPrecalcSummary:
    def _seed_band(self, organization, decision_type):
        from conftest import (
            AFMEntityFactory,
            DecisionAmountFieldFactory,
            DecisionEntityRelationshipFactory,
            DecisionFactory,
        )

        entity = AFMEntityFactory(afm="555555555", name="Banded vendor")
        decision = DecisionFactory(
            ada="BAND-1",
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
            amount=Decimal("33000"),
            parent_key_path="grantee[0].expenseAmount",
        )
        return decision

    def test_banded_receivers_use_summary(self, organization, decision_type):
        from core.services.analytics_precalc.banded_direct_assignments import (
            compute_top_banded_da_receivers,
        )

        self._seed_band(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_top_banded_da_receivers(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert 'SUM(COALESCE("core_decisionamountfield".' not in sql
        assert "core_relationshipamountsummary" in sql
        row = data["results"][0]
        assert row["banded_amount_sum"] == "33000.00"
        assert "avg_amount" not in row

    def test_banded_givers_use_summary(self, organization, decision_type):
        from core.services.analytics_precalc.banded_direct_assignments import (
            compute_top_banded_da_givers,
        )

        self._seed_band(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_top_banded_da_givers(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert 'SUM(COALESCE("core_decisionamountfield".' not in sql
        assert "core_relationshipamountsummary" in sql
        row = data["results"][0]
        assert row["banded_amount_sum"] == "33000.00"
        assert "avg_amount" not in row

    def test_top_direct_assignments_uses_linked_total(
        self, organization, decision_type
    ):
        _seed(organization, decision_type)
        _enable()
        try:
            with CaptureQueriesContext(connection) as ctx:
                data = compute_top_direct_assignments(
                    START, END, "2026-01-01", "2026-09-30"
                )
        finally:
            _clear_flag_cache()

        sql = "\n".join(query["sql"] for query in ctx.captured_queries)
        assert 'SUM(COALESCE("core_decisionamountfield".' not in sql
        assert "core_relationshipamountsummary" in sql
        assert data["results"][0]["amount"] == 100.0
