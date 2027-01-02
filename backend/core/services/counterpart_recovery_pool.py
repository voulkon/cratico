"""
Indexed candidate-pool enumeration for counterpart recovery.

Shared by the read-only audit command and the backfill job.  Instead of joining
and sorting the whole relationship table (which times out on prod-sized
databases), the pool is found in two cheap steps:

1. Build the org-VAT <-> entity-AFM self-match map from the small organization
   table and the entity catalogue (``build_self_match_maps``).
2. Query ``DecisionEntityRelationship`` with the composite
   ``(decision_id, entity_id, ...)`` index, filtering on those entity/org ids
   and streaming in ``decision_id`` order so PostgreSQL can stop early
   (``coarse_candidate_ids`` / ``resolve_priority_candidates``).

Priority ordering for the backfill job uses the self relationship's
``RelationshipAmountSummary.total_amount`` (falling back to the decision's
amount), then the decision's publication date, then id.
"""

from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from typing import Iterable

from core.models.amount_summaries import RelationshipAmountSummary
from core.models.counterpart_recovery import (
    CounterpartRecoveryAttempt,
    RecoveryStatus,
)
from core.models.entities import (
    AFMEntity,
    DecisionEntityRelationship,
    EntityRole,
)
from core.models.organizations import Organization
from core.services.text_processes.afm import normalize_afm
from django.db.models import ExpressionWrapper, F, IntegerField
from django.utils import timezone

ORDER_BY_CHOICES = ("value_recent", "recent_value", "value", "recent")

# Ignore tiny decisions: they dominate the recent pool, almost never carry a
# useful counterpart AFM, and waste document downloads/OCR/DB storage.
DEFAULT_MIN_RECOVERY_AMOUNT = Decimal("100.00")
MIN_RECOVERY_AMOUNT_ENV = "COUNTERPART_RECOVERY_MIN_AMOUNT"


def min_recovery_amount() -> Decimal:
    """Configured minimum amount (EUR) for recovery candidates."""
    raw = os.environ.get(MIN_RECOVERY_AMOUNT_ENV)
    if raw is None or not str(raw).strip():
        return DEFAULT_MIN_RECOVERY_AMOUNT
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        return DEFAULT_MIN_RECOVERY_AMOUNT
    return value if value > 0 else Decimal("0")


def normalize_org_vat(value) -> str | None:
    """Digit-only, plausible org VAT, matching ``collect_org_afm``."""
    afm = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not afm or len(set(afm)) <= 1:
        return None
    return afm


def merge_org_uids(org_uid=None, org_uids: Iterable[str] | str | None = None):
    """Normalize ``org_uid`` / ``org_uids`` (comma-separated or iterable)."""
    values: list[str] = []
    if org_uid:
        values.append(str(org_uid))
    if org_uids:
        items = [org_uids] if isinstance(org_uids, str) else list(org_uids)
        for item in items:
            if not item:
                continue
            values.extend(part.strip() for part in str(item).split(",") if part.strip())
    deduped = list(dict.fromkeys(values))
    return deduped or None


def normalize_uid_list(values: Iterable[str] | str | None) -> list[str]:
    """Normalize a uid filter (comma-separated string or iterable)."""
    if not values:
        return []
    items = [values] if isinstance(values, str) else list(values)
    normalized: list[str] = []
    for item in items:
        if not item:
            continue
        normalized.extend(part.strip() for part in str(item).split(",") if part.strip())
    return list(dict.fromkeys(normalized))


def build_self_match_maps(org_uids: Iterable[str] | None = None):
    """Map each org uid to the entity ids whose AFM matches its VAT.

    Semantics mirror ``CounterpartRecoveryService.get_candidates``
    (``collect_org_afm`` + ``normalize_afm`` + ``is_self_counterpart``):
    normalized entity AFMs are 9 digits, so an exact 9-digit org VAT matches
    exactly and an 8-digit (truncated) org VAT matches by 8-digit prefix.
    """
    orgs_qs = Organization.objects.exclude(vat_number__isnull=True)
    if org_uids is not None:
        org_uids = list(org_uids)
        if not org_uids:
            return {}, [], []
        orgs_qs = orgs_qs.filter(uid__in=org_uids)

    org_by_afm: dict[str, set[str]] = defaultdict(set)
    for uid, vat_number in orgs_qs.values_list("uid", "vat_number").iterator(
        chunk_size=2000
    ):
        afm = normalize_org_vat(vat_number)
        if afm:
            org_by_afm[afm].add(uid)

    entity_ids_by_afm: dict[str, set[int]] = defaultdict(set)
    entity_ids_by_prefix8: dict[str, set[int]] = defaultdict(set)
    for entity_id, afm in AFMEntity.objects.values_list("id", "afm").iterator(
        chunk_size=5000
    ):
        normalized = normalize_afm(afm)
        if not normalized:
            continue
        entity_ids_by_afm[normalized].add(entity_id)
        # ``normalize_afm`` only returns 9-digit values, so a truncated org
        # VAT can only be an 8-digit prefix.
        if len(normalized) > 8:
            entity_ids_by_prefix8[normalized[:8]].add(entity_id)

    entity_ids_by_org: dict[str, set[int]] = defaultdict(set)
    for org_afm, uids in org_by_afm.items():
        if len(org_afm) == 9:
            matched = entity_ids_by_afm.get(org_afm)
        elif len(org_afm) == 8:
            matched = entity_ids_by_prefix8.get(org_afm)
        else:
            matched = None
        if not matched:
            continue
        for uid in uids:
            entity_ids_by_org[uid].update(matched)

    all_entity_ids = sorted(
        {eid for eids in entity_ids_by_org.values() for eid in eids}
    )
    all_org_uids = sorted(entity_ids_by_org)
    return entity_ids_by_org, all_entity_ids, all_org_uids


