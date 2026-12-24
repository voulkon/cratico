"""Search history isolation and payload validation tests."""

from unittest.mock import patch

import pytest
from django.test import override_settings
from django_redis import get_redis_connection
from rest_framework.test import APIClient

from api.redis_keys import get_ip_search_history_key
from core.services.search_history_service import SearchHistoryService


@pytest.fixture(autouse=True)
def clean_search_history():
    redis = get_redis_connection("default")
    for pattern in ("search_history:*", "ratelimit:search_history:*"):
        for key in redis.scan_iter(pattern):
            redis.delete(key)
    yield
    for pattern in ("search_history:*", "ratelimit:search_history:*"):
        for key in redis.scan_iter(pattern):
            redis.delete(key)


@pytest.fixture
def user_a(db):
    from conftest import UserFactory

    return UserFactory()


@pytest.fixture
def user_b(db):
    from conftest import UserFactory

    return UserFactory()


@pytest.fixture
def client_a(user_a):
    client = APIClient()
    client.force_authenticate(user=user_a)
    return client


@pytest.fixture
def client_b(user_b):
    client = APIClient()
    client.force_authenticate(user=user_b)
    return client


TRACK_URL = "/api/search/history/track-selection/"
HISTORY_URL = "/api/search/history/"
CLEAR_URL = "/api/search/history/clear/"


def _track(client, query="ΔΗΜΟΣ", **extra):
    payload = {
        "query": query,
        "result_type": "organization",
        "result_id": "100000001",
        "result_name": "ΔΗΜΟΣ ΑΘΗΝΑΙΩΝ",
        "result_url": "/entity/organization/100000001",
    }
    payload.update(extra)
    return client.post(TRACK_URL, payload, format="json")


class TestAuthenticatedIsolation:
    def test_users_only_see_their_own_history(self, client_a, client_b):
        assert _track(client_a, query="alpha query").status_code == 200

        resp_a = client_a.get(HISTORY_URL)
        resp_b = client_b.get(HISTORY_URL)

        assert [item["query"] for item in resp_a.data["history"]] == ["alpha query"]
        assert resp_b.data["history"] == []

    def test_authenticated_tracking_does_not_write_ip_bucket(self, client_a):
        assert _track(client_a, query="alpha query").status_code == 200
        redis = get_redis_connection("default")
        assert list(redis.scan_iter("search_history:ip:*")) == []
        assert list(redis.scan_iter("search_history:anon:*")) == []


class TestAnonymousIsolation:
    def test_shared_ip_anonymous_clients_do_not_share_history(self):
        first = APIClient()
        second = APIClient()
        ip = {"REMOTE_ADDR": "8.8.8.8"}

        assert _track(first, query="first query").status_code == 200
        assert _track(second, query="second query").status_code == 200

        first_queries = [
            item["query"] for item in first.get(HISTORY_URL, **ip).data["history"]
        ]
        second_queries = [
            item["query"] for item in second.get(HISTORY_URL, **ip).data["history"]
        ]

        assert first_queries == ["first query"]
        assert second_queries == ["second query"]
        redis = get_redis_connection("default")
        assert list(redis.scan_iter("search_history:ip:*")) == []

    @patch("api.views.search.entity_search.get_entities_fast")
    def test_anonymous_search_issues_cookie_and_scopes_history(self, mock_search):
        mock_search.return_value = {
            "query": "alpha",
            "results": {},
            "total_count": 0,
        }
        client = APIClient()
        resp = client.get(
            "/api/search/entities-fast/", {"q": "alpha", "types": "organization"}
        )
        assert resp.status_code == 200
        assert "search_history_anon" in resp.cookies

        history = client.get(HISTORY_URL).data["history"]
        assert [item["query"] for item in history] == ["alpha"]

    def test_signed_cookie_is_issued_and_tampering_is_rejected(self):
        client = APIClient()
        response = _track(client, query="cookie query")
        assert response.status_code == 200
        assert "search_history_anon" in response.cookies

        original = client.cookies["search_history_anon"].value
        client.cookies["search_history_anon"] = original + "tampered"
        resp = client.get(HISTORY_URL)
        assert resp.data["history"] == []
        assert "search_history_anon" in resp.cookies
        assert resp.cookies["search_history_anon"].value != original + "tampered"


