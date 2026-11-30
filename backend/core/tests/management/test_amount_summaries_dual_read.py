"""Tests for the sampled, off-request dual-read runner."""

from decimal import Decimal
from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command

from core.management.commands.dual_read_amount_summaries import (
    DUAL_READ_METRICS_CACHE_KEY,
)
from core.models import DecisionAmountSummary

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]


@pytest.fixture(autouse=True)
def clear_dual_read_metrics():
    cache.delete(DUAL_READ_METRICS_CACHE_KEY)
    yield
    cache.delete(DUAL_READ_METRICS_CACHE_KEY)


def _seed_drift():
    from conftest import DecisionAmountFieldFactory, DecisionFactory

    decision = DecisionFactory()
    DecisionAmountFieldFactory(
        decision=decision,
        amount=Decimal("100"),
        verified_amount=None,
        invalid_amount_reason=None,
        parent_key_path="sponsor[0].expenseAmount",
    )
    call_command("backfill_amount_summaries", "--sleep", "0", stdout=StringIO())
    DecisionAmountSummary.objects.filter(decision_id=decision.id).update(
        total_amount=999
    )
    return decision


def test_dual_read_runs_validation_and_records_metrics():
    decision = _seed_drift()
    output = StringIO()

    call_command(
        "dual_read_amount_summaries",
        sample_size=0,
        mismatch_limit=5,
        stdout=output,
    )

    metrics = cache.get(DUAL_READ_METRICS_CACHE_KEY)
    assert metrics is not None
    assert metrics["decision_mismatches"] == 1
    assert metrics["total_mismatches"] == 1
    assert metrics["parent_ids"] == [decision.id]
    assert metrics["recorded_at"]
    assert metrics["sample_size"] == 0
    assert f"parent_ids=[{decision.id}]" in output.getvalue()


def test_dual_read_records_zero_drift():
    from conftest import DecisionFactory

    DecisionFactory()
    output = StringIO()

    call_command("dual_read_amount_summaries", sample_size=0, stdout=output)

    metrics = cache.get(DUAL_READ_METRICS_CACHE_KEY)
    assert metrics["total_mismatches"] == 0
    assert metrics["parent_ids"] == []


def test_dual_read_can_fail_on_drift():
    from django.core.management.base import CommandError

    _seed_drift()

    with pytest.raises(CommandError):
        call_command(
            "dual_read_amount_summaries",
            sample_size=0,
            fail_on_drift=True,
            stdout=StringIO(),
        )

    # Metrics are still recorded before the non-zero exit.
    assert cache.get(DUAL_READ_METRICS_CACHE_KEY)["total_mismatches"] == 1


def test_dual_read_does_not_fail_requests(client):
    _seed_drift()

    before = client.get("/api/version/")
    call_command("dual_read_amount_summaries", sample_size=0, stdout=StringIO())
    after = client.get("/api/version/")

    assert before.status_code == after.status_code == 200
    before_payload = before.json()
    after_payload = after.json()
    before_payload.pop("timestamp", None)
    after_payload.pop("timestamp", None)
    assert before_payload == after_payload
