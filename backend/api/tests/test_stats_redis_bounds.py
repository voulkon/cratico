"""Tests for Redis analytics bounds, TTLs and redaction (task 17)."""

from unittest.mock import patch

import pytest
from django.test import RequestFactory

from api.middleware.rate_limit import (
    RateLimitMiddleware,
    normalize_endpoint_for_stats,
)
from api.redis_keys import (
    STATS_EXPIRE,
    STATS_MAX_ENDPOINTS_PER_IP,
    STATS_MAX_IPS_PER_ENDPOINT,
    STATS_MAX_UNIQUE_IPS,
    STATS_MAX_USER_AGENTS,
    STATS_USER_AGENT_MAX_LENGTH,
    UNIQUE_IPS,
    USER_AGENTS,
    get_endpoint_ips_key,
    get_endpoint_key,
    get_ip_endpoints_key,
    get_method_key,
)
from api.utils.redaction import redact_mapping

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


class FakeRedis:
    def __init__(self, *, scard_value=0, zcard_value=0):
        self.scard_value = scard_value
        self.zcard_value = zcard_value
        self.sadd_calls = []
        self.expire_calls = []
        self.zadd_calls = []
        self.zincrby_calls = []
        self.zremrangebyscore_calls = []
        self.zremrangebyrank_calls = []
        self.missing_keys = set()

    def scard(self, key):
        return self.scard_value

    def zcard(self, key):
        return self.zcard_value

    def sismember(self, key, value):
        return False

    def zscore(self, key, value):
        return None

    def sadd(self, key, *values):
        self.sadd_calls.append((key, values))
        return 1

    def zincrby(self, key, increment, member):
        self.zincrby_calls.append((key, increment, member))
        return 1

    def zremrangebyscore(self, key, minimum, maximum):
        self.zremrangebyscore_calls.append((key, minimum, maximum))
        return 0

    def zremrangebyrank(self, key, start, stop):
        self.zremrangebyrank_calls.append((key, start, stop))
        return 0

    def expire(self, key, timeout):
        self.expire_calls.append((key, timeout))
        return True

    def zadd(self, key, mapping):
        self.zadd_calls.append((key, mapping))
        return 1


def _middleware(fake_redis):
    middleware = RateLimitMiddleware(lambda request: None)
    middleware.redis = fake_redis
    return middleware


def _request(path="/api/search/", params=None, method="GET", ua=None):
    factory = RequestFactory()
    maker = getattr(factory, method.lower())
    env = {"REMOTE_ADDR": "8.8.8.8"}
    if ua is not None:
        env["HTTP_USER_AGENT"] = ua
    request = maker(path, data=params or {}, **env)
    return request


def test_unknown_paths_collapse_to_unmatched_route():
    a = "/api/random-path-alpha/"
    b = "/api/random-path-beta/"
    assert normalize_endpoint_for_stats(a) == "/<unmatched>"
    assert normalize_endpoint_for_stats(b) == "/<unmatched>"
    assert normalize_endpoint_for_stats("/api/search/") == "/api/search/"


def test_endpoint_keys_are_route_bounded_and_ttl_set():
    fake = FakeRedis()
    middleware = _middleware(fake)

    with patch(
        "api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"
    ), patch("api.middleware.rate_limit.safe_incr") as mock_incr:
        middleware.record_api_request(_request("/api/not-a-real-route-xyz/"))

    incremented_keys = [call.args[0] for call in mock_incr.call_args_list]
    assert get_endpoint_key("/<unmatched>") in incremented_keys
    assert get_endpoint_key("/api/not-a-real-route-xyz/") not in incremented_keys
    assert all(call.kwargs.get("timeout") == STATS_EXPIRE for call in mock_incr.call_args_list)


def test_unique_ips_is_capped_and_expires():
    fake = FakeRedis(scard_value=STATS_MAX_UNIQUE_IPS)
    middleware = _middleware(fake)

    with patch("api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"):
        middleware.record_api_request(_request())

    assert all(key != UNIQUE_IPS for key, _values in fake.sadd_calls)
    assert any(key == UNIQUE_IPS and timeout == STATS_EXPIRE for key, timeout in fake.expire_calls)


