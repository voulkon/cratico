"""Tests for the ImportJob admin "Seed Today (Hourly)" helper view."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.urls import resolve, reverse
from django.utils import timezone

from core.models.import_jobs import ImportJobType

pytestmark = pytest.mark.django_db


class _QueueRecorder:
    calls = []

    def __init__(self, *args, **kwargs):
        pass

    def enqueue_job(self, **kwargs):
        type(self).calls.append(kwargs)
        return SimpleNamespace(
            id=42, status="FETCHING", refresh_from_db=lambda: None
        )


@pytest.fixture(autouse=True)
def _reset_queue_recorder():
    _QueueRecorder.calls = []


def _url():
    return reverse("admin:import_job_seed_hourly")


def test_seed_hourly_page_renders(client, admin_user):
    client.force_login(admin_user)

    response = client.get(_url())

    assert response.status_code == 200
    html = response.content.decode()
    assert "Seed Today (Hourly Import)" in html
    assert 'name="window_minutes"' in html
    assert 'name="apply_profile"' in html


def test_changelist_shows_seed_hourly_button(client, admin_user):
    client.force_login(admin_user)

    response = client.get(reverse("admin:core_importjob_changelist"))

    assert response.status_code == 200
    assert _url() in response.content.decode()


def test_post_queues_hourly_job_and_applies_profile(client, admin_user):
    client.force_login(admin_user)

    with (
        patch(
            "core.services.quickstart_seed_service.ImportJobQueue",
            _QueueRecorder,
        ),
        patch(
            "core.services.quickstart_seed_service.apply_feature_profile",
            return_value={"enabled": [], "disabled": []},
        ) as apply_profile,
    ):
        response = client.post(
            _url(),
            {"window_minutes": "20", "apply_profile": "1"},
        )

    assert response.status_code == 302
    assert response["Location"] == reverse("admin:core_importjob_changelist")

    assert len(_QueueRecorder.calls) == 1
    kwargs = _QueueRecorder.calls[0]
    assert kwargs["target_date"] == timezone.localdate()
    assert kwargs["import_type"] == ImportJobType.HOURLY
    assert kwargs["created_by"] == admin_user
    assert "window_from_estimate" in kwargs["search_params"]

    from core.services.quickstart_seed_service import LIGHT_PROFILE

    apply_profile.assert_called_once_with(LIGHT_PROFILE)


def test_post_without_profile_checkbox_leaves_flags_alone(client, admin_user):
    client.force_login(admin_user)

    with (
        patch(
            "core.services.quickstart_seed_service.ImportJobQueue",
            _QueueRecorder,
        ),
        patch(
            "core.services.quickstart_seed_service.apply_feature_profile"
        ) as apply_profile,
    ):
        response = client.post(_url(), {"window_minutes": "15"})

    assert response.status_code == 302
    assert len(_QueueRecorder.calls) == 1
    apply_profile.assert_not_called()


def test_post_rejects_window_below_overlap(client, admin_user):
    client.force_login(admin_user)

    with patch(
        "core.services.quickstart_seed_service.ImportJobQueue",
        _QueueRecorder,
    ):
        response = client.post(_url(), {"window_minutes": "5"})

    assert response.status_code == 302
    assert response["Location"] == _url()
    assert _QueueRecorder.calls == []


def test_route_resolves_to_import_job_admin():
    match = resolve(_url())

    assert match.url_name == "import_job_seed_hourly"
