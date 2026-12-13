"""Behavioural tests for the amount-sync delta trigger (Task 06).

Every mutation of ``core_decisionamountfield`` must keep the stored summary
totals equal to the live D1 aggregate. Assertions compare stored values with a
live aggregate rather than hardcoded totals, so changing the canonical
expression breaks the suite.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from django.db import connection
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.models import DecisionAmountSummary, RelationshipAmountSummary
from core.models.entities import DecisionAmountField

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

KAE_PATH = "amountWithKae[0].amount"
NORMAL_PATH = "sponsor[0].expenseAmount"
AMOUNT_TABLE = "core_decisionamountfield"
SYNC_TRIGGER = "core_decisionamountfield_sync_summary"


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


def _effective_total():
    return Sum(
        Coalesce("verified_amount", "amount"),
        filter=Q(invalid_amount_reason__isnull=True)
        & ~Q(parent_key_path__startswith="amountWithKae"),
    )


def live_decision_total(decision):
    total = DecisionAmountField.objects.filter(decision=decision).aggregate(
        total=_effective_total()
    )["total"]
    return Decimal("0") if total is None else total


def live_relationship_total(relationship):
    total = DecisionAmountField.objects.filter(
        associated_relationship=relationship
    ).aggregate(total=_effective_total())["total"]
    return Decimal("0") if total is None else total


def stored_decision_total(decision):
    return DecisionAmountSummary.objects.get(decision_id=decision.id).total_amount


def stored_relationship_total(relationship):
    return RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    ).total_amount


def assert_decision_in_sync(decision):
    assert stored_decision_total(decision) == live_decision_total(decision)


def assert_relationship_in_sync(relationship):
    assert stored_relationship_total(relationship) == live_relationship_total(
        relationship
    )


def assert_in_sync(decision, *relationships):
    assert_decision_in_sync(decision)
    for relationship in relationships:
        assert_relationship_in_sync(relationship)


def create_amount(
    decision,
    amount,
    *,
    relationship=None,
    verified=None,
    path=None,
    invalid_reason=None,
):
    from conftest import DecisionAmountFieldFactory

    kwargs = {
        "decision": decision,
        "associated_relationship": relationship,
        "amount": Decimal(str(amount)),
        "verified_amount": None if verified is None else Decimal(str(verified)),
        "invalid_amount_reason": invalid_reason,
    }
    if path is not None:
        kwargs["parent_key_path"] = path
    return DecisionAmountFieldFactory(**kwargs)


def test_sync_trigger_is_installed():
    assert SYNC_TRIGGER in user_triggers(AMOUNT_TABLE)


def test_insert_linked_amount_increments_both_totals():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    create_amount(decision, 120, relationship=relationship)

    assert_in_sync(decision, relationship)


def test_insert_unlinked_amount_increments_decision_only():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    create_amount(decision, 75)

    assert_in_sync(decision, relationship)
    assert stored_relationship_total(relationship) == Decimal("0")


def test_set_and_clear_verified_amount():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 120, relationship=relationship)

    field.verified_amount = Decimal("80")
    field.save(update_fields=["verified_amount"])
    assert_in_sync(decision, relationship)

    field.verified_amount = None
    field.save(update_fields=["verified_amount"])
    assert_in_sync(decision, relationship)


def test_bulk_update_verified_amount():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    linked = create_amount(decision, 100, relationship=relationship)
    unlinked = create_amount(decision, 50)

    linked.verified_amount = Decimal("90")
    linked.amount_verified_at = timezone.now()
    unlinked.verified_amount = Decimal("45")
    unlinked.amount_verified_at = timezone.now()
    DecisionAmountField.objects.bulk_update(
        [linked, unlinked], ["verified_amount", "amount_verified_at"]
    )

    assert_in_sync(decision, relationship)


def test_change_amount_applies_delta():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 100, relationship=relationship)

    DecisionAmountField.objects.filter(pk=field.pk).update(amount=Decimal("250"))

    assert_in_sync(decision, relationship)


def test_set_and_clear_invalid_reason_via_bulk_update():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 100, relationship=relationship)

    field.invalid_amount_reason = "afm_as_amount"
    field.invalid_amount_value = "100000000"
    field.invalid_amount_flagged_at = timezone.now()
    DecisionAmountField.objects.bulk_update(
        [field],
        [
            "invalid_amount_reason",
            "invalid_amount_value",
            "invalid_amount_flagged_at",
        ],
    )
    assert_in_sync(decision, relationship)

    field.invalid_amount_reason = None
    field.invalid_amount_value = None
    field.invalid_amount_flagged_at = None
    DecisionAmountField.objects.bulk_update(
        [field],
        [
            "invalid_amount_reason",
            "invalid_amount_value",
            "invalid_amount_flagged_at",
        ],
    )
    assert_in_sync(decision, relationship)


def test_clear_invalid_reason_via_queryset_update():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    create_amount(
        decision, 100, relationship=relationship, invalid_reason="afm_as_amount"
    )

    DecisionAmountField.objects.filter(decision=decision).update(
        invalid_amount_reason=None,
        invalid_amount_value=None,
        invalid_amount_flagged_at=None,
    )

    assert_in_sync(decision, relationship)


def test_parent_key_path_to_and_from_kae():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 100, relationship=relationship, path=NORMAL_PATH)

    DecisionAmountField.objects.filter(pk=field.pk).update(parent_key_path=KAE_PATH)
    assert_in_sync(decision, relationship)

    DecisionAmountField.objects.filter(pk=field.pk).update(parent_key_path=NORMAL_PATH)
    assert_in_sync(decision, relationship)


def test_move_amount_between_decisions_moves_total():
    from conftest import DecisionFactory

    old_decision = DecisionFactory()
    new_decision = DecisionFactory()
    field = create_amount(old_decision, 95)

    DecisionAmountField.objects.filter(pk=field.pk).update(decision=new_decision)

    assert_decision_in_sync(old_decision)
    assert_decision_in_sync(new_decision)
    assert stored_decision_total(old_decision) == Decimal("0")


def test_move_associated_relationship_moves_total_between_summaries():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    first = DecisionEntityRelationshipFactory(decision=decision)
    second = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 140, relationship=first)

    DecisionAmountField.objects.filter(pk=field.pk).update(
        associated_relationship=second
    )

    assert_in_sync(decision, first, second)


def test_delete_amount_decrements_totals():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 90, relationship=relationship)

    field.delete()

    assert_in_sync(decision, relationship)


def test_repoint_der_entity_changes_nothing():
    from conftest import (
        AFMEntityFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    create_amount(decision, 110, relationship=relationship)
    decision_before = stored_decision_total(decision)
    relationship_before = stored_relationship_total(relationship)

    relationship.entity = AFMEntityFactory()
    relationship.save(update_fields=["entity"])

    assert stored_decision_total(decision) == decision_before
    assert stored_relationship_total(relationship) == relationship_before
    assert_in_sync(decision, relationship)


def test_merge_relationships_moves_total():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    first = DecisionEntityRelationshipFactory(decision=decision)
    second = DecisionEntityRelationshipFactory(decision=decision)
    create_amount(decision, 130, relationship=first)

    DecisionAmountField.objects.filter(associated_relationship=first).update(
        associated_relationship=second
    )
    first.delete()

    assert_in_sync(decision, second)
    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=first.id
    ).exists()


def test_counterpart_recovery_amount_creation_updates_totals():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    create_amount(decision, 160, relationship=relationship)

    assert_in_sync(decision, relationship)


def test_delete_der_with_no_amounts_deletes_summary_row():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    assert RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).exists()

    relationship.delete()

    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).exists()
    assert_decision_in_sync(decision)


def test_delete_der_after_relink_moves_totals():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    old = DecisionEntityRelationshipFactory(decision=decision)
    new = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 170, relationship=old)

    DecisionAmountField.objects.filter(pk=field.pk).update(associated_relationship=new)
    old.delete()

    assert_in_sync(decision, new)
    assert not RelationshipAmountSummary.objects.filter(relationship_id=old.id).exists()


def test_raw_sql_update_and_delete():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    field = create_amount(decision, 100, relationship=relationship)

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE core_decisionamountfield SET amount = %s, verified_amount = %s "
            "WHERE id = %s",
            [Decimal("180"), Decimal("175"), field.pk],
        )
    assert_in_sync(decision, relationship)

    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM core_decisionamountfield WHERE id = %s",
            [field.pk],
        )
    assert_in_sync(decision, relationship)


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_decision_updates_serialize_correctly():
    from conftest import DecisionFactory

    decision = DecisionFactory()
    first = create_amount(decision, 10)
    second = create_amount(decision, 20)
    barrier = threading.Barrier(2)

    def bump(field_id, new_amount):
        try:
            barrier.wait(timeout=10)
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE core_decisionamountfield SET amount = %s WHERE id = %s",
                    [Decimal(str(new_amount)), field_id],
                )
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(bump, first.pk, 100),
            pool.submit(bump, second.pk, 200),
        ]
        for future in futures:
            future.result()

    assert_decision_in_sync(decision)


def test_kae_row_never_contributes():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)

    create_amount(decision, 999, relationship=relationship, path=KAE_PATH)

    assert_in_sync(decision, relationship)
    assert stored_decision_total(decision) == Decimal("0")
    assert stored_relationship_total(relationship) == Decimal("0")


def test_zero_delta_updates_are_skipped():
    from conftest import DecisionEntityRelationshipFactory, DecisionFactory

    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    kae = create_amount(decision, 999, relationship=relationship, path=KAE_PATH)
    normal = create_amount(decision, 100, relationship=relationship)
    decision_before = stored_decision_total(decision)
    relationship_before = stored_relationship_total(relationship)

    DecisionAmountField.objects.filter(pk__in=[kae.pk, normal.pk]).update(
        source_field_name="someOtherField"
    )

    assert stored_decision_total(decision) == decision_before
    assert stored_relationship_total(relationship) == relationship_before
    assert_in_sync(decision, relationship)


def test_relationship_summary_entity_trigger_is_installed():
    assert "core_decisionentityrelationship_sync_entity" in user_triggers(
        "core_decisionentityrelationship"
    )


def test_repoint_relationship_entity_updates_summary_and_aggregates():
    from conftest import (
        AFMEntityFactory,
        DecisionEntityRelationshipFactory,
        DecisionFactory,
    )

    decision = DecisionFactory()
    old_entity = AFMEntityFactory()
    new_entity = AFMEntityFactory()
    relationship = DecisionEntityRelationshipFactory(
        decision=decision, entity=old_entity
    )
    create_amount(decision, 215500, relationship=relationship)

    summary = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )
    assert summary.entity_id == old_entity.id

    from core.models.entities import DecisionEntityRelationship

    DecisionEntityRelationship.objects.filter(pk=relationship.pk).update(
        entity=new_entity
    )

    summary.refresh_from_db()
    assert summary.entity_id == new_entity.id
    assert summary.total_amount == Decimal("215500")
    assert_relationship_in_sync(relationship)

    org_id = decision.organization_id
    assert RelationshipAmountSummary.objects.filter(
        organization_id=org_id, entity_id=new_entity.id
    ).exists()
    assert not RelationshipAmountSummary.objects.filter(
        organization_id=org_id, entity_id=old_entity.id
    ).exists()
