"""
Shared decision-projection layer.

A "projection" is a way to aggregate / paginate / summarise a Decision
queryset into a response dict.  Every projection function:
  - accepts a filtered, sorted queryset (+ optional extra params)
  - returns a dict suitable for wrapping in a DRF Response

Projections are source-agnostic — the caller is responsible for building
and filtering the queryset.  These functions only care about *what* to
return, not *where* the decisions came from.

Projections:
  - paginate_decisions     → paginated list with entity relationships
  - aggregate_decision_types → unique decision-type list with counts & amounts
  - compute_statistics     → summary stats (count, amount, orgs, etc.)
  - compute_date_range     → earliest/latest date + activity chart
  - compute_relationship_date_range → the same, at counterpart grain
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Optional, Sequence

from django.core.paginator import Paginator
from django.db import models
from django.db.models import Count, Exists, OuterRef, Prefetch, QuerySet, Window
from django.db.models.functions import Coalesce
from django.utils.functional import cached_property

from core.constants.act_types import PAYMENT_DECISION_TYPE_UID
from core.services.decision_facets import (
    amount_sum_excluding_kae,
    calculated_amount_expression,
    daf_effective_sum_excluding_kae,
    effective_linked_amount_sum,
    parse_sort_by,
)
from core.services.feature_flag_service import feature_flags, use_amount_summaries

# Columns the default card serializer reads; ``.only()`` keeps the wide
# DocumentExtraction columns off the list query.
DEFAULT_LIST_ONLY_FIELDS = (
    "id",
    "ada",
    "subject",
    "issue_date_day",
    "amount",
    "status",
    "document_url",
    "decision_type__uid",
    "decision_type__label",
    "organization__uid",
    "organization__label",
)


# ---------------------------------------------------------------------------
# Amount-summary read path (Tasks 08 / 20)
# ---------------------------------------------------------------------------

_SUMMARY_FIELD = "amount_summary__total_amount"


def _resolve_entity_id(*, entity_id=None, afm=None):
    if entity_id is not None:
        return entity_id
    if not afm:
        return None
    from core.models.entities import AFMEntity

    return (
        AFMEntity.objects.filter(afm=afm)
        .values_list("id", flat=True)
        .first()
    )


def payment_summary_qs(
    *,
    organization_id: Optional[str] = None,
    entity_id: Optional[int] = None,
    afm: Optional[str] = None,
    start_date=None,
    end_date=None,
):
    """Relationship-summary rows for payment (Β.2.2) decisions."""
    from core.models.amount_summaries import RelationshipAmountSummary

    qs = RelationshipAmountSummary.objects.filter(
        decision_type_id=PAYMENT_DECISION_TYPE_UID
    )
    if organization_id:
        qs = qs.filter(organization_id=organization_id)
    if afm:
        resolved_id = _resolve_entity_id(afm=afm)
        if resolved_id is None:
            return qs.none()
        entity_id = resolved_id
    if entity_id is not None:
        qs = qs.filter(entity_id=entity_id)
    if start_date is not None:
        qs = qs.filter(issue_date_day__gte=start_date)
    if end_date is not None:
        qs = qs.filter(issue_date_day__lte=end_date)
    return qs


def _payment_rollup_qs(
    *,
    organization_id=None,
    entity_id=None,
    afm=None,
    start_date=None,
    end_date=None,
):
    """Daily payment rollup rows for a page scope."""
    from core.models.payment_summaries import (
        EntityPaymentSummary,
        OrganizationPaymentSummary,
        PairPaymentSummary,
    )

    has_entity_scope = entity_id is not None or afm is not None
    resolved_entity_id = entity_id
    if afm is not None and resolved_entity_id is None:
        resolved_entity_id = _resolve_entity_id(afm=afm)

    if organization_id and has_entity_scope:
        qs = PairPaymentSummary.objects.filter(organization_id=organization_id)
        if resolved_entity_id is None:
            return qs.none()
        qs = qs.filter(entity_id=resolved_entity_id)
    elif organization_id:
        qs = OrganizationPaymentSummary.objects.filter(
            organization_id=organization_id
        )
    elif has_entity_scope:
        if resolved_entity_id is None:
            return EntityPaymentSummary.objects.none()
        qs = EntityPaymentSummary.objects.filter(entity_id=resolved_entity_id)
    else:
        return None

    if start_date is not None:
        qs = qs.filter(issue_date_day__gte=start_date)
    if end_date is not None:
        qs = qs.filter(issue_date_day__lte=end_date)
    return qs


def _summary_total(field: str = _SUMMARY_FIELD):
    """Coalesced SUM over a 1:1 summary relation (or the summary table)."""
    return Coalesce(
        models.Sum(field),
        models.Value(Decimal("0")),
        output_field=models.DecimalField(max_digits=15, decimal_places=2),
    )


def _summary_scope_from_qs(qs: QuerySet):
    """Extract ``organization + issue_date_day`` when those are the only filters.

    The hot organization date-range aggregate can then read the summary table
    directly through ``core_das_org_day_idx`` instead of scanning
    ``core_decision`` and probing one summary row per decision.  Any other
    predicate (search, type, status, amount, to-many join) returns ``None`` so
    the general summary-join path stays correct.
    """
    from django.db.models.lookups import (
        Exact,
        GreaterThan,
        GreaterThanOrEqual,
        LessThan,
        LessThanOrEqual,
    )
    from django.db.models.sql.where import WhereNode

    from core.models.decisions import Decision

    query = qs.query
    if query.is_sliced or query.distinct or query.combinator or query.annotations:
        return None

    scope = {"organization_id": None, "start_date": None, "end_date": None}

    def is_leaf(node):
        lhs = getattr(node, "lhs", None)
        target = getattr(lhs, "target", None)
        if target is None or getattr(target, "model", None) is not Decision:
            return False
        if getattr(lhs, "alias", None) != query.base_table:
            return False

        if target.name == "organization" and isinstance(node, Exact):
            scope["organization_id"] = node.rhs
            return True
        if target.name == "issue_date_day":
            if isinstance(node, (GreaterThanOrEqual, GreaterThan)):
                scope["start_date"] = node.rhs
                return True
            if isinstance(node, (LessThanOrEqual, LessThan)):
                scope["end_date"] = node.rhs
                return True
        return False

    def walk(node):
        if isinstance(node, WhereNode):
            if node.connector != "AND":
                return False
            return all(walk(child) for child in node.children)
        return is_leaf(node)

    if not walk(query.where) or scope["organization_id"] is None:
        return None
    return scope


def _summary_scope_activity(scope, period_column):
    """Activity groups straight from the summary table for an org/date scope."""
    from core.models.amount_summaries import DecisionAmountSummary

    summary_qs = DecisionAmountSummary.objects.filter(
        organization_id=scope["organization_id"]
    )
    if scope["start_date"] is not None:
        summary_qs = summary_qs.filter(issue_date_day__gte=scope["start_date"])
    if scope["end_date"] is not None:
        summary_qs = summary_qs.filter(issue_date_day__lte=scope["end_date"])

    return (
        summary_qs.annotate(period=models.F(period_column))
        .values("period")
        .annotate(
            count=models.Count("*"),
            total_amount=_summary_total("total_amount"),
        )
        .order_by("period")
    )


# ---------------------------------------------------------------------------
# Shared decision totals — no to-many fan-out, no double aggregation
# ---------------------------------------------------------------------------


def _amount_fields_for(qs: QuerySet):
    """``DecisionAmountField`` rows belonging to the decisions in ``qs``.

    Rooting the amount query at the child table keeps the parent queryset
    free of the to-many join, so neither a count nor a sum fans out.
    """
    from core.models.entities import DecisionAmountField

    return DecisionAmountField.objects.filter(
        decision_id__in=qs.order_by().values("pk")
    )


def decision_totals(qs: QuerySet) -> Dict[str, Any]:
    """Return ``total_decisions`` and ``total_amount`` for a decision qs."""
    total_decisions = qs.aggregate(n=models.Count("id", distinct=True))["n"] or 0
    total_amount = (
        _amount_fields_for(qs).aggregate(total=daf_effective_sum_excluding_kae())[
            "total"
        ]
        or 0
    )
    return {
        "total_decisions": total_decisions,
        "total_amount": float(total_amount),
    }


def decision_amount_summary(qs: QuerySet) -> Dict[str, Any]:
    """Count decisions and describe their per-decision amount spread.

    The amount pass groups the child table by decision first, so
    ``AVG``/``MIN``/``MAX`` are computed over decision totals instead of
    individual amount rows.
    """
    total_decisions = qs.aggregate(n=models.Count("id", distinct=True))["n"] or 0
    per_decision = (
        _amount_fields_for(qs)
        .values("decision_id")
        .annotate(decision_total=daf_effective_sum_excluding_kae())
    )
    stats = per_decision.aggregate(
        total_amount=models.Sum("decision_total"),
        avg_amount=models.Avg("decision_total"),
        min_amount=models.Min("decision_total"),
        max_amount=models.Max("decision_total"),
        decisions_with_amounts=models.Count("decision_id"),
    )
    return {
        "total_decisions": total_decisions,
        "total_amount": float(stats["total_amount"] or 0),
        "avg_amount": float(stats["avg_amount"] or 0),
        "min_amount": float(stats["min_amount"] or 0),
        "max_amount": float(stats["max_amount"] or 0),
        "decisions_with_amounts": stats["decisions_with_amounts"] or 0,
    }


# ---------------------------------------------------------------------------
# Batch helpers — entity relationships + calculated amounts
# ---------------------------------------------------------------------------


def build_entity_relationships_by_decision(decision_ids):
    """
    Bulk-fetch entity relationships for a list of decision IDs, grouped by
    decision id, in the same dict shape used by
    ``serialize_decision_with_entities``.
    """
    from core.models.entities import DecisionEntityRelationship

    decision_ids = list(decision_ids)
    if not decision_ids:
        return {}

    if use_amount_summaries("counterparts"):
        relationship_total = Coalesce(
            models.F("amount_summary__total_amount"),
            models.Value(Decimal("0")),
            output_field=models.DecimalField(max_digits=15, decimal_places=2),
        )
    else:
        relationship_total = effective_linked_amount_sum()

    relationships_qs = (
        DecisionEntityRelationship.objects.filter(decision_id__in=decision_ids)
        .select_related("entity")
        .annotate(total_amount=relationship_total)
    )

    relationships_by_decision: dict = {}
    grouped: dict = {}
    for rel in relationships_qs:
        key = (rel.decision_id, rel.role, rel.entity.afm)
        bucket = grouped.get(key)
        amount = rel.total_amount or Decimal("0")
        if bucket is None:
            bucket = {
                "role": rel.role,
                "entity": {
                    "afm": rel.entity.afm,
                    "name": rel.entity.name,
                    "entity_type": rel.entity.entity_type,
                },
                "total_amount": Decimal("0"),
                "occurrences": 0,
                "parent_key_paths": [],
            }
            grouped[key] = bucket
            relationships_by_decision.setdefault(rel.decision_id, []).append(bucket)
        bucket["total_amount"] += amount
        bucket["occurrences"] += 1
        if rel.parent_key_path:
            bucket["parent_key_paths"].append(rel.parent_key_path)

    for rows in relationships_by_decision.values():
        for row in rows:
            row["total_amount"] = float(row["total_amount"])
    return relationships_by_decision


def build_calculated_amounts_by_decision(decision_ids):
    """
    Bulk-compute the verified amount (sum of linked amount fields, excluding
    KAE rows) for a list of decision IDs, keyed by decision id.
    """
    from core.models.decisions import Decision

    decision_ids = list(decision_ids)
    if not decision_ids:
        return {}

    amounts_qs = (
        Decision.objects.filter(id__in=decision_ids)
        .annotate(calculated_amount=calculated_amount_expression())
        .values("id", "calculated_amount")
    )
    return {
        row["id"]: (
            float(row["calculated_amount"]) if row["calculated_amount"] else None
        )
        for row in amounts_qs
    }


def build_decision_card_context(decision_ids):
    """
    Bulk-compute the data needed to embed entity + amount info into
    decision-card payloads, grouped by decision id.

    Returns a serializer context dict:
      - entity_relationships_by_decision
      - calculated_amount_by_decision
    """
    return {
        "entity_relationships_by_decision": build_entity_relationships_by_decision(
            decision_ids
        ),
        "calculated_amount_by_decision": build_calculated_amounts_by_decision(
            decision_ids
        ),
    }


def build_one_liners_by_decision(decision_ids, prompt_kinds=None):
    """
    Bulk-fetch the default per-decision one-liner (the latest-COMPLETED
    ``DecisionOneLiner`` attempt, mirroring ``default_for_decision``) for a
    list of decision IDs, keyed by decision id.  ONE query — list endpoints
    render the one-liner under the card title with no N+1.

    ``prompt_kinds`` restricts the result to those ``OneLinerConfig`` prompt
    kinds; the budget inventory passes the same shareable allowlist as the
    runtime cache so a free cache hit is never counted as new work.

    Decisions without a completed attempt are simply absent (the frontend
    renders nothing).
    """
    from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus

    decision_ids = list(decision_ids)
    if not decision_ids:
        return {}

    rows = DecisionOneLiner.display_queryset().filter(
        decision_id__in=decision_ids,
        status=OneLinerStatus.COMPLETED,
        one_liner__isnull=False,
    )
    if prompt_kinds is not None:
        rows = rows.filter(config__prompt_kind__in=prompt_kinds)
    rows = rows.exclude(one_liner__exact="").order_by(
        "decision_id", "-completed_at", "-attempt", "-id"
    )

    one_liners_by_decision: dict = {}
    for row in rows:
        serialized = {
            "id": row.id,
            "attempt": row.attempt,
            "status": row.status,
            "one_liner": row.one_liner,
            "model": row.config.model,
            "prompt_kind": row.config.prompt_kind,
            "extraction_provider": (
                row.extraction.extraction_provider if row.extraction else None
            ),
            "cost_usd": str(row.cost_usd) if row.cost_usd is not None else None,
            "completed_at": row.completed_at,
        }
        entry = one_liners_by_decision.get(row.decision_id)
        if entry is None:
            one_liners_by_decision[row.decision_id] = {
                "one_liner": row.one_liner,
                "model": row.config.model,
                "prompt_kind": row.config.prompt_kind,
                "extraction_provider": serialized["extraction_provider"],
                "attempt": row.attempt,
                "completed_at": row.completed_at,
                "attempts": [serialized],
            }
        else:
            entry["attempts"].append(serialized)
    return one_liners_by_decision


def build_shareable_one_liners_by_decision(decision_ids):
    """``build_one_liners_by_decision`` restricted to cross-user shareable kinds."""
    from core.services.pipeline_steps.ai_call import SHAREABLE_ONE_LINER_KINDS

    return build_one_liners_by_decision(
        decision_ids, prompt_kinds=SHAREABLE_ONE_LINER_KINDS
    )


# ---------------------------------------------------------------------------
# paginate_decisions  (view=decisions)
# ---------------------------------------------------------------------------


def annotate_has_document_content(qs: QuerySet) -> QuerySet:
    """
    Annotate ``has_document_content`` without joining the extraction row.

    The serializer only needs ``bool(raw_text)``.  An ``Exists`` subquery
    returns the same value without pulling the wide ``raw_text`` /
    ``search_vector`` columns for every list row.
    """
    from core.models.document_analysis import DocumentExtraction, ProcessingStatus

    if "has_document_content" in qs.query.annotations:
        return qs

    has_content = (
        DocumentExtraction.objects.filter(
            decision=OuterRef("pk"),
            extraction_status=ProcessingStatus.COMPLETED,
        )
        .exclude(raw_text__isnull=True)
        .exclude(raw_text="")
    )
    return qs.annotate(has_document_content=Exists(has_content))


class _PrecountedPaginator(Paginator):
    """Paginator that uses a precomputed total.

    Counting the optimized list queryset would evaluate the
    ``has_document_content`` ``Exists`` subquery for every row, which cost
    about 274 ms on the organization page.  Count the unannotated queryset
    once and reuse it.
    """

    def __init__(self, object_list, per_page, total_count):
        super().__init__(object_list, per_page)
        self._total_count = total_count

    @cached_property
    def count(self):
        return self._total_count


def _prefetch_list_relations(qs: QuerySet) -> QuerySet:
    """Prefetch the per-card relations the list serializer reads.

    ``ai_analyses`` is limited to completed rows with a summary, the only
    rows the card renders, so the page costs one bounded query.  Newest
    first.
    """
    from core.models.decision_ai_analysis import (
        AnalysisStatus,
        DecisionAIAnalysis,
    )

    completed_analyses = (
        DecisionAIAnalysis.objects.filter(status=AnalysisStatus.COMPLETED)
        .exclude(summary="")
        .order_by("-created_at", "-id")
    )
    return qs.prefetch_related(
        "signers",
        Prefetch("ai_analyses", queryset=completed_analyses),
    )


def temporal_amount_rank_params(request, start_dt, end_dt):
    """Return ``(start_date, end_date, ascending)`` when a temporal amount
    sort can be served by :func:`rank_decisions_by_amount_summary`.

    Returns ``None`` when any facet narrows the decision set (search, types,
    organizations, amount range, direct-only, status, viewed) or when the
    ``decision_list`` summary phase is off.  Such a narrowing must be applied
    to ``core_decision`` before ranking, so the generic page query is used.
    """
    if start_dt is None or end_dt is None:
        return None
    if not use_amount_summaries("decision_list"):
        return None

    sort_by = parse_sort_by(request)
    if sort_by not in ("amount_desc", "amount_asc"):
        return None

    for name in (
        "q",
        "decision_types",
        "organization_ids",
        "min_amount",
        "max_amount",
        "status",
    ):
        if (request.GET.get(name) or "").strip():
            return None
    if (request.GET.get("direct_assignments_only") or "").lower() in {
        "true",
        "1",
        "yes",
    }:
        return None
    if (request.GET.get("viewed") or "").strip().lower() in {"true", "false"}:
        return None

    return start_dt.date(), end_dt.date(), sort_by == "amount_asc"


def rank_decisions_by_amount_summary(
    start_date,
    end_date,
    *,
    page: int = 1,
    page_size: int = 20,
    ascending: bool = False,
) -> tuple[list[int], int]:
    """Rank decisions by their summary total for a date window.

    Drives from the narrow ``DecisionAmountSummary`` table (one row per
    decision) instead of joining every decision in the window to its summary
    and sorting the wide ``core_decision`` rows.  The old shape read 175k
    decision rows and probed the summary PK 175k times for an 8-day temporal
    window; this scans only the summary columns and returns the page ids.

    Returns ``(ordered_decision_ids, total_count)``.  Callers must only use
    this when no other facet narrows the decision set, and only while the
    ``decision_list`` summary phase is enabled (the summary total is the
    displayed/sorted ``calculated_amount``).
    """
    from core.models.amount_summaries import DecisionAmountSummary

    summary_qs = DecisionAmountSummary.objects.filter(
        issue_date_day__gte=start_date,
        issue_date_day__lte=end_date,
    )

    # Count rides along with the ranking scan (window function) instead of a
    # second pass over the same date range.
    amount_order = "total_amount" if ascending else "-total_amount"
    offset = max(0, (page - 1) * page_size)
    rows = list(
        summary_qs.annotate(rank_total=Window(Count("decision_id")))
        .order_by(
            amount_order,
            "-issue_date_day",
            "-decision_id",
        )
        .values("decision_id", "rank_total")[offset : offset + page_size]
    )
    if rows:
        total_count = rows[0]["rank_total"]
    else:
        # Empty window, or a page past the end: fall back to a plain count so
        # the caller still gets the real total.
        total_count = summary_qs.count()

    return [row["decision_id"] for row in rows], total_count


def paginate_decisions(
    qs: QuerySet,
    page: int = 1,
    page_size: int = 20,
    *,
    serialize_fn=None,
    only_fields: Optional[tuple[str, ...]] = None,
    filters: Optional[Dict[str, Any]] = None,
    count_qs: Optional[QuerySet] = None,
    search_log_id: Optional[int] = None,
    counterpart_afm: Optional[str] = None,
    page_ids: Optional[Sequence[int]] = None,
    total_count: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Paginate a Decision queryset and return a standardised response dict.

    Includes batched entity-relationship, one-liner, amount-field, and
    AI-analysis fetching, so the page costs a constant number of queries
    regardless of page size.

    Args:
        qs: Filtered & sorted Decision queryset.
        page: 1-based page number.
        page_size: Items per page.
        serialize_fn: Optional callable(decision, entity_rels) → dict.
                      Defaults to ``serialize_decision_with_entities``.
        only_fields: Optional model-field paths to ``.only()`` on the page
                     query.  Defaults to ``DEFAULT_LIST_ONLY_FIELDS`` when
                     the default serializer is used; pass ``None`` with a
                     custom ``serialize_fn`` to load every column.
        filters: Optional dict of applied filters to echo back to the
                 frontend (search_query, status, dates, sort, etc.).
        count_qs: Optional queryset for the paginator total.  Pass a
                  queryset with the same filters but built with
                  ``apply_decision_facets(..., count_only=True)`` so the
                  COUNT does not join the amount table.  Defaults to ``qs``.
        search_log_id: Optional search-analytics log ID for click tracking.
        counterpart_afm: When the caller is scoped to a counterpart
                  (relationship/AFM entity list), expose its relationship-grain
                  total as ``counterpart_amount`` alongside the decision total.
        page_ids: Optional ordered decision ids for the exact page.  When set,
                  the caller has already resolved the page (for example from
                  ``rank_decisions_by_amount_summary``); the paginator is
                  skipped and the ids are hydrated in the given order.
                  Requires ``total_count``.
        total_count: Total matching rows when ``page_ids`` is set.

    Returns a dict with ``results``, ``pagination``, ``filters``, and
    (when present) ``search_log_id`` keys.
    """
    from api.views.search.base import serialize_decision_with_entities

    if serialize_fn is None:
        serialize_fn = serialize_decision_with_entities
        if only_fields is None:
            only_fields = DEFAULT_LIST_ONLY_FIELDS

    # Count before the list annotation: the paginator's COUNT(*) would
    # otherwise evaluate has_document_content for every row.  ``count_qs``
    # additionally keeps calculated_amount (and its amount-table join) out
    # of the count.  A caller that already resolved the page (page_ids)
    # passes the total so no count query runs at all.
    if page_ids is None:
        total_count = (count_qs if count_qs is not None else qs).count()

    # ``text_extraction`` is not joined: the page carries ``has_document_content``
    # instead, keeping the wide raw_text / search_vector columns off the SELECT.
    qs = qs.select_related("decision_type", "organization")
    qs = annotate_has_document_content(qs)
    qs = _prefetch_list_relations(qs)
    if only_fields:
        qs = qs.only(*only_fields)

    if page_ids is not None:
        if total_count is None:
            raise ValueError("total_count is required when page_ids is provided")
        page = max(1, page)
        page_size = max(1, page_size)
        page_items = list(qs.filter(pk__in=page_ids))
        order = {pk: position for position, pk in enumerate(page_ids)}
        page_items.sort(key=lambda item: order.get(item.pk, len(page_ids)))
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        has_next = page * page_size < total_count
        has_previous = page > 1
    else:
        # Ensure the queryset has deterministic ordering (Django Paginator warns
        # on unordered querysets).  Callers should have already applied a sort
        # via apply_sort / apply_decision_facets; this is a safety net.
        if not qs.query.order_by:
            qs = qs.order_by("-issue_date_day")

        paginator = _PrecountedPaginator(qs, page_size, total_count)
        page_obj = paginator.get_page(page)
        page_items = page_obj
        total_pages = paginator.num_pages
        has_next = page_obj.has_next()
        has_previous = page_obj.has_previous()

    # ── Batch-fetch entity relationships (eliminates N+1) ──────────
    decision_ids = [d.id for d in page_items]
    relationships_by_decision = build_entity_relationships_by_decision(decision_ids)

    # ── Batch-fetch per-decision one-liners (eliminates N+1) ───────
    # One bounded query per page; rendered at the top level of each item
    # dict so DecisionCard shows it without an extra fetch.
    one_liners_by_decision = build_one_liners_by_decision(decision_ids)

    # ── Batch-fetch decisions whose amount is not money ────────────
    # Their recorded amount is a counterpart AFM (ΑΦΜ) or a budget KAE,
    # excluded from every aggregation by the facet layer.  One bounded query
    # per page (page_size ids) so list endpoints never render the bogus
    # 9-figure value as a monetary amount.
    from core.models.entities import DecisionAmountField

    invalid_amount_decision_ids = set(
        DecisionAmountField.objects.filter(
            decision_id__in=decision_ids,
            invalid_amount_reason__isnull=False,
        ).values_list("decision_id", flat=True)
    )

    # Serialize
    results = []
    for decision in page_items:
        entity_rels = relationships_by_decision.get(decision.id, [])
        decision_data = serialize_fn(decision, entity_rels)

        # Include calculated_amount when available (explore queries annotate this)
        if (
            hasattr(decision, "calculated_amount")
            and decision.calculated_amount is not None
        ):
            decision_data["amount"] = float(decision.calculated_amount)

        # The recorded amount is a non-monetary value → report no amount.
        if decision.id in invalid_amount_decision_ids:
            decision_data["amount"] = None
            decision_data["has_invalid_amount"] = True

        # Explicit dual grain.  ``amount`` stays for legacy consumers.
        decision_data["decision_total_amount"] = decision_data.get("amount")
        if counterpart_afm:
            decision_data["counterpart_afm"] = counterpart_afm
            decision_data["counterpart_amount"] = round(
                sum(
                    rel.get("total_amount", 0)
                    for rel in entity_rels
                    if rel.get("entity", {}).get("afm") == counterpart_afm
                ),
                2,
            )

        if decision.organization:
            decision_data["organization"] = {
                "uid": decision.organization.uid,
                "label": decision.organization.label,
            }
        one_liner_entry = one_liners_by_decision.get(decision.id, {}) or {}
        decision_data["one_liner"] = one_liner_entry.get("one_liner")
        decision_data["one_liners"] = one_liner_entry.get("attempts", [])
        results.append(decision_data)

    result = {
        "results": results,
        "pagination": {
            "current_page": page,
            "total_pages": total_pages,
            "total_count": total_count,
            "has_next": has_next,
            "has_previous": has_previous,
            "page_size": page_size,
        },
        "filters": filters or {},
    }
    if search_log_id is not None:
        result["search_log_id"] = search_log_id
    return result


