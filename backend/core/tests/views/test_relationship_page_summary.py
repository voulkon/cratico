"""Task 11: relationship page reads counterpart grain from the summary."""

from datetime import datetime, timezone

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext

from api.views.organization_entity_relationships.date_range_and_stats import (
    relationship_date_range_api,
    relationship_decision_types_api,
    relationship_statistics_api,
)
from core.models.feature_flags import FeatureFlag
from core.services.decision_sources import build_relationship_source
from core.services.feature_flag_service import AMOUNT_SUMMARY_FLAG_KEY
from core.services.financial_calculation_service import financial_service

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

ISSUE_DATE = datetime(2026, 2, 15, 12, tzinfo=timezone.utc)
START = "2026-01-01"
END = "2026-09-30"
AFM = "111111111"
ORG_UID = "777777777"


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
        list_value=["relationship_page"],
        category="system",
    )


def _seed(organization, decision_type):
    from conftest import (
        AFMEntityFactory,
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    organization.uid = ORG_UID
    organization.save()
    entity = AFMEntityFactory(afm=AFM, name="This counterpart")
    other = AFMEntityFactory(afm="222222222", name="Other counterpart")
    decision = DecisionFactory(
        ada="REL-PAGE-1",
        organization=organization,
        decision_type=decision_type,
        issue_date=ISSUE_DATE,
    )
    rel_this = DecisionEntityRelationshipFactory(
        decision=decision, entity=entity, role="grantee", parent_key_path="grantee[0]"
    )
    rel_other = DecisionEntityRelationshipFactory(
        decision=decision, entity=other, role="sponsorAFMName", parent_key_path="sponsor[0]"
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=rel_this,
        amount=100,
        parent_key_path="grantee[0].expenseAmount",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=rel_other,
        amount=200,
        parent_key_path="sponsor[0].expenseAmount",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        amount=999,
        parent_key_path="unlinked.expenseAmount",
    )
    return decision, rel_this, rel_other


def _date_range():
    request = RequestFactory().get(f"/api/relationships/{AFM}/{ORG_UID}/date-range/")
    return relationship_date_range_api(request, afm=AFM, orgUid=ORG_UID)


def _statistics():
    request = RequestFactory().get(
        f"/api/relationships/{AFM}/{ORG_UID}/statistics/",
        {"start_date": START, "end_date": END},
    )
    return relationship_statistics_api(request, afm=AFM, orgUid=ORG_UID)


def _decision_types():
    request = RequestFactory().get(
        f"/api/relationships/{AFM}/{ORG_UID}/decision-types/",
        {"start_date": START, "end_date": END},
    )
    return relationship_decision_types_api(request, afm=AFM, orgUid=ORG_UID)


def _sql(ctx):
    return "\n".join(query["sql"] for query in ctx.captured_queries)


def _assert_pair_summary_only(sql):
    """The pair aggregates must not walk DER or probe core_decision."""
    assert "core_decisionamountfield" not in sql
    assert "core_relationshipamountsummary" in sql
    assert "core_decisionentityrelationship" not in sql
    assert '"core_decision"' not in sql


class TestRelationshipPageSummaryRead:
    def test_date_range_uses_relationship_grain(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                response = _date_range()
        finally:
            _clear_flag_cache()

        assert response.status_code == 200, response.data
        assert response.data["has_data"] is True
        assert response.data["summary"]["total_decisions"] == 1
        assert response.data["summary"]["total_amount"] == 100.0
        _assert_pair_summary_only(_sql(ctx))

    def test_date_range_includes_payment_timeline(self, organization):
        from core.models.types import ActType

        payment_type, _ = ActType.objects.get_or_create(
            uid="Β.2.2",
            defaults={"label": "ΟΡΙΣΤΙΚΟΠΟΙΗΣΗ ΠΛΗΡΩΜΗΣ"},
        )
        _seed(organization, payment_type)
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                response = _date_range()
        finally:
            _clear_flag_cache()

        assert response.status_code == 200, response.data
        chart = response.data["payments_chart"]
        assert chart["granularity"] == "day"
        assert chart["stats"]["total_amount"] == 100.0
        assert chart["data"] == [{"period": "2026-02-15", "amount": 100.0}]
        _assert_pair_summary_only(_sql(ctx))

    def test_date_range_excludes_non_payment_types_from_payment_timeline(
        self, organization, decision_type
    ):
        _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            response = _date_range()
        finally:
            _clear_flag_cache()

        assert response.status_code == 200, response.data
        chart = response.data["payments_chart"]
        assert chart["stats"]["total_amount"] == 0
        assert chart["data"] == []

    def test_statistics_uses_relationship_grain(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                response = _statistics()
        finally:
            _clear_flag_cache()

        assert response.status_code == 200, response.data
        assert response.data["total_decisions"] == 1
        assert response.data["total_amount"] == 100.0
        assert response.data["decision_total_amount"] == 1299.0
        assert response.data["avg_amount"] == 100.0
        assert response.data["decisions_with_amounts"] == 1
        _assert_pair_summary_only(_sql(ctx))

    def test_decision_types_uses_relationship_grain(
        self, organization, decision_type
    ):
        _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            with CaptureQueriesContext(connection) as ctx:
                response = _decision_types()
        finally:
            _clear_flag_cache()

        assert response.status_code == 200, response.data
        assert response.data["total_types"] == 1
        row = response.data["decision_types"][0]
        assert row["count"] == 1
        assert row["total_amount"] == 100.0
        assert row["avg_amount"] == 100.0
        _assert_pair_summary_only(_sql(ctx))

    def test_unified_relationship_source_uses_summary_when_enabled(
        self, organization, decision_type
    ):
        _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            request = RequestFactory().get(
                "/api/decisions/unified/",
                {"afm": AFM, "org_uid": ORG_UID},
            )
            qs = build_relationship_source(request)
            sql = str(qs.query)
            assert "core_relationshipamountsummary" in sql
            assert "core_decisionentityrelationship" not in sql
            assert qs.count() == 1
        finally:
            _clear_flag_cache()

    def test_card_total_matches_page_total(self, organization, decision_type):
        _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            page = _date_range()
            card = financial_service.get_top_counterparts_for_organization(
                organization,
                datetime(2026, 1, 1, tzinfo=timezone.utc),
                datetime(2026, 9, 30, 23, 59, tzinfo=timezone.utc),
                limit=10,
            )
        finally:
            _clear_flag_cache()

        row = next(r for r in card.results if r.entity_afm == AFM)
        assert row.total_amount == 100
        assert page.data["summary"]["total_amount"] == 100.0

    def test_relinked_amount_moves_between_counterparts(
        self, organization, decision_type
    ):
        _, rel_this, rel_other = _seed(organization, decision_type)
        _enable_summary_flag()
        try:
            before = _date_range()
            rel_this.linked_amounts.update(associated_relationship=rel_other)
            after = _date_range()
        finally:
            _clear_flag_cache()

        assert before.data["summary"]["total_amount"] == 100.0
        assert after.data["summary"]["total_amount"] == 0.0