def test_invalid_client_ip_is_not_stored_in_analytics_sets():
    fake = FakeRedis()
    middleware = _middleware(fake)

    with patch(
        "api.middleware.rate_limit.get_client_ip",
        return_value="127.0.0.1,127.0.0.1",
    ):
        middleware.record_api_request(_request())

    sadd_keys = [key for key, _values in fake.sadd_calls]
    assert UNIQUE_IPS not in sadd_keys
    assert get_ip_endpoints_key("127.0.0.1,127.0.0.1") not in sadd_keys


def test_ip_and_endpoint_sets_are_capped():
    fake = FakeRedis(scard_value=max(STATS_MAX_ENDPOINTS_PER_IP, STATS_MAX_IPS_PER_ENDPOINT))
    middleware = _middleware(fake)

    with patch("api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"):
        middleware.record_api_request(_request())

    sadd_keys = [key for key, _values in fake.sadd_calls]
    assert get_ip_endpoints_key("8.8.8.8") not in sadd_keys
    assert get_endpoint_ips_key("/api/search/") not in sadd_keys
    assert any(
        key == get_ip_endpoints_key("8.8.8.8") and timeout == STATS_EXPIRE
        for key, timeout in fake.expire_calls
    )


def test_user_agent_is_truncated_capped_and_trimmed():
    long_ua = "U" * (STATS_USER_AGENT_MAX_LENGTH + 100)
    fake = FakeRedis(zcard_value=STATS_MAX_USER_AGENTS)
    middleware = _middleware(fake)

    with patch("api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"):
        middleware.record_api_request(_request(ua=long_ua))

    # New UA when the capped set is full is skipped (sampled out).
    assert not any(key == USER_AGENTS for key, _inc, _m in fake.zincrby_calls)
    assert any(key == USER_AGENTS and timeout == STATS_EXPIRE for key, timeout in fake.expire_calls)


def test_user_agent_recorded_when_below_cap():
    long_ua = "U" * (STATS_USER_AGENT_MAX_LENGTH + 100)
    fake = FakeRedis(zcard_value=10)
    middleware = _middleware(fake)

    with patch("api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"):
        middleware.record_api_request(_request(ua=long_ua))

    recorded = [member for key, _inc, member in fake.zincrby_calls if key == USER_AGENTS]
    assert recorded == [long_ua[:STATS_USER_AGENT_MAX_LENGTH]]


def test_hourly_and_daily_stats_are_trimmed_and_expire():
    fake = FakeRedis()
    middleware = _middleware(fake)

    with patch("api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"):
        middleware.record_api_request(_request())

    trimmed_keys = {key for key, _min, _max in fake.zremrangebyscore_calls}
    assert {"stats:hourly", "stats:daily"} <= trimmed_keys
    expired_keys = {key for key, _timeout in fake.expire_calls}
    assert {"stats:hourly", "stats:daily"} <= expired_keys


def test_query_logs_redact_sensitive_keys_and_bound_payload_size():
    fake = FakeRedis()
    middleware = _middleware(fake)

    with patch("api.middleware.rate_limit.get_client_ip", return_value="8.8.8.8"):
        middleware.record_api_request(
            _request(
                "/api/search/",
                params={
                    "q": "x" * 600,
                    "email": "user@example.com",
                    "afm": "090000045",
                    "session": "secret",
                },
            )
        )

    assert len(fake.zadd_calls) == 1
    key, mapping = fake.zadd_calls[0]
    assert key == "stats:query_logs:/api/search/"
    import json

    payload = json.loads(next(iter(mapping)))
    assert payload["get_params"]["email"] == "[REDACTED]"
    assert payload["get_params"]["afm"] == "[REDACTED]"
    assert payload["get_params"]["session"] == "[REDACTED]"
    assert len(payload["get_params"]["q"][0]) == 256


def test_redact_mapping_offsets_sensitive_keys_any_case():
    data = redact_mapping({"Email": "a@b.gr", "AFM": "090000045", "q": "hello"})
    assert data == {"Email": "[REDACTED]", "AFM": "[REDACTED]", "q": "hello"}


def test_redact_mapping_bounds_items_and_value_length():
    data = redact_mapping(
        {"a": "1", "b": "2", "c": "3"},
        max_items=2,
        max_value_length=1,
    )
    assert list(data.keys()) == ["a", "b"]
    assert data["a"] == "1"
