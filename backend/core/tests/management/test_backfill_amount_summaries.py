"""Tests for the ``backfill_amount_summaries`` management command.

The command is the bulk writer for the two summary tables: it inserts the
zero-row predicate rows and computes the D1 canonical total (verified-aware,
KAE and invalid rows excluded) per decision and per relationship.
"""

import io
from decimal import Decimal

import pytest
from django.core.management import call_command

from core.models import DecisionAmountSummary, RelationshipAmountSummary
from core.models.entities import DecisionAmountField

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

KAE_PATH = "amountWithKae[0].amount"


def run(*args):
    out = io.StringIO()
    call_command("backfill_amount_summaries", *args, stdout=out, stderr=out)
    return out.getvalue()


def add_amount(
    decision,
    amount,
    *,
    relationship=None,
    verified=None,
    kae=False,
    invalid_reason=None,
):
    from conftest import DecisionAmountFieldFactory

    position = DecisionAmountField.objects.filter(decision=decision).count()
    return DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        parent_key_path=(KAE_PATH if kae else f"sponsor[{position}].expenseAmount"),
        amount=Decimal(str(amount)),
        verified_amount=None if verified is None else Decimal(str(verified)),
        invalid_amount_reason=invalid_reason,
    )


def test_zero_rows_created_for_all_parents():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    run("--sleep", "0")

    summary = DecisionAmountSummary.objects.get(decision_id=decision.id)
    assert summary.total_amount == Decimal("0")
    assert summary.organization_id == decision.organization_id
    assert summary.issue_date_day == decision.issue_date_day
    assert summary.issue_date_month == decision.issue_date_month
    assert summary.issue_date_year == decision.issue_date_year

    relationship_summary = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )
    assert relationship_summary.total_amount == Decimal("0")
    assert relationship_summary.organization_id == decision.organization_id
    assert relationship_summary.entity_id == relationship.entity_id
    assert relationship_summary.decision_id == relationship.decision_id
    assert relationship_summary.decision_type_id == decision.decision_type_id
    assert relationship_summary.issue_date_day == decision.issue_date_day
    assert relationship_summary.issue_date_month == decision.issue_date_month
    assert relationship_summary.issue_date_year == decision.issue_date_year


def test_decision_totals_match_live_aggregate():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 100)
    add_amount(decision, 50, verified=40)
    add_amount(decision, 999, kae=True)
    add_amount(decision, 777, invalid_reason="afm_as_amount")
    add_amount(decision, 0)

    run("--decisions-only", "--sleep", "0")

    summary = DecisionAmountSummary.objects.get(decision_id=decision.id)
    assert summary.total_amount == Decimal("140")


def test_relationship_totals_match_live_aggregate():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    other = DecisionEntityRelationshipFactory(decision=decision)

    add_amount(decision, 100, relationship=relationship)
    add_amount(decision, 50, relationship=relationship, verified=30)
    add_amount(decision, 999, relationship=relationship, kae=True)
    add_amount(decision, 777, relationship=relationship, invalid_reason="kae_as_amount")
    add_amount(decision, 500)

    run("--relationships-only", "--sleep", "0")

    summary = RelationshipAmountSummary.objects.get(relationship_id=relationship.id)
    assert summary.total_amount == Decimal("130")

    empty = RelationshipAmountSummary.objects.get(relationship_id=other.id)
    assert empty.total_amount == Decimal("0")


def test_idempotent_second_run():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    add_amount(decision, 10)
    add_amount(decision, 20, relationship=relationship)

    run("--sleep", "0")
    first = DecisionAmountSummary.objects.get(decision_id=decision.id)
    first_relationship = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )

    run("--sleep", "0")

    assert DecisionAmountSummary.objects.count() == 1
    assert RelationshipAmountSummary.objects.count() == 1
    assert (
        DecisionAmountSummary.objects.get(decision_id=decision.id).total_amount
        == first.total_amount
    )
    assert (
        RelationshipAmountSummary.objects.get(
            relationship_id=relationship.id
        ).total_amount
        == first_relationship.total_amount
    )


def test_rerun_repairs_predicate_columns_without_changing_totals():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    add_amount(decision, 10)
    add_amount(decision, 20, relationship=relationship)

    run("--sleep", "0")
    decision_total = DecisionAmountSummary.objects.get(
        decision_id=decision.id
    ).total_amount
    relationship_total = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    ).total_amount

    DecisionAmountSummary.objects.filter(decision=decision).update(
        organization_id=None,
        issue_date_day=None,
        issue_date_month=None,
        issue_date_year=None,
    )
    RelationshipAmountSummary.objects.filter(relationship=relationship).update(
        organization_id=None,
        entity_id=0,
    )

    run("--sleep", "0")

    summary = DecisionAmountSummary.objects.get(decision_id=decision.id)
    assert summary.organization_id == decision.organization_id
    assert summary.issue_date_day == decision.issue_date_day
    assert summary.issue_date_month == decision.issue_date_month
    assert summary.issue_date_year == decision.issue_date_year
    assert summary.total_amount == decision_total

    relationship_summary = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )
    assert relationship_summary.organization_id == decision.organization_id
    assert relationship_summary.entity_id == relationship.entity_id
    assert relationship_summary.total_amount == relationship_total


def test_dry_run_writes_nothing():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 25)
    before = list(DecisionAmountSummary.objects.order_by("decision_id").values())

    output = run("--dry-run", "--sleep", "0")

    assert "DRY RUN" in output
    assert (
        list(DecisionAmountSummary.objects.order_by("decision_id").values()) == before
    )
    assert not RelationshipAmountSummary.objects.exists()


