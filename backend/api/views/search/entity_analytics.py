import traceback
from datetime import timedelta

from api.utils.date_utils import _parse_optional_date_range
from core.models.organizations import Organization, Signer, Unit
from core.services.decision_facets import (
    amount_sum_excluding_kae,
    decision_summary_total,
)
from core.services.feature_flag_service import use_amount_summaries
from core.services.decision_projections import (
    decision_amount_summary,
    decision_totals,
)
from core.services.financial_calculation_service import financial_service
from core.services.search_analytics_service import SearchAnalyticsService
from core.utils.performance_monitoring import monitor_query_performance
from django.conf import settings
from django.db import models

from django.utils import timezone
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework.decorators import api_view, permission_classes
from api.permissions import PublicReadOnly
from api.utils.request_bounds import parse_page, parse_page_size
from rest_framework.response import Response

from .base import get_entity_decisions_queryset, get_entity_info


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "lite",
            openapi.IN_QUERY,
            description="Return only lightweight totals and period metadata",
            type=openapi.TYPE_BOOLEAN,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@monitor_query_performance(include_context=True)
def entity_statistics_api_dev(request, entity_type, entity_id):
    """Get statistics for a specific entity using the enhanced financial service."""
    start_dt, end_dt, err = _parse_optional_date_range(request)
    if err:
        return err

    lite_mode = str(request.GET.get("lite", "")).lower() in {
        "1",
        "true",
        "yes",
        "on",
    }

    # Default to last 12 months if no dates provided
    end_date = end_dt if end_dt else timezone.now()
    start_date = start_dt if start_dt else end_date - timedelta(days=365)

    try:
        # Get entity info
        entity_info = get_entity_info(entity_type, entity_id)

        # Special handling for AFM entities using financial service
        if entity_type == "afm":
            from core.models.entities import AFMEntity

            try:
                afm_entity = AFMEntity.objects.get(afm=entity_id)

                # Lite mode: skip expensive financial_service calls, use legacy
                # queryset for cheap Count + Sum aggregates only.
                if lite_mode:
                    decisions_qs = get_entity_decisions_queryset("afm", entity_id)
                    filtered_qs = decisions_qs.filter_by_date_range(
                        start_date, end_date
                    )
                    stats = decision_totals(filtered_qs)
                    return Response(
                        {
                            "entity": entity_info,
                            "date_range": {
                                "start_date": start_date.isoformat(),
                                "end_date": end_date.isoformat(),
                            },
                            "statistics": {
                                "total_decisions": stats["total_decisions"],
                                "total_amount": stats["total_amount"],
                                "avg_amount": 0.0,
                                "unique_organizations": 0,
                                "unique_roles": 0,
                            },
                            "financial_summary": {
                                "top_organizations": [],
                            },
                            "timeline_data": [],
                            "data_source": "financial_service_lite",
                        }
                    )

                # Use financial service for comprehensive statistics
                financial_summary = financial_service.get_entity_financial_summary(
                    afm_entity, start_date=start_date, end_date=end_date
                )

                # Get timeline data for charts
                timeline_data = financial_service.get_entity_timeline_data(
                    afm_entity,
                    start_date=start_date,
                    end_date=end_date,
                    granularity="month",
                )

                return Response(
                    {
                        "entity": entity_info,
                        "date_range": {
                            "start_date": start_date.isoformat(),
                            "end_date": end_date.isoformat(),
                        },
                        "statistics": {
                            "total_decisions": financial_summary.decision_count,
                            "total_amount": float(financial_summary.total_received),
                            "avg_amount": float(financial_summary.avg_amount),
                            "unique_organizations": financial_summary.unique_organizations,
                            "unique_roles": len(financial_summary.role_breakdown),
                        },
                        "financial_summary": financial_summary.model_dump(mode="json"),
                        "timeline_data": [t.model_dump(mode="json") for t in timeline_data],
                        "data_source": "financial_service",
                    }
                )

            except AFMEntity.DoesNotExist:
                # Fall back to legacy approach if AFM entity doesn't exist
                pass

        # Legacy approach for non-AFM entities or fallback
        decisions_qs = get_entity_decisions_queryset(entity_type, entity_id)

        # Apply date filters
        filtered_qs = decisions_qs.filter_by_date_range(start_date, end_date)

        # Lightweight mode: only Count + Sum, skips Avg/Max/Min and all expensive
        # breakdown queries (financial summary, charts, recent decisions).
        if lite_mode:
            stats = decision_totals(filtered_qs)
            return Response(
                {
                    "entity": entity_info,
                    "period": {
                        "start_date": start_date.isoformat(),
                        "end_date": end_date.isoformat(),
                        "days_count": (end_date - start_date).days + 1,
                    },
                    "summary": {
                        "decisions": {
                            "total_count": stats["total_decisions"],
                            "avg_amount": 0.0,
                            "max_amount": 0.0,
                            "min_amount": 0.0,
                        },
                        "financial": {
                            "primary_amount": stats["total_amount"],
                            "kae_amount": 0.0,
                            "legacy_amount": stats["total_amount"],
                            "decisions_with_amounts": 0,
                            "decisions_with_kae": 0,
                            "total_decisions": stats["total_decisions"],
                            "discrepancy_percentage": 0.0,
                            "avg_amount": 0.0,
                            "unique_organizations": 0,
                            "has_discrepancy": False,
                        },
                        "status_breakdown": {},
                    },
                    "charts": {
                        "monthly_breakdown": [],
                        "top_decision_types": [],
                    },
                    "recent_decisions": [],
                }
            )

        # Calculate basic statistics from one grouped amount pass.  The
        # decision count stays on the parent queryset, so a multi-amount
        # decision is counted once and AVG/MIN/MAX are per-decision totals.
        stats = decision_amount_summary(filtered_qs)

        # Calculate financial summary (legacy path for non-AFM entities)
        decision_total = stats["total_amount"]
        financial_summary = {
            "primary_amount": decision_total,
            "kae_amount": 0,
            "legacy_amount": decision_total,
            "decisions_with_amounts": stats["decisions_with_amounts"],
            "decisions_with_kae": 0,
            "total_decisions": stats["total_decisions"],
            "discrepancy_percentage": 0,
            "avg_amount": stats["avg_amount"],
            "unique_organizations": filtered_qs.values("organization")
            .distinct()
            .count(),
        }

        # Monthly breakdown for charts.  Grouping the child amount table by
        # month gives correct sums; the distinct count keeps decisions that
        # carry several amount rows from being counted more than once.
        amount_expr = (
            decision_summary_total()
            if use_amount_summaries("remaining")
            else amount_sum_excluding_kae()
        )
        monthly_stats = (
            filtered_qs.values(month=models.F("issue_date_month"))
            .annotate(
                count=models.Count("id", distinct=True),
                amount=amount_expr,
            )
            .order_by("month")
        )

        # Top decision types
        top_types = (
            filtered_qs.values("decision_type__label")
            .annotate(
                count=models.Count("id", distinct=True),
                total_amount=amount_expr,
            )
            .order_by("-count")[:10]
        )

        # Status breakdown
        status_breakdown = (
            filtered_qs.values("status")
            .annotate(count=models.Count("id", distinct=True))
            .order_by("-count")
        )

        # Recent decisions
        recent_decisions = (
            filtered_qs.annotate(calculated_amount=amount_expr)
            .order_by("-issue_date_day")[:5]
            .values(
                "ada",
                "subject",
                "issue_date_day",
                "calculated_amount",
                "decision_type__label",
            )
        )

        return Response(
            {
                "entity": entity_info,
                "period": {
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "days_count": (end_date - start_date).days + 1,
                },
                "summary": {
                    "decisions": {
                        "total_count": stats["total_decisions"],
                        "avg_amount": stats["avg_amount"],
                        "max_amount": stats["max_amount"],
                        "min_amount": stats["min_amount"],
                    },
                    "financial": financial_summary,
                    "status_breakdown": {
                        item["status"]: item["count"] for item in status_breakdown
                    },
                },
                "charts": {
                    "monthly_breakdown": [
                        {
                            "month": (
                                item["month"].isoformat()
                                if hasattr(item["month"], "isoformat")
                                else str(item["month"])
                            ),
                            "count": item["count"],
                            "amount": float(item["amount"] or 0),
                        }
                        for item in monthly_stats
                    ],
                    "top_decision_types": [
                        {
                            "type": item["decision_type__label"] or "Unknown",
                            "count": item["count"],
                            "total_amount": float(item["total_amount"] or 0),
                        }
                        for item in top_types
                    ],
                },
                "recent_decisions": [
                    {
                        "ada": item["ada"],
                        "subject": item["subject"],
                        "issue_date": (
                            item["issue_date_day"].isoformat()
                            if item["issue_date_day"] else None
                        ),
                        "amount": (
                            float(item["calculated_amount"])
                            if item["calculated_amount"]
                            else None
                        ),
                        "decision_type": item["decision_type__label"],
                    }
                    for item in recent_decisions
                ],
            }
        )

    except (Organization.DoesNotExist, Signer.DoesNotExist, Unit.DoesNotExist):
        return Response({"error": "Entity not found"}, status=404)
    except Exception as e:
        return Response(
            {
                "error": f"Internal server error: {str(e)}",
                "traceback": traceback.format_exc() if settings.DEBUG else None,
            },
            status=500,
        )


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "page",
            openapi.IN_QUERY,
            description="Page number",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "page_size",
            openapi.IN_QUERY,
            description="Page size",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "q", openapi.IN_QUERY, description="Search query", type=openapi.TYPE_STRING
        ),
        openapi.Parameter(
            "status",
            openapi.IN_QUERY,
            description="Filter by status",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "sort_by",
            openapi.IN_QUERY,
            description="Sort by: recent, amount_desc, amount_asc",
            type=openapi.TYPE_STRING,
        ),
        # Add decision type filtering
        openapi.Parameter(
            "decision_types",
            openapi.IN_QUERY,
            description="Comma-separated decision type UIDs",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "min_amount",
            openapi.IN_QUERY,
            description="Minimum amount filter",
            type=openapi.TYPE_NUMBER,
        ),
        openapi.Parameter(
            "max_amount",
            openapi.IN_QUERY,
            description="Maximum amount filter",
            type=openapi.TYPE_NUMBER,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
def entity_decisions_api_dev(request, entity_type, entity_id):
    """Get paginated decisions for a specific entity"""
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")
    page = parse_page(request, 1)
    page_size = parse_page_size(request, 20, max=100)
    search_query = request.GET.get("q", "")
    status_filter = request.GET.get("status", "")
    sort_by = request.GET.get("sort_by", "recent")

    # New filters
    decision_types_str = request.GET.get("decision_types", "")
    min_amount_str = request.GET.get("min_amount", "")
    max_amount_str = request.GET.get("max_amount", "")

    # Parse decision types
    decision_type_uids = []
    if decision_types_str:
        decision_type_uids = [
            t.strip() for t in decision_types_str.split(",") if t.strip()
        ]

    # Parse amount filters
    min_amount = None
    max_amount = None
    try:
        if min_amount_str:
            min_amount = float(min_amount_str)
        if max_amount_str:
            max_amount = float(max_amount_str)
    except ValueError:
        return Response({"error": "Invalid amount format"}, status=400)

    # Parse date range via shared helper
    start_dt, end_dt, err = _parse_optional_date_range(request)
    if err:
        return err

    # Start search analytics tracking
    search_tracking = None
    if search_query:
        search_tracking = SearchAnalyticsService.log_search_start(
            query=search_query,
            search_types=["metadata", "content"],
            entity_type=entity_type,
            entity_id=entity_id,
            request=request,
            filters_applied={
                "start_date": start_date_str,
                "end_date": end_date_str,
                "status": status_filter,
                "sort_by": sort_by,
                "decision_types": decision_types_str,
                "min_amount": min_amount_str,
                "max_amount": max_amount_str,
            },
        )

    try:
        # Get decisions queryset
        decisions_qs = get_entity_decisions_queryset(entity_type, entity_id)

        # Apply all standard facets via shared helper (date, search, status,
        # decision types, amount range, sort)
        from core.services.decision_facets import apply_decision_facets
        from core.services.decision_projections import paginate_decisions

        facet_kwargs = dict(
            start_dt=start_dt,
            end_dt=end_dt,
            search_query=search_query,
            decision_type_uids=decision_type_uids,
            min_amount=min_amount,
            max_amount=max_amount,
            sort_by=sort_by,
            status_filter=status_filter,
        )
        decisions_qs = apply_decision_facets(decisions_qs, **facet_kwargs)

        # The paginator total comes from a count-only queryset, so COUNT(*)
        # does not inherit the calculated_amount annotation or its
        # amount-table join (see 01.organization-page docs).
        count_qs = apply_decision_facets(
            get_entity_decisions_queryset(entity_type, entity_id),
            count_only=True,
            **facet_kwargs,
        )

        # paginate_decisions owns the whole pagination shape: precomputed
        # count, one page query, batched relationships, one-liners, and
        # invalid amounts, plus the results/pagination/filters payload.
        response_data = paginate_decisions(
            decisions_qs,
            page=page,
            page_size=page_size,
            filters={
                "search_query": search_query,
                "status": status_filter,
                "start_date": start_date_str,
                "end_date": end_date_str,
                "sort_by": sort_by,
                "decision_types": decision_types_str,
                "min_amount": min_amount,
                "max_amount": max_amount,
            },
            count_qs=count_qs,
            counterpart_afm=(
                entity_id if entity_type == "afm" else None
            ),
        )

        # Log search completion
        if search_tracking:
            search_log = SearchAnalyticsService.log_search_complete(
                search_tracking, response_data["pagination"]["total_count"]
            )
            if search_log is not None:
                response_data["search_log_id"] = search_log.id

        return Response(response_data)

    except ValueError as e:
        return Response({"error": str(e)}, status=400)
    except Exception as e:
        return Response(
            {
                "error": f"Internal server error: {str(e)}",
                "traceback": traceback.format_exc() if settings.DEBUG else None,
            },
            status=500,
        )


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "granularity",
            openapi.IN_QUERY,
            description="Timeline granularity: day, week, month, quarter, year",
            type=openapi.TYPE_STRING,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
def entity_timeline_api_dev(request, entity_type, entity_id):
    """Get timeline data for a specific entity"""
    granularity = request.GET.get(
        "granularity", "month"
    )  # day, week, month, quarter, year

    start_dt, end_dt, err = _parse_optional_date_range(request)
    if err:
        return err

    # Default to last 12 months if no dates provided
    end_date = end_dt if end_dt else timezone.now()
    start_date = start_dt if start_dt else end_date - timedelta(days=365)

    try:
        # Get decisions queryset for the entity
        decisions_qs = get_entity_decisions_queryset(entity_type, entity_id)

        # Apply date filters
        decisions_qs = decisions_qs.filter_by_date_range(start_date, end_date)

        # Use precomputed indexed fields; week/quarter have no precomputed equivalent
        _PERIOD_FIELD = {
            "day": "issue_date_day",
            "month": "issue_date_month",
            "year": "issue_date_year",
        }
        if granularity not in _PERIOD_FIELD:
            return Response(
                {
                    "error": f"Invalid granularity: {granularity}. Supported: day, month, year"
                },
                status=400,
            )
        period_column = _PERIOD_FIELD[granularity]

        # Get timeline data.  Grouping the amount table by period directly
        # (instead of pre-annotating the parent queryset) keeps the counts
        # distinct and avoids Django nesting the aggregate in a per-amount
        # subquery.
        timeline_data = (
            decisions_qs.values(period=models.F(period_column))
            .annotate(
                count=models.Count("id", distinct=True),
                total_amount=(
                    decision_summary_total()
                    if use_amount_summaries("remaining")
                    else amount_sum_excluding_kae()
                ),
            )
            .order_by("period")
        )

        # Format results
        formatted_timeline = []
        for item in timeline_data:
            period_val = item["period"]
            period_str = (
                str(period_val)
                if granularity == "year"
                else (period_val.isoformat() if period_val else None)
            )
            count_val = item["count"] or 0
            total_val = float(item["total_amount"] or 0)
            formatted_timeline.append(
                {
                    "period": period_str,
                    "count": count_val,
                    "total_amount": total_val,
                    "avg_amount": (
                        round(total_val / count_val, 2) if count_val else 0
                    ),
                }
            )

        return Response(
            {
                "entity": {"type": entity_type, "id": entity_id},
                "timeline": formatted_timeline,
                "period": {
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "granularity": granularity,
                },
                "summary": {
                    "total_periods": len(formatted_timeline),
                    "total_decisions": sum(
                        item["count"] for item in formatted_timeline
                    ),
                    "total_amount": sum(
                        item["total_amount"] for item in formatted_timeline
                    ),
                },
            }
        )

    except (Organization.DoesNotExist, Signer.DoesNotExist, Unit.DoesNotExist):
        return Response({"error": "Entity not found"}, status=404)
    except Exception as e:
        import traceback

        return Response(
            {
                "error": f"Internal server error: {str(e)}",
                "traceback": traceback.format_exc() if settings.DEBUG else None,
            },
            status=500,
        )


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
def entity_decision_types_api_dev(request, entity_type, entity_id):
    """Get available decision types for a specific entity"""
    start_dt, end_dt, err = _parse_optional_date_range(request)
    if err:
        return err

    try:
        # Resolve entity metadata (name, type, etc.) — lightweight DB lookup
        entity_info = get_entity_info(entity_type, entity_id)

        # Get decisions queryset + apply date filter
        decisions_qs = get_entity_decisions_queryset(entity_type, entity_id)
        decisions_qs = decisions_qs.filter_by_date_range(start_dt, end_dt)

        # Use shared projection (single source of truth for the uid-grouped aggregation)
        from core.services.decision_projections import aggregate_decision_types

        result = aggregate_decision_types(decisions_qs)
        result["entity"] = entity_info
        return Response(result)

    except (Organization.DoesNotExist, Signer.DoesNotExist, Unit.DoesNotExist):
        return Response({"error": "Entity not found"}, status=404)
    except Exception as e:
        return Response(
            {
                "error": f"Internal server error: {str(e)}",
                "traceback": traceback.format_exc() if settings.DEBUG else None,
            },
            status=500,
        )


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
def entity_date_range_api_dev(request, entity_type, entity_id):
    """Get the available date range and activity overview for an entity"""
    try:
        # Resolve entity metadata (name, type, etc.) — lightweight DB lookup
        entity_info = get_entity_info(entity_type, entity_id)

        # Get decisions queryset for the entity
        decisions_qs = get_entity_decisions_queryset(entity_type, entity_id)

        # Use shared projection (single source of truth)
        from core.services.decision_projections import compute_date_range

        payment_scope = None
        if entity_type == "afm":
            payment_scope = {"afm": entity_id}
        elif entity_type == "organization":
            payment_scope = {"organization_id": entity_id}

        result = compute_date_range(
            decisions_qs,
            payment_scope=payment_scope,
        )

        # Preserve the exact response shape the frontend expects, with entity_info
        # embedded and a no-data message matching the old format.
        if not result["has_data"]:
            return Response({
                "entity": entity_info,
                "has_data": False,
                "message": (
                    "No decisions found for this entity. "
                    "Contact the administrator if you expect data to be available."
                ),
                "date_range": None,
                "activity_chart": [],
            })

        # stats are now computed inside compute_date_range — no enrichment needed
        result["entity"] = entity_info
        return Response(result)

    except (Organization.DoesNotExist, Signer.DoesNotExist, Unit.DoesNotExist):
        return Response({"error": "Entity not found"}, status=404)
    except Exception as e:
        import traceback

        return Response(
            {
                "error": f"Internal server error: {str(e)}",
                "traceback": traceback.format_exc() if settings.DEBUG else None,
            },
            status=500,
        )
