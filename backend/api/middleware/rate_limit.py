"""
Rate limiting middleware.

Two independent counters share this code path:

* authenticated callers  -> ``ratelimit:user:<id>``  (``user.daily_request_limit``)
* everyone else          -> ``ratelimit:ip:<ip>``    (``ANON_API_DAILY_LIMIT``)

Two subtleties this middleware has to get right:

1. **Identity.** ``request.user`` is populated by Django's
   ``AuthenticationMiddleware``, which only understands session cookies. The
   SPA authenticates with ``Authorization: Token <key>`` (DRF
   ``TokenAuthentication``), so ``request.user`` is ``AnonymousUser`` for every
   logged-in SPA call. Counting those against the anonymous per-IP bucket meant
   the per-user limit and the staff exemption were unreachable for token
   traffic. ``_resolve_user()`` falls back to the DRF authenticators.

2. **Boot chatter.** A single page load fires 8-15 ``/api/`` calls (auth/me,
   system config, per-widget dashboards...). Charging all of them against the
   daily quota made ``ANON_API_DAILY_LIMIT=300`` mean ~25 page loads. Safe
   reads of the endpoints the SPA always calls (the same set the threat layer
   already ignores via ``security_service.is_noisy_endpoint``) are therefore
   not counted. Writes and everything else still are.
"""

import time

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.urls import Resolver404, resolve
from django_redis import get_redis_connection
from loguru import logger

from api.redis_keys import (
    DAILY_STATS,
    HOURLY_STATS,
    STATS_DAILY_RETENTION_DAYS,
    STATS_EXPIRE,
    STATS_HOURLY_RETENTION_HOURS,
    STATS_MAX_ENDPOINTS_PER_IP,
    STATS_MAX_IPS_PER_ENDPOINT,
    STATS_MAX_UNIQUE_IPS,
    STATS_MAX_USER_AGENTS,
    STATS_QUERY_LOG_MAX_PARAMS,
    STATS_QUERY_LOG_MAX_VALUE_LENGTH,
    STATS_QUERY_LOGS_MAX_ENTRIES,
    STATS_USER_AGENT_MAX_LENGTH,
    TOTAL_REQUESTS,
    UNIQUE_IPS,
    USER_AGENTS,
    get_endpoint_ips_key,
    get_endpoint_key,
    get_ip_endpoints_key,
    get_ip_ratelimit_key,
    get_method_key,
    get_user_ratelimit_key,
)
from api.services.security_service import security_service
import ipaddress

from api.utils.ip import get_client_ip, is_infrastructure_ip
from api.utils.redaction import redact_mapping

from ..redis_utils import safe_incr



def normalize_endpoint_for_stats(path: str) -> str:
    """Map a request path to its URL route so stats keys have bounded names.

    Unknown paths collapse into a single ``/<unmatched>`` bucket instead of
    creating one Redis key per arbitrary path an attacker sends.
    """
    try:
        match = resolve(path)
        return "/" + (match.route or "").lstrip("/")
    except (Resolver404, ValueError):
        return "/<unmatched>"
    except Exception:
        return "/<unmatched>"



