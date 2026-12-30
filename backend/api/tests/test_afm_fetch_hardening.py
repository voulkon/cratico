"""Tests for public AFM fetch endpoint hardening (task 18)."""

from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.test import override_settings
from django_redis import get_redis_connection
from rest_framework.test import APIClient

from core.models.entities import AFMEntity
from core.services.feature_flag_service import feature_flags

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


def _make_valid_afm(prefix8="12345678") -> str:
    total = sum(int(digit) * (2 ** (8 - index)) for index, digit in enumerate(prefix8))
    check = (total % 11) % 10
    return f"{prefix8}{check}"


VALID_AFM = _make_valid_afm()


@pytest.fixture(autouse=True)
def clear_afm_fetch_keys(db):
    redis = get_redis_connection("default")
    cache.delete_pattern("feature_flag:GEMI_FETCH*")
    for pattern in (
        "gemi_fetch_req:*",
        "ratelimit:afm_fetch:*",
        "feature_flag:GEMI_FETCH*",
    ):
        for key in redis.scan_iter(pattern):
            redis.delete(key)
    yield


def _url(afm):
    return f"/api/entity/afm/{afm}/request-fetch/"


def _mock_public_access(daily=10, global_limit=200):
    def fake_is_enabled(key, default=None):
        return key in ("GEMI_FETCH_REQUEST_PUBLIC_ACCESS", "HAVE_AFM_FETCH_JOB")

    def fake_get_value(key, default=None):
        return {
            "GEMI_FETCH_REQUEST_DAILY_LIMIT": daily,
            "GEMI_FETCH_GLOBAL_DAILY_LIMIT": global_limit,
        }.get(key, default)

    return fake_is_enabled, fake_get_value


def test_public_access_defaults_to_false():
    assert (
        feature_flags.KNOWN_FLAGS["GEMI_FETCH_REQUEST_PUBLIC_ACCESS"]["default"]
        is False
    )


def test_anonymous_requires_auth_by_default(api_client):
    resp = api_client.post(_url(VALID_AFM), REMOTE_ADDR="8.8.8.8")
    assert resp.status_code == 401
    assert resp.json()["status"] == "auth_required"


def test_malformed_afm_rejected_before_quota_or_queue(api_client):
    fake_enabled, fake_value = _mock_public_access()
    with patch.object(feature_flags, "is_enabled", side_effect=fake_enabled), patch.object(
        feature_flags, "get_value", side_effect=fake_value
    ), patch(
        "core.services.afm_fetch_queue_service.AFMFetchQueueService.add_single_afm"
    ) as mock_add:
        resp = api_client.post(_url("12345"), REMOTE_ADDR="8.8.8.8")

    assert resp.status_code == 400
    assert resp.json()["status"] == "invalid_afm"
    mock_add.assert_not_called()

    redis = get_redis_connection("default")
    assert list(redis.scan_iter("gemi_fetch_req:*")) == []


def test_bad_checksum_afm_rejected(api_client):
    bad_afm = VALID_AFM[:-1] + str((int(VALID_AFM[-1]) + 1) % 10)
    fake_enabled, fake_value = _mock_public_access()
    with patch.object(feature_flags, "is_enabled", side_effect=fake_enabled), patch.object(
        feature_flags, "get_value", side_effect=fake_value
    ):
        resp = api_client.post(_url(bad_afm), REMOTE_ADDR="8.8.8.8")
    assert resp.status_code == 400
    assert resp.json()["status"] == "invalid_afm"


def _create_entity():
    AFMEntity.objects.create(
        afm=VALID_AFM,
        entity_type="company",
        name="Test Company",
    )


def test_authenticated_invalid_afm_returns_400_even_with_public_access(api_client):
    fake_enabled, fake_value = _mock_public_access()
    _create_entity()
    with patch.object(feature_flags, "is_enabled", side_effect=fake_enabled), patch.object(
        feature_flags, "get_value", side_effect=fake_value
    ), patch(
        "core.services.afm_fetch_queue_service.AFMFetchQueueService.add_single_afm",
        return_value=True,
    ) as mock_add:
        resp = api_client.post(_url("000000000"), REMOTE_ADDR="8.8.8.8")
    assert resp.status_code == 400
    mock_add.assert_not_called()


def test_daily_quota_per_verified_ip_and_spoofed_header_cannot_bypass(api_client):
    _create_entity()
    fake_enabled, fake_value = _mock_public_access(daily=2, global_limit=100)
    with patch.object(feature_flags, "is_enabled", side_effect=fake_enabled), patch.object(
        feature_flags, "get_value", side_effect=fake_value
    ), patch(
        "core.services.afm_fetch_queue_service.AFMFetchQueueService.add_single_afm",
        return_value=True,
    ) as mock_add:
        statuses = []
        for index in range(3):
            resp = api_client.post(
                _url(VALID_AFM),
                REMOTE_ADDR="8.8.8.8",
                HTTP_X_FORWARDED_FOR=f"203.0.113.{index + 10}",
            )
            statuses.append(resp.status_code)

    assert statuses == [200, 200, 429]
    assert mock_add.call_count == 2


def test_global_daily_limit_blocks_new_ips(api_client):
    _create_entity()
    fake_enabled, fake_value = _mock_public_access(daily=100, global_limit=1)
    with patch.object(feature_flags, "is_enabled", side_effect=fake_enabled), patch.object(
        feature_flags, "get_value", side_effect=fake_value
    ), patch(
        "core.services.afm_fetch_queue_service.AFMFetchQueueService.add_single_afm",
        return_value=True,
    ) as mock_add:
        first = api_client.post(_url(VALID_AFM), REMOTE_ADDR="8.8.8.8")
        second = api_client.post(_url(VALID_AFM), REMOTE_ADDR="9.9.9.9")

    assert first.status_code == 200
    assert second.status_code == 429
    assert mock_add.call_count == 1


@override_settings(AFM_FETCH_THROTTLE_RATES={"identity": "100/m", "ip": "1/m"})
def test_short_window_throttle_applies(api_client):
    _create_entity()
    fake_enabled, fake_value = _mock_public_access(daily=100, global_limit=100)
    with patch.object(feature_flags, "is_enabled", side_effect=fake_enabled), patch.object(
        feature_flags, "get_value", side_effect=fake_value
    ), patch(
        "core.services.afm_fetch_queue_service.AFMFetchQueueService.add_single_afm",
        return_value=True,
    ):
        first = api_client.post(_url(VALID_AFM), REMOTE_ADDR="8.8.8.8")
        second = api_client.post(_url(VALID_AFM), REMOTE_ADDR="8.8.8.8")

    assert first.status_code == 200
    assert second.status_code == 429


def test_request_fetch_disabled_when_gemi_enrichment_off(api_client):
    _create_entity()

    def fake_is_enabled(key, default=None):
        return key == "GEMI_FETCH_REQUEST_PUBLIC_ACCESS"

    with patch.object(feature_flags, "is_enabled", side_effect=fake_is_enabled), patch(
        "core.services.afm_fetch_queue_service.AFMFetchQueueService.add_single_afm"
    ) as mock_add:
        resp = api_client.post(_url(VALID_AFM), REMOTE_ADDR="8.8.8.8")

    assert resp.status_code == 503
    assert resp.json()["status"] == "disabled"
    mock_add.assert_not_called()
