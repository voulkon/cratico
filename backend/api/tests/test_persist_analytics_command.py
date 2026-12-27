"""Tests for persisting Redis analytics safely."""

from io import StringIO
from unittest.mock import patch

import pytest
from api.models import APIAnalytics, IPJourney
from api.redis_keys import DAILY_STATS, UNIQUE_IPS, get_ip_endpoints_key
from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings

pytestmark = pytest.mark.django_db

LOCMEM_CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "persist-analytics-tests",
    }
}


class FakeRedis:
    def __init__(self, unique_ips):
        self.unique_ips = unique_ips

    def scard(self, key):
        return len(self.unique_ips) if key == UNIQUE_IPS else 0

    def scan(self, cursor=0, match=None, count=100):
        return 0, []

    def zrange(self, key, start, end, withscores=False):
        return []

    def smembers(self, key):
        if key == UNIQUE_IPS:
            return set(self.unique_ips)
        if key == get_ip_endpoints_key("8.8.8.8"):
            return {b"/api/search/"}
        return {b"/api/other/"}

    def delete(self, *keys):
        return len(keys)

    def keys(self, pattern):
        return []


def test_persist_analytics_skips_invalid_ip_entries():
    fake = FakeRedis(
        {
            b"8.8.8.8",
            b"127.0.0.1,127.0.0.1",
            b"unknown",
        }
    )
    with override_settings(CACHES=LOCMEM_CACHES):
        cache.clear()
        with patch(
            "api.management.commands.persist_analytics.get_redis_connection",
            return_value=fake,
        ):
            call_command("persist_analytics", stdout=StringIO())

    assert APIAnalytics.objects.count() == 1
    journeys = list(IPJourney.objects.values_list("ip_address", flat=True))
    assert journeys == ["8.8.8.8"]
