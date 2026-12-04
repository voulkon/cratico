"""
View-level regression tests for the remaining decision-list paginators.

The unified endpoint builds its paginator total from
``apply_decision_facets(..., count_only=True)`` so ``COUNT(*)`` does not
inherit the ``calculated_amount`` annotation or its LEFT JOIN to
``core_decisionamountfield``.  Three call sites bypassed that discipline:

- ``entity_decisions_api_dev`` (plain ``Paginator`` over the annotated
  queryset: the count re-ran the heavy list subquery),
- ``explore_decisions_api_dev``,
- ``relationship_decisions_api`` (no ``count_qs`` passed).

All three now pass a ``count_only=True`` queryset.  An amount filter is the
exception: the filter needs the annotation, so the join is expected there.
"""

from datetime import datetime, timezone

import pytest
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext

from api.views.organization_entity_relationships.date_range_and_stats import (
    relationship_decisions_api,
)
from api.views.search.entity_analytics import entity_decisions_api_dev
from api.views.search.temporal_exploration import explore_decisions_api_dev
from core.models.entities import DecisionEntityRelationship

pytestmark = pytest.mark.django_db

ISSUE_DATE = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
START = "2025-11-01"
END = "2026-10-31"


def _seed(organization, decision_type, count=3):
    from conftest import DecisionAmountFieldFactory, DecisionFactory

    for i in range(count):
        decision = DecisionFactory(
            ada=f"LEGACY-COUNT-{i}",
            organization=organization,
            decision_type=decision_type,
            issue_date=ISSUE_DATE,
        )
        DecisionAmountFieldFactory(decision=decision, amount=100 + i)


def _count_sql(ctx):
    sql = [
        q["sql"]
        for q in ctx.captured_queries
        if q["sql"].lstrip().upper().startswith("SELECT COUNT(")
    ]
    assert len(sql) == 1, sql
    return sql[0]


class TestEntityDecisionsCount:
    def test_count_skips_amount_join(self, organization, decision_type):
        _seed(organization, decision_type, 3)
        request = RequestFactory().get(
            f"/api/entity/organization/{organization.uid}/decisions/",
            {
                "start_date": START,
                "end_date": END,
                "sort_by": "amount_desc",
                "page": "1",
                "page_size": "2",
            },
        )

        with CaptureQueriesContext(connection) as ctx:
            response = entity_decisions_api_dev(
                request, entity_type="organization", entity_id=organization.uid
            )

        assert response.status_code == 200
        count_sql = _count_sql(ctx)
        assert "core_decisionamountfield" not in count_sql
        assert "GROUP BY" not in count_sql
        assert response.data["pagination"]["total_count"] == 3

    def test_count_keeps_amount_join_with_amount_filter(
        self, organization, decision_type
    ):
        _seed(organization, decision_type, 3)
        request = RequestFactory().get(
            f"/api/entity/organization/{organization.uid}/decisions/",
            {
                "start_date": START,
                "end_date": END,
                "min_amount": "50",
                "page": "1",
                "page_size": "2",
            },
        )

        with CaptureQueriesContext(connection) as ctx:
            response = entity_decisions_api_dev(
                request, entity_type="organization", entity_id=organization.uid
            )

        assert response.status_code == 200
        count_sql = _count_sql(ctx)
        assert "core_decisionamountfield" in count_sql
        assert response.data["pagination"]["total_count"] == 3


class TestExploreDecisionsCount:
    def test_count_skips_amount_join(self, decision_type, organization):
        _seed(organization, decision_type, 3)
        request = RequestFactory().get(
            "/api/explore/decisions/",
            {
                "start_date": "2026-01-01",
                "end_date": "2026-01-31",
                "page": "1",
                "page_size": "2",
            },
        )

        with CaptureQueriesContext(connection) as ctx:
            response = explore_decisions_api_dev(request)

        assert response.status_code == 200
        count_sql = _count_sql(ctx)
        assert "core_decisionamountfield" not in count_sql
        assert "GROUP BY" not in count_sql
        assert response.data["pagination"]["total_count"] == 3


class TestRelationshipDecisionsCount:
    def test_count_skips_amount_join(self, decision_type, afm_entity, organization):
        from conftest import DecisionFactory

        afm_entity.afm = "444444444"
        afm_entity.save()
        organization.uid = "777777777"
        organization.save()

        for i in range(3):
            decision = DecisionFactory(
                ada=f"REL-COUNT-{i}",
                organization=organization,
                decision_type=decision_type,
                issue_date=ISSUE_DATE,
            )
            DecisionEntityRelationship.objects.create(
                decision=decision, entity=afm_entity
            )

        request = RequestFactory().get(
            "/api/relationships/444444444/777777777/decisions/",
            {
                "start_date": START,
                "end_date": END,
                "page": "1",
                "page_size": "2",
            },
        )

        with CaptureQueriesContext(connection) as ctx:
            response = relationship_decisions_api(
                request, afm="444444444", orgUid="777777777"
            )

        assert response.status_code == 200
        count_sql = _count_sql(ctx)
        assert "core_decisionamountfield" not in count_sql
        assert "GROUP BY" not in count_sql
        assert response.data["pagination"]["total_count"] == 3
