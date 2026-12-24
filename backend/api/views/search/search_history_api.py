"""
Search History API Endpoints

This module contains all API endpoints related to user search behavior tracking:
- Personal search history
- Recent search queries
- Recently visited items
- Search selection tracking
- History clearing
"""

from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from api.permissions import PublicReadOnly
from api.utils.common import get_client_ip
from api.utils.search_history import (
    ANON_COOKIE_NAME,
    get_anonymous_history_id,
    get_history_owner,
    validate_track_selection_payload,
    with_search_history_identity,
)
from api.utils.search_history_rate_limit import (
    check_search_history_track_rate_limit,
)
from core.services.search_history_service import SearchHistoryService


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "limit",
            openapi.IN_QUERY,
            description="Maximum number of history items",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "offset",
            openapi.IN_QUERY,
            description="Offset for pagination",
            type=openapi.TYPE_INTEGER,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@with_search_history_identity
def personal_search_history_api(request):
    """
    Get personal search history for the current user or signed anonymous session.

    Returns recent searches in chronological order (newest first).
    Authenticated users only see their own user-scoped history.
    """
    limit = max(1, min(int(request.GET.get("limit", 20)), 100))
    offset = max(0, int(request.GET.get("offset", 0)))

    service = SearchHistoryService()
    user_id, anon_id = get_history_owner(request, create_anonymous=True)

    if user_id:
        history = service.get_user_history(user_id, limit=limit, offset=offset)
    elif anon_id:
        history = service.get_anon_history(anon_id, limit=limit, offset=offset)
    else:
        history = []

    stats = service.get_history_stats(user_id=user_id, anon_id=anon_id)

    return Response(
        {
            "history": history,
            "count": len(history),
            "limit": limit,
            "offset": offset,
            "stats": stats,
            "user_authenticated": request.user.is_authenticated,
        }
    )


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "limit",
            openapi.IN_QUERY,
            description="Maximum number of queries",
            type=openapi.TYPE_INTEGER,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@with_search_history_identity
def recent_search_queries_api(request):
    """
    Get recent search query strings (for autocomplete/suggestions).

    Returns only the query strings (deduplicated) from the caller's own scope.
    """
    limit = max(1, min(int(request.GET.get("limit", 10)), 50))

    service = SearchHistoryService()
    user_id, anon_id = get_history_owner(request, create_anonymous=True)

    queries = service.get_recent_queries(
        user_id=user_id, anon_id=anon_id, limit=limit, unique=True
    )

    return Response(
        {
            "queries": queries,
            "count": len(queries),
        }
    )


@swagger_auto_schema(
    method="delete",
    operation_description="Delete a single item from search history by timestamp",
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=["timestamp"],
        properties={
            "timestamp": openapi.Schema(
                type=openapi.TYPE_NUMBER,
                description="Unix timestamp of the item to delete",
            ),
        },
    ),
    responses={
        200: openapi.Response(
            description="Item deleted successfully",
            examples={
                "application/json": {
                    "success": True,
                    "message": "History item deleted successfully",
                }
            },
        ),
        400: "Timestamp is required",
        404: "Item not found",
    },
)
@api_view(["DELETE"])
@permission_classes([AllowAny])
def delete_single_history_item_api(request):
    """
    Delete a single item from the caller's search history.

    Requires the timestamp of the item to delete (from the history list).
    """
    timestamp = request.data.get("timestamp")

    if not timestamp:
        return Response(
            {"success": False, "message": "Timestamp is required"}, status=400
        )

    try:
        timestamp = float(timestamp)
    except (ValueError, TypeError):
        return Response(
            {"success": False, "message": "Invalid timestamp format"}, status=400
        )

    service = SearchHistoryService()

    user_id = request.user.id if request.user.is_authenticated else None
    anon_id = get_anonymous_history_id(request, create=False)
    ip_address = get_client_ip(request)

    success = service.delete_single_item(
        item_timestamp=timestamp,
        user_id=user_id,
        anon_id=anon_id,
        ip_address=ip_address,
    )

    if success:
        return Response(
            {"success": True, "message": "History item deleted successfully"}
        )
    else:
        return Response(
            {"success": False, "message": "Failed to delete history item"}, status=500
        )


