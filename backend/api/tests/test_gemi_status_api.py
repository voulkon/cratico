import pytest
from django.utils import timezone

from conftest import AFMEntityFactory

pytestmark = pytest.mark.django_db


class _FakeRedis:
    def __init__(self, active=False, pending=False, fail=False):
        self.active = active
        self.pending = pending
        self.fail = fail

    def sismember(self, key, afm):
        if self.fail:
            raise RuntimeError("redis down")
        return self.active

    def zscore(self, key, afm):
        if self.fail:
            raise RuntimeError("redis down")
        return 1.0 if self.pending else None


class TestAfmEntityGemiStatus:
    def test_returns_lightweight_status(self, api_client):
        entity = AFMEntityFactory(
            gemi_lookup_attempted=None,
            gemi_lookup_success=False,
            gemi_companies_count=0,
        )

        resp = api_client.get(f"/api/entity/afm/{entity.afm}/gemi-status/")

        assert resp.status_code == 200
        assert resp.data["afm"] == entity.afm
        assert resp.data["gemi_lookup_attempted"] is None
        assert resp.data["gemi_lookup_success"] is False
        assert resp.data["gemi_companies_count"] == 0
        assert resp.data["queue_status"] is None

    def test_reports_queue_status(self, api_client, monkeypatch):
        from api.views.entities import details

        entity = AFMEntityFactory()
        monkeypatch.setattr(details, "_get_afm_queue_status", lambda afm: "pending")

        resp = api_client.get(f"/api/entity/afm/{entity.afm}/gemi-status/")

        assert resp.status_code == 200
        assert resp.data["queue_status"] == "pending"

    def test_returns_attempted_and_success_fields(self, api_client):
        entity = AFMEntityFactory(
            gemi_lookup_attempted=timezone.now(),
            gemi_lookup_success=True,
            gemi_companies_count=2,
        )

        resp = api_client.get(f"/api/entity/afm/{entity.afm}/gemi-status/")

        assert resp.status_code == 200
        assert resp.data["gemi_lookup_attempted"] is not None
        assert resp.data["gemi_lookup_success"] is True
        assert resp.data["gemi_companies_count"] == 2

    def test_unknown_afm_404(self, api_client):
        resp = api_client.get("/api/entity/afm/000000000/gemi-status/")
        assert resp.status_code == 404


class TestGetAfmQueueStatus:
    def test_active_is_processing(self, monkeypatch):
        from api.views.entities import details

        monkeypatch.setattr(
            details, "get_redis_connection", lambda *_: _FakeRedis(active=True)
        )
        assert details._get_afm_queue_status("123") == "processing"

    def test_pending_is_pending(self, monkeypatch):
        from api.views.entities import details

        monkeypatch.setattr(
            details, "get_redis_connection", lambda *_: _FakeRedis(pending=True)
        )
        assert details._get_afm_queue_status("123") == "pending"

    def test_not_queued_is_none(self, monkeypatch):
        from api.views.entities import details

        monkeypatch.setattr(details, "get_redis_connection", lambda *_: _FakeRedis())
        assert details._get_afm_queue_status("123") is None

    def test_redis_failure_degrades_to_none(self, monkeypatch):
        from api.views.entities import details

        monkeypatch.setattr(
            details, "get_redis_connection", lambda *_: _FakeRedis(fail=True)
        )
        assert details._get_afm_queue_status("123") is None
