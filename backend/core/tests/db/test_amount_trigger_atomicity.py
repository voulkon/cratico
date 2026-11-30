"""Atomicity and cascade tests for the amount-sync trigger (Task 06).

The amount mutation and its summary mutation must commit or roll back together
(invariant 7), and deleting a relationship must move linked amounts out of the
relationship total via the ``SET_NULL`` update path (§5.4).
"""

from decimal import Decimal

import pytest
from django.db import transaction

from core.models import DecisionAmountSummary, RelationshipAmountSummary
from core.models.entities import DecisionAmountField

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]


def stored_decision_total(decision):
    return DecisionAmountSummary.objects.get(decision_id=decision.id).total_amount


def stored_relationship_total(relationship):
    return RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    ).total_amount


def test_amount_and_summary_commit_atomically():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            from conftest import DecisionAmountFieldFactory

            DecisionAmountFieldFactory(
                decision=decision,
                associated_relationship=relationship,
                amount=Decimal("100"),
                verified_amount=None,
                invalid_amount_reason=None,
                parent_key_path="sponsor[0].expenseAmount",
            )
            assert stored_decision_total(decision) == Decimal("100")
            assert stored_relationship_total(relationship) == Decimal("100")
            raise RuntimeError("force rollback")

    assert not DecisionAmountField.objects.filter(decision=decision).exists()
    assert stored_decision_total(decision) == Decimal("0")
    assert stored_relationship_total(relationship) == Decimal("0")


def test_set_null_on_der_delete_moves_total_out():
    from conftest import (
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        amount=Decimal("150"),
        verified_amount=None,
        invalid_amount_reason=None,
        parent_key_path="sponsor[0].expenseAmount",
    )
    assert stored_decision_total(decision) == Decimal("150")
    assert stored_relationship_total(relationship) == Decimal("150")

    relationship.delete()

    amount = DecisionAmountField.objects.get(decision=decision)
    assert amount.associated_relationship_id is None
    assert stored_decision_total(decision) == Decimal("150")
    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).exists()
