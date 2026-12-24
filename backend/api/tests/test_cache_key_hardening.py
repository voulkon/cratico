"""Tests for cache-key allowlisting/canonicalization (task 17)."""

import pytest
from django.test import RequestFactory
from rest_framework.response import Response

from core.decorators.cache_decorator import canonicalize_cache_value, cached_view
from core.services.response_cache_service import response_cache

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


def test_dates_are_canonicalized():
    assert canonicalize_cache_value("start_date", "2024-01-01") == "2024-01-01"
    assert (
        canonicalize_cache_value("start_date", "2024-01-01T00:00:00Z")
        == "2024-01-01T00:00:00+00:00"
    )
    assert canonicalize_cache_value("start_date", "not-a-date") == "invalid-date"
    assert canonicalize_cache_value("start_date", "") == ""


def test_ints_are_clamped_and_bounded():
    assert canonicalize_cache_value("limit", "50") == "50"
    assert canonicalize_cache_value("limit", "999999999") == "200"
    assert canonicalize_cache_value("limit", "abc") == "invalid-int"
    assert canonicalize_cache_value("offset", "-5") == "0"
    assert canonicalize_cache_value("offset", "999999999") == "100000"


def test_long_and_control_values_are_hashed():
    short = canonicalize_cache_value("q", "hello")
    assert short == "hello"

    long_value = "a" * 500
    hashed = canonicalize_cache_value("q", long_value)
    assert hashed.startswith("sha256:")
    assert len(hashed) == len("sha256:") + 64

    assert canonicalize_cache_value("q", "a\x00b") == canonicalize_cache_value(
        "q", "a\x00b"
    )
    assert canonicalize_cache_value("q", "a\x00b").startswith("sha256:")


def test_unknown_params_are_not_part_of_cache_key(db):
    @cached_view(cache_prefix="test_allowlist", cache_params=["limit"], ttl=60)
    def dummy_view(request):
        return Response({"ok": True})

    request = RequestFactory().get("/", {"limit": "7", "evil": "injected"})
    response = dummy_view(request)
    assert response.status_code == 200

    assert response_cache.get(response_cache.build_key("test_allowlist", limit="7"))
    assert (
        response_cache.get(
            response_cache.build_key(
                "test_allowlist", limit="7", evil="injected"
            )
        )
        is None
    )


def test_none_cache_params_creates_no_query_params(db):
    @cached_view(cache_prefix="test_none", cache_params=None, ttl=60)
    def dummy_view(request):
        return Response({"ok": True})

    request = RequestFactory().get("/", {"anything": "goes"})
    response = dummy_view(request)
    assert response.status_code == 200
    assert response_cache.get(response_cache.build_key("test_none")) is not None
    assert (
        response_cache.get(
            response_cache.build_key("test_none", anything="goes")
        )
        is None
    )


def test_categorical_params_are_normalized():
    assert canonicalize_cache_value("letter", "a") == "A"
    assert canonicalize_cache_value("letter", "Α") == "Α"
    assert canonicalize_cache_value("letter", "random-string") == "invalid"
    assert canonicalize_cache_value("sort", "ASC") == "asc"
    assert canonicalize_cache_value("sort", "weird") == "invalid"
    assert canonicalize_cache_value("sort_by", "amount_desc") == "amount_desc"
    assert canonicalize_cache_value("sort_by", "entity_amount_desc") == "amount_desc"
    assert canonicalize_cache_value("sort_by", "nonsense") == "recent"
    assert canonicalize_cache_value("source", "TEMPORAL") == "temporal"
    assert canonicalize_cache_value("source", "nonsense") == "invalid"
    assert canonicalize_cache_value("direct_assignments_only", "yes") == "true"


def test_random_params_and_huge_limits_cannot_grow_cache_keys(api_client):
    from django_redis import get_redis_connection

    redis = get_redis_connection("default")
    before = {key for key in redis.scan_iter("api_cache:*")}

    huge = "x" * 4000
    for index in range(5):
        resp = api_client.get(
            "/api/browse/entities/",
            {
                "type": "organization",
                "limit": str(1000000 + index),
                "offset": str(900000 + index),
                "random_param": f"value-{index}-{huge}",
                "letter": f"not-a-letter-{index}",
            },
        )
        assert resp.status_code == 200

    after = {key for key in redis.scan_iter("api_cache:*")}
    assert len(after - before) <= 1
