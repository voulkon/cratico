"""Per-user rate limiting for user-triggered action endpoints."""

from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

from api.utils.rate_limit import hash_identifier, parse_rate, record_hit, remaining_ttl


def check_action_rate_limit(
    request,
    *,
    user,
    scope: str,
    setting_name: str,
    default_rate: str,
    message: str,
) -> Response | None:
    raw = getattr(settings, setting_name, default_rate)
    try:
        max_requests, window = parse_rate(raw, label=scope)
    except (TypeError, ValueError):
        max_requests, window = parse_rate(default_rate, label=scope)

    identifier = f"user:{getattr(user, 'pk', user)}"
    key = f"ratelimit:action:{scope}:{hash_identifier(identifier)}"
    count = record_hit(key, window)
    if count <= max_requests:
        return None

    response = Response(
        {"error": message},
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    response["Retry-After"] = str(max(1, remaining_ttl(key, window)))
    return response