# ---------------------------------------------------------------------------
# aggregate_decision_types  (view=decision_types)
# ---------------------------------------------------------------------------


def aggregate_decision_types(qs: QuerySet) -> Dict[str, Any]:
    """
    Aggregate a Decision queryset into a list of unique decision types
    with counts and financial data.

    Groups by ``decision_type__uid`` only (NOT label), using
    ``Max(label)`` to avoid duplicate rows when the same uid has
    inconsistent labels.  This is the canonical fix for the "duplicate
    decision-type rows" bug.

    Returns ``{"decision_types": [...], "total_types": N}``.
    """
    # D3/Task 20: ``max_amount`` was per amount row and is not rendered, so the
    # projection no longer reads the amount table when the summary flag is on.
    use_summary = use_amount_summaries("date_range")
    # An amount-range facet annotates ``calculated_amount`` and fans the query
    # out one row per amount field.  Keep that path on the live aggregate so
    # its count and sum stay correct; only the unannotated path is summary-only.
    summary_only = use_summary and not qs.query.annotations
    simple_count = summary_only and not qs.query.distinct
    count_expr = (
        models.Count("*") if simple_count else models.Count("id", distinct=True)
    )
    total_expr = _summary_total() if summary_only else amount_sum_excluding_kae()

    decision_types = (
        qs.values("decision_type__uid")
        .annotate(
            count=count_expr,
            total_amount=total_expr,
            label=models.Max("decision_type__label"),
        )
        .filter(decision_type__uid__isnull=False)
        .order_by("-count")
    )

    formatted_types = []
    for dt in decision_types:
        count_val = dt["count"]
        total = float(dt["total_amount"] or 0)
        formatted_types.append(
            {
                "uid": dt["decision_type__uid"],
                "label": dt["label"],
                "count": count_val,
                "total_amount": total,
                "avg_amount": round(total / count_val, 2) if count_val else 0,
            }
        )

    return {
        "decision_types": formatted_types,
        "total_types": len(formatted_types),
    }


