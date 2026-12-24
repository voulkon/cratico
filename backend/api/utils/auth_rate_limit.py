"""
Dedicated rate limits for authentication endpoints.

Each check increments two counters: one per client IP and one per normalized
email/account (or token when the request carries no email). Kept separate so a
distributed attacker cannot rotate one identifier to bypass the other.
"""

from typing import Optional

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

from api.constants import DEFAULT_AUTH_THROTTLE_RATES
from api.utils.ip import get_client_ip
from api.utils.rate_limit import hash_identifier, parse_rate, record_hit, remaining_ttl


def _parse_rate(rate: str) -> tuple[int, int]:
    return parse_rate(rate, label="auth")


def _get_rate(scope: str) -> tuple[int, int]:
    rates = getattr(settings, "AUTH_THROTTLE_RATES", {}) or {}
    raw = rates.get(scope, DEFAULT_AUTH_THROTTLE_RATES[scope])
    try:
        return _parse_rate(raw)
    except (KeyError, ValueError):
        return _parse_rate(DEFAULT_AUTH_THROTTLE_RATES[scope])


def check_auth_rate_limit(
    request,
    scope: str,
    *,
    email: Optional[str] = None,
    token: Optional[str] = None,
) -> Optional[Response]:
    max_requests, window = _get_rate(scope)
    ip = get_client_ip(request) or "unknown"
    buckets = [(f"ratelimit:auth:{scope}:ip:{hash_identifier(ip)}", window)]

    identifier = email.strip().lower() if email else token
    if identifier:
        buckets.append(
            (
                f"ratelimit:auth:{scope}:account:{hash_identifier(str(identifier).strip())}",
                window,
            )
        )

    exceeded = False
    retry_after = 0
    for key, ttl_window in buckets:
        count = record_hit(key, ttl_window)
        if count > max_requests:
            exceeded = True
            retry_after = max(retry_after, remaining_ttl(key, ttl_window))

    if not exceeded:
        return None

    response = Response(
        {"error": "Too many attempts. Please try again later."},
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(max(1, retry_after))
    return response
