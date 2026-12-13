"""Tests for the parent-init triggers (Task 05).

Every newly inserted ``Decision`` / ``DecisionEntityRelationship`` must get a
zero ``*AmountSummary`` row in the same transaction, so the delta trigger
(Task 06) always has a row to update. The triggers are PL/pgSQL, so the module
is PostgreSQL-only.
"""

from decimal import Decimal

import pytest
from django.db import connection, transaction

from core.models import Decision, DecisionAmountSummary, RelationshipAmountSummary

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

DECISION_PARENT_TABLE = "core_decision"
RELATIONSHIP_PARENT_TABLE = "core_decisionentityrelationship"
DECISION_SUMMARY_TABLE = "core_decisionamountsummary"
RELATIONSHIP_SUMMARY_TABLE = "core_relationshipamountsummary"

DECISION_INIT_TRIGGER = "core_decision_amount_summary_init"
RELATIONSHIP_INIT_TRIGGER = "core_relationship_amount_summary_init"

RAW_DECISION_COLUMNS = (
    "ada, version_id, subject, issue_date, thematic_category_ids, "
    "has_private_data, status, submission_timestamp, organization_id, "
    "created_at, updated_at"
)


def user_triggers(table):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT t.tgname
            FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relname = %s
              AND n.nspname = current_schema()
              AND NOT t.tgisinternal
            """,
            [table],
        )
        return {row[0] for row in cursor.fetchall()}


def raw_insert_decision(organization, ada):
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {DECISION_PARENT_TABLE} ({RAW_DECISION_COLUMNS})
            VALUES (%s, %s, %s, now(), '[]'::jsonb, false, 'PUBLISHED', now(), %s,
                    now(), now())
            RETURNING id
            """,
            [ada, "1", "Raw SQL decision", organization.uid],
        )
        return cursor.fetchone()[0]


def test_decision_insert_creates_zero_summary():
    from conftest import DecisionFactory

    decision = DecisionFactory()

    summary = DecisionAmountSummary.objects.get(decision_id=decision.id)

    assert summary.total_amount == Decimal("0")
    assert summary.organization_id == decision.organization_id
    assert summary.issue_date_day == decision.issue_date_day
    assert summary.issue_date_month == decision.issue_date_month
    assert summary.issue_date_year == decision.issue_date_year


def test_relationship_insert_creates_zero_summary():
    from conftest import DecisionEntityRelationshipFactory

    relationship = DecisionEntityRelationshipFactory()

    summary = RelationshipAmountSummary.objects.get(relationship_id=relationship.id)

    assert summary.total_amount == Decimal("0")
    assert summary.organization_id == relationship.decision.organization_id
    assert summary.entity_id == relationship.entity_id
    assert summary.decision_id == relationship.decision_id
    assert summary.decision_type_id == relationship.decision.decision_type_id
    assert summary.issue_date_day == relationship.decision.issue_date_day
    assert summary.issue_date_month == relationship.decision.issue_date_month
    assert summary.issue_date_year == relationship.decision.issue_date_year


def test_raw_sql_insert_creates_summary():
    from conftest import OrganizationFactory

    organization = OrganizationFactory()
    decision_id = raw_insert_decision(organization, "RAWSQL00000001")

    summary = DecisionAmountSummary.objects.get(decision_id=decision_id)

    assert summary.total_amount == Decimal("0")
    assert summary.organization_id == organization.uid
    # The before-insert date trigger populated the date parts from issue_date
    # and the init trigger copied them.
    assert summary.issue_date_day is not None
    assert summary.issue_date_month is not None
    assert summary.issue_date_year is not None


def test_bulk_create_creates_summaries():
    from conftest import DecisionFactory, OrganizationFactory

    organization = OrganizationFactory()
    decisions = [
        DecisionFactory.build(organization=organization, decision_type=None)
        for _ in range(3)
    ]

    Decision.objects.bulk_create(decisions)

    summaries = DecisionAmountSummary.objects.filter(
        decision_id__in=[decision.id for decision in decisions]
    )
    assert summaries.count() == len(decisions)
    assert {summary.total_amount for summary in summaries} == {Decimal("0")}


def test_summary_row_commits_with_parent():
    from conftest import DecisionFactory

    decision_id = None
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            decision = DecisionFactory()
            decision_id = decision.id
            # Visible immediately: no deferred creation signal to wait for.
            assert DecisionAmountSummary.objects.filter(
                decision_id=decision_id
            ).exists()
            raise RuntimeError("force rollback")

    assert not Decision.objects.filter(pk=decision_id).exists()
    assert not DecisionAmountSummary.objects.filter(decision_id=decision_id).exists()


def test_existing_summary_row_not_overwritten():
    from conftest import OrganizationFactory

    organization = OrganizationFactory()
    decision_id = 987_654_321

    # The summary FK is deferrable, so the child row can be written first
    # inside this transaction. The parent insert then hits ON CONFLICT
    # DO NOTHING, which must leave the existing total untouched.
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {DECISION_SUMMARY_TABLE}
                (decision_id, total_amount, organization_id)
            VALUES (%s, %s, %s)
            """,
            [decision_id, 42, organization.uid],
        )
        cursor.execute(
            f"""
            INSERT INTO {DECISION_PARENT_TABLE}
                (id, {RAW_DECISION_COLUMNS})
            VALUES (%s, %s, %s, %s, now(), '[]'::jsonb, false, 'PUBLISHED', now(),
                    %s, now(), now())
            """,
            [
                decision_id,
                "CONFLICT000001",
                "1",
                "Pre-existing summary",
                organization.uid,
            ],
        )

    summary = DecisionAmountSummary.objects.get(decision_id=decision_id)
    assert summary.total_amount == Decimal("42")


def test_parent_init_triggers_are_installed():
    assert DECISION_INIT_TRIGGER in user_triggers(DECISION_PARENT_TABLE)
    assert RELATIONSHIP_INIT_TRIGGER in user_triggers(RELATIONSHIP_PARENT_TABLE)


def test_no_user_triggers_on_summary_tables():
    assert user_triggers(DECISION_SUMMARY_TABLE) == set()
    assert user_triggers(RELATIONSHIP_SUMMARY_TABLE) == set()
