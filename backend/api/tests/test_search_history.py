"""Unit tests for search-history identity, URL, and payload utilities."""

from types import SimpleNamespace

import pytest
from django.core import signing
from django.http import HttpResponse
from django.test import override_settings

from api.redis_keys import SEARCH_HISTORY_EXPIRE
from api.utils.search_history import (
    ANON_COOKIE_NAME,
    get_anonymous_history_id,
    get_history_owner,
    is_valid_result_url,
    set_anonymous_history_cookie,
    validate_track_selection_payload,
    with_search_history_identity,
)


def _request(*, cookies=None, meta=None, authenticated=False, user_id=1):
    return SimpleNamespace(
        COOKIES=cookies or {},
        META=meta or {},
        user=SimpleNamespace(is_authenticated=authenticated, id=user_id),
    )


class TestResultUrlValidation:
    @pytest.mark.parametrize(
        "url",
        [
            "",
            "/",
            "/entity/unit/100092757",
            "/decision/123?tab=content#top",
            "https://diavgeia.gov.gr/decision/view/ADA1",
            "http://www.diavgeia.gov.gr/",
        ],
    )
    def test_accepts_relative_and_allowlisted_urls(self, url):
        assert is_valid_result_url(url) is True

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://app.example.com"],
        ALLOWED_HOSTS=["api.example.com"],
    )
    @pytest.mark.parametrize(
        "url",
        [
            "https://app.example.com/entity/unit/1",
            "https://api.example.com/entity/unit/1",
        ],
    )
    def test_accepts_configured_frontend_and_api_hosts(self, url):
        assert is_valid_result_url(url) is True

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://app.example.com"],
        ALLOWED_HOSTS=["api.example.com"],
    )
    def test_rejects_unknown_absolute_host(self):
        assert is_valid_result_url("https://evil.example.com/x") is False

    @pytest.mark.parametrize(
        "url",
        [
            None,
            123,
            "   ",
            "javascript:alert(1)",
            "JaVaScRiPt:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "vbscript:msgbox(1)",
            "file:///etc/passwd",
            "//evil.example/path",
            "/\\evil.example",
            "http://evil.example/",
            "http://user:pass@diavgeia.gov.gr/",
            "https://diavgeia.gov.gr/pa th",
            "https://diavgeia.gov.gr/line\nbreak",
            "https://evil.example/" + "a" * 600,
        ],
    )
    def test_rejects_unsafe_or_malformed_urls(self, url):
        assert is_valid_result_url(url) is False


class TestTrackSelectionPayloadValidation:
    def test_cleans_valid_payload(self):
        payload, error = validate_track_selection_payload(
            {
                "query": "  ΔΗΜΟΣ  ",
                "result_type": "organization",
                "result_id": "100",
                "result_name": "  ΔΗΜΟΣ  ",
                "result_url": " /entity/organization/100 ",
            }
        )
        assert error is None
        assert payload == {
            "query": "ΔΗΜΟΣ",
            "result_type": "organization",
            "result_id": "100",
            "result_name": "ΔΗΜΟΣ",
            "result_url": "/entity/organization/100",
        }

    def test_optional_empty_fields_become_none(self):
        payload, error = validate_track_selection_payload(
            {
                "query": "valid query",
                "result_type": "custom_type",
                "result_id": "  ",
                "result_name": "",
                "result_url": "",
            }
        )
        assert error is None
        assert payload["result_type"] == "custom_type"
        assert payload["result_id"] is None
        assert payload["result_name"] is None
        assert payload["result_url"] is None

    def test_rejects_non_mapping_payload(self):
        payload, error = validate_track_selection_payload(["not", "a", "mapping"])
        assert payload is None
        assert error == "Invalid payload"

    @pytest.mark.parametrize(
        "data",
        [
            {},
            {"query": ""},
            {"query": ["list"]},
            {"query": "x" * 201},
            {"query": "valid", "result_type": 5},
            {"query": "valid", "result_type": "bad type!"},
            {"query": "valid", "result_id": 5},
            {"query": "valid", "result_id": "x" * 129},
            {"query": "valid", "result_name": {"nested": 1}},
            {"query": "valid", "result_name": "x" * 301},
            {"query": "valid", "result_url": 5},
            {"query": "valid", "result_url": "javascript:alert(1)"},
            {"query": "valid", "result_url": "x" * 513},
        ],
    )
    def test_rejects_invalid_payloads(self, data):
        payload, error = validate_track_selection_payload(data)
        assert payload is None
        assert error