@swagger_auto_schema(method="post")
@api_view(["POST"])
@permission_classes([AllowAny])
def clear_search_history_api(request):
    """
    Clear every search-history scope owned by the caller.
    """
    service = SearchHistoryService()

    user_id = request.user.id if request.user.is_authenticated else None
    anon_id = get_anonymous_history_id(request, create=False)
    ip_address = get_client_ip(request)

    success = service.clear_history_for_caller(
        user_id=user_id, anon_id=anon_id, ip_address=ip_address
    )

    if success:
        response = Response(
            {"success": True, "message": "Search history cleared successfully"}
        )
        response.delete_cookie(ANON_COOKIE_NAME, path="/")
        return response
    else:
        return Response(
            {"success": False, "message": "Failed to clear search history"}, status=500
        )


@swagger_auto_schema(
    method="get",
    operation_description="Get recently visited items (entities/documents user clicked on from search results). "
    "Returns enriched entity details including name and URL for easy navigation.",
    manual_parameters=[
        openapi.Parameter(
            "limit",
            openapi.IN_QUERY,
            description="Maximum number of items",
            type=openapi.TYPE_INTEGER,
        ),
        openapi.Parameter(
            "unique",
            openapi.IN_QUERY,
            description="Deduplicate by item ID",
            type=openapi.TYPE_BOOLEAN,
        ),
    ],
    responses={
        200: openapi.Response(
            description="List of recently visited items with enriched details",
            examples={
                "application/json": {
                    "visited": [
                        {
                            "query": "ΔΗΜΟΣΙΑ ΕΠ",
                            "normalized_query": "δημοσια επ",
                            "timestamp": 1778594856.1195428,
                            "is_selection": True,
                            "entity_type": "unit",
                            "selected_item_id": "100092757",
                            "selected_item_name": "ΔΗΜΟΣΙΑ ΕΠΙΧΕΙΡΗΣΗ",
                            "selected_item_url": "/entity/unit/100092757",
                        }
                    ],
                    "count": 1,
                }
            },
        )
    },
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
@with_search_history_identity
def recently_visited_api(request):
    """
    Get recently visited items from search selections for the caller's own scope.

    Entity details are automatically enriched from the database if missing.
    """
    limit = max(1, min(int(request.GET.get("limit", 10)), 50))
    unique = request.GET.get("unique", "true").lower() in ("true", "1", "t", "yes")

    service = SearchHistoryService()
    user_id, anon_id = get_history_owner(request, create_anonymous=True)

    visited = service.get_recently_visited(
        user_id=user_id, anon_id=anon_id, limit=limit, unique=unique
    )

    return Response(
        {
            "visited": visited,
            "count": len(visited),
        }
    )


@swagger_auto_schema(
    method="post",
    operation_description="Track a search result selection (when user clicks on a search result)",
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=["query"],
        properties={
            "query": openapi.Schema(
                type=openapi.TYPE_STRING, description="The search query that was used"
            ),
            "result_type": openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Type of result selected (e.g., organization, signer, document)",
            ),
            "result_id": openapi.Schema(
                type=openapi.TYPE_STRING, description="ID of the selected result"
            ),
            "result_name": openapi.Schema(
                type=openapi.TYPE_STRING,
                description="Name/title of the selected result",
            ),
            "result_url": openapi.Schema(
                type=openapi.TYPE_STRING, description="URL path to the selected result"
            ),
        },
    ),
    responses={200: "Selection tracked successfully"},
)
@api_view(["POST"])
@permission_classes([AllowAny])
@with_search_history_identity
def track_search_selection_api(request):
    """
    Track when a user clicks on a search result.

    Payload is strictly validated and the endpoint is throttled per caller
    identity and client IP.
    """
    payload, error = validate_track_selection_payload(request.data)
    if error:
        return Response({"success": False, "message": error}, status=400)

    try:
        service = SearchHistoryService()
        user_id, anon_id = get_history_owner(request, create_anonymous=True)

        throttled = check_search_history_track_rate_limit(
            request, user_id=user_id, anon_id=anon_id
        )
        if throttled is not None:
            return throttled

        service.track_search(
            query=payload["query"],
            user_id=user_id,
            anon_id=anon_id,
            entity_type=payload["result_type"],
            is_selection=True,
            selected_item_id=payload["result_id"],
            selected_item_name=payload["result_name"],
            selected_item_url=payload["result_url"],
        )

        return Response({"success": True, "message": "Selection tracked successfully"})
    except Exception as e:
        from loguru import logger

        logger.error(f"Failed to track search selection: {e}")
        return Response(
            {"success": False, "message": "Failed to track selection"}, status=500
        )
