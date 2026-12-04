"""Task 12 D1: every canonical amount helper agrees on exclusions."""

from decimal import Decimal

import pytest

from core.models.decisions import Decision
from core.models.entities import DecisionAmountField, DecisionEntityRelationship
from core.services.decision_facets import (
    amount_sum_excluding_kae,
    daf_effective_sum_excluding_kae,
    effective_amount_sum,
    effective_linked_amount_sum,
)

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]


def test_helpers_agree_on_kae_invalid_verified_linked_unlinked_rows():
    from conftest import (
        DecisionAmountFieldFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    valid = DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        amount=Decimal("100"),
        parent_key_path="sponsor[0].expenseAmount",
        invalid_amount_reason=None,
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        amount=Decimal("9999"),
        parent_key_path="amountWithKae[0].amount",
        invalid_amount_reason=None,
    )
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        amount=Decimal("500"),
        parent_key_path="sponsor[1].expenseAmount",
        invalid_amount_reason="bad",
    )
    DecisionAmountFieldFactory(
        decision=decision,
        amount=Decimal("200"),
        parent_key_path="sponsor[2].expenseAmount",
        invalid_amount_reason=None,
    )

    valid.verified_amount = Decimal("120")
    valid.save(update_fields=["verified_amount"])

    decision_grain = Decision.objects.filter(pk=decision.pk).aggregate(
        plain=amount_sum_excluding_kae(),
        effective=effective_amount_sum(),
    )
    relationship_grain = DecisionEntityRelationship.objects.filter(
        pk=relationship.pk
    ).aggregate(effective_linked=effective_linked_amount_sum())
    daf_grain = DecisionAmountField.objects.filter(decision=decision).aggregate(
        daf=daf_effective_sum_excluding_kae()
    )

    assert decision_grain["plain"] == Decimal("320")
    assert decision_grain["effective"] == Decimal("320")
    assert relationship_grain["effective_linked"] == Decimal("120")
    assert daf_grain["daf"] == Decimal("320")
