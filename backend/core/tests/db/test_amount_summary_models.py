import pytest
from core.models import DecisionAmountSummary, RelationshipAmountSummary
from django.db import connection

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
    DecisionAmountSummary.objects.create(decision=decision, total_amount=10)

    decision.delete()

    assert not DecisionAmountSummary.objects.filter(decision_id=decision.id).exists()


def test_cascade_delete_relationship_removes_summary():
    from conftest import DecisionEntityRelationshipFactory

    relationship = DecisionEntityRelationshipFactory()
    RelationshipAmountSummary.objects.create(relationship=relationship, total_amount=10)

    relationship.delete()

    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).exists()


def test_default_total_is_zero():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    summary = DecisionAmountSummary.objects.create(decision=decision)

    summary.refresh_from_db()

    assert summary.total_amount == 0


def test_fillfactor_is_set():
    assert table_reloptions(DECISION_SUMMARY_TABLE) == ["fillfactor=70"]
    assert table_reloptions(RELATIONSHIP_SUMMARY_TABLE) == ["fillfactor=70"]


def test_tables_have_no_secondary_indexes():
    decision_indexes = table_indexes(DECISION_SUMMARY_TABLE)
    relationship_indexes = table_indexes(RELATIONSHIP_SUMMARY_TABLE)

    assert len(decision_indexes) == 1
    assert decision_indexes[0][0] == f"{DECISION_SUMMARY_TABLE}_pkey"
    assert len(relationship_indexes) == 1
    assert relationship_indexes[0][0] == f"{RELATIONSHIP_SUMMARY_TABLE}_pkey"
