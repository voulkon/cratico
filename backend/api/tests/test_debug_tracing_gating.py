"""
Security tests for task 07: debug-tracing endpoints must not be publicly
reachable, must be admin-only while enabled for local development, and must
not create users or leak PII into trace spans.
"""

import importlib

import pytest
from api.views.tracing_test_views import tracing_test_views
from django.test import Client, override_settings
from django.urls import clear_url_caches, resolve

DEBUG_ENV_URL = "/api/debug-tracing/environment/"
DEBUG_ERROR_URL = "/api/debug-tracing/test-error/"
DEBUG_CELERY_URL = "/api/debug-tracing/test-celery/"


def _point_jaeger_at_localhost(monkeypatch):
    monkeypatch.setenv("JAEGER_HOST", "127.0.0.1")
    monkeypatch.setenv("JAEGER_PORT", "1")


@pytest.mark.django_db
class TestDebugTracingPermissions:
    def test_anonymous_cannot_access_debug_view(self, api_client, monkeypatch):
        _point_jaeger_at_localhost(monkeypatch)
        response = api_client.get(DEBUG_ENV_URL)
        assert response.status_code in (401, 403)

    def test_regular_user_cannot_access_debug_view(
        self, authenticated_client, monkeypatch
    ):
        _point_jaeger_at_localhost(monkeypatch)
        response = authenticated_client.get(DEBUG_ENV_URL)
        assert response.status_code == 403

    def test_staff_user_can_access_debug_view(self, admin_client, monkeypatch):
        _point_jaeger_at_localhost(monkeypatch)
        response = admin_client.get(DEBUG_ENV_URL)
        assert response.status_code == 200


@pytest.mark.django_db
class TestPlainDjangoDebugViews:
    def test_anonymous_redirected(self):
        response = Client().get(DEBUG_ERROR_URL)
        assert response.status_code == 302

    def test_regular_user_redirected(self, client, user):
        client.force_login(user)
        response = client.get(DEBUG_ERROR_URL)
        assert response.status_code == 302

    def test_staff_allowed(self, client, admin_user):
        client.force_login(admin_user)
        response = client.get(DEBUG_ERROR_URL)
        assert response.status_code == 200


@pytest.mark.django_db
class TestDebugViewHardening:
    def test_test_user_operations_removed(self):
        assert not hasattr(tracing_test_views, "test_user_operations")

    def test_celery_delay_is_capped(self, admin_client, monkeypatch):
        captured = []

        class FakeTask:
            id = "fake-task-id"

            def delay(self, delay_seconds):
                captured.append(delay_seconds)
                return self

        monkeypatch.setattr(
            "api.tasks.debug_tracing.test_tracing_task", FakeTask()
        )

        response = admin_client.post(
            DEBUG_CELERY_URL, {"delay": 99999}, format="json"
        )
        assert response.status_code == 200
        assert captured == [tracing_test_views.MAX_DEBUG_DELAY_SECONDS]
        assert response.json()["delay_seconds"] == (
            tracing_test_views.MAX_DEBUG_DELAY_SECONDS
        )

    def test_celery_invalid_delay_rejected(self, admin_client):
        response = admin_client.post(
            DEBUG_CELERY_URL, {"delay": "not-a-number"}, format="json"
        )
        assert response.status_code == 400

    def test_nested_tracing_does_not_expose_user_pii(self, client, admin_user):
        client.force_login(admin_user)
        response = client.get("/api/debug-tracing/test-nested/")
        assert response.status_code == 200
        payload = response.json()
        assert "email" not in payload
        assert "username" not in payload


class TestDebugRoutingGate:
    def test_debug_routes_mounted_even_when_debug_false(self):
        import api.urls as api_urls

        try:
            with override_settings(DEBUG=False):
                importlib.reload(api_urls)
                clear_url_caches()
                names = {
                    getattr(p, "name", None) for p in api_urls.urlpatterns
                }
                assert "debug-environment" in names
                assert resolve(DEBUG_ENV_URL)
        finally:
            importlib.reload(api_urls)
            clear_url_caches()

    def test_debug_routes_still_deny_anonymous(self):
        response = Client().get(DEBUG_ENV_URL)
        assert response.status_code in (401, 403)
