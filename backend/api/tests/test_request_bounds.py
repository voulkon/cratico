"""Tests for request bound parsing and public streaming rate limiting (task 17)."""

from unittest.mock import MagicMock, patch

import pytest
from django.test import RequestFactory, override_settings
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from api.utils.request_bounds import (
    MAX_LIMIT,
    MAX_OFFSET,
    parse_limit,
    parse_offset,
    parse_page,
    parse_page_size,
)

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


def _req(**params):
    return RequestFactory().get("/", params)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_parse_limit_defaults_and_clamps():
    assert parse_limit(_req(), 5, max=100) == 5
    assert parse_limit(_req(limit="25"), 5, max=100) == 25
    assert parse_limit(_req(limit="999999"), 5, max=100) == 100
    assert parse_limit(_req(limit="0"), 5, max=100) == 0


def test_parse_limit_rejects_non_integer_and_negative():
    with pytest.raises(APIException) as exc:
        parse_limit(_req(limit="abc"), 5, max=100)
    assert exc.value.status_code == 400

    with pytest.raises(APIException) as exc:
        parse_limit(_req(limit="-1"), 5, max=100)
    assert exc.value.status_code == 400


def test_parse_offset_rejects_negative_and_clamps_high():
    assert parse_offset(_req()) == 0
    assert parse_offset(_req(offset="50")) == 50
    assert parse_offset(_req(offset=str(MAX_OFFSET + 5000))) == MAX_OFFSET
    with pytest.raises(APIException):
        parse_offset(_req(offset="-1"))
    with pytest.raises(APIException):
        parse_offset(_req(offset="nope"))


def test_parse_page_and_page_size_bounds():
    assert parse_page(_req()) == 1
    assert parse_page(_req(page=str(10**9))) <= 100_000
    with pytest.raises(APIException):
        parse_page(_req(page="0"))
    with pytest.raises(APIException):
        parse_page(_req(page="abc"))

    assert parse_page_size(_req(), default=20, max=100) == 20
    assert parse_page_size(_req(page_size="999999"), default=20, max=100) == 100
    with pytest.raises(APIException):
        parse_page_size(_req(page_size="0"), default=20, max=100)


# ---------------------------------------------------------------------------
# Endpoint integration
# ---------------------------------------------------------------------------


def test_browse_invalid_limit_returns_400(api_client):
    resp = api_client.get("/api/browse/entities/", {"limit": "abc"})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_browse_clamps_limit_and_offset(api_client):
    captured = {}

    def fake_browse(self, **kwargs):
        captured.update(kwargs)
        return {"results": [], "has_more": False, "total_count": 0, "available_letters": []}

    with patch("api.views.browse.BrowseService.browse_entities", fake_browse):
        resp = api_client.get(
            "/api/browse/entities/",
            {"limit": "999999", "offset": "99999999", "type": "organization"},
        )
    assert resp.status_code == 200
    assert captured["limit"] == 200
    assert captured["offset"] == MAX_OFFSET


def test_document_search_clamps_limit_and_rejects_bad_int(api_client):
    bad = api_client.get("/api/search/documents/", {"q": "test", "limit": "nope"})
    assert bad.status_code == 400

    fake_result = {"results": [], "total_count": 0, "count": 0, "highlights": {}}
    with patch("api.views.search.document_search.SearchService") as mock_cls:
        mock_cls.return_value.search_documents.return_value = fake_result
        resp = api_client.get("/api/search/documents/", {"q": "test", "limit": "9999"})
    assert resp.status_code == 200
    assert mock_cls.return_value.search_documents.call_args.kwargs["limit"] == 100


def test_decision_list_rejects_invalid_limit(api_client):
    resp = api_client.get(
        "/api/decisions/top-payments/",
        {
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "limit": "abc",
        },
    )
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_search_stream_clamps_limit(api_client):
    from api.views.search import entity_search

    with patch.object(entity_search, "get_entities_fast", return_value={"results": {}}) as mock_fast, patch.object(
        entity_search, "get_documents_slow", return_value={"results": {}}
    ):
        resp = api_client.get(
            "/api/search/stream/",
            {"q": "test", "limit": "999999"},
        )
        assert resp.status_code == 200
        list(resp.streaming_content)

    assert mock_fast.call_args.kwargs["limit"] == 100


@override_settings(
    SEARCH_STREAM_THROTTLE_RATES={"identity": "2/m", "ip": "2/m"},
)
def test_search_stream_is_rate_limited(api_client):
    from api.views.search import entity_search

    with patch.object(entity_search, "get_entities_fast", return_value={"results": {}}), patch.object(
        entity_search, "get_documents_slow", return_value={"results": {}}
    ):
        statuses = []
        for _ in range(3):
            resp = api_client.get(
                "/api/search/stream/",
                {"q": "test"},
                REMOTE_ADDR="8.8.8.8",
            )
            statuses.append(resp.status_code)
            if resp.status_code == 200:
                list(resp.streaming_content)
    assert statuses == [200, 200, 429]

