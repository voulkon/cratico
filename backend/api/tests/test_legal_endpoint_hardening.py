"""Tests for legal documents endpoint hardening (task 18)."""

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django_redis import get_redis_connection

from api.services.security_service import is_noisy_endpoint
from core.models import LegalDocument
from core.utils.default_legal_content import get_available_types

pytestmark = [pytest.mark.django_db, pytest.mark.fast]

LEGAL_URL = "/api/system/legal/"


@pytest.fixture(autouse=True)
def clear_legal_cache(db):
    try:
        cache.delete_pattern("legal_docs:*")
    except Exception:
        pass
    redis = get_redis_connection("default")
    for key in redis.scan_iter("legal_docs:*"):
        redis.delete(key)
    yield


def test_unknown_legal_type_is_rejected_without_creating_rows(api_client):
    before = LegalDocument.objects.count()
    resp = api_client.get(LEGAL_URL, {"type": "attacker-controlled"})
    assert resp.status_code == 400
    assert "error" in resp.json()
    assert LegalDocument.objects.count() == before
    assert not LegalDocument.objects.filter(type="attacker-controlled").exists()


def test_legal_type_path_traversal_payload_is_rejected(api_client):
    resp = api_client.get(LEGAL_URL, {"type": "../../etc/passwd"})
    assert resp.status_code == 400


def test_known_legal_type_returns_document(api_client):
    doc_type = get_available_types()[0]
    resp = api_client.get(LEGAL_URL, {"type": doc_type, "language": "en"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == doc_type
    assert "content" in body
    assert LegalDocument.objects.filter(type=doc_type, language="en").exists()


def test_legal_response_is_cached(api_client):
    doc_type = get_available_types()[0]
    first = api_client.get(LEGAL_URL, {"type": doc_type, "language": "en"})
    assert first.status_code == 200

    with CaptureQueriesContext(connection) as ctx:
        second = api_client.get(LEGAL_URL, {"type": doc_type, "language": "en"})
    assert second.status_code == 200
    assert second.json() == first.json()
    assert not [q for q in ctx.captured_queries if "core_legaldocument" in q["sql"]]


def test_legal_cache_invalidated_on_document_change(api_client):
    doc_type = get_available_types()[0]
    first = api_client.get(LEGAL_URL, {"type": doc_type, "language": "en"})
    assert first.status_code == 200

    doc = LegalDocument.objects.get(type=doc_type, language="en")
    doc.title = "Updated Legal Title"
    doc.save()

    second = api_client.get(LEGAL_URL, {"type": doc_type, "language": "en"})
    assert second.status_code == 200
    assert second.json()["title"] == "Updated Legal Title"


def test_legal_endpoint_is_no_longer_excluded_from_rate_limiting():
    assert is_noisy_endpoint("/api/system/legal/") is False
