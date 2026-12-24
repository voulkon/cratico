"""Validation, quota, and throttle guards for the public AFM fetch endpoint."""

from datetime import datetime, timedelta, timezone as dt_timezone
import hashlib

from django.conf import settings
from django_redis import get_redis_connection
from rest_framework import status
from rest_framework.response import Response

from api.constants import DEFAULT_AFM_FETCH_THROTTLE_RATES
from api.utils.ip import get_client_ip
from api.utils.rate_limit import hash_identifier, parse_rate, record_hit, remaining_ttl
from core.services.text_processes.afm import is_valid_afm, normalize_afm

DEFAULT_DAILY_LIMIT = 10
DEFAULT_GLOBAL_DAILY_LIMIT = 200


def normalize_and_validate_afm(afm):
    """Return the canonical 9-digit AFM or None if malformed/invalid checksum."""
    normalized = normalize_afm(afm)
    if normalized is None or not is_valid_afm(normalized):
        return None
    return normalized


def _quota_keys(request, today: str) -> list[str]:
    keys = []
    ip = get_client_ip(request) or "unknown"
    ip_hash = hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]
    keys.append(f"gemi_fetch_req:{ip_hash}:{today}")

    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        keys.append(f"gemi_fetch_req:user:{user.id}:{today}")
    return keys


def _rate_limited_response(message: str, *, retry_after: int | None = None):
    response = Response(
        {"status": "rate_limited", "message": message},
        status=status.HTTP_429_TOO_MANY_REQUESTS,
    )
    if retry_after:
        response["Retry-After"] = str(max(1, int(retry_after)))
    return response


def reserve_afm_fetch_quota(request, *, daily_limit: int, global_limit: int):
    """Reserve one daily fetch quota for every applicable bucket.

    Returns None when the request is allowed (all counters incremented), or a
    429 Response when any per-identity or global daily cap is reached.
    """
    redis_client = get_redis_connection("default")
    now = datetime.now(dt_timezone.utc)
    today = now.date().isoformat()
    midnight = datetime(now.year, now.month, now.day, tzinfo=dt_timezone.utc) + timedelta(days=1)
    seconds_until_midnight = max(1, int((midnight - now).total_seconds()))

    identity_keys = _quota_keys(request, today)
    global_key = f"gemi_fetch_req:global:{today}"

    if global_limit and int(redis_client.get(global_key) or 0) >= global_limit:
        return _rate_limited_response(
            "The daily limit for GEMI fetch requests has been reached. Please try again tomorrow.",
            retry_after=seconds_until_midnight,
        )

    for key in identity_keys:
        if int(redis_client.get(key) or 0) >= daily_limit:
            return _rate_limited_response(
                f"You have reached the daily limit of {daily_limit} fetch requests. Please try again tomorrow.",
                retry_after=seconds_until_midnight,
            )

    keys_to_increment = list(identity_keys)
    if global_limit:
        keys_to_increment.append(global_key)
    for key in keys_to_increment:
        count = redis_client.incr(key)
        if count == 1:
            redis_client.expire(key, seconds_until_midnight)
    return None


def _parse_rate(rate: str) -> tuple[int, int]:
    return parse_rate(rate, label="afm-fetch")


def _get_rate(scope: str) -> tuple[int, int]:
    rates = (
        getattr(settings, "AFM_FETCH_THROTTLE_RATES", None)
        or DEFAULT_AFM_FETCH_THROTTLE_RATES
    )
    raw = rates.get(scope, DEFAULT_AFM_FETCH_THROTTLE_RATES[scope])
    try:
        return _parse_rate(raw)
    except (KeyError, ValueError):
        return _parse_rate(DEFAULT_AFM_FETCH_THROTTLE_RATES[scope])


def check_afm_fetch_rate_limit(request, *, user_id=None) -> Response | None:
    """Short-window throttle applied before the daily quota reservation."""
    ip = get_client_ip(request) or "unknown"
    buckets = []

    if user_id is not None:
        max_requests, window = _get_rate("identity")
        buckets.append(
            (
                f"ratelimit:afm_fetch:identity:{hash_identifier(str(user_id))}",
                max_requests,
                window,
            )
        )
    ip_max, ip_window = _get_rate("ip")
    buckets.append(
        (
            f"ratelimit:afm_fetch:ip:{hash_identifier(ip)}",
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
    return _rate_limited_response(
        "Too many fetch requests. Please wait a moment and try again.",
        retry_after=retry_after,
    )
