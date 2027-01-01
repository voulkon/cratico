"""Admin superuser gating tests for custom admin views and admin actions."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory
from django.urls import reverse

from admin_custom.admin_classes.backup import BackupAdmin
from admin_custom.sites import admin_site
from core.models.backups import Backup
from core.models.request_profile_run import RequestProfileRun

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_user(db):
    from conftest import UserFactory

    return UserFactory(is_staff=True, is_superuser=False)


@pytest.fixture
def staff_client(staff_user):
    from django.test import Client

    client = Client()
    client.force_login(staff_user)
    return client


@pytest.fixture
def superuser_client(admin_user):
    from django.test import Client

    client = Client()
    client.force_login(admin_user)
    return client


GATED_ADMIN_URLS = [
    ("request_profiler", {}),
    ("request_profiler_status", {"job_id": "job-1"}),
    ("request_profiler_compare", {}),
    ("export_analytics", {}),
    ("trigger_analytics_warmup", {}),
    ("trigger_subscription_checks", {}),
    ("trigger_entity_rankings", {}),
    ("execute_search_command", {}),
    ("run_vacuum", {}),
    ("run_vacuum_bloated", {}),
    ("trigger_postgres_backup", {}),
    ("trigger_opensearch_backup", {}),
    ("cancel_backup", {"backup_id": 1}),
    ("restore_postgres_from_s3", {"s3_key": "backups/postgres/x.dump"}),
    ("restore_opensearch_from_s3", {"snapshot_name": "snap-1"}),
    ("health_refresh_single", {"pk": 1}),
    ("health_fix_entities", {"pk": 1}),
    ("health_retry_extraction", {"pk": 1}),
    ("health_reindex", {"pk": 1}),
    ("health_reextract_entities", {"pk": 1}),
    ("health_relink_relations", {"pk": 1}),
    ("health_update_coverage", {"pk": 1}),
    ("delete_search_suggestion", {"pk": 1}),
    ("toggle_search_suggestion", {"pk": 1}),
    ("move_suggestion_up", {"pk": 1}),
    ("move_suggestion_down", {"pk": 1}),
    ("fetch_daily_decisions", {}),
    ("amount_entity_analysis_refresh_samples", {}),
]


@pytest.mark.parametrize("url_name,kwargs", GATED_ADMIN_URLS)
def test_non_superuser_staff_gets_403(staff_client, url_name, kwargs):
    url = reverse(f"admin:{url_name}", kwargs=kwargs or None)
    resp = staff_client.get(url)
    assert resp.status_code == 403


def test_admin_index_marks_superuser_only_entries(staff_client):
    resp = staff_client.get(reverse("admin:index"))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "(superuser only)" in html
    assert "(writes: superuser only)" in html


def test_non_superuser_staff_cannot_create_suggestion(staff_client):
    resp = staff_client.post(
        reverse("admin:search_suggestion_manager"),
        {"suggestion_type": "organization", "entity_id": "1"},
    )
    assert resp.status_code == 403


def test_non_superuser_staff_cannot_refresh_amount_entity_analysis(staff_client):
    resp = staff_client.post(
        reverse("admin:amount_entity_analysis"), {"action": "refresh"}
    )
    assert resp.status_code == 403


def test_backup_admin_actions_require_superuser(staff_user):
    request = RequestFactory().post("/")
    request.user = staff_user
    model_admin = BackupAdmin(Backup, admin_site)
    queryset = Backup.objects.none()

    with pytest.raises(PermissionDenied):
        model_admin.restore_backup(request, queryset)
    with pytest.raises(PermissionDenied):
        model_admin.cancel_backup_action(request, queryset)


def test_backup_action_urls_require_superuser(staff_user, staff_client):
    perm_change = Permission.objects.get(codename="change_backup")
    perm_view = Permission.objects.get(codename="view_backup")
    staff_user.user_permissions.add(perm_change, perm_view)
    backup = Backup.objects.create(
        backup_type=Backup.BackupType.POSTGRES,
        status=Backup.Status.SUCCESS,
    )

    resp = staff_client.post(
        reverse("admin:core_backup_changelist"),
        {"action": "restore_backup", "_selected_action": [str(backup.pk)]},
    )
    assert resp.status_code == 403

    resp = staff_client.post(
        reverse("admin:core_backup_changelist"),
        {"action": "cancel_backup_action", "_selected_action": [str(backup.pk)]},
    )
    assert resp.status_code == 403


def test_superuser_can_open_profiler_pages(superuser_client):
    run = RequestProfileRun.objects.create(
        task_id="job-1",
        status=RequestProfileRun.Status.PENDING,
        targets=["/api/version/"],
    )

    resp = superuser_client.get(reverse("admin:request_profiler"))
    assert resp.status_code == 200

    resp = superuser_client.get(
        reverse("admin:request_profiler_status", kwargs={"job_id": str(run.id)})
    )
    assert resp.status_code == 200
    assert resp.json()["state"] == "PENDING"

    resp = superuser_client.get(reverse("admin:request_profiler_compare"))
    assert resp.status_code == 200


def test_superuser_can_export_analytics(superuser_client):
    class _FakeRedis:
        def keys(self, _pattern):
            return []

    with patch(
        "admin_custom.views.analytics.redis.get_redis_connection",
        return_value=_FakeRedis(),
    ):
        resp = superuser_client.get(reverse("admin:export_analytics"))
    assert resp.status_code == 200


def test_superuser_can_open_trigger_forms(superuser_client):
    for url_name in (
        "trigger_analytics_warmup",
        "trigger_subscription_checks",
        "trigger_entity_rankings",
    ):
        resp = superuser_client.get(reverse(f"admin:{url_name}"))
        assert resp.status_code == 200


def test_superuser_can_execute_search_command(superuser_client):
    with patch(
        "admin_custom.views.search_management.postgres_search_dashboard._execute_command",
        return_value={"success": True},
    ):
        resp = superuser_client.post(
            reverse("admin:execute_search_command"),
            data='{"command": "check_status"}',
            content_type="application/json",
        )
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_superuser_backup_triggers_allowed(superuser_client, settings):
    settings.INDEX_THE_OPENSEARCH = True
    fake_task = SimpleNamespace(id="task-1")
    with (
        patch(
            "admin_custom.admin_classes.backup.create_backup_task.delay",
            return_value=fake_task,
        ),
        patch(
            "admin_custom.admin_classes.backup.restore_backup_task.delay",
            return_value=fake_task,
        ),
    ):
        for url_name in ("trigger_postgres_backup", "trigger_opensearch_backup"):
            resp = superuser_client.get(reverse(f"admin:{url_name}"))
            assert resp.status_code == 302

        resp = superuser_client.get(
            reverse(
                "admin:restore_postgres_from_s3",
                kwargs={"s3_key": "backups/postgres/x.dump"},
            )
        )
        assert resp.status_code == 302

        resp = superuser_client.get(
            reverse(
                "admin:restore_opensearch_from_s3",
                kwargs={"snapshot_name": "snap-1"},
            )
        )
        assert resp.status_code == 302

        resp = superuser_client.get(
            reverse("admin:cancel_backup", kwargs={"backup_id": 999999})
        )
        assert resp.status_code == 302


def test_superuser_can_refresh_amount_entity_samples(superuser_client, monkeypatch):
    from admin_custom.views import amount_entity_analysis as amount_mod

    monkeypatch.setattr(amount_mod.cache, "get", lambda *args, **kwargs: None)

    resp = superuser_client.get(reverse("admin:amount_entity_analysis_refresh_samples"))
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_superuser_passes_health_guards(superuser_client):
    for url_name in (
        "health_refresh_single",
        "health_fix_entities",
        "health_retry_extraction",
        "health_reindex",
        "health_reextract_entities",
        "health_relink_relations",
        "health_update_coverage",
    ):
        resp = superuser_client.get(reverse(f"admin:{url_name}", kwargs={"pk": 999999}))
        assert resp.status_code == 404


def test_superuser_passes_suggestion_guards(superuser_client):
    for url_name in (
        "delete_search_suggestion",
        "toggle_search_suggestion",
        "move_suggestion_up",
        "move_suggestion_down",
    ):
        resp = superuser_client.get(reverse(f"admin:{url_name}", kwargs={"pk": 999999}))
        assert resp.status_code == 302


def test_superuser_passes_fetch_daily_guard(superuser_client):
    resp = superuser_client.get(reverse("admin:fetch_daily_decisions"))
    assert resp.status_code == 405


def test_read_only_dashboards_stay_available_to_staff(staff_client, monkeypatch):
    from admin_custom.views import amount_entity_analysis as amount_mod

    monkeypatch.setattr(amount_mod.cache, "get", lambda *args, **kwargs: None)

    resp = staff_client.get(reverse("admin:health_dashboard"))
    assert resp.status_code == 200

    resp = staff_client.get(reverse("admin:search_suggestion_manager"))
    assert resp.status_code == 200

    resp = staff_client.get(reverse("admin:amount_entity_analysis"))
    assert resp.status_code == 200


def test_profiler_rejects_oversized_har_upload(superuser_client, monkeypatch, settings):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from admin_custom.views import profiler

    monkeypatch.setattr(profiler, "MAX_HAR_UPLOAD_BYTES", 16)
    upload = SimpleUploadedFile("big.har", b"x" * 32)
    resp = superuser_client.post(
        reverse("admin:request_profiler"), {"har_file": upload}
    )
    assert resp.status_code == 200
    assert any("too large" in error for error in resp.context["errors"])


def test_silk_settings_are_locked_to_superusers(settings, admin_user, staff_user):
    assert settings.SILKY_AUTHENTICATION is True
    assert settings.SILKY_AUTHORISATION is True
    assert settings.SILKY_PERMISSIONS(admin_user) is True
    assert settings.SILKY_PERMISSIONS(staff_user) is False


def test_search_dev_endpoint_requires_authentication(api_client):
    resp = api_client.get(reverse("universal_search_dev"), {"q": "test"})
    assert resp.status_code == 401
