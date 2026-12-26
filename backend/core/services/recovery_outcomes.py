"""
Outcome reasons, text-quality heuristics, and OCR gating for counterpart recovery.

The recovery service used to answer two different questions with one boolean
(``_has_usable_text``): is the text readable, and does it contain a candidate
AFM.  That collapsed a readable document with no candidate AFM into the same
``no_usable_text`` outcome as a failed OCR run and forced OCR on every rerun.
This module separates the concerns:

* ``text_quality`` / ``is_text_usable`` judge readability only.
* ``classify_text_state`` maps an extraction to one exact reason and whether
  OCR may run for it.
* Candidate presence is decided later by the service, after scoring.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass

from core.models.document_analysis import ProcessingStatus

# Minimum text length before we consider an extraction usable for recovery.
MIN_USABLE_TEXT_CHARS = 50

# Existing extraction retry limit (see DocumentAnalysisService).
OCR_MAX_RETRIES = 3

NO_EXTRACTION = "no_extraction"
EXTRACTION_PENDING = "extraction_pending"
EXTRACTION_FAILED = "extraction_failed"
EXTRACTION_NOT_READABLE = "extraction_not_readable"
TEXT_TOO_SHORT = "text_too_short"
TEXT_LOW_QUALITY = "text_low_quality"
NO_CANDIDATE_AFM = "no_candidate_afm"
ONLY_SELF_AFM = "only_self_afm"
WEAK_CANDIDATES_ONLY = "weak_candidates_only"

LEGACY_NO_USABLE_TEXT = "no_usable_text"
DRY_RUN_NO_TEXT = "dry_run_no_text"

NO_TEXT_REASONS = frozenset(
    {
        NO_EXTRACTION,
        EXTRACTION_PENDING,
        EXTRACTION_FAILED,
        EXTRACTION_NOT_READABLE,
        TEXT_TOO_SHORT,
        TEXT_LOW_QUALITY,
    }
)

NO_CANDIDATE_REASONS = frozenset(
    {NO_CANDIDATE_AFM, ONLY_SELF_AFM, WEAK_CANDIDATES_ONLY}
)

# Reasons for which the pipeline may try forced OCR.
OCR_ALLOWED_REASONS = frozenset(
    {
        NO_EXTRACTION,
        EXTRACTION_FAILED,
        EXTRACTION_NOT_READABLE,
        TEXT_TOO_SHORT,
        TEXT_LOW_QUALITY,
    }
)

OUTCOME_MESSAGES = {
    NO_EXTRACTION: "No text extraction exists for this decision.",
    EXTRACTION_PENDING: "Text extraction is still pending.",
    EXTRACTION_FAILED: "Text extraction failed.",
    EXTRACTION_NOT_READABLE: (
        "Extracted text is not readable (needs vision or corrupted content)."
    ),
    TEXT_TOO_SHORT: "Extracted text is too short to be usable.",
    TEXT_LOW_QUALITY: "Extracted text failed the quality check.",
    NO_CANDIDATE_AFM: "Readable text contains no candidate AFM.",
    ONLY_SELF_AFM: "Readable text contains only the organization's own AFM.",
    WEAK_CANDIDATES_ONLY: (
        "Readable text contains only weak candidate AFMs (no strong signal)."
    ),
    LEGACY_NO_USABLE_TEXT: "No usable text.",
}


def message_for_reason(reason: str | None) -> str:
    """Reason-specific human message for attempt rows and job results."""
    return OUTCOME_MESSAGES.get(reason or "", "No usable text.")


def text_quality(text: str | None) -> dict:
    """Return simple, JSON-safe readability metrics for *text*."""
    raw = text or ""
    stripped = raw.strip()
    length = len(stripped)
    if not raw:
        return {
            "length": 0,
            "greek_ratio": 0.0,
            "replacement_chars": 0,
            "control_chars": 0,
            "whitespace_ratio": 0.0,
        }

    non_whitespace = [ch for ch in raw if not ch.isspace()]
    letters = [ch for ch in non_whitespace if ch.isalpha()]
    greek = sum(
        1
        for ch in letters
        if "\u0370" <= ch <= "\u03ff" or "\u1f00" <= ch <= "\u1fff"
    )
    replacement_chars = raw.count("\ufffd")
    control_chars = sum(
        1
        for ch in raw
        if unicodedata.category(ch) == "Cc" and ch not in "\n\r\t"
    )
    whitespace = sum(1 for ch in raw if ch.isspace())

    return {
        "length": length,
        "greek_ratio": round(greek / len(letters), 4) if letters else 0.0,
        "replacement_chars": replacement_chars,
        "control_chars": control_chars,
        "whitespace_ratio": round(whitespace / len(raw), 4),
    }


def is_text_usable(text: str | None, metrics: dict | None = None) -> bool:
    """Whether *text* is readable and long enough.  Never runs ``AfmProcess``.

    The rule is deliberately conservative so valid OCR text is not rejected:
    length must meet the minimum and the text must not be clearly garbled
    (many replacement characters, mostly control characters, or one repeated
    character).
    """
    raw = text or ""
    quality = metrics if metrics is not None else text_quality(raw)
    if quality["length"] < MIN_USABLE_TEXT_CHARS:
        return False

    replacement_limit = max(2, int(quality["length"] * 0.01))
    if quality["replacement_chars"] > replacement_limit:
        return False

    control_limit = max(2, int(quality["length"] * 0.10))
    if quality["control_chars"] > control_limit:
        return False

    non_whitespace = [ch for ch in raw if not ch.isspace()]
    if non_whitespace:
        most_common = Counter(non_whitespace).most_common(1)[0][1]
        if most_common / len(non_whitespace) > 0.60:
            return False

    return True


@dataclass(frozen=True)
class TextState:
    """Exact text outcome for one extraction."""

    usable: bool
    reason: str | None
    status: str | None
    metrics: dict
    ocr_allowed: bool = False


def classify_text_state(extraction, text: str | None = None) -> TextState:
    """Classify *extraction* / *text* into one exact reason and status."""
    if extraction is None:
        return TextState(
            usable=False,
            reason=NO_EXTRACTION,
            status="NO_TEXT",
            metrics=text_quality(text or ""),
            ocr_allowed=True,
        )

    status = extraction.extraction_status
    if status in (ProcessingStatus.PENDING, ProcessingStatus.PROCESSING):
        return TextState(
            usable=False,
            reason=EXTRACTION_PENDING,
            status="NO_TEXT",
            metrics=text_quality(text or ""),
            ocr_allowed=False,
        )
    if status == ProcessingStatus.FAILED:
        return TextState(
            usable=False,
            reason=EXTRACTION_FAILED,
            status="NO_TEXT",
            metrics=text_quality(text or ""),
            ocr_allowed=True,
        )
    if status in (
        ProcessingStatus.NEEDS_VISION,
        ProcessingStatus.CORRUPTED_CONTENT,
    ):
        return TextState(
            usable=False,
            reason=EXTRACTION_NOT_READABLE,
            status="NO_TEXT",
            metrics=text_quality(text or ""),
            ocr_allowed=True,
        )
    if status != ProcessingStatus.COMPLETED:
        return TextState(
            usable=False,
            reason=EXTRACTION_FAILED,
            status="NO_TEXT",
            metrics=text_quality(text or ""),
            ocr_allowed=True,
        )

    if text is None:
        text = extraction.raw_text or ""
    metrics = text_quality(text)
    if metrics["length"] < MIN_USABLE_TEXT_CHARS:
        return TextState(
            usable=False,
            reason=TEXT_TOO_SHORT,
            status="NO_TEXT",
            metrics=metrics,
            ocr_allowed=True,
        )
    if not is_text_usable(text, metrics=metrics):
        return TextState(
            usable=False,
            reason=TEXT_LOW_QUALITY,
            status="NO_TEXT",
            metrics=metrics,
            ocr_allowed=True,
        )
    return TextState(
        usable=True,
        reason=None,
        status=None,
        metrics=metrics,
        ocr_allowed=False,
    )
