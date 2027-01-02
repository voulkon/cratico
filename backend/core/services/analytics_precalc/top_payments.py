"""
Pre-calculation for decisions/top-payments/ endpoint.

Two-layer design:
  compute_top_payments(…)    → pure DB query
  warm_top_payments_window(…) → calls compute + caches under exact Redis keys
"""

from datetime import date, datetime

from django.db.models import Case, DecimalField, IntegerField, Sum, Value, When

from core.constants.act_types import PAYMENT_DECISION_TYPE_UID
from core.models.decisions import Decision
from core.services.decision_projections import paginate_decisions

from ._helpers import _make_aware_start, _make_aware_end, _validate_dates, parse_date

__all__ = [
    "compute_top_payments",
    "warm_top_payments_window",
]

PAYMENT_TYPE_UID = PAYMENT_DECISION_TYPE_UID


def compute_top_payments(
    start_dt: datetime,
    end_dt: datetime,
    start_date_str: str,
    end_date_str: str,
    limit: int = 5,
    offset: int = 0,
) -> dict:
    """
    Return the highest-amount payment (Β.2.2) decisions in a date range.

    Single source of truth shared by:
      - top_payments_api            (view delegates here on cache miss)
      - warm_top_payments_window    (warmup pre-populates cache)

    Returns the same shape as ``paginate_decisions`` so the frontend can
    reuse the same rendering code as ``DecisionsSection``.

    Ranking reads the denormalized relationship summary directly: the
    summary carries ``decision_type_id`` / ``issue_date_day`` / ``decision_id``,
    so the old ``Sum(entity_relationships__amount_summary…)`` join over
    ``core_decisionentityrelationship`` (and the width-1378
    ``Bitmap Heap Scan`` + ``GROUP BY core_decision.id`` it forced) is gone.
    Only the winning page of decisions is hydrated.

    Decisions with no linked relationship have a linked total of 0 and sort
    after every ranked row; they are omitted from the summary-driven ranking
    (they could only appear on pages past the last relationship-bearing
    decision).
    """
    from core.models.amount_summaries import RelationshipAmountSummary

    start_parsed = parse_date(start_date_str)
    end_parsed = parse_date(end_date_str)

    # Decision-grain total (every payment decision in the window), no amount
    # join: the COUNT can be an index scan instead of a wide GROUP BY.
    count_qs = Decision.objects.filter(
        issue_date_day__gte=start_dt,
        issue_date_day__lte=end_dt,
        decision_type__uid=PAYMENT_TYPE_UID,
    )

    ranked_qs = RelationshipAmountSummary.objects.filter(
        decision_type_id=PAYMENT_TYPE_UID
    )
    if start_parsed:
        ranked_qs = ranked_qs.filter(issue_date_day__gte=start_parsed)
    if end_parsed:
        ranked_qs = ranked_qs.filter(issue_date_day__lte=end_parsed)
    ranked_qs = (
        ranked_qs.values("decision_id")
        .annotate(calculated_amount=Sum("total_amount"))
        .order_by("-calculated_amount", "decision_id")
    )
    rank_rows = list(ranked_qs[offset : offset + limit])
    decision_ids = [row["decision_id"] for row in rank_rows]

    if decision_ids:
        amounts = {
            row["decision_id"]: row["calculated_amount"] for row in rank_rows
        }
        amount_case = Case(
            *[When(pk=pk, then=Value(amounts[pk])) for pk in decision_ids],
            output_field=DecimalField(max_digits=15, decimal_places=2),
        )
        rank_case = Case(
            *[
                When(pk=pk, then=Value(index))
                for index, pk in enumerate(decision_ids)
            ],
            output_field=IntegerField(),
        )
        qs = (
            Decision.objects.filter(pk__in=decision_ids)
            .annotate(calculated_amount=amount_case, _top_rank=rank_case)
            .order_by("_top_rank")
        )
    else:
        qs = Decision.objects.none()

    result = paginate_decisions(
        qs,
        page=1,
        page_size=limit,
        count_qs=count_qs,
        filters={
            "start_date": start_date_str,
            "end_date": end_date_str,
            "sort_by": "amount_desc",
        },
    )

    # ``qs`` is already the exact requested slice, so paginate_decisions sees
    # it as page 1; restore the offset-based metadata the caller expects.
    total_count = result["pagination"]["total_count"]
    result["pagination"].update(
        {
            "current_page": (offset // limit) + 1 if limit else 1,
            "has_next": offset + len(decision_ids) < total_count,
            "has_previous": offset > 0,
        }
    )
    return result


def warm_top_payments_window(
    start_date_str: str,
    end_date_str: str,
    end_date: date,
    max_limit: int = 100,
    page_size: int = 5,
) -> None:
    """
    Compute top payments ONCE with a large limit, then slice into
    page_size batches and cache each one under the exact key the frontend
    will request (matching offset + limit).

    Why: the TopPaymentsSection infinite-scrolls with ``limit=5``, so the
    cache key includes both ``limit`` and ``offset``.  A single
    ``limit=max_limit`` entry never satisfies a request for
    ``limit=5&offset=10``.  By pre-slicing we cover every page the user can
    scroll to without re-running the heavy DB query; pages beyond
    ``max_limit`` fall through to the view's synchronous compute + cache
    (the query is bounded by limit/offset and cheap).
    """
    from ._warmup import cache_paginated_offset

    _validate_dates(start_date_str, end_date_str, "warm_top_payments_window")

    data = compute_top_payments(
        start_dt=_make_aware_start(parse_date(start_date_str)),
        end_dt=_make_aware_end(parse_date(end_date_str)),
        start_date_str=start_date_str,
        end_date_str=end_date_str,
        limit=max_limit,
        offset=0,
    )

    cache_paginated_offset(
        cache_prefix="top_payments",
        full_results=data["results"],
        total_count=data["pagination"]["total_count"],
        page_size=page_size,
        start_date_str=start_date_str,
        end_date_str=end_date_str,
        end_date=end_date,
        use_historical_ttl=True,
        max_limit=max_limit,
        build_page_data=lambda results, offset, page, total_pages: {
            "results": results,
            "pagination": {
                "current_page": page,
                "total_pages": total_pages,
                "total_count": data["pagination"]["total_count"],
                "has_next": (offset + page_size < len(data["results"]))
                or data["pagination"]["has_next"],
                "has_previous": page > 1,
                "page_size": page_size,
            },
            "filters": {
                "start_date": start_date_str,
                "end_date": end_date_str,
                "sort_by": "amount_desc",
            },
        },
        build_empty_data=lambda ps: {
            "results": [],
            "pagination": {
                "current_page": 1,
                "total_pages": 0,
                "total_count": 0,
                "has_next": False,
                "has_previous": False,
                "page_size": ps,
            },
            "filters": {
                "start_date": start_date_str,
                "end_date": end_date_str,
                "sort_by": "amount_desc",
            },
        },
    )
