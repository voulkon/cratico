"""Warmup behaviour around the operational-day boundary.

- An empty window that includes the active data day must never sit behind a
  historical 24h TTL (it may fill later the same day).
- ``warm_today_window`` must warm the operational day, not the calendar day.
"""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from core.services.analytics_precalc import _warmup
from core.services.response_cache_service import response_cache


def _run_empty_warm(end_date, use_historical_ttl=True, op_date=date(2026, 12, 31)):
    captured = {}

    def _fake_set(key, data, **kwargs):
        captured["key"] = key
        captured["kwargs"] = kwargs

    with (
        patch.object(_warmup, "operational_date", return_value=op_date),
        patch.object(response_cache, "set", side_effect=_fake_set),
    ):
        _warmup.cache_paginated_offset(
            cache_prefix="top_payments",
            full_results=[],
            total_count=0,
            page_size=5,
            start_date_str=end_date.isoformat(),
            end_date_str=end_date.isoformat(),
            end_date=end_date,
            build_page_data=lambda *a: {},
            build_empty_data=lambda ps: {"results": [], "page_size": ps},
            use_historical_ttl=use_historical_ttl,
        )
    return captured


def test_empty_active_day_window_uses_short_ttl():
    captured = _run_empty_warm(date(2026, 12, 31))

    assert captured["kwargs"]["timeout"] == response_cache.EXPIRE_CURRENT


def test_empty_historical_window_keeps_24h_ttl():
    captured = _run_empty_warm(date(2026, 12, 30))

    assert captured["kwargs"]["timeout"] == response_cache.EXPIRE_HISTORICAL


def test_warm_today_window_uses_operational_date():
    from core.tasks import tasks_post_import as tasks

    captured = {}

    def _fake_warm_window(label, start, end):
        captured["args"] = (label, start, end)
        return {"keys_warmed": 7, "errors": []}

    def _flag_enabled(name):
        return name == "ANALYTICS_WARMUP_ENABLED"

    with (
        patch.object(tasks.feature_flags, "is_enabled", side_effect=_flag_enabled),
        patch.object(tasks, "operational_date", return_value=date(2026, 12, 31)),
        patch.object(tasks, "_warm_window", side_effect=_fake_warm_window),
    ):
        result = tasks.warm_today_window()

    assert captured["args"] == ("daily", date(2026, 12, 31), date(2026, 12, 31))
    assert result["reference_date"] == "2026-12-31"


def test_warm_analytics_cache_defaults_to_operational_date():
    from core.tasks import tasks_post_import as tasks

    def _flag_enabled(name):
        return name == "ANALYTICS_WARMUP_ENABLED"

    with (
        patch.object(tasks.feature_flags, "is_enabled", side_effect=_flag_enabled),
        patch.object(tasks, "operational_date", return_value=date(2026, 12, 31)),
        patch.object(tasks, "_warm_window", return_value={"keys_warmed": 0, "errors": []}),
    ):
        result = tasks.warm_analytics_cache()

    assert result["reference_date"] == "2026-12-31"
    assert result["windows_warmed"] == 4
