"""Dedicated throttle for notification summary override requests."""

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

from api.constants import DEFAULT_AI_OVERRIDE_THROTTLE_RATE
from api.utils.rate_limit import hash_identifier, parse_rate, record_hit, remaining_ttl


def _parse_rate(rate: str) -> tuple[int, int]:
    return parse_rate(rate, label="AI override")


def _get_rate() -> tuple[int, int]:
    raw = getattr(
        settings, "AI_OVERRIDE_THROTTLE_RATE", DEFAULT_AI_OVERRIDE_THROTTLE_RATE
    )
    try:
        return _parse_rate(raw)
    except (TypeError, ValueError):
        return _parse_rate(DEFAULT_AI_OVERRIDE_THROTTLE_RATE)


def check_ai_override_rate_limit(request, *, user) -> Response | None:
    max_requests, window = _get_rate()
    identifier = f"user:{getattr(user, 'pk', user)}"
    key = f"ratelimit:ai:override:{hash_identifier(identifier)}"
    count = record_hit(key, window)
    if count <= max_requests:
        return None

    response = Response(
        {"error": "Too many override requests. Please try again later."},
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(max(1, remaining_ttl(key, window)))
    return response