# ---------------------------------------------------------------------------
# compute_statistics  (view=statistics)
# ---------------------------------------------------------------------------


def compute_statistics(
    qs: QuerySet,
    start_date_str: str = "",
    end_date_str: str = "",
) -> Dict[str, Any]:
    """
    Compute summary statistics for a Decision queryset.

    Returns a dict with ``period`` and ``summary`` keys matching the
    shape expected by the frontend statistics display.

    Args:
        qs: Filtered Decision queryset.
        start_date_str, end_date_str: Original date strings for the response.
    """
    # Counting decisions needs no amount join; only the money total does.
    # ``distinct`` keeps the count correct even if a caller hands us a
    # queryset that still carries an aggregate annotation (which fans the
    # amount join out one row per amount field).
    total_decisions = (
        qs.aggregate(total_decisions=models.Count("id", distinct=True))[
            "total_decisions"
        ]
        or 0
    )
    if use_amount_summaries("date_range") and not qs.query.annotations:
        total_amount = float(
            qs.aggregate(total_amount=_summary_total())["total_amount"] or 0
        )
    else:
        total_amount = float(
            qs.aggregate(total_amount=amount_sum_excluding_kae())["total_amount"] or 0
        )

    organizations_count = qs.values("organization").distinct().count()

    return {
        "period": {
            "start_date": start_date_str,
            "end_date": end_date_str,
            "days_count": 0,
        },
        "summary": {
            "decisions": {
                "total_count": total_decisions,
                "total_amount": total_amount,
                "avg_amount": (
                    round(total_amount / total_decisions, 2) if total_decisions else 0
                ),
            },
            "financial": {
                "primary_amount": total_amount,
                "has_discrepancy": False,
                "discrepancy_percentage": 0,
            },
            "organizations_count": organizations_count,
            "status_breakdown": {},
        },
    }


