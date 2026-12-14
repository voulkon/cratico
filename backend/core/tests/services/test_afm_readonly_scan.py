"""
Tests for the read-only AFM span scanner.

``collect_afm_spans`` must reproduce the span payload of the persisted ``afm``
text process (discover, then enrich with known entities) without writing
``TextProcessRun`` / ``TextSpan`` rows, OCRing, or mutating the extraction.
"""

from unittest.mock import patch

import pytest

from core.models.document_analysis import (
    ProcessingStatus,
    TextProcessRun,
    TextSpan,
)
from core.services.afm_readonly_scan import collect_afm_spans

pytestmark = pytest.mark.django_db

ORG_AFM = "090064864"
COUNTERPART_AFM = "998701519"

# Production-shaped text: the issuing org appears twice, the real counterpart
# twice next to the "ΑΦΜ" keyword.
PRODUCTION_TEXT = (
    "ΓΕΝΙΚΟ ΝΟΣΟΚΟΜΕΙΟ ΔΙΔΥΜΟΤΕΙΧΟΥ (ΑΦΜ 090064864)\n"
    "Εγκρίνεται δαπάνη στον προμηθευτή με ΑΦΜ 998701519 για υλικά.\n"
    "Η εταιρεία με ΑΦΜ: 998701519 αναλαμβάνει την προμήθεια.\n"
    "ΑΦΜ φορέα: 090064864.\n"
)


def _make_extraction(text: str = PRODUCTION_TEXT):
    from conftest import DocumentExtractionFactory

    return DocumentExtractionFactory(raw_text=text)


def _persisted_span_payload(extraction, org_afm: str):
    """Run the persisted ``afm`` process twice, as the recovery service does."""
    from core.models.entities import AFMEntity
    from core.services.text_process_service import TextProcessService

    service = TextProcessService()
    first = service.run_process(
        extraction, "afm", force=True, params={"org_afm": org_afm}
    )
    afms = {s.value.get("afm") for s in first.spans.all() if s.value.get("afm")}
    entities = AFMEntity.objects.filter(afm__in=afms)
    params = {
        "org_afm": org_afm,
        "known_afms": {e.afm for e in entities},
        "seen_counts": {e.afm: e.total_appearances for e in entities},
    }
    run = service.run_process(extraction, "afm", force=True, params=params)
    return [
        (s.start, s.end, s.text_snippet, s.value, s.confidence) for s in run.spans.all()
    ]


def _span_payload(spans):
    return [(s.start, s.end, s.text_snippet, s.value, s.confidence) for s in spans]


class TestCollectAfmSpansParity:
    def test_matches_enriched_persisted_run(self):
        from conftest import AFMEntityFactory

        AFMEntityFactory(afm=COUNTERPART_AFM, total_appearances=3)
        extraction = _make_extraction()

        expected = _persisted_span_payload(extraction, ORG_AFM)
        actual = _span_payload(collect_afm_spans(extraction, ORG_AFM))

        assert actual == expected

    def test_marks_known_entity_and_seen_count(self):
        from conftest import AFMEntityFactory

        AFMEntityFactory(afm=COUNTERPART_AFM, total_appearances=3)
        extraction = _make_extraction()

        spans = collect_afm_spans(extraction, ORG_AFM)

        counterpart = [s for s in spans if s.value["afm"] == COUNTERPART_AFM]
        assert len(counterpart) == 2
        for span in counterpart:
            assert span.value["known_in_db"] is True
            assert span.value["seen_count"] == 3

        org = [s for s in spans if s.value["afm"] == ORG_AFM]
        assert len(org) == 2
        for span in org:
            assert span.value["is_org_afm"] is True
            assert span.value["known_in_db"] is False
            assert span.value["seen_count"] == 0

    def test_unknown_afms_are_not_enriched(self):
        extraction = _make_extraction()

        spans = collect_afm_spans(extraction, ORG_AFM)

        counterpart = [s for s in spans if s.value["afm"] == COUNTERPART_AFM]
        assert len(counterpart) == 2
        assert all(s.value["known_in_db"] is False for s in counterpart)
        assert all(s.value["seen_count"] == 0 for s in counterpart)


class TestCollectAfmSpansNoSideEffects:
    def test_does_not_write_process_or_span_rows(self):
        extraction = _make_extraction()
        runs_before = TextProcessRun.objects.count()
        spans_before = TextSpan.objects.count()

        result = collect_afm_spans(extraction, ORG_AFM)

        assert result
        assert TextProcessRun.objects.count() == runs_before
        assert TextSpan.objects.count() == spans_before

    def test_does_not_mutate_extraction(self):
        extraction = _make_extraction()
        raw_before = extraction.raw_text
        status_before = extraction.extraction_status

        collect_afm_spans(extraction, ORG_AFM)
        extraction.refresh_from_db()

        assert extraction.raw_text == raw_before
        assert extraction.extraction_status == status_before

    def test_never_calls_ocr(self):
        extraction = _make_extraction()

        with patch(
            "core.tasks.tasks_decision_ai.extract_decision_text"
        ) as mock_extract:
            collect_afm_spans(extraction, ORG_AFM)

        mock_extract.assert_not_called()


class TestCollectAfmSpansUnusableInput:
    def test_none_extraction_returns_empty(self):
        assert collect_afm_spans(None, ORG_AFM) == []

    def test_empty_raw_text_returns_empty(self):
        extraction = _make_extraction("")
        assert collect_afm_spans(extraction, ORG_AFM) == []

    @pytest.mark.parametrize(
        "status",
        [
            ProcessingStatus.PENDING,
            ProcessingStatus.PROCESSING,
            ProcessingStatus.FAILED,
        ],
    )
    def test_non_completed_extraction_returns_empty(self, status):
        extraction = _make_extraction()
        extraction.extraction_status = status
        extraction.save(update_fields=["extraction_status"])

        assert collect_afm_spans(extraction, ORG_AFM) == []
