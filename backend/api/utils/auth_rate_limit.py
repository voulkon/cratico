"""
Dedicated rate limits for authentication endpoints.

Each check increments two counters: one per client IP and one per normalized
email/account (or token when the request carries no email). Kept separate so a
distributed attacker cannot rotate one identifier to bypass the other.
"""

import hashlib
from typing import Optional

from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.response import Response

from api.constants import DEFAULT_AUTH_THROTTLE_RATES
from api.utils.ip import get_client_ip

_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _parse_rate(rate: str) -> tuple[int, int]:
    count_str, _, period = str(rate).partition("/")
    count = int(count_str)
    amount = int(period[:-1] or "1")
    window = amount * _DURATION_UNITS[period[-1]]
    if count <= 0 or window <= 0:
        raise ValueError(f"Invalid auth throttle rate: {rate!r}")
    return count, window


def _get_rate(scope: str) -> tuple[int, int]:
    rates = getattr(settings, "AUTH_THROTTLE_RATES", {}) or {}
    raw = rates.get(scope, DEFAULT_AUTH_THROTTLE_RATES[scope])
    try:
        return _parse_rate(raw)
    except (KeyError, ValueError):
        return _parse_rate(DEFAULT_AUTH_THROTTLE_RATES[scope])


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


def check_auth_rate_limit(
    request,
    scope: str,
    *,
    email: Optional[str] = None,
    token: Optional[str] = None,
) -> Optional[Response]:
    max_requests, window = _get_rate(scope)
    ip = get_client_ip(request) or "unknown"
    buckets = [(f"ratelimit:auth:{scope}:ip:{_hash(ip)}", window)]

    identifier = email.strip().lower() if email else token
    if identifier:
        buckets.append(
            (
                f"ratelimit:auth:{scope}:account:{_hash(str(identifier).strip())}",
                window,
            )
        )

    exceeded = False
    retry_after = 0
    for key, ttl_window in buckets:
        count = _record(key, ttl_window)
        if count > max_requests:
            exceeded = True
            retry_after = max(retry_after, _remaining_ttl(key, ttl_window))

    if not exceeded:
        return None

    response = Response(
        {"error": "Too many attempts. Please try again later."},
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(max(1, retry_after))
    return response