# ---------------------------------------------------------------------------
# compute_date_range  (view=date_range)
# ---------------------------------------------------------------------------


def _period_columns_for_span(span_days):
    if span_days <= 31:
        return "day", "issue_date_day"
    if span_days <= 1825:
        return "month", "issue_date_month"
    return "year", "issue_date_year"


def _period_string(period_val, granularity):
    if period_val is None:
        return None
    if granularity == "year":
        return str(period_val)
    return period_val.isoformat() if hasattr(period_val, "isoformat") else str(period_val)


def _payment_chart_payload(chart_data, granularity):
    total_amount = sum(item["amount"] for item in chart_data)
    amounts = [item["amount"] for item in chart_data if item["amount"] > 0]
    return {
        "data": chart_data,
        "granularity": granularity,
        "stats": {
            "max_amount": max(amounts) if amounts else 0,
            "total_amount": total_amount,
            "periods_with_payments": len(amounts),
            "total_periods": len(chart_data),
        },
    }


def _build_payment_chart_from_summary(summary_qs, granularity, period_column):
    """Shape Β.2.2 payment amounts from relationship-summary rows."""
    rows = (
        summary_qs.annotate(period=models.F(period_column))
        .values("period")
        .annotate(total_amount=_summary_total("total_amount"))
        .order_by("period")
    )
    chart_data = []
    for item in rows:
        period_str = _period_string(item["period"], granularity)
        if period_str is None:
            continue
        amount_val = float(item["total_amount"] or 0)
        if amount_val == 0:
            continue
        chart_data.append({"period": period_str, "amount": amount_val})
    return _payment_chart_payload(chart_data, granularity)


