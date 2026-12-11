import pytest
from django.db import connection

from core.models import DecisionAmountSummary, RelationshipAmountSummary

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

DECISION_SUMMARY_TABLE = "core_decisionamountsummary"
RELATIONSHIP_SUMMARY_TABLE = "core_relationshipamountsummary"


def primary_key_columns(table):
    with connection.cursor() as cursor:
        return connection.introspection.get_primary_key_columns(cursor, table)


def table_indexes(table):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() AND tablename = %s",
            [table],
        )
        return cursor.fetchall()


def table_reloptions(table):
    with connection.cursor() as cursor:
        cursor.execute("SELECT reloptions FROM pg_class WHERE relname = %s", [table])
        row = cursor.fetchone()
    return row[0] if row else None


def test_decision_summary_pk_is_decision_id():
    assert primary_key_columns(DECISION_SUMMARY_TABLE) == ["decision_id"]


def test_relationship_summary_pk_is_relationship_id():
    assert primary_key_columns(RELATIONSHIP_SUMMARY_TABLE) == ["relationship_id"]


def test_cascade_delete_decision_removes_summary():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    # The parent-init trigger already created the zero summary row; change its
    # total so the delete assertion is not vacuous.
    DecisionAmountSummary.objects.filter(decision_id=decision.id).update(
        total_amount=10
    )

    decision.delete()

    assert not DecisionAmountSummary.objects.filter(decision_id=decision.id).exists()


def test_cascade_delete_relationship_removes_summary():
    from conftest import DecisionEntityRelationshipFactory

    relationship = DecisionEntityRelationshipFactory()
    RelationshipAmountSummary.objects.filter(relationship_id=relationship.id).update(
        total_amount=10
    )

    relationship.delete()

    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).exists()


def test_default_total_is_zero():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    summary = DecisionAmountSummary.objects.get(decision_id=decision.id)

    summary.refresh_from_db()

    assert summary.total_amount == 0


def test_fillfactor_is_set():
    assert table_reloptions(DECISION_SUMMARY_TABLE) == ["fillfactor=70"]
    assert table_reloptions(RELATIONSHIP_SUMMARY_TABLE) == ["fillfactor=70"]


def test_decision_summary_has_org_day_index():
    # The predicate/group columns are indexed so the org aggregate drives from
    # the summary instead of scanning core_decision. The index leads with
    # organization_id then issue_date_day so one index serves day/month/year
    # grouping and the issue_date_day range filter.
    decision_indexes = table_indexes(DECISION_SUMMARY_TABLE)
    by_name = dict(decision_indexes)
    assert f"{DECISION_SUMMARY_TABLE}_pkey" in by_name
    assert "core_das_org_day_idx" in by_name
    indexdef = by_name["core_das_org_day_idx"]
    assert "organization_id" in indexdef
    assert "issue_date_day" in indexdef


def test_relationship_summary_has_org_entity_index():
    # Dominant counterpart shape: filter org, group by entity.
    relationship_indexes = table_indexes(RELATIONSHIP_SUMMARY_TABLE)
    by_name = dict(relationship_indexes)
    assert f"{RELATIONSHIP_SUMMARY_TABLE}_pkey" in by_name
    assert "core_ras_org_entity_idx" in by_name
    indexdef = by_name["core_ras_org_entity_idx"]
    assert "organization_id" in indexdef
    assert "entity_id" in indexdef


def test_relationship_summary_has_pair_day_cover_index():
    # AFM↔organization page: filter the pair + day range and read the amount,
    # decision id/type and month/year buckets from the index only.
    relationship_indexes = table_indexes(RELATIONSHIP_SUMMARY_TABLE)
    by_name = dict(relationship_indexes)
    assert "core_ras_org_entity_day_idx" in by_name
    indexdef = by_name["core_ras_org_entity_day_idx"]
    assert "organization_id" in indexdef
    assert "entity_id" in indexdef
    assert "issue_date_day" in indexdef
    assert "INCLUDE" in indexdef
    for column in (
        "total_amount",
        "decision_id",
        "decision_type_id",
        "issue_date_month",
        "issue_date_year",
    ):
        assert column in indexdef


def test_summary_predicate_columns_exist():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_name IN (%s, %s)",
            [DECISION_SUMMARY_TABLE, RELATIONSHIP_SUMMARY_TABLE],
        )
        cols = set(cursor.fetchall())

    assert (DECISION_SUMMARY_TABLE, "organization_id") in cols
    assert (DECISION_SUMMARY_TABLE, "issue_date_day") in cols
    assert (DECISION_SUMMARY_TABLE, "issue_date_month") in cols
    assert (DECISION_SUMMARY_TABLE, "issue_date_year") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "organization_id") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "entity_id") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "decision_id") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "decision_type_id") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "issue_date_day") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "issue_date_month") in cols
    assert (RELATIONSHIP_SUMMARY_TABLE, "issue_date_year") in cols
