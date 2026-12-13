"""Phases for all-counterparts.spec.js and dual-amounts.spec.js.

Seeds one organization/counterpart pair with ten counterparts on a single
decision.  Entity 1 appears on two parent paths (same role) so the card must
merge it into one row with ``x2``.  The decision also has an unlinked amount,
so the decision total differs from the counterpart total.
"""

from decimal import Decimal

from api.e2e_fixtures import shared

UNLINKED_AMOUNT = Decimal("900")


def _afm(run_id: str, index: int) -> str:
    import hashlib

    digest = hashlib.md5(run_id.encode()).hexdigest()
    offset = int(digest[:8], 16) % 90_000_000
    return f"{100_000_000 + offset + index:09d}"


def _entity(afm: str, name: str):
    from core.models.entities import AFMEntity

    entity, _ = AFMEntity.objects.get_or_create(
        afm=afm, defaults={"name": name, "entity_type": "company"}
    )
    return entity


def setup(run_id: str) -> dict:
    from core.models.entities import (
        DecisionAmountField,
        DecisionEntityRelationship,
    )

    org = shared.make_organization(run_id, i=0)
    decision = shared.make_decision(run_id, org, i=0)

    for index in range(10):
        entity = _entity(_afm(run_id, index), f"E2E counterpart {run_id} {index}")
        paths = (
            (f"grantee[{index}]", f"grantee[{index}].expenseAmount", "5"),
            (f"grantee[{index}].secondary", f"grantee[{index}].secondaryAmount", "5"),
        ) if index == 1 else (
            (f"grantee[{index}]", f"grantee[{index}].expenseAmount", "10"),
        )
        for parent_path, path, amount in paths:
            relationship = DecisionEntityRelationship.objects.create(
                decision=decision,
                entity=entity,
                role="grantee",
                parent_key_path=parent_path,
            )
            DecisionAmountField.objects.create(
                decision=decision,
                parent_key_path=path,
                source_field_name=path.rsplit(".", 1)[-1],
                amount=Decimal(amount),
                currency="EUR",
                associated_relationship=relationship,
            )

    DecisionAmountField.objects.create(
        decision=decision,
        parent_key_path="unlinked.expenseAmount",
        source_field_name="expenseAmount",
        amount=UNLINKED_AMOUNT,
        currency="EUR",
    )

    return {
        "organization_uid": org.uid,
        "main_afm": _afm(run_id, 0),
        "decision_ada": decision.ada,
    }


def teardown(run_id: str) -> dict:
    return shared.teardown_run_data(run_id)