def _build_payment_chart_from_rollup(rollup_qs, granularity):
    """Group daily rollup rows into day, month, or year buckets."""
    totals = {}
    for day, amount in rollup_qs.values_list(
        "issue_date_day", "total_amount"
    ):
        if day is None:
            continue
        amount_val = amount or Decimal("0")
        if amount_val == 0:
            continue
        if granularity == "day":
            key = day
        elif granularity == "month":
            key = day.replace(day=1)
        else:
            key = day.year
        totals[key] = totals.get(key, Decimal("0")) + amount_val

    chart_data = []
    for key in sorted(totals):
        period_str = _period_string(key, granularity)
        if period_str is not None:
            chart_data.append(
                {"period": period_str, "amount": float(totals[key])}
            )
    return _payment_chart_payload(chart_data, granularity)


def _build_payment_chart(payment_scope, granularity, period_column):
    if not payment_scope:
        return None
    scope_kwargs = {
        "organization_id": payment_scope.get("organization_id"),
        "entity_id": payment_scope.get("entity_id"),
        "afm": payment_scope.get("afm"),
        "start_date": payment_scope.get("start_date"),
        "end_date": payment_scope.get("end_date"),
    }
    if feature_flags.is_enabled("USE_PAYMENT_SUMMARIES"):
        rollup_qs = _payment_rollup_qs(**scope_kwargs)
        if rollup_qs is None:
            return None
        return _build_payment_chart_from_rollup(rollup_qs, granularity)
    summary_qs = payment_summary_qs(**scope_kwargs)
    return _build_payment_chart_from_summary(
        summary_qs, granularity, period_column
    )


