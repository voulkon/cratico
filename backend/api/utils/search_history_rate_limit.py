"""Dedicated throttles for search-history selection tracking."""

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

from api.constants import DEFAULT_SEARCH_HISTORY_TRACK_THROTTLE_RATES
from api.utils.ip import get_client_ip
from api.utils.rate_limit import hash_identifier, parse_rate, record_hit, remaining_ttl


def _parse_rate(rate: str) -> tuple[int, int]:
    return parse_rate(rate, label="search-history")


def _get_rate(scope: str) -> tuple[int, int]:
    rates = (
        getattr(settings, "SEARCH_HISTORY_TRACK_THROTTLE_RATES", {})
        or DEFAULT_SEARCH_HISTORY_TRACK_THROTTLE_RATES
    )
    raw = rates.get(scope, DEFAULT_SEARCH_HISTORY_TRACK_THROTTLE_RATES[scope])
    try:
        return _parse_rate(raw)
    except (KeyError, ValueError):
        return _parse_rate(DEFAULT_SEARCH_HISTORY_TRACK_THROTTLE_RATES[scope])


def check_search_history_track_rate_limit(
    request, *, user_id=None, anon_id=None
) -> Response | None:
    if user_id is not None:
        identity = f"user:{user_id}"
    elif anon_id:
        identity = f"anon:{anon_id}"
    else:
        identity = None
    ip = get_client_ip(request) or "unknown"

    buckets = []
    if identity:
        max_requests, window = _get_rate("identity")
        buckets.append(
            (
                f"ratelimit:search_history:track:{hash_identifier(identity)}",
                max_requests,
                window,
            )
        )
    ip_max, ip_window = _get_rate("ip")
    buckets.append(
        (
            f"ratelimit:search_history:track_ip:{hash_identifier(ip)}",
            ip_max,
            ip_window,
        )
    )

    exceeded = False
    retry_after = 0
    for key, max_requests, window in buckets:
        count = record_hit(key, window)
        if count > max_requests:
            exceeded = True
            retry_after = max(retry_after, remaining_ttl(key, window))

    if not exceeded:
        return None

    response = Response(
        {
            "success": False,
            "error": "Too many tracking requests. Please try again later.",
        },
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(max(1, retry_after))
    return response
