"""Tests for ``repair_relationship_amount_summaries``.

The command repairs rows that predate the entity-sync trigger and inserts
summary rows that were missing.  All tests require PostgreSQL because the
summary rows and totals are maintained by PL/pgSQL triggers.
"""

from decimal import Decimal
from io import StringIO

import pytest
from conftest import (
    AFMEntityFactory,
    DecisionAmountFieldFactory,
    DecisionEntityRelationshipFactory,
    DecisionFactory,
)
from django.core.management import call_command

from core.models import RelationshipAmountSummary

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]


def _relationship_with_amount(amount="100"):
    decision = DecisionFactory()
    relationship = DecisionEntityRelationshipFactory(decision=decision)
    DecisionAmountFieldFactory(
        decision=decision,
        associated_relationship=relationship,
        amount=Decimal(amount),
    )
    return decision, relationship


def _patch_stats(monkeypatch):
    captured = []
    monkeypatch.setattr(
        "core.services.afm_entity_stats_service.AFMEntityStatsService.compute_entities",
        lambda self, ids: captured.append(set(ids)),
    )
    return captured


def test_fixes_stale_entity_and_is_idempotent(monkeypatch):
    _, relationship = _relationship_with_amount()
    wrong_entity = AFMEntityFactory()
    RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).update(entity_id=wrong_entity.id)

    stats = _patch_stats(monkeypatch)

    out = StringIO()
    call_command("repair_relationship_amount_summaries", stdout=out)

    summary = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )
    assert summary.entity_id == relationship.entity_id
    assert "stale_fixed': 1" in out.getvalue()
    assert stats and wrong_entity.id in stats[0]
    assert relationship.entity_id in stats[0]

    # Second run finds nothing to fix.
    second = StringIO()
    call_command("repair_relationship_amount_summaries", stdout=second)
    assert "stale_fixed': 0" in second.getvalue()
    assert "missing_inserted': 0" in second.getvalue()


def test_inserts_missing_row_and_recomputes_total(monkeypatch):
    _, relationship = _relationship_with_amount(amount="215500")
    expected_total = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    ).total_amount
    RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).delete()
    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).exists()

    _patch_stats(monkeypatch)

    out = StringIO()
    call_command("repair_relationship_amount_summaries", stdout=out)

    summary = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )
    assert summary.entity_id == relationship.entity_id
    assert summary.total_amount == expected_total
    assert "missing_inserted': 1" in out.getvalue()


def test_dry_run_writes_nothing(monkeypatch):
    _, relationship = _relationship_with_amount()
    wrong_entity = AFMEntityFactory()
    RelationshipAmountSummary.objects.filter(
        relationship_id=relationship.id
    ).update(entity_id=wrong_entity.id)

    _, missing_relationship = _relationship_with_amount()
    RelationshipAmountSummary.objects.filter(
        relationship_id=missing_relationship.id
    ).delete()

    stats = _patch_stats(monkeypatch)

    out = StringIO()
    call_command(
        "repair_relationship_amount_summaries", "--dry-run", stdout=out
    )

    stale = RelationshipAmountSummary.objects.get(
        relationship_id=relationship.id
    )
    assert stale.entity_id == wrong_entity.id
    assert not RelationshipAmountSummary.objects.filter(
        relationship_id=missing_relationship.id
    ).exists()
    assert "dry_run': True" in out.getvalue()
    assert "stale_fixed': 1" in out.getvalue()
    assert "missing_inserted': 1" in out.getvalue()
    assert stats == []


def test_limit_caps_rows(monkeypatch):
    for _ in range(2):
        _, relationship = _relationship_with_amount()
        RelationshipAmountSummary.objects.filter(
            relationship_id=relationship.id
        ).update(entity_id=relationship.entity_id + 100_000)

    _patch_stats(monkeypatch)

    out = StringIO()
    call_command(
        "repair_relationship_amount_summaries", "--limit", "1", stdout=out
    )
    assert "stale_fixed': 1" in out.getvalue()