def _build_date_range_response(
    earliest,
    latest,
    granularity,
    period_column,
    activity_data,
    payment_scope=None,
):
    """Shape the shared date-range response from grouped activity rows."""
    span_days = (latest - earliest).days
    chart_data = []
    total_amount_decimal = 0
    total_decisions = 0
    for item in activity_data:
        period_str = _period_string(item["period"], granularity)
        amount_val = item["total_amount"] or 0
        total_amount_decimal += amount_val
        total_decisions += item["count"] or 0
        chart_data.append(
            {
                "period": period_str,
                "count": item["count"],
                "amount": float(amount_val),
            }
        )
    total_amount = float(total_amount_decimal)

    amounts = [item["amount"] for item in chart_data if item["amount"] > 0]
    counts = [item["count"] for item in chart_data]
    chart_stats = {
        "max_amount": max(amounts) if amounts else 0,
        "max_count": max(counts) if counts else 0,
        "avg_amount": sum(amounts) / len(amounts) if amounts else 0,
        "avg_count": sum(counts) / len(counts) if counts else 0,
        "periods_with_activity": len([c for c in counts if c > 0]),
        "total_periods": len(chart_data),
    }

    payments_chart = _build_payment_chart(
        payment_scope, granularity, period_column
    )

    return {
        "has_data": True,
        "date_range": {
            "earliest": (
                earliest.isoformat()
                if hasattr(earliest, "isoformat")
                else str(earliest)
            ),
            "latest": (
                latest.isoformat() if hasattr(latest, "isoformat") else str(latest)
            ),
            "span_days": span_days,
            "recommended_granularity": granularity,
        },
        "summary": {
            "total_decisions": total_decisions,
            "total_amount": total_amount,
            "avg_daily_decisions": round(total_decisions / max(span_days, 1), 2),
            "avg_daily_amount": round(total_amount / max(span_days, 1), 2),
        },
        "activity_chart": {
            "data": chart_data,
            "granularity": granularity,
            "stats": chart_stats,
        },
        "payments_chart": payments_chart,
    }


