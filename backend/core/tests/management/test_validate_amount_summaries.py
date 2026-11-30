"""Tests for the ``validate_amount_summaries`` management command.

The command is the reconciliation gate: it must report stored-versus-live
drift with concrete parent ids, detect missing summary rows, honor organization
scope and deterministic sampling, and optionally cross-check the decision total
against its relationship summaries plus unlinked amounts.
"""

import io
import re
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from core.models import DecisionAmountSummary, RelationshipAmountSummary
from core.models.entities import DecisionAmountField

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

KAE_PATH = "amountWithKae[0].amount"


def backfill(*args):
    call_command("backfill_amount_summaries", "--sleep", "0", *args)


def validate(*args):
    out = io.StringIO()
    error = None
    try:
        call_command("validate_amount_summaries", *args, stdout=out, stderr=out)
    except CommandError as exc:
        error = exc
    return out.getvalue(), error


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


def decision_examples(output):
    return [int(value) for value in re.findall(r"decision parent_id=(\d+)", output)]


def test_clean_database_reports_zero_mismatches():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    add_amount(decision, 10)
    add_amount(decision, 20, relationship=relationship)
    backfill()

    output, error = validate("--sample-size", "0", "--batch-size", "2")

    assert error is None
    assert "decision_mismatches=0" in output
    assert "relationship_mismatches=0" in output
    assert "total_mismatches=0" in output


def test_detects_decision_drift():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 10)
    backfill()
    DecisionAmountSummary.objects.filter(decision=decision).update(total_amount=999)

    output, error = validate("--sample-size", "0", "--batch-size", "1")

    assert error is None
    assert "decision_mismatches=1" in output
    assert f"decision parent_id={decision.id}" in output
    assert "stored=999" in output
    assert "live=10" in output


def test_detects_relationship_drift():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    add_amount(decision, 10, relationship=relationship)
    backfill()
    RelationshipAmountSummary.objects.filter(relationship=relationship).update(
        total_amount=999
    )

    output, error = validate("--sample-size", "0", "--batch-size", "1")

    assert error is None
    assert "relationship_mismatches=1" in output
    assert f"relationship parent_id={relationship.id}" in output
    assert "stored=999" in output
    assert "live=10" in output


def test_detects_missing_summary_row():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 10)
    backfill()
    DecisionAmountSummary.objects.filter(decision=decision).delete()

    output, error = validate("--sample-size", "0", "--batch-size", "1")

    assert error is None
    assert "decision_mismatches=1" in output
    assert f"decision parent_id={decision.id}" in output
    assert "stored=0" in output
    assert "live=10" in output


def test_fail_on_drift_exit_code():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    add_amount(decision, 10)
    backfill()

    output, error = validate("--sample-size", "0", "--fail-on-drift")
    assert error is None
    assert "total_mismatches=0" in output

    DecisionAmountSummary.objects.filter(decision=decision).update(total_amount=999)
    output, error = validate("--sample-size", "0", "--fail-on-drift")

    assert error is not None
    assert "drift detected" in str(error)
    assert "decision_mismatches=1" in output


def test_organization_scope():
    from conftest import DecisionFactory, OrganizationFactory

    first_org = OrganizationFactory()
    second_org = OrganizationFactory()
    first = DecisionFactory(organization=first_org)
    second = DecisionFactory(organization=second_org)
    add_amount(first, 10)
    add_amount(second, 20)
    backfill()
    DecisionAmountSummary.objects.filter(decision=second).update(total_amount=999)

    scoped_output, _ = validate("--sample-size", "0", "--organization", first_org.uid)
    assert "total_mismatches=0" in scoped_output
    assert f"parent_id={second.id}" not in scoped_output

    second_output, _ = validate("--sample-size", "0", "--organization", second_org.uid)
    assert "decision_mismatches=1" in second_output
    assert f"decision parent_id={second.id}" in second_output

    full_output, _ = validate("--sample-size", "0")
    assert "decision_mismatches=1" in full_output
    assert f"decision parent_id={second.id}" in full_output


def test_cross_check_catches_relink_drift():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    linked = add_amount(decision, 10, relationship=relationship)
    add_amount(decision, 5)
    backfill()

    DecisionAmountField.objects.filter(pk=linked.pk).update(
        associated_relationship=None
    )
    # The sync trigger now keeps the relationship total consistent on relink,
    # so simulate the stale total a relink used to leave behind.
    RelationshipAmountSummary.objects.filter(relationship=relationship).update(
        total_amount=10
    )

    output, error = validate("--sample-size", "0", "--cross-check")

    assert error is None
    assert "cross_check_mismatches=1" in output
    assert f"cross-check parent_id={decision.id}" in output
    assert "components_total=" in output


def test_sample_is_deterministic():
    from conftest import DecisionFactory

    decisions = [DecisionFactory() for _ in range(20)]
    for decision in decisions:
        add_amount(decision, 10)
    backfill()
    DecisionAmountSummary.objects.update(total_amount=999)

    first, _ = validate("--sample-size", "5", "--sample-seed", "7", "--batch-size", "2")
    second, _ = validate(
        "--sample-size", "5", "--sample-seed", "7", "--batch-size", "2"
    )

    first_ids = decision_examples(first)
    assert 0 < len(first_ids) <= 5
    assert first_ids == decision_examples(second)
