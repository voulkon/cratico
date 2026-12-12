"""Guard: the decision detail flag must not select the wide extraction text.

``has_document_content`` is a boolean, but it used to be computed by loading
the whole ``DocumentExtraction`` row — including the TOASTed ``raw_text``
column (p50 ~4 KB, p95 ~18 KB) — on every detail request.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from conftest import DecisionFactory, DocumentExtractionFactory
from core.models.document_analysis import ProcessingStatus

pytestmark = pytest.mark.django_db


def _raw_text_selects(ctx):
    # Direct fetches select the column under the table's own alias; the
    # Exists annotation only references it through an aliased subquery (U0).
    return [
        q["sql"]
        for q in ctx.captured_queries
        if '"core_documentextraction"."raw_text"' in q["sql"]
    ]


def test_detail_reports_content_without_selecting_raw_text(api_client):
    decision = DecisionFactory(ada="DETAIL-CONTENT")
    DocumentExtractionFactory(
        decision=decision,
        extraction_status=ProcessingStatus.COMPLETED,
        raw_text="Extracted body.",
    )

    with CaptureQueriesContext(connection) as ctx:
        response = api_client.get(f"/api/decisions/{decision.id}/")

    assert response.status_code == 200
    assert response.json()["has_document_content"] is True
    assert _raw_text_selects(ctx) == []


def test_detail_reports_no_content_for_empty_extraction(api_client):
    decision = DecisionFactory(ada="DETAIL-EMPTY")
    DocumentExtractionFactory(
        decision=decision,
        extraction_status=ProcessingStatus.COMPLETED,
        raw_text="",
    )

    response = api_client.get(f"/api/decisions/{decision.id}/")

    assert response.status_code == 200
    assert response.json()["has_document_content"] is False