def compute_date_range(
    qs: QuerySet,
    payment_scope: Optional[dict] = None,
) -> Dict[str, Any]:
    """
    Compute date-range metadata and activity-chart data for a Decision
    queryset.

    Returns ``has_data``, ``date_range``, ``summary``, ``activity_chart``,
    and ``payments_chart`` keys.  ``payment_scope`` describes the page scope
    (organization_id, entity_id/afm, optional date bounds); when provided, the
    response includes the Β.2.2 payment timeline for the slider overview.
    """
    from django.db import models as dj_models

    # Only the date bounds are needed here, and they live in the
    # ``(organization, issue_date_day)`` index.  Keeping the aggregate to
    # MIN/MAX lets Postgres answer it with an index-only scan instead of
    # fetching the decision heap (which ``COUNT(id)`` forces).
    date_bounds = qs.aggregate(
        earliest_date=dj_models.Min("issue_date_day"),
        latest_date=dj_models.Max("issue_date_day"),
    )

    if not date_bounds["earliest_date"]:
        return {
            "has_data": False,
            "message": "No decisions found.",
            "date_range": None,
            "activity_chart": [],
            "payments_chart": None,
        }

    earliest = date_bounds["earliest_date"]
    latest = date_bounds["latest_date"]
    span_days = (latest - earliest).days

    granularity, period_column = _period_columns_for_span(span_days)

    # Activity data.  With the summary flag on, the hot organization scope
    # (org + optional date range, nothing else) reads the summary table
    # directly via core_das_org_day_idx; every other unannotated shape joins
    # the 1:1 summary by decision PK.  Neither path touches the amount table.
    #
    # With the flag off — or with an amount-range facet, which annotates the
    # queryset and fans out the amount join — this stays live.  The chart
    # totals are derived from the groups instead of a second aggregate:
    # every decision falls in exactly one period.
    use_summary = use_amount_summaries("date_range") and not qs.query.annotations
    summary_scope = _summary_scope_from_qs(qs) if use_summary else None
    if summary_scope is not None:
        activity_data = _summary_scope_activity(summary_scope, period_column)
    elif use_summary:
        activity_data = (
            qs.annotate(period=dj_models.F(period_column))
            .values("period")
            .annotate(
                count=dj_models.Count("id"),
                total_amount=_summary_total(),
            )
            .order_by("period")
        )
    else:
        activity_data = (
            qs.annotate(period=dj_models.F(period_column))
            .values("period")
            .annotate(
                count=dj_models.Count("id", distinct=True),
                total_amount=amount_sum_excluding_kae(),
            )
            .order_by("period")
        )

    return _build_date_range_response(
        earliest,
        latest,
        granularity,
        period_column,
        activity_data,
        payment_scope,
    )


