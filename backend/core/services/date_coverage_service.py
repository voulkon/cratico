"""Deferred DateCoverage recomputation for bulk imports.

Bulk chunk storage suppresses the per-decision coverage signals (see
``core.signals``) and calls these helpers once per chunk.  A chunk holds up to
ten decisions, so each affected coverage row is recalculated with one query
instead of one COUNT per decision and per signer relation.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from core.models.decisions import Decision
from core.models.import_jobs import DateCoverage
from django.db.models import Count
from loguru import logger


@dataclass
class CoverageKeys:
    """Affected DateCoverage rows for a set of decisions."""

    org_pairs: set[tuple[date, str]] = field(default_factory=set)
    signer_pairs: set[tuple[date, str]] = field(default_factory=set)


def collect_coverage_keys_for_adas(adas: list[str]) -> CoverageKeys:
    """Return existing org and signer coverage keys for the given ADAs."""
    keys = CoverageKeys()
    if not adas:
        return keys

    for day, organization_id in (
        Decision.objects.filter(ada__in=adas, issue_date_day__isnull=False)
        .values_list("issue_date_day", "organization_id")
        .distinct()
    ):
        if organization_id:
            keys.org_pairs.add((day, organization_id))

    through = Decision.signers.through
    for day, signer_id in (
        through.objects.filter(decision__ada__in=adas)
        .values_list("decision__issue_date_day", "signer_id")
        .distinct()
    ):
        if day and signer_id:
            keys.signer_pairs.add((day, signer_id))

    return keys


def collect_coverage_keys_for_decisions(decisions) -> CoverageKeys:
    """Return org and signer coverage keys for imported Decision instances."""
    keys = CoverageKeys()
    decisions = list(decisions)
    if not decisions:
        return keys

    for decision in decisions:
        if decision.issue_date_day and decision.organization_id:
            keys.org_pairs.add((decision.issue_date_day, decision.organization_id))

    decision_ids = [decision.pk for decision in decisions]
    through = Decision.signers.through
    for day, signer_id in (
        through.objects.filter(decision_id__in=decision_ids)
        .values_list("decision__issue_date_day", "signer_id")
        .distinct()
    ):
        if day and signer_id:
            keys.signer_pairs.add((day, signer_id))

    return keys


def merge_coverage_keys(*keysets: CoverageKeys) -> CoverageKeys:
    merged = CoverageKeys()
    for keyset in keysets:
        merged.org_pairs.update(keyset.org_pairs)
        merged.signer_pairs.update(keyset.signer_pairs)
    return merged


def recompute_date_coverage(keys: CoverageKeys) -> int:
    """Recalculate DateCoverage rows for the affected keys.

    Returns the number of rows updated or created.
    """
    updated = 0

    org_by_date: dict[date, set[str]] = defaultdict(set)
    for day, organization_id in keys.org_pairs:
        org_by_date[day].add(organization_id)

    for day, organization_ids in org_by_date.items():
        counts = dict(
            Decision.objects.filter(
                issue_date_day=day,
                organization_id__in=organization_ids,
            )
            .values_list("organization_id")
            .annotate(count=Count("pk"))
        )
        for organization_id in organization_ids:
            updated += _upsert_org_coverage(
                day, organization_id, counts.get(organization_id, 0)
            )

    signer_by_date: dict[date, set[str]] = defaultdict(set)
    for day, signer_id in keys.signer_pairs:
        signer_by_date[day].add(signer_id)

    through = Decision.signers.through
    for day, signer_ids in signer_by_date.items():
        counts = dict(
            through.objects.filter(
                decision__issue_date_day=day,
                signer_id__in=signer_ids,
            )
            .values_list("signer_id")
            .annotate(count=Count("decision_id", distinct=True))
        )
        for signer_id in signer_ids:
            updated += _upsert_signer_coverage(day, signer_id, counts.get(signer_id, 0))

    return updated


def _upsert_org_coverage(day: date, organization_id: str, count: int) -> int:
    filters = {
        "date": day,
        "organization_id": organization_id,
        "unit": None,
        "signer": None,
    }
    return _upsert("organization", filters, count)


def _upsert_signer_coverage(day: date, signer_id: str, count: int) -> int:
    filters = {
        "date": day,
        "organization": None,
        "unit": None,
        "signer_id": signer_id,
    }
    return _upsert("signer", filters, count)


def _upsert(scope: str, filters: dict, count: int) -> int:
    try:
        coverage, created = DateCoverage.objects.get_or_create(
            **filters, defaults={"decision_count": count}
        )
        if not created and coverage.decision_count != count:
            coverage.decision_count = count
            coverage.save(update_fields=["decision_count", "last_updated"])
        return 1
    except DateCoverage.MultipleObjectsReturned:
        logger.warning(
            f"Multiple DateCoverage rows found for {scope} on {filters['date']}, cleaning up duplicates"
        )
        duplicates = DateCoverage.objects.filter(**filters).order_by("id")
        keeper = duplicates.first()
        keeper.decision_count = count
        keeper.save(update_fields=["decision_count", "last_updated"])
        duplicates.exclude(id=keeper.id).delete()
        return 1