class TestTrackPayloadValidation:
    @pytest.mark.parametrize(
        "payload",
        [
            {"query": ["not", "a", "string"]},
            {"query": "x" * 201},
            {"query": "valid", "result_type": ["organization"]},
            {"query": "valid", "result_type": "bad type!"},
            {"query": "valid", "result_id": 123},
            {"query": "valid", "result_name": {"nested": "object"}},
            {"query": "valid", "result_name": "n" * 301},
            {"query": "valid", "result_url": "javascript:alert(1)"},
            {"query": "valid", "result_url": "data:text/html,<script>"},
            {"query": "valid", "result_url": "//evil.example/path"},
            {"query": "valid", "result_url": "https://evil.example/path"},
            {"query": "valid", "result_url": "http://user:pass@diavgeia.gov.gr/"},
            {"query": "valid", "result_url": "/\\evil.example"},
            {"query": "valid", "result_url": "https://evil.example/" + "a" * 600},
        ],
    )
    def test_rejects_malformed_or_unsafe_payload(self, client_a, payload):
        resp = client_a.post(TRACK_URL, payload, format="json")
        assert resp.status_code == 400

    @pytest.mark.parametrize(
        "url",
        [
            "/entity/unit/100092757",
            "https://diavgeia.gov.gr/decision/view/ADA1",
        ],
    )
    def test_accepts_valid_urls(self, client_a, url):
        resp = _track(client_a, query="valid query", result_url=url)
        assert resp.status_code == 200
        history = client_a.get(HISTORY_URL).data["history"]
        assert history[0]["selected_item_url"] == url

    def test_rejects_oversized_entry_at_service_boundary(self):
        from conftest import UserFactory

        service = SearchHistoryService()
        user = UserFactory()
        assert (
            service.track_search(
                query="valid query",
                user_id=user.id,
                filters_applied={"blob": "x" * 5000},
            )
            is False
        )
        assert service.get_user_history(user.id) == []


class TestTrackingThrottle:
    @override_settings(
        SEARCH_HISTORY_TRACK_THROTTLE_RATES={"identity": "3/m", "ip": "100/m"}
    )
    def test_track_endpoint_returns_429_after_limit(self, client_a):
        for i in range(3):
            assert _track(client_a, query=f"query {i}").status_code == 200
        resp = _track(client_a, query="query over limit")
        assert resp.status_code == 429
        assert resp["Retry-After"]


class TestCaps:
    def test_entries_per_key_are_capped(self):
        from conftest import UserFactory

        service = SearchHistoryService()
        user = UserFactory()
        for i in range(120):
            service.track_search(query=f"query number {i}", user_id=user.id)
        history = service.get_user_history(user.id, limit=200)
        assert len(history) == 100


class TestClearAllScopes:
    def test_clear_deletes_user_anon_and_legacy_ip_scopes(self, client_a):
        from api.utils.search_history import ANON_COOKIE_NAME

        anon = APIClient()
        assert _track(anon, query="anon query").status_code == 200
        anon_cookie = anon.cookies[ANON_COOKIE_NAME].value

        client_a.cookies[ANON_COOKIE_NAME] = anon_cookie
        assert _track(client_a, query="user query").status_code == 200

        service = SearchHistoryService()
        service._add_to_history(
            key=get_ip_search_history_key("127.0.0.1"),
            query="legacy query",
            metadata={
                "query": "legacy query",
                "normalized_query": "legacy query",
                "timestamp": 1.0,
            },
            timestamp=1.0,
            recording_mode="all",
        )

        redis = get_redis_connection("default")
        keys_before = set(redis.scan_iter("search_history:*"))
        assert any(b":user:" in key for key in keys_before)
        assert any(b":anon:" in key for key in keys_before)
        assert any(b":ip:" in key for key in keys_before)

        resp = client_a.post(CLEAR_URL)
        assert resp.status_code == 200
        assert set(redis.scan_iter("search_history:*")) == set()

    def test_anonymous_can_clear_own_history(self):
        client = APIClient()
        assert _track(client, query="anonymous query").status_code == 200
        redis = get_redis_connection("default")
        assert list(redis.scan_iter("search_history:anon:*"))

        resp = client.post(CLEAR_URL)
        assert resp.status_code == 200
        assert list(redis.scan_iter("search_history:anon:*")) == []


class TestStoredUrlSanitization:
    def test_legacy_poisoned_url_is_not_returned(self, client_a, user_a):
        service = SearchHistoryService()
        service._add_to_history(
            key=f"search_history:user:{user_a.id}",
            query="legacy query",
            metadata={
                "query": "legacy query",
                "normalized_query": "legacy query",
                "timestamp": 100.0,
                "is_selection": True,
                "entity_type": "organization",
                "selected_item_id": "missing-org",
                "selected_item_url": "javascript:alert(1)",
            },
            timestamp=100.0,
            recording_mode="all",
        )
        resp = client_a.get("/api/search/history/recently-visited/")
        assert resp.status_code == 200
        assert "javascript:" not in str(resp.data)
