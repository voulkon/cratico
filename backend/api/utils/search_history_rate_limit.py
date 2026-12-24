"""Dedicated throttles for search-history selection tracking."""

import hashlib

from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response

from api.constants import DEFAULT_SEARCH_HISTORY_TRACK_THROTTLE_RATES
from api.utils.ip import get_client_ip

_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _parse_rate(rate: str) -> tuple[int, int]:
    count_str, _, period = str(rate).partition("/")
    count = int(count_str)
    amount = int(period[:-1] or "1")
    window = amount * _DURATION_UNITS[period[-1]]
    if count <= 0 or window <= 0:
        raise ValueError(f"Invalid search-history throttle rate: {rate!r}")
    return count, window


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


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _record(key: str, window: int) -> int:
    if cache.add(key, 1, timeout=window):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window)
        return 1


def _remaining_ttl(key: str, fallback: int) -> int:
    try:
        ttl = cache.ttl(key)
        if ttl and ttl > 0:
            return int(ttl)
    except Exception:
        pass
    return fallback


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
            (f"ratelimit:search_history:track:{_hash(identity)}", max_requests, window)
        )
    ip_max, ip_window = _get_rate("ip")
    buckets.append(
        (f"ratelimit:search_history:track_ip:{_hash(ip)}", ip_max, ip_window)
    )

    exceeded = False
    retry_after = 0
    for key, max_requests, window in buckets:
        count = _record(key, window)
        if count > max_requests:
            exceeded = True
            retry_after = max(retry_after, _remaining_ttl(key, window))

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
