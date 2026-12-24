"""
Organization-Entity Relationship Views

This module provides endpoints for exploring relationships between organizations
and entities (vendors, companies, AFMs). These are NOT search endpoints,
but rather analytical views for understanding financial flows.

Key use cases:
- Top counterparts for an organization by amount
- Organization-entity transaction history
- Financial breakdowns by entity
"""

from django.conf import settings
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from loguru import logger
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from api.permissions import PublicReadOnly
from api.utils.request_bounds import parse_limit, parse_offset
from api.utils.date_utils import _parse_and_validate_date_range, _validate_temporal_span
from core.decorators.cache_decorator import cached_view
from core.models.entities import AFMEntity
from core.models.organizations import Organization
from core.services.financial_calculation_service import financial_service
from core.utils.performance_monitoring import monitor_query_performance


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "organization_uid",
            openapi.IN_PATH,
            description="Organization UID",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "limit",
            openapi.IN_QUERY,
            description="Number of results to return",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "offset",
            openapi.IN_QUERY,
            description="Pagination offset",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "q",
            openapi.IN_QUERY,
            description="Search counterpart entities by name",
            type=openapi.TYPE_STRING,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@cached_view(
    # "top_" keeps this under the post-import invalidation prefix.
    cache_prefix="top_org_counterparts",
    cache_params=["start_date", "end_date", "limit", "offset", "q"],
    cache_path_params=["organization_uid"],
    end_date_param="end_date",
    should_cache_fn=lambda req: not req.GET.get("q"),
    log_cache_operations=True,
)
@monitor_query_performance(operation="organization_top_counterparts")
def organization_top_counterparts_api(
    request, organization_uid
):  # Added organization_uid parameter
    """
    Get top entities (counterparts) by total amount for an organization in a date range.

    This endpoint is optimized for pagination and will be heavily cached since
    vendor interactions per day are typically low (data is mostly static).

    Use case: Show which vendors/entities received the most money from an organization
    in a given time period, with pagination for exploring all counterparts.
    """
    # Parse and validate date range
    start_date, end_date, error_response = _parse_and_validate_date_range(
        request, context_label=f"organization {organization_uid}"
    )
    if error_response:
        return error_response

    # Get pagination and search parameters
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")
    limit = parse_limit(request, 5, max=100)
    offset = parse_offset(request, 0)
    search_query = request.GET.get("q")

    try:
        # Get organization
        try:
            organization = Organization.objects.get(uid=organization_uid)
        except Organization.DoesNotExist:
            return Response(
                {"error": f"Organization with UID '{organization_uid}' not found"},
                status=404,
            )

        # Get top counterparts using financial service
        result = financial_service.get_top_counterparts_for_organization(
            organization=organization,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            offset=offset,
            search_query=search_query,
        )

        return Response(
            {
                "organization": {
                    "uid": organization.uid,
                    "label": organization.label,
                },
                "date_range": {
                    "start": start_date_str,
                    "end": end_date_str,
                },
                "results": [r.model_dump() for r in result.results],
                "pagination": {
                    "limit": limit,
                    "offset": offset,
                    "total_count": result.total_count,
                    "has_more": result.has_more,
                },
            }
        )

    except Exception as e:
        import traceback

        logger.error(f"Error in organization_top_counterparts_api: {e}")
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
            "afm",
            openapi.IN_PATH,
            description="Entity AFM",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "start_date",
            openapi.IN_QUERY,
            description="Start date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "limit",
            openapi.IN_QUERY,
            description="Number of results to return",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "offset",
            openapi.IN_QUERY,
            description="Pagination offset",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "q",
            openapi.IN_QUERY,
            description="Search organizations by name",
            type=openapi.TYPE_STRING,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@monitor_query_performance(operation="entity_top_organizations")
def entity_top_organizations_api(request, afm):
    """
    Get top organizations by total amount for an entity in a date range.

    This is the inverse of organization_top_counterparts - instead of finding
    which entities received money from an organization, this finds which
    organizations paid money to a specific entity.

    Use case: Show which organizations paid the most to a specific vendor/entity
    in a given time period, with pagination for exploring all organizations.
    """
    # Parse and validate date range
    start_date, end_date, error_response = _parse_and_validate_date_range(
        request, context_label=f"entity {afm}"
    )
    if error_response:
        return error_response

    # Get pagination and search parameters
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")
    limit = parse_limit(request, 5, max=100)
    offset = parse_offset(request, 0)
    search_query = request.GET.get("q")

    try:
        # Get entity
        try:
            entity = AFMEntity.objects.get(afm=afm)
        except AFMEntity.DoesNotExist:
            return Response({"error": f"Entity with AFM '{afm}' not found"}, status=404)

        # Get top organizations using financial service
        result = financial_service.get_top_organizations_for_entity(
            entity=entity,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            offset=offset,
            search_query=search_query,
        )

        return Response(
            {
                "entity": {
                    "afm": entity.afm,
                    "name": entity.name,
                    "entity_type": entity.entity_type,
                },
                "date_range": {
                    "start": start_date_str,
                    "end": end_date_str,
                },
                "results": [r.model_dump() for r in result.results],
                "pagination": {
                    "limit": limit,
                    "offset": offset,
                    "total_count": result.total_count,
                    "has_more": result.has_more,
                },
            }
        )

    except Exception as e:
        import traceback

        logger.error(f"Error in entity_top_organizations_api: {e}")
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
            required=True,
        ),
        openapi.Parameter(
            "end_date",
            openapi.IN_QUERY,
            description="End date (YYYY-MM-DD)",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "limit",
            openapi.IN_QUERY,
            description="Number of results to return",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "offset",
            openapi.IN_QUERY,
            description="Pagination offset",
            type=openapi.TYPE_INTEGER,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@monitor_query_performance(operation="temporal_top_relationships")
def temporal_top_relationship_pairs_api(request):
    """
    Get top organization-entity relationship pairs by total amount across all orgs/entities.

    This endpoint is for TEMPORAL EXPLORATION - it shows which Org×Entity combinations
    had the highest transaction amounts in a given date range, regardless of which
    specific organization or entity you're looking at.

    Use case: On /explore/temporal/{dates}, show the top money flows between
    any organization and any entity, allowing users to discover the biggest
    financial relationships in that time period.
    """
    # Parse and validate date range
    start_date, end_date, error_response = _parse_and_validate_date_range(
        request, context_label="temporal exploration"
    )
    if error_response:
        return error_response

    # Validate temporal span (no explicit bucket — uses TEMPORAL_MAX_SPAN_DAYS)
    span_err = _validate_temporal_span(start_date, end_date)
    if span_err:
        return span_err

    # Get pagination parameters
    start_date_str = request.GET.get("start_date")
    end_date_str = request.GET.get("end_date")
    limit = parse_limit(request, 10, max=100)
    offset = parse_offset(request, 0)

    try:
        # Get top relationship pairs using financial service
        result = financial_service.get_top_relationship_pairs(
            start_date=start_date, end_date=end_date, limit=limit, offset=offset
        )

        return Response(
            {
                "date_range": {
                    "start": start_date_str,
                    "end": end_date_str,
                },
                "results": [r.model_dump() for r in result.results],
                "pagination": {
                    "limit": limit,
                    "offset": offset,
                    "total_count": result.total_count,
                    "has_more": result.has_more,
                },
            }
        )

    except Exception as e:
        import traceback

        logger.error(f"Error in temporal_top_relationship_pairs_api: {e}")
        return Response(
            {
                "error": f"Internal server error: {str(e)}",
                "traceback": traceback.format_exc() if settings.DEBUG else None,
            },
            status=500,
        )
