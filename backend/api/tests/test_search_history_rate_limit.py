"""Unit tests for search-history selection tracking throttles."""

from types import SimpleNamespace

import pytest
from django.test import override_settings
from django_redis import get_redis_connection

from api.utils.search_history_rate_limit import (
    _get_rate,
    _parse_rate,
    check_search_history_track_rate_limit,
)


@pytest.fixture(autouse=True)
def clean_search_history_throttle():
    redis = get_redis_connection("default")
    for pattern in ("ratelimit:search_history:*",):
        for key in redis.scan_iter(pattern):
            redis.delete(key)
    yield
    for pattern in ("ratelimit:search_history:*",):
        for key in redis.scan_iter(pattern):
            redis.delete(key)


def _request(*, meta=None):
    return SimpleNamespace(META=meta or {})


class TestTrackRateLimit:
    def test_parse_rate_and_invalid_rate(self):
        assert _parse_rate("5/m") == (5, 60)
        assert _parse_rate("2/h") == (2, 3600)
        with pytest.raises(ValueError):
            _parse_rate("bad")

    @override_settings(SEARCH_HISTORY_TRACK_THROTTLE_RATES={"identity": "bad"})
    def test_invalid_setting_falls_back_to_default(self):
        assert _get_rate("identity") == (60, 60)

    @override_settings(
        SEARCH_HISTORY_TRACK_THROTTLE_RATES={"identity": "2/m", "ip": "100/m"}
    )
    def test_identity_limit_and_retry_after(self):
        request = _request(meta={"REMOTE_ADDR": "8.8.8.8"})
        assert (
            check_search_history_track_rate_limit(request, user_id=1, anon_id=None)
            is None
        )
        assert (
            check_search_history_track_rate_limit(request, user_id=1, anon_id=None)
            is None
        )
        throttled = check_search_history_track_rate_limit(
            request, user_id=1, anon_id=None
        )
        assert throttled.status_code == 429
        assert 1 <= int(throttled["Retry-After"]) <= 60
        assert throttled.data["success"] is False

        other_identity = check_search_history_track_rate_limit(
            request, user_id=2, anon_id=None
        )
        assert other_identity is None

    @override_settings(
        SEARCH_HISTORY_TRACK_THROTTLE_RATES={"identity": "100/m", "ip": "2/m"}
    )
    def test_ip_limit_applies_without_identity(self):
        request = _request(meta={"REMOTE_ADDR": "9.9.9.9"})
        assert check_search_history_track_rate_limit(request) is None
        assert check_search_history_track_rate_limit(request) is None
        throttled = check_search_history_track_rate_limit(request)
        assert throttled.status_code == 429
        assert throttled["Retry-After"]
