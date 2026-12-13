"""
Read-only AFM span scanning.

A side-effect-free equivalent of running the persisted ``afm`` text process
twice (discover, then enrich with known entities): it returns the same
``TextSpanData`` shape a reader would get from the persisted ``TextSpan`` rows,
without writing ``TextProcessRun`` / ``TextSpan`` rows, triggering OCR, or
mutating the ``DocumentExtraction``.
"""

from __future__ import annotations

from core.models.document_analysis import DocumentExtraction, ProcessingStatus
from core.models.entities import AFMEntity
from core.services.text_processes.afm import AfmProcess, normalize_afm
from core.services.text_processes.base import TextSpanData


def collect_afm_spans(
    extraction: DocumentExtraction | None, org_afm: str
) -> list[TextSpanData]:
    """Read-only equivalent of the persisted ``afm`` process.

    Never writes TextProcessRun/TextSpan, never OCRs, never mutates the
    extraction.  Caller guarantees the text is already usable.
    """
    if extraction is None:
        return []
    if extraction.extraction_status != ProcessingStatus.COMPLETED:
        return []
    text = extraction.raw_text or ""
    if not text:
        return []

    process = AfmProcess()
    first = process.detect(text, org_afm=org_afm)

    afms = {normalize_afm(span.value.get("afm")) for span in first.spans}
    afms.discard(None)

    seen_counts: dict[str, int] = dict(
        AFMEntity.objects.filter(afm__in=afms).values_list("afm", "total_appearances")
    )

    result = process.detect(
        text,
        org_afm=org_afm,
        known_afms=set(seen_counts),
        seen_counts=seen_counts,
    )
    return list(result.spans)