class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        # Initialize Redis connection once
        self.redis = get_redis_connection("default")

    def __call__(self, request):
        # Record analytics for all requests
        if request.path.startswith("/api/"):
            self.record_api_request(request)

        # Rate-limit management stays reachable after throttling.
        if "/system/rate-limit/" in request.path:
            return self.get_response(request)

        # ── Boot/widget chatter is not billed ────────────────────────────
        # Safe reads of the endpoints the SPA fires on every navigation are
        # free (see the module docstring). Analytics above still records them.
        if self._is_noisy_read(request):
            return self.get_response(request)

        # ── Resolve the caller (session cookie OR DRF token) ─────────────
        user = self._resolve_user(request)

        # Skip rate limiting in development, for staff users, or when the
        # RESOLVED client IP is missing/local/private. We decide exclusively
        # from get_client_ip(): nginx's REMOTE_ADDR is a private compose/CF
        # gateway in every real stack, so it must not drive the exemption.
        client_ip = get_client_ip(request)
        if (
            settings.DEBUG
            or (user is not None and user.is_staff)
            or not client_ip
            or is_infrastructure_ip(client_ip)
        ):
            return self.get_response(request)

        # A banned IP must reach SecurityMonitoringMiddleware's 403 fast path;
        # returning 429 here would make the ban invisible to the client.
        if security_service.is_banned(client_ip):
            return self.get_response(request)

        # ── Diagnostic log (remove once confirmed working) ────────────────
        # nginx's REMOTE_ADDR is only logged for diagnostics — it no longer
        # drives the exemption (see the gate above). "anonymous" here means no
        # session AND no usable DRF credential.
        logger.warning(
            "RateLimitMiddleware applying limit: path={} user={} is_staff={} "
            "client_ip={} remote_addr={}",
            request.path,
            getattr(user, "username", "anonymous") if user else "anonymous",
            bool(user and user.is_staff),
            client_ip,
            request.META.get("REMOTE_ADDR", ""),
        )

        if user is not None:
            key = get_user_ratelimit_key(user.id)

            # Read usage from Django cache (NOT raw redis — cache adds a
            # ":1:" version prefix, so raw redis reads always miss).
            usage = cache.get(key, {"count": 0, "reset_time": time.time() + 86400})

            # Get user's limit from their subscription
            limit = user.daily_request_limit

            # Check if limit reached
            if usage["count"] >= limit:
                remaining = int(usage["reset_time"] - time.time())
                if remaining <= 0:
                    # Reset if time expired
                    usage = {"count": 1, "reset_time": time.time() + 86400}
                    cache.set(key, usage, 86400)
                else:
                    # Return rate limit exceeded response
                    response = JsonResponse(
                        {
                            "error": "Rate limit exceeded. Please upgrade your subscription for more requests."
                        },
                        status=429,
                    )
                    response["X-RateLimit-Limit"] = limit
                    response["X-RateLimit-Remaining"] = 0
                    response["X-RateLimit-Reset"] = int(usage["reset_time"])
                    return response

            # Increment usage counter
            usage["count"] += 1
            cache.set(key, usage, 86400)

            response = self.get_response(request)

            # Add rate limit headers
            response["X-RateLimit-Limit"] = limit
            response["X-RateLimit-Remaining"] = max(0, limit - usage["count"])
            response["X-RateLimit-Reset"] = int(usage["reset_time"])

            return response

        # Get client IP address
        ip = get_client_ip(request)

        # Check if this is an API request
        if request.path.startswith("/api/"):
            # Get current usage stats
            key = get_ip_ratelimit_key(ip)
            usage = cache.get(key, {"count": 0, "reset_time": time.time() + 86400})

            # Check if limit reached.
            # Anonymous daily cap is a FeatureFlag (admin-tunable, env-backed)
            # whose effective default is the ANON_API_DAILY_LIMIT setting. Local
            # import keeps this middleware decoupled from app-load ordering.
            from api.constants import DEFAULT_ANON_API_DAILY_LIMIT
            from core.services.feature_flag_service import feature_flags

            limit = feature_flags.get_value(
                "ANON_API_DAILY_LIMIT",
                default=getattr(
                    settings, "ANON_API_DAILY_LIMIT", DEFAULT_ANON_API_DAILY_LIMIT
                ),
            )
            if usage["count"] >= limit:
                remaining = int(usage["reset_time"] - time.time())
                if remaining <= 0:
                    # Reset if time expired
                    usage = {"count": 1, "reset_time": time.time() + 86400}
                    cache.set(key, usage, 86400)
                else:
                    # Return rate limit exceeded response
                    response = JsonResponse(
                        {"error": "Rate limit exceeded. Please try again later."},
                        status=429,
                    )
                    response["X-RateLimit-Limit"] = limit
                    response["X-RateLimit-Remaining"] = 0
                    response["X-RateLimit-Reset"] = int(usage["reset_time"])
                    return response

            # Increment usage counter
            usage["count"] += 1
            cache.set(key, usage, 86400)  # Store for 24 hours

            # Process the request
            response = self.get_response(request)

            # Add rate limit headers
            response["X-RateLimit-Limit"] = limit
            response["X-RateLimit-Remaining"] = max(0, limit - usage["count"])
            response["X-RateLimit-Reset"] = int(usage["reset_time"])

            return response

        return self.get_response(request)

    @staticmethod
    def _resolve_user(request):
        """
        Return the authenticated caller, or None if truly anonymous.

        Session-authenticated requests come straight from ``request.user``
        (Django ``AuthenticationMiddleware``). Token/Bearer/API-key requests are
        resolved through the DRF authenticators, so the limiter keys them by
        user id exactly like the API view will.
        """
        django_user = getattr(request, "user", None)
        if django_user is not None and django_user.is_authenticated:
            return django_user

        from api.utils.drf_auth import authenticate_request

        resolved = authenticate_request(request)
        if resolved is not None:
            # Keep downstream middleware, logging and (defensive) views that read
            # request.user consistent with the identity the API view will see.
            request.user = resolved
        return resolved

    @staticmethod
    def _is_noisy_read(request):
        """
        True for safe reads of endpoints the SPA calls on every page.

        Single source of truth: ``security_service.is_noisy_endpoint``, which the
        threat layer already uses so that normal browsing cannot self-ban. Only
        safe methods qualify — writes on the same paths (e.g. bookmark
        mutations) keep consuming quota, so the carve-out cannot be used to
        hammer a mutating endpoint for free.
        """
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return False

        from api.services.security_service import is_noisy_endpoint

        return is_noisy_endpoint(request.path)

    def _redis_call(self, method, *args, **kwargs):
        """Call a Redis method defensively (analytics must never break requests)."""
        try:
            fn = getattr(self.redis, method)
            return fn(*args, **kwargs)
        except Exception:
            return None

    def record_api_request(self, request):
        """Record API request analytics in Redis with bounded growth."""
        raw_ip = get_client_ip(request)
        try:
            ip = str(ipaddress.ip_address(raw_ip)) if raw_ip else None
        except ValueError:
            ip = None
        endpoint = normalize_endpoint_for_stats(request.path)

        # Increment total request counter (with TTL)
        safe_incr(TOTAL_REQUESTS, 1, timeout=STATS_EXPIRE)

        # Increment requests per endpoint (route-bounded key, with TTL)
        endpoint_key = get_endpoint_key(endpoint)
        safe_incr(endpoint_key, 1, timeout=STATS_EXPIRE)

        # Track unique IPs (Redis Set, capped); skip unresolved/invalid IPs.
        if ip:
            unique_ip_count = self._redis_call("scard", UNIQUE_IPS) or 0
            if unique_ip_count < STATS_MAX_UNIQUE_IPS:
                self._redis_call("sadd", UNIQUE_IPS, ip)
            self._redis_call("expire", UNIQUE_IPS, STATS_EXPIRE)

        # Store hourly stats (Sorted Set, trimmed to retention window)
        hour_key = int(time.time() / 3600)  # Current hour timestamp
        self._redis_call("zincrby", HOURLY_STATS, 1, str(hour_key))
        self._redis_call(
            "zremrangebyscore",
            HOURLY_STATS,
            "-inf",
            hour_key - STATS_HOURLY_RETENTION_HOURS,
        )
        self._redis_call("expire", HOURLY_STATS, STATS_EXPIRE)

        # Store daily stats (Sorted Set, trimmed to retention window)
        day_key = int(time.time() / 86400)  # Current day timestamp
        self._redis_call("zincrby", DAILY_STATS, 1, str(day_key))
        self._redis_call(
            "zremrangebyscore",
            DAILY_STATS,
            "-inf",
            day_key - STATS_DAILY_RETENTION_DAYS,
        )
        self._redis_call("expire", DAILY_STATS, STATS_EXPIRE)

        # Store method stats (with TTL)
        method_key = get_method_key(request.method)
        safe_incr(method_key, 1, timeout=STATS_EXPIRE)

        # Track which endpoints each IP visits and vice versa (only valid IPs).
        if ip:
            ip_endpoints_key = get_ip_endpoints_key(ip)
            ip_endpoint_count = self._redis_call("scard", ip_endpoints_key) or 0
            if ip_endpoint_count < STATS_MAX_ENDPOINTS_PER_IP or self._redis_call(
                "sismember", ip_endpoints_key, endpoint
            ):
                self._redis_call("sadd", ip_endpoints_key, endpoint)
            self._redis_call("expire", ip_endpoints_key, STATS_EXPIRE)

            endpoint_ips_key = get_endpoint_ips_key(endpoint)
            endpoint_ip_count = self._redis_call("scard", endpoint_ips_key) or 0
            if endpoint_ip_count < STATS_MAX_IPS_PER_ENDPOINT or self._redis_call(
                "sismember", endpoint_ips_key, ip
            ):
                self._redis_call("sadd", endpoint_ips_key, ip)
            self._redis_call("expire", endpoint_ips_key, STATS_EXPIRE)

        # Optionally track user agent (bounded/canonicalized + capped cardinality)
        raw_user_agent = request.META.get("HTTP_USER_AGENT")
        if raw_user_agent:
            user_agent = str(raw_user_agent)[:STATS_USER_AGENT_MAX_LENGTH]
            existing = self._redis_call("zscore", USER_AGENTS, user_agent)
            current_size = self._redis_call("zcard", USER_AGENTS) or 0
            if existing is not None or current_size < STATS_MAX_USER_AGENTS:
                self._redis_call("zincrby", USER_AGENTS, 1, user_agent)
                if current_size > STATS_MAX_USER_AGENTS:
                    self._redis_call(
                        "zremrangebyrank",
                        USER_AGENTS,
                        0,
                        current_size - STATS_MAX_USER_AGENTS - 1,
                    )
            self._redis_call("expire", USER_AGENTS, STATS_EXPIRE)

        # Track query parameters for important endpoints (search, filters, etc.)
        # Store in Redis as hash for easy retrieval
        if request.GET or request.POST:
            # Only track for specific endpoints to avoid noise
            trackable_patterns = [
                "/api/search",
                "/api/decisions",
                "/api/organizations",
                "/api/filters",
            ]
            should_track = any(pattern in endpoint for pattern in trackable_patterns)

            if should_track:
                import json
                from datetime import datetime as dt

                query_data = {
                    "ip": ip,
                    "endpoint": endpoint,
                    "method": request.method,
                    "get_params": redact_mapping(
                        request.GET,
                        max_items=STATS_QUERY_LOG_MAX_PARAMS,
                        max_value_length=STATS_QUERY_LOG_MAX_VALUE_LENGTH,
                    ),
                    "post_params": (
                        redact_mapping(
                            request.POST,
                            max_items=STATS_QUERY_LOG_MAX_PARAMS,
                            max_value_length=STATS_QUERY_LOG_MAX_VALUE_LENGTH,
                        )
                        if request.method == "POST"
                        else {}
                    ),
                    "timestamp": dt.now().isoformat(),
                }

                # Store in Redis sorted set with timestamp as score
                query_log_key = f"stats:query_logs:{endpoint}"
                self._redis_call(
                    "zadd", query_log_key, {json.dumps(query_data): time.time()}
                )

                # Keep only the most recent entries per endpoint
                self._redis_call(
                    "zremrangebyrank",
                    query_log_key,
                    0,
                    -STATS_QUERY_LOGS_MAX_ENTRIES - 1,
                )
                self._redis_call("expire", query_log_key, STATS_EXPIRE)