def test_ids_option_scopes_updates():
    from conftest import DecisionFactory

    first = DecisionFactory()
    second = DecisionFactory()
    add_amount(first, 10)
    add_amount(second, 20)
    # The trigger already made ``second`` correct; corrupt it so the assertion
    # proves the scoped backfill left it untouched.
    DecisionAmountSummary.objects.filter(decision_id=second.id).update(total_amount=999)

    run("--decisions-only", "--ids", str(first.id), "--sleep", "0")

    assert DecisionAmountSummary.objects.get(
        decision_id=first.id
    ).total_amount == Decimal("10")
    assert DecisionAmountSummary.objects.get(
        decision_id=second.id
    ).total_amount == Decimal("999")


def test_relationship_ids_option_scopes_updates():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    first = DecisionEntityRelationshipFactory(decision=decision)
    second = DecisionEntityRelationshipFactory(decision=decision)
    add_amount(decision, 10, relationship=first)
    add_amount(decision, 20, relationship=second)
    RelationshipAmountSummary.objects.filter(relationship_id=second.id).update(
        total_amount=999
    )

    run(
        "--relationships-only",
        "--relationship-ids",
        str(first.id),
        "--sleep",
        "0",
    )

    assert RelationshipAmountSummary.objects.get(
        relationship_id=first.id
    ).total_amount == Decimal("10")
    assert RelationshipAmountSummary.objects.get(
        relationship_id=second.id
    ).total_amount == Decimal("999")


def test_recompute_all_repairs_drift():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 30)

    run("--decisions-only", "--sleep", "0")
    DecisionAmountSummary.objects.filter(decision=decision).update(total_amount=999)

    run("--decisions-only", "--recompute-all", "--sleep", "0")

    assert DecisionAmountSummary.objects.get(
        decision_id=decision.id
    ).total_amount == Decimal("30")

    DecisionAmountField.objects.filter(decision=decision).delete()
    run("--decisions-only", "--recompute-all", "--sleep", "0")

    assert DecisionAmountSummary.objects.get(
        decision_id=decision.id
    ).total_amount == Decimal("0")


def test_batch_boundaries_process_every_parent_once():
    from conftest import DecisionFactory

    decisions = [DecisionFactory() for _ in range(5)]
    for decision in decisions:
        add_amount(decision, 10)

    run("--decisions-only", "--decision-batch-size", "2", "--sleep", "0")

    assert DecisionAmountSummary.objects.count() == len(decisions)
    for decision in decisions:
        assert DecisionAmountSummary.objects.get(
            decision_id=decision.id
        ).total_amount == Decimal("10")


def test_skip_zero_rows_does_not_touch_zero_totals():
    from conftest import DecisionFactory

    zero = DecisionFactory()
    nonzero = DecisionFactory()
    add_amount(zero, 0)
    add_amount(nonzero, 5)

    run("--decisions-only", "--sleep", "0")
    DecisionAmountSummary.objects.filter(decision=zero).update(total_amount=7)

    run("--decisions-only", "--skip-zero-rows", "--sleep", "0")

    assert DecisionAmountSummary.objects.get(
        decision_id=zero.id
    ).total_amount == Decimal("7")
    assert DecisionAmountSummary.objects.get(
        decision_id=nonzero.id
    ).total_amount == Decimal("5")


def test_phase_rows_only_leaves_totals_for_totals_phase():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 40)
    DecisionAmountSummary.objects.filter(decision_id=decision.id).update(
        total_amount=0
    )

    run("--decisions-only", "--phase", "rows", "--sleep", "0")

    assert DecisionAmountSummary.objects.get(
        decision_id=decision.id
    ).total_amount == Decimal("0")

    run("--decisions-only", "--phase", "totals", "--sleep", "0")

    assert DecisionAmountSummary.objects.get(
        decision_id=decision.id
    ).total_amount == Decimal("40")


def test_phase_totals_only_never_inserts_rows():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 40)
    DecisionAmountSummary.objects.filter(decision_id=decision.id).delete()

    run("--decisions-only", "--phase", "totals", "--sleep", "0")

    assert not DecisionAmountSummary.objects.filter(
        decision_id=decision.id
    ).exists()


def test_progress_logs_batch_id_range():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 5)

    output = run("--decisions-only", "--decision-batch-size", "1", "--sleep", "0")

    assert f"ids {decision.id}..{decision.id}" in output


def test_execute_batch_retries_a_dropped_connection():
    from unittest.mock import patch

    from django.db import OperationalError

    from core.management.commands.backfill_amount_summaries import Batch, Command

    command = Command(stdout=io.StringIO(), stderr=io.StringIO())
    command.max_retries = 1
    command.retry_delay = 0
    batch = Batch(
        where="BETWEEN %s AND %s",
        amount_column="decision_id",
        params=[1, 1],
        span=1,
    )
    calls = []

    def operation(cursor):
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError("server closed the connection unexpectedly")
        cursor.execute("SELECT 1")
        return cursor.rowcount

    with patch(
        "core.management.commands.backfill_amount_summaries.connection.close"
    ) as close, patch("core.management.commands.backfill_amount_summaries.time.sleep"):
        result = command._execute_batch("decision", "zero-rows", batch, operation)

    assert result == 1
    assert len(calls) == 2
    close.assert_called_once()