def coarse_candidate_ids(
    *,
    all_entity_ids,
    all_org_uids,
    since_id=None,
    imported_since=None,
    imported_until=None,
    every=1,
    limit=None,
):
    """Return up to *limit* candidate decision ids in ascending order.

    Uses the composite ``(decision_id, entity_id, ...)`` index so the database
    streams relationship rows by ``decision_id`` and stops early.  ``org``-role
    rows point at the issuing organization itself, not a counterpart (the
    importer skips them), so they are excluded here.
    """
    if not all_entity_ids or not all_org_uids:
        return []
    queryset = (
        DecisionEntityRelationship.objects.filter(
            entity_id__in=all_entity_ids,
            decision__organization_id__in=all_org_uids,
        )
        .exclude(role=EntityRole.ORGANIZATION)
        .order_by("decision_id")
    )
    if since_id is not None:
        queryset = queryset.filter(decision_id__gt=since_id)
    if imported_since is not None:
        queryset = queryset.filter(decision__created_at__gte=imported_since)
    if imported_until is not None:
        queryset = queryset.filter(decision__created_at__lt=imported_until)
    if every > 1:
        queryset = queryset.annotate(
            _sample_mod=ExpressionWrapper(
                F("decision_id") % every, output_field=IntegerField()
            )
        ).filter(_sample_mod=0)
    queryset = queryset.values_list("decision_id", flat=True).distinct()
    if limit:
        queryset = queryset[:limit]
    return list(queryset)


@dataclass(frozen=True)
class CandidatePriority:
    decision_id: int
    priority_value: Decimal
    priority_date: datetime | None


def _date_timestamp(value: datetime | None) -> float:
    if value is None:
        return float("-inf")
    if timezone.is_naive(value):
        value = timezone.make_aware(value, dt_timezone.utc)
    return value.timestamp()


def _sort_key(item: CandidatePriority, order_by: str):
    value = item.priority_value or Decimal("0")
    date_ts = _date_timestamp(item.priority_date)
    if order_by == "value_recent":
        return (-value, -date_ts, -item.decision_id)
    if order_by == "recent_value":
        return (-date_ts, -value, -item.decision_id)
    if order_by == "value":
        return (-value, -item.decision_id)
    if order_by == "recent":
        return (-date_ts, -item.decision_id)
    raise ValueError(f"Unknown order_by: {order_by}")