class TestAnonymousIdentity:
    def test_create_disabled_returns_none_without_cookie(self):
        request = _request()
        assert get_anonymous_history_id(request, create=False) is None

    def test_creation_is_stable_within_request_and_round_trips(self):
        request = _request()
        sid = get_anonymous_history_id(request, create=True)
        assert sid
        assert get_anonymous_history_id(request, create=True) == sid
        signed_value = request._new_search_history_cookie
        assert signed_value

        second_request = _request(cookies={ANON_COOKIE_NAME: signed_value})
        assert get_anonymous_history_id(second_request, create=False) == sid
        assert not hasattr(second_request, "_new_search_history_cookie")

    def test_tampered_signed_cookie_is_rejected(self):
        request = _request()
        original_sid = get_anonymous_history_id(request, create=True)
        signed_value = request._new_search_history_cookie

        tampered = signed_value + "tampered"
        second_request = _request(cookies={ANON_COOKIE_NAME: tampered})
        assert get_anonymous_history_id(second_request, create=False) is None
        new_sid = get_anonymous_history_id(second_request, create=True)
        assert new_sid and new_sid != original_sid
        assert second_request._new_search_history_cookie != tampered

    def test_wrong_salt_signature_is_rejected(self):
        sid = "valid-anonymous-session-id-1234"
        bad_cookie = signing.dumps(sid, salt="wrong-salt", compress=True)
        request = _request(cookies={ANON_COOKIE_NAME: bad_cookie})
        assert get_anonymous_history_id(request, create=False) is None

    def test_history_owner_scopes_authenticated_and_anonymous(self):
        authenticated = _request(authenticated=True, user_id=7)
        user_id, anon_id = get_history_owner(authenticated, create_anonymous=True)
        assert user_id == 7
        assert anon_id is None
        assert not hasattr(authenticated, "_new_search_history_cookie")

        anonymous = _request(authenticated=False)
        user_id, anon_id = get_history_owner(anonymous, create_anonymous=True)
        assert user_id is None
        assert anon_id
        assert hasattr(anonymous, "_new_search_history_cookie")

    def test_set_cookie_attributes_and_skip_for_authenticated(self):
        request = _request()
        get_anonymous_history_id(request, create=True)
        response = set_anonymous_history_cookie(HttpResponse(), request)
        assert ANON_COOKIE_NAME in response.cookies
        morsel = response.cookies[ANON_COOKIE_NAME]
        assert int(morsel["max-age"]) == SEARCH_HISTORY_EXPIRE
        assert morsel["samesite"] == "Lax"
        assert bool(morsel["httponly"]) is True
        assert request._new_search_history_cookie is None

        auth_request = _request(authenticated=True)
        auth_request._new_search_history_cookie = "signed-value"
        auth_response = set_anonymous_history_cookie(HttpResponse(), auth_request)
        assert ANON_COOKIE_NAME not in auth_response.cookies

    @override_settings(SESSION_COOKIE_SECURE=True)
    def test_secure_cookie_when_configured(self):
        request = _request()
        get_anonymous_history_id(request, create=True)
        response = set_anonymous_history_cookie(HttpResponse(), request)
        assert response.cookies[ANON_COOKIE_NAME]["secure"] is True

    def test_decorator_sets_cookie_on_response(self):
        @with_search_history_identity
        def view(request):
            get_anonymous_history_id(request, create=True)
            return HttpResponse("ok")

        request = _request()
        response = view(request)
        assert ANON_COOKIE_NAME in response.cookies