# ---------------------------------------------------------------------------
# relationship page — counterpart grain (Tasks 11 / 21)
# ---------------------------------------------------------------------------


def relationship_summary_qs(afm: str, org_uid: str) -> QuerySet:
    """Summary rows for one AFM↔organization pair.

    Resolves the entity id once, then ``core_ras_org_entity_day_idx`` drives
    every pair aggregate without touching DER or ``core_decision``.
    """
    from core.models.amount_summaries import RelationshipAmountSummary
    from core.models.entities import AFMEntity

    entity_id = AFMEntity.objects.filter(afm=afm).values_list("id", flat=True).first()
    if entity_id is None:
        return RelationshipAmountSummary.objects.none()
    return RelationshipAmountSummary.objects.filter(
        organization_id=org_uid,
        entity_id=entity_id,
    )


def compute_relationship_date_range(
    summary_qs: QuerySet,
    payment_scope: Optional[dict] = None,
) -> Dict[str, Any]:
    """Date-range/activity chart from relationship-summary rows only."""
    date_bounds = summary_qs.aggregate(
        earliest_date=models.Min("issue_date_day"),
        latest_date=models.Max("issue_date_day"),
    )
    if not date_bounds["earliest_date"]:
        return {
            "has_data": False,
            "message": "No decisions found.",
            "date_range": None,
            "activity_chart": [],
            "payments_chart": None,
        }

    earliest = date_bounds["earliest_date"]
    latest = date_bounds["latest_date"]
    span_days = (latest - earliest).days

    granularity, period_column = _period_columns_for_span(span_days)

    activity_data = (
        summary_qs.annotate(period=models.F(period_column))
        .values("period")
        .annotate(
            count=models.Count("decision_id", distinct=True),
            total_amount=_summary_total("total_amount"),
        )
        .order_by("period")
    )
    return _build_date_range_response(
        earliest,
        latest,
        granularity,
        period_column,
        activity_data,
        payment_scope,
    )


def aggregate_relationship_decision_types(summary_qs: QuerySet) -> Dict[str, Any]:
    """Decision-type breakdown from relationship-summary rows only."""
    from core.models.types import ActType

    rows = list(
        summary_qs.filter(decision_type_id__isnull=False)
        .values("decision_type_id")
        .annotate(
            count=models.Count("decision_id", distinct=True),
            total_amount=_summary_total("total_amount"),
        )
        .order_by("-count")
    )

    labels = dict(
        ActType.objects.filter(
            uid__in=[row["decision_type_id"] for row in rows]
        ).values_list("uid", "label")
    )

    formatted_types = []
    for row in rows:
        count_val = row["count"]
        total = float(row["total_amount"] or 0)
        formatted_types.append(
            {
                "uid": row["decision_type_id"],
                "label": labels.get(row["decision_type_id"]),
                "count": count_val,
                "total_amount": total,
                "avg_amount": round(total / count_val, 2) if count_val else 0,
            }
        )

    return {
        "decision_types": formatted_types,
        "total_types": len(formatted_types),
    }


def relationship_totals(summary_qs: QuerySet) -> Dict[str, Any]:
    """Totals for a relationship-scoped summary queryset."""
    from core.models.amount_summaries import DecisionAmountSummary

    stats = summary_qs.aggregate(
        total_decisions=models.Count("decision_id", distinct=True),
        relationship_amount_total=_summary_total("total_amount"),
        decisions_with_amounts=models.Count(
            "decision_id",
            distinct=True,
            filter=models.Q(total_amount__gt=0),
        ),
    )
    decision_total = (
        DecisionAmountSummary.objects.filter(
            decision_id__in=summary_qs.values("decision_id")
        ).aggregate(total=models.Sum("total_amount"))["total"]
        or 0
    )
    return {
        "total_decisions": stats["total_decisions"] or 0,
        "total_amount": float(stats["relationship_amount_total"] or 0),
        "decision_total_amount": float(decision_total),
        "decisions_with_amounts": stats["decisions_with_amounts"] or 0,
    }
