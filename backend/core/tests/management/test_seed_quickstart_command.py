from datetime import date, datetime, timedelta, timezone as dt_timezone
from io import StringIO
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from core.management.commands import seed_quickstart
from core.models.feature_flags import FeatureFlag
from core.models.import_jobs import ImportJobType
from core.models.sync_status import SyncStatus
from core.services.quickstart_seed_service import (
    compute_hourly_watermark,
)

pytestmark = [pytest.mark.django_db, pytest.mark.fast]

TODAY = date(2026, 11, 21)


class _FakeDiscovery:
    def __init__(self):
        self.rows = []
        self.discovery_called = False

    def get_all_official_daily_counts(self):
        self.discovery_called = True
        return list(self.rows)


class _QueueRecorder:
    calls = []

    def enqueue_job(self, **kwargs):
        type(self).calls.append(kwargs)
        return SimpleNamespace(id=7, status="FETCHING", refresh_from_db=lambda: None)


@pytest.fixture
def discovery(monkeypatch):
    fake = _FakeDiscovery()
    _QueueRecorder.calls = []
    monkeypatch.setattr(seed_quickstart, "DecisionFetchReconcileService", lambda: fake)
    monkeypatch.setattr(seed_quickstart, "ImportJobQueue", _QueueRecorder)
    monkeypatch.setattr(
        seed_quickstart,
        "apply_feature_profile",
        lambda profile: {"enabled": [], "disabled": []},
    )
    monkeypatch.setattr(seed_quickstart.timezone, "localdate", lambda: TODAY)
    return fake


def test_picks_most_recent_completed_day_in_range(discovery):
    discovery.rows = [
        {"date": date(2026, 11, 21), "count": 495},
        {"date": date(2026, 11, 20), "count": 27287},
        {"date": date(2026, 11, 15), "count": 569},
        {"date": date(2026, 11, 14), "count": 421},
    ]

    call_command("seed_quickstart", stdout=StringIO())

    assert len(_QueueRecorder.calls) == 1
    kwargs = _QueueRecorder.calls[0]
    assert kwargs["target_date"] == date(2026, 11, 15)
    assert kwargs["import_type"] == ImportJobType.DAILY


def test_skips_today(discovery):
    discovery.rows = [
        {"date": TODAY, "count": 200},
        {"date": date(2026, 11, 14), "count": 421},
    ]

    call_command("seed_quickstart", stdout=StringIO())

    assert _QueueRecorder.calls[0]["target_date"] == date(2026, 11, 14)


def test_above_range_uses_smallest_above(discovery):
    discovery.rows = [
        {"date": date(2026, 11, 20), "count": 9000},
        {"date": date(2026, 11, 15), "count": 2000},
        {"date": date(2026, 11, 14), "count": 1500},
    ]

    call_command("seed_quickstart", stdout=StringIO())

    assert _QueueRecorder.calls[0]["target_date"] == date(2026, 11, 14)


def test_explicit_date_skips_discovery(discovery):
    discovery.rows = [{"date": date(2026, 11, 15), "count": 569}]

    call_command("seed_quickstart", "--date", "2026-11-15", stdout=StringIO())

    assert not discovery.discovery_called
    assert _QueueRecorder.calls[0]["target_date"] == date(2026, 11, 15)


def test_dry_run_does_not_enqueue(discovery):
    discovery.rows = [{"date": date(2026, 11, 15), "count": 569}]

    call_command("seed_quickstart", "--dry-run", stdout=StringIO())

    assert _QueueRecorder.calls == []


def test_falls_back_to_yesterday_without_official_counts(discovery):
    discovery.rows = []

    call_command("seed_quickstart", stdout=StringIO())

    assert _QueueRecorder.calls[0]["target_date"] == date(2026, 11, 20)


def test_default_applies_light_profile(discovery, monkeypatch):
    discovery.rows = [{"date": date(2026, 11, 15), "count": 569}]
    calls = []
    monkeypatch.setattr(
        seed_quickstart,
        "apply_feature_profile",
        lambda profile: calls.append(profile) or {"enabled": [], "disabled": []},
    )

    call_command("seed_quickstart", stdout=StringIO())

    assert calls == [seed_quickstart.LIGHT_PROFILE]


