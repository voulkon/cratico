from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.models.feature_flags import FeatureFlag
from core.models.payment_summaries import (
    EntityPaymentSummary,
    OrganizationPaymentSummary,
    PairPaymentSummary,
)
from core.models.types import ActType
from core.services.decision_projections import compute_date_range
from core.services.payment_summary_service import (
    refresh_payment_summaries,
    refresh_payment_summaries_for_days,
)

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]


def _clear_flag_cache(key="USE_PAYMENT_SUMMARIES"):
    cache.delete(f"feature_flag:{key}")
    cache.delete("feature_flags:all")


def _enable_payment_summary_flag():
    _clear_flag_cache()
    return FeatureFlag.objects.create(
        key="USE_PAYMENT_SUMMARIES",
        name="Use Payment Summary Tables",
        description="",
        value_type="boolean",
        enabled=True,
        category="system",
    )


def _payment_type():
    act_type, _ = ActType.objects.get_or_create(
        uid="Β.2.2",
        defaults={"label": "ΟΡΙΣΤΙΚΟΠΟΙΗΣΗ ΠΛΗΡΩΜΗΣ"},
    )
    return act_type


def _add_payment(organization, entity, amount, day, decision_type, ada):
    from conftest import (
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    decision = DecisionFactory(
        ada=ada,
        organization=organization,
        decision_type=decision_type,
        issue_date=datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc),
    )
    relationship = DecisionEntityRelationshipFactory(
        decision=decision,
        entity=entity,
        role="grantee",
        parent_key_path=f"grantee[{ada}]",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        amount=amount,
        parent_key_path=f"{ada}.expenseAmount",
    )
    return decision


def _seeded_summaries():
    from conftest import AFMEntityFactory, OrganizationFactory

    org_a = OrganizationFactory(uid="PAY-ORG-A", label="Org A")
    org_b = OrganizationFactory(uid="PAY-ORG-B", label="Org B")
    entity_x = AFMEntityFactory(afm="111111111", name="Entity X")
    entity_y = AFMEntityFactory(afm="222222222", name="Entity Y")
    payment_type = _payment_type()
    other_type, _ = ActType.objects.get_or_create(
        uid="Δ.PAYTEST",
        defaults={"label": "Other act"},
    )

    _add_payment(
        org_a, entity_x, 100, date(2026, 1, 15), payment_type, "PAY-A1"
    )
    _add_payment(
        org_a, entity_x, 50, date(2026, 1, 15), payment_type, "PAY-A2"
    )
    _add_payment(
        org_b, entity_x, 200, date(2026, 1, 15), payment_type, "PAY-B1"
    )
    _add_payment(
        org_a, entity_y, 30, date(2026, 1, 16), payment_type, "PAY-A3"
    )
    _add_payment(
        org_a, entity_x, 999, date(2026, 1, 15), other_type, "PAY-N1"
    )
    return org_a, org_b, entity_x, entity_y, payment_type


def _rows(model, fields):
    return {
        tuple(row[field] for field in fields): row["total_amount"]
        for row in model.objects.values(*fields, "total_amount")
    }


def test_refresh_builds_entity_org_and_pair_daily_rollups():
    org_a, org_b, entity_x, entity_y, _ = _seeded_summaries()

    result = refresh_payment_summaries(date(2026, 1, 15), date(2026, 1, 16))

    assert result["days_refreshed"] == 2
    assert _rows(
        EntityPaymentSummary, ("entity_id", "issue_date_day")
    ) == {
        (entity_x.id, date(2026, 1, 15)): Decimal("350.00"),
        (entity_y.id, date(2026, 1, 16)): Decimal("30.00"),
    }
    assert _rows(
        OrganizationPaymentSummary, ("organization_id", "issue_date_day")
    ) == {
        (org_a.uid, date(2026, 1, 15)): Decimal("150.00"),
        (org_b.uid, date(2026, 1, 15)): Decimal("200.00"),
        (org_a.uid, date(2026, 1, 16)): Decimal("30.00"),
    }
    assert _rows(
        PairPaymentSummary,
        ("organization_id", "entity_id", "issue_date_day"),
    ) == {
        (org_a.uid, entity_x.id, date(2026, 1, 15)): Decimal("150.00"),
        (org_b.uid, entity_x.id, date(2026, 1, 15)): Decimal("200.00"),
        (org_a.uid, entity_y.id, date(2026, 1, 16)): Decimal("30.00"),
    }


