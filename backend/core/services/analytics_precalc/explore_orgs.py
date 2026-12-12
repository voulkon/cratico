"""
Pre-calculation for explore/organizations/ endpoint.

Two-layer design:
  compute_explore_orgs(…)    → pure DB query
  warm_explore_orgs_window(…) → calls compute + caches under exact Redis keys
"""

from datetime import date

from django.db.models import Count, Sum

from ._helpers import parse_date

__all__ = [
    "compute_explore_orgs",
    "warm_explore_orgs_window",
]


def compute_explore_orgs(
    start_date_str: str,
    end_date_str: str,
    limit: int = 6,
    offset: int = 0,
) -> dict:
    """
    Run the explore-organizations DB query and return the response dict.

    Single source of truth shared by:
      - explore_organizations_api_dev (view delegates here on cache miss)
      - warm_explore_orgs_window      (warmup pre-populates cache)

    Args:
        start_date_str: ISO date string "YYYY-MM-DD"
        end_date_str:   ISO date string "YYYY-MM-DD"
        limit:          Max number of orgs to return
        offset:         Number of orgs to skip (for infinite-scroll pagination)
    """
    from core.models.amount_summaries import RelationshipAmountSummary
    from core.models.decisions import Decision  # avoid circular import at module level
    from core.models.organizations import Organization

    start_parsed = parse_date(start_date_str)
    end_parsed = parse_date(end_date_str)

    # Two narrow aggregations instead of one multi-valued join:
    #
    #   * decision counts come from core_decision (index-only on
    #     core_dec_org_day_cover_idx), so decisions with no linked
    #     relationship are still counted;
    #   * linked totals come from the denormalized relationship summary,
    #     which already carries organization_id + issue_date_day.
    #
    # Neither query joins core_decisionentityrelationship.  The previous
    # `Sum(entity_relationships__amount_summary…)` shape hash-joined both
    # 6.4M-row tables and drove the yearly warm into multi-GB memory.
    counts_qs = Decision.objects.all()
    linked_qs = RelationshipAmountSummary.objects.all()
    if start_parsed:
        counts_qs = counts_qs.filter(issue_date_day__gte=start_parsed)
        linked_qs = linked_qs.filter(issue_date_day__gte=start_parsed)
    if end_parsed:
        counts_qs = counts_qs.filter(issue_date_day__lte=end_parsed)
        linked_qs = linked_qs.filter(issue_date_day__lte=end_parsed)

    counts = {
        row["organization_id"]: row["count"]
        for row in counts_qs.filter(organization_id__isnull=False)
        .values("organization_id")
        .annotate(count=Count("pk"))
    }
    linked_totals = {
        row["organization_id"]: row["total_amount"] or 0
        for row in linked_qs.filter(organization_id__isnull=False)
        .values("organization_id")
        .annotate(total_amount=Sum("total_amount"))
    }

    rows = [
        {
            "uid": uid,
            "count": count,
            "total_amount": linked_totals.get(uid, 0),
        }
        for uid, count in counts.items()
    ]
    # Deterministic tie-break keeps the warmed pages stable across runs.
    rows.sort(key=lambda row: (-row["count"], row["uid"]))

    has_more = len(rows) > offset + limit
    page = rows[offset : offset + limit]

    labels = dict(
        Organization.objects.filter(
            uid__in=[row["uid"] for row in page]
        ).values_list("uid", "label")
    )

    formatted = []
    for row in page:
        count = row["count"]
        total = float(row["total_amount"] or 0)
        formatted.append(
            {
                "uid": row["uid"],
                "label": labels.get(row["uid"], ""),
                "count": count,
                "total_amount": total,
                "avg_amount": total / count if count > 0 else 0,
            }
        )

    return {
        "organizations": formatted,
        "total_organizations": len(formatted),
        "has_more": has_more,
        "offset": offset,
        "limit": limit,
    }


def warm_explore_orgs_window(
    start_date_str: str,
    end_date_str: str,
    end_date: date,
    max_limit: int = 200,
    page_size: int = 6,
) -> None:
    """
    Compute explore-orgs ONCE with a large limit, then slice into
    page_size batches and cache each one under the exact key the
    frontend will request (matching offset + limit).

    Why: the cache key includes both ``limit`` and ``offset``, so a
    single ``limit=200`` cache entry would never satisfy a frontend
    request for ``limit=6&offset=12``.  By pre-slicing we cover every
    paginated request the frontend makes while infinite-scrolling —
    without re-running the heavy DB query.

    Args:
        start_date_str: ISO date string used verbatim in the cache key
        end_date_str:   ISO date string used verbatim in the cache key
        end_date:       Python date for smart TTL selection (historical vs current)
        max_limit:      How many orgs to pre-compute in one query
        page_size:      Frontend's page size — must match what the
                        OrganizationsSection sends (homepage sends limit=6)
    """
    from ._warmup import cache_paginated_offset

    data = compute_explore_orgs(start_date_str, end_date_str, limit=max_limit)

    cache_paginated_offset(
        cache_prefix="explore_orgs",
        full_results=data["organizations"],
        total_count=len(data["organizations"]),
        page_size=page_size,
        start_date_str=start_date_str,
        end_date_str=end_date_str,
        end_date=end_date,
        max_limit=max_limit,
        use_historical_ttl=True,
        log_label="explore_orgs",
        # explore_orgs uses "organizations" not "results" and has no pagination section.
        build_page_data=lambda results, offset, page, total_pages: {
            "organizations": results,
            "total_organizations": len(results),
            "has_more": (offset + page_size < len(data["organizations"]))
            or data["has_more"],
            "offset": offset,
            "limit": page_size,
        },
        build_empty_data=lambda ps: {
            "organizations": [],
            "total_organizations": 0,
            "has_more": False,
            "offset": 0,
            "limit": ps,
        },
    )