def test_full_flag_applies_full_profile(discovery, monkeypatch):
    discovery.rows = [{"date": date(2026, 11, 15), "count": 569}]
    calls = []
    monkeypatch.setattr(
        seed_quickstart,
        "apply_feature_profile",
        lambda profile: calls.append(profile) or {"enabled": [], "disabled": []},
    )

    call_command("seed_quickstart", "--full", stdout=StringIO())

    assert calls == [seed_quickstart.FULL_PROFILE]


def test_no_post_import_leaves_flags_alone(discovery, monkeypatch):
    discovery.rows = [{"date": date(2026, 11, 15), "count": 569}]
    calls = []
    monkeypatch.setattr(
        seed_quickstart,
        "apply_feature_profile",
        lambda profile: calls.append(profile) or {"enabled": [], "disabled": []},
    )

    call_command("seed_quickstart", "--no-post-import", stdout=StringIO())

    assert calls == []


def test_no_post_import_conflicts_with_full(discovery):
    with pytest.raises(CommandError):
        call_command("seed_quickstart", "--no-post-import", "--full", stdout=StringIO())


@pytest.mark.django_db
def test_apply_feature_profile_enables_and_disables_flags():
    seed_quickstart.apply_feature_profile(seed_quickstart.FULL_PROFILE)

    changed = seed_quickstart.apply_feature_profile(seed_quickstart.LIGHT_PROFILE)

    assert changed["enabled"] == []
    assert set(changed["disabled"]) == {
        "POST_IMPORT_AMOUNT_VERIFICATION_ENABLED",
        "EXTRACT_THE_DOCS_FROM_PDFS",
        "HAVE_AFM_FETCH_JOB",
        "COUNTERPART_RECOVERY_ENABLED",
    }
    for key, desired in seed_quickstart.LIGHT_PROFILE.items():
        assert FeatureFlag.objects.get(key=key).enabled is desired

    again = seed_quickstart.apply_feature_profile(seed_quickstart.LIGHT_PROFILE)
    assert again == {"enabled": [], "disabled": []}


def test_hourly_enqueues_today_with_requested_window(discovery):
    call_command(
        "seed_quickstart", "--hourly", "--window-minutes", "20", stdout=StringIO()
    )

    assert not discovery.discovery_called
    assert len(_QueueRecorder.calls) == 1
    kwargs = _QueueRecorder.calls[0]
    assert kwargs["target_date"] == TODAY
    assert kwargs["import_type"] == ImportJobType.HOURLY
    assert kwargs["search_params"]["force"] is False
    assert "window_from_estimate" in kwargs["search_params"]

    # window = watermark - overlap, so for 20 min the watermark is now - 10 min
    row = SyncStatus.objects.get(sync_type="decisions_hourly")
    expected_watermark = timezone.now() - timedelta(minutes=10)
    assert abs((row.last_sync_timestamp - expected_watermark).total_seconds()) < 10

    window_from_estimate = datetime.fromisoformat(
        kwargs["search_params"]["window_from_estimate"]
    )
    expected_window_from = timezone.now() - timedelta(minutes=20)
    assert abs((window_from_estimate - expected_window_from).total_seconds()) < 10


def test_hourly_dry_run_does_not_touch_watermark_or_enqueue(discovery):
    call_command(
        "seed_quickstart", "--hourly", "--dry-run", stdout=StringIO()
    )

    assert _QueueRecorder.calls == []
    assert not SyncStatus.objects.filter(sync_type="decisions_hourly").exists()


def test_hourly_rejects_date(discovery):
    with pytest.raises(CommandError):
        call_command(
            "seed_quickstart",
            "--hourly",
            "--date",
            "2026-11-15",
            stdout=StringIO(),
        )


def test_window_minutes_requires_hourly(discovery):
    with pytest.raises(CommandError):
        call_command(
            "seed_quickstart", "--window-minutes", "20", stdout=StringIO()
        )


def test_hourly_rejects_window_below_overlap(discovery):
    with pytest.raises(CommandError):
        call_command(
            "seed_quickstart", "--hourly", "--window-minutes", "5", stdout=StringIO()
        )


def test_compute_hourly_watermark_places_window_exactly():
    now = datetime(2026, 11, 21, 12, 0, tzinfo=dt_timezone.utc)

    watermark, window_from = compute_hourly_watermark(30, now=now)

    assert now - window_from == timedelta(minutes=30)
    assert now - watermark == timedelta(minutes=20)


def test_compute_hourly_watermark_rejects_below_overlap():
    with pytest.raises(ValueError):
        compute_hourly_watermark(5)
