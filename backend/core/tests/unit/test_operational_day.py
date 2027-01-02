"""Unit tests for the operational-day helper (06:00 data-day start)."""

from datetime import date, datetime

import pytest
from core.services.feature_flag_service import feature_flags
from core.services.operational_day import (
    DEFAULT_DAY_START_HOUR,
    get_day_start_hour,
    operational_date,
)
from django.utils import timezone

FLAG = "OPERATIONAL_DAY_START_HOUR"


@pytest.fixture(autouse=True)
def _clear_flag_cache():
    """Tests share the Redis cache; never inherit another run's cached value."""
    feature_flags.clear_cache(FLAG)
    yield
    feature_flags.clear_cache(FLAG)


def _athens(y, m, d, hh, mm):
    return timezone.make_aware(datetime(y, m, d, hh, mm))


def test_flag_registered_with_default_six():
    from core.services.feature_flag_service import FeatureFlagService

    flag = FeatureFlagService.KNOWN_FLAGS[FLAG]
    assert flag["default"] == 6
    assert flag["env_var"] == FLAG
    assert flag["value_type"] == "integer"
    assert flag["requires_restart"] is False


class TestOperationalDate:
    def test_afternoon_is_the_calendar_day(self):
        assert operational_date(_athens(2027, 1, 1, 12, 0)) == date(2027, 1, 1)

    def test_day_start_boundary_is_the_new_day(self):
        assert operational_date(_athens(2027, 1, 1, 6, 0)) == date(2027, 1, 1)

    def test_just_before_day_start_is_the_previous_day(self):
        assert operational_date(_athens(2027, 1, 1, 5, 59)) == date(2026, 12, 31)

    def test_local_midnight_stays_on_the_previous_day(self):
        assert operational_date(_athens(2027, 1, 1, 0, 0)) == date(2026, 12, 31)
        assert operational_date(_athens(2027, 1, 1, 1, 30)) == date(2026, 12, 31)


@pytest.mark.django_db
class TestDayStartHour:
    def test_defaults_to_six(self, monkeypatch):
        monkeypatch.delenv(FLAG, raising=False)
        feature_flags.clear_cache(FLAG)
        assert get_day_start_hour() == DEFAULT_DAY_START_HOUR == 6

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv(FLAG, "4")
        feature_flags.clear_cache(FLAG)
        assert get_day_start_hour() == 4
        feature_flags.clear_cache(FLAG)

    @pytest.mark.parametrize("raw", ["not-a-number", "24", "-1"])
    def test_invalid_value_falls_back_to_default(self, monkeypatch, raw):
        monkeypatch.setenv(FLAG, raw)
        feature_flags.clear_cache(FLAG)
        assert get_day_start_hour() == DEFAULT_DAY_START_HOUR
        feature_flags.clear_cache(FLAG)