def resolve_priority_candidates(
    *,
    imported_since=None,
    imported_until=None,
    org_uid=None,
    org_uids=None,
    since_id=None,
    order_by: str = "value_recent",
    limit: int | None = None,
    min_amount: Decimal | None = None,
    decision_type_uids: Iterable[str] | str | None = None,
    exclude_decision_type_uids: Iterable[str] | str | None = None,
) -> list[CandidatePriority]:
    """Resolve the repairable pool and order it for the backfill job.

    Each candidate is confirmed to link to one of *its own* org's self entities
    with a non-``org`` role and to have an active (non-``APPLIED``-suppressed)
    self relationship.  Priority value is the higher of the self relationships'
    summed ``RelationshipAmountSummary.total_amount`` and the decision's
    ``amount``; priority date is ``publish_timestamp`` (falling back to
    ``issue_date`` then ``created_at``).

    ``decision_type_uids`` / ``exclude_decision_type_uids`` filter on
    ``Decision.decision_type_id`` (the ActType uid) in SQL.
    """
    if order_by not in ORDER_BY_CHOICES:
        raise ValueError(f"Unknown order_by: {order_by}")
    threshold = min_recovery_amount() if min_amount is None else min_amount
    include_types = normalize_uid_list(decision_type_uids)
    exclude_types = normalize_uid_list(exclude_decision_type_uids)

    org_filter = merge_org_uids(org_uid, org_uids)
    entity_ids_by_org, all_entity_ids, all_org_uids = build_self_match_maps(org_filter)
    if not all_entity_ids:
        return []

    # Resolve one issuing organization at a time.  A single all-org
    # ``entity_id IN (...) AND organization_id IN (...)`` query scans enough
    # of the relationship table to exceed the 30s role statement_timeout in
    # production; the per-org queries stay on the (entity, role) index and are
    # individually cheap.
    candidates: dict[int, dict] = {}
    for org_uid_value in sorted(entity_ids_by_org):
        org_entity_ids = sorted(entity_ids_by_org[org_uid_value])
        if not org_entity_ids:
            continue
        queryset = DecisionEntityRelationship.objects.filter(
            entity_id__in=org_entity_ids,
            decision__organization_id=org_uid_value,
        ).exclude(role=EntityRole.ORGANIZATION)
        if include_types:
            queryset = queryset.filter(decision__decision_type_id__in=include_types)
        if exclude_types:
            queryset = queryset.exclude(decision__decision_type_id__in=exclude_types)
        if imported_since is not None:
            queryset = queryset.filter(decision__created_at__gte=imported_since)
        if imported_until is not None:
            queryset = queryset.filter(decision__created_at__lt=imported_until)
        if since_id is not None:
            queryset = queryset.filter(decision_id__gt=since_id)

        rows = queryset.values_list(
            "id",
            "decision_id",
            "entity_id",
            "decision__organization_id",
            "decision__amount",
            "decision__publish_timestamp",
            "decision__issue_date",
            "decision__created_at",
            "entity__afm",
        ).iterator(chunk_size=5000)

        for (
            rel_id,
            decision_id,
            entity_id,
            row_org_uid,
            decision_amount,
            publish_timestamp,
            issue_date,
            created_at,
            entity_afm,
        ) in rows:
            if row_org_uid != org_uid_value or entity_id not in org_entity_ids:
                continue
            normalized_entity_afm = normalize_afm(entity_afm)
            if not normalized_entity_afm:
                continue
            info = candidates.get(decision_id)
            if info is None:
                info = {
                    "rels": [],
                    "amount": decision_amount,
                    "date": publish_timestamp or issue_date or created_at,
                }
                candidates[decision_id] = info
            info["rels"].append((rel_id, normalized_entity_afm))

    if not candidates:
        return []

    recovered_by_decision: dict[int, set[str]] = defaultdict(set)
    candidate_ids = list(candidates)
    for start in range(0, len(candidate_ids), 5000):
        chunk = candidate_ids[start : start + 5000]
        for decision_id, original_afm in CounterpartRecoveryAttempt.objects.filter(
            decision_id__in=chunk,
            status=RecoveryStatus.APPLIED,
            original_afm__isnull=False,
        ).values_list("decision_id", "original_afm"):
            if original_afm:
                recovered_by_decision[decision_id].add(original_afm)

    active: dict[int, list[tuple[int, str]]] = {}
    for decision_id, info in candidates.items():
        recovered = recovered_by_decision.get(decision_id, set())
        active_rels = [
            (rel_id, afm) for rel_id, afm in info["rels"] if afm not in recovered
        ]
        if active_rels:
            active[decision_id] = active_rels

    if not active:
        return []

    rel_to_decision: dict[int, int] = {}
    for decision_id, rels in active.items():
        for rel_id, _afm in rels:
            rel_to_decision[rel_id] = decision_id
    summary_totals: dict[int, Decimal] = defaultdict(Decimal)
    rel_ids = list(rel_to_decision)
    for start in range(0, len(rel_ids), 5000):
        chunk = rel_ids[start : start + 5000]
        for rel_id, total_amount in RelationshipAmountSummary.objects.filter(
            relationship_id__in=chunk
        ).values_list("relationship_id", "total_amount"):
            if total_amount is not None:
                summary_totals[rel_to_decision[rel_id]] += total_amount

    results: list[CandidatePriority] = []
    for decision_id in active:
        info = candidates[decision_id]
        decision_amount = info["amount"] or Decimal("0")
        linked_total = summary_totals.get(decision_id, Decimal("0"))
        priority_value = max(linked_total, decision_amount)
        if threshold and priority_value < threshold:
            continue
        results.append(
            CandidatePriority(
                decision_id=decision_id,
                priority_value=priority_value,
                priority_date=info["date"],
            )
        )

    results.sort(key=lambda item: _sort_key(item, order_by))
    if limit:
        results = results[:limit]
    return results