def test_org_scoped_refresh_keeps_entity_total_across_orgs():
    org_a, org_b, entity_x, _, payment_type = _seeded_summaries()
    refresh_payment_summaries(date(2026, 1, 15), date(2026, 1, 15))
    _add_payment(
        org_a, entity_x, 25, date(2026, 1, 15), payment_type, "PAY-A4"
    )

    refresh_payment_summaries(
        date(2026, 1, 15),
        date(2026, 1, 15),
        organization_ids=[org_a.uid],
    )

    entity_rows = _rows(
        EntityPaymentSummary, ("entity_id", "issue_date_day")
    )
    assert entity_rows[(entity_x.id, date(2026, 1, 15))] == Decimal("375.00")
    org_rows = _rows(
        OrganizationPaymentSummary, ("organization_id", "issue_date_day")
    )
    assert org_rows[(org_a.uid, date(2026, 1, 15))] == Decimal("175.00")
    pair_rows = _rows(
        PairPaymentSummary,
        ("organization_id", "entity_id", "issue_date_day"),
    )
    assert pair_rows[(org_a.uid, entity_x.id, date(2026, 1, 15))] == Decimal(
        "175.00"
    )
    assert pair_rows[(org_b.uid, entity_x.id, date(2026, 1, 15))] == Decimal(
        "200.00"
    )


def test_contiguous_days_are_refreshed_together():
    _seeded_summaries()

    result = refresh_payment_summaries_for_days(
        [date(2026, 1, 16), date(2026, 1, 15), date(2026, 1, 15)]
    )

    assert result["days_refreshed"] == 2
    assert EntityPaymentSummary.objects.exists()


def test_rollup_read_path_uses_scope_tables():
    from conftest import AFMEntityFactory, OrganizationFactory

    org = OrganizationFactory(uid="PAY-READ-ORG", label="Read Org")
    entity_x = AFMEntityFactory(afm="333333333", name="Read X")
    entity_y = AFMEntityFactory(afm="444444444", name="Read Y")
    payment_type = _payment_type()
    _add_payment(org, entity_x, 100, date(2026, 1, 15), payment_type, "PAY-R1")
    _add_payment(org, entity_y, 200, date(2026, 3, 15), payment_type, "PAY-R2")
    refresh_payment_summaries(date(2026, 1, 1), date(2026, 3, 31))

    flag = _enable_payment_summary_flag()
    try:
        with CaptureQueriesContext(connection) as ctx:
            org_result = compute_date_range(
                _org_qs(org),
                payment_scope={"organization_id": org.uid},
            )
        sql = "\n".join(q["sql"] for q in ctx.captured_queries)
        assert "core_organizationpaymentsummary" in sql
        assert "core_relationshipamountsummary" not in sql
        assert org_result["payments_chart"]["data"] == [
            {"period": "2026-01-15", "amount": 100.0},
            {"period": "2026-03-15", "amount": 200.0},
        ]

        with CaptureQueriesContext(connection) as ctx:
            entity_result = compute_date_range(
                _org_qs(org),
                payment_scope={"afm": entity_x.afm},
            )
        sql = "\n".join(q["sql"] for q in ctx.captured_queries)
        assert "core_entitypaymentsummary" in sql
        assert entity_result["payments_chart"]["data"] == [
            {"period": "2026-01-15", "amount": 100.0}
        ]

        with CaptureQueriesContext(connection) as ctx:
            pair_result = compute_date_range(
                _org_qs(org),
                payment_scope={
                    "organization_id": org.uid,
                    "afm": entity_x.afm,
                },
            )
        sql = "\n".join(q["sql"] for q in ctx.captured_queries)
        assert "core_pairpaymentsummary" in sql
        assert pair_result["payments_chart"]["data"] == [
            {"period": "2026-01-15", "amount": 100.0}
        ]
    finally:
        flag.delete()
        _clear_flag_cache()


def _org_qs(organization):
    from core.models.decisions import Decision

    return Decision.objects.filter(organization__uid=organization.uid)


def test_rebuild_command_runs_for_date_scope():
    _seeded_summaries()

    call_command(
        "rebuild_payment_summaries",
        "--start-date",
        "2026-01-15",
        "--end-date",
        "2026-01-16",
        "--chunk-days",
        "1",
    )

    assert EntityPaymentSummary.objects.count() == 2
    assert OrganizationPaymentSummary.objects.count() == 3
    assert PairPaymentSummary.objects.count() == 3

def test_payment_chart_uses_daily_granularity(monkeypatch):
    from core.services import decision_projections as projections

    class FakeRollup:
        def values_list(self, *args):
            return [
                (date(2024, 1, 15), Decimal("10.00")),
                (date(2025, 2, 3), Decimal("5.00")),
            ]

    monkeypatch.setattr(
        projections, "_payment_rollup_qs", lambda **kwargs: FakeRollup()
    )
    monkeypatch.setattr(
        projections.feature_flags, "is_enabled", lambda key: True
    )

    chart = projections._build_payment_chart(
        {"organization_id": "6"}, "year", "issue_date_year"
    )

    assert chart["granularity"] == "day"
    assert [item["period"] for item in chart["data"]] == [
        "2024-01-15",
        "2025-02-03",
    ]
    assert chart["stats"]["total_amount"] == 15.0
