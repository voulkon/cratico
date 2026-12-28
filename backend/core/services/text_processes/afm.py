"""
Greek Tax Number (ΑΦΜ) detection text process.

Detects 9-digit Greek tax registration numbers (ΑΦΜ / VAT) in decision text
and validates each candidate against the official checksum algorithm.  The
checksum is the *core* mechanism — a random 9-digit number has roughly a
1-in-11 chance of passing — and the word ``ΑΦΜ`` (or ``AFM``) nearby is used
as an extra proximity signal that is recorded on the span (and can optionally
be required via ``require_keyword=True``).
"""

from __future__ import annotations

import re

from .base import BaseTextProcess, TextProcessResult, TextSpanData

# Checksum weights: digit i (0-indexed, i = 0..7) × 2 ** (8 - i)
_WEIGHTS = (256, 128, 64, 32, 16, 8, 4, 2)

# A 9-digit candidate, optionally Greek-formatted with spaces/dots/hyphens
# (``899 972 873``, ``899.972.873``, ``899-972-873``).  Not embedded in a
# longer run of digits — this also keeps phone numbers / protocol IDs out.
_CANDIDATE_RE = re.compile(
    r"(?<!\d)(\d{3}(?:[\s.\-]?\d{3}){2})(?!\d)"
)

# "ΑΦΜ" may appear accented or not, Greek or Latin, dotted or not.
_KEYWORD_RE = re.compile(r"ΑΦΜ|Α\.Φ\.Μ\.|AFM", re.IGNORECASE)

# Default window (chars) around a candidate in which we look for the keyword.
_DEFAULT_WINDOW = 40

# Amount, IBAN, and identifier context guards.  A checksum-valid 9-digit run
# can still sit inside a larger amount or an IBAN; those are not AFMs.
_CURRENCY_TOKEN = r"(?:€|EUR|ΕΥΡ[ΩΏ]|ΕΥΡ[ωώ])"
_CURRENCY_PREFIX_RE = re.compile(
    rf"(?<![0-9A-Z]){_CURRENCY_TOKEN}\s*$", re.IGNORECASE
)
_CURRENCY_SUFFIX_RE = re.compile(
    rf"^{_CURRENCY_TOKEN}(?![0-9A-Z])", re.IGNORECASE
)
_IBAN_RE = re.compile(r"(?<![0-9A-Z])GR\d{2}[0-9A-Z ]{20,30}", re.IGNORECASE)


def _iban_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _IBAN_RE.finditer(text):
        compact = re.sub(r"\s+", "", match.group(0))
        if 24 <= len(compact) <= 34:
            spans.append((match.start(), match.end()))
    return spans


def _amount_context_reason(text: str, start: int, end: int) -> str | None:
    prefix = text[max(0, start - 24) : start]
    tail = text[end : end + 24].lstrip()
    if _CURRENCY_PREFIX_RE.search(prefix):
        return "amount"
    if _CURRENCY_SUFFIX_RE.match(tail):
        return "amount"
    if tail[:1] in (".", ",") and tail[1:2].isdigit():
        return "amount"
    if start >= 2 and text[start - 1] in ".," and text[start - 2].isdigit():
        return "amount"
    return None


def _identifier_context_reason(text: str, start: int, end: int) -> str | None:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    if (before and before in "/_-") or (after and after in "/_-"):
        return "identifier"
    if before.isascii() and before.isalpha():
        prefix_match = re.search(r"[A-Za-z]+$", text[max(0, start - 4) : start])
        prefix = prefix_match.group(0).upper() if prefix_match else ""
        if prefix not in {"AFM", "EL", "GR"}:
            return "identifier"
    if after.isascii() and after.isalpha():
        return "identifier"
    return None


# Role/payment keywords that hint a nearby AFM is the counterparty receiving
# money (or otherwise transacting).  Matched case-insensitively in the same
# context window and recorded as ``role_keywords`` on the span.
DEFAULT_CONTEXT_KEYWORDS = (
    "προμηθευτής",
    "προμηθευτή",
    "ανάδοχος",
    "αναδόχου",
    "δικαιούχος",
    "δικαιούχου",
    "λήπτης",
    "εισπράττει",
    "καταβολή",
    "πληρωμή",
    "σύμβαση",
    "ανάθεση",
    "χορηγία",
    "δωρεά",
    # Company-name labels: the counterpart is often introduced as
    # "στην εταιρεία με την επωνυμία «...», με ΑΦΜ: ...".
    "εταιρεία",
    "εταιρείας",
    "επωνυμία",
    "επωνυμίας",
)


# Placeholder AFMs (all same digit) are never real entities.
def _is_placeholder_afm(afm: str) -> bool:
    return bool(afm) and len(set(afm)) == 1


def normalize_afm(value: str | int | None) -> str | None:
    """
    Normalize a raw value to a 9-digit AFM string, or ``None`` if impossible.

    Handles integers, surrounding whitespace, an optional ``EL``/``GR`` VAT
    prefix, and the usual formatting characters (spaces, dots, hyphens).
    """
    if value is None:
        return None

    if isinstance(value, int):
        s = str(value)
    else:
        s = value.strip()

    # Optional EU VAT country prefix sometimes present in structured data.
    if len(s) > 2 and s[:2].upper() in ("EL", "GR"):
        s = s[2:]

    # Drop formatting characters.
    s = re.sub(r"[\s.\-]", "", s)

    if len(s) != 9 or not s.isdigit():
        return None
    return s


def is_valid_afm(value: str | int | None) -> bool:
    """
    Validate a Greek ΑΦΜ using the official checksum algorithm.

    ``(sum(first 8 digits × 2**(8-i)) % 11) % 10`` must equal the 9th digit
    (the check digit).  The classic special case where the remainder is 10 is
    handled implicitly by the outer ``% 10`` (10 → 0).
    """
    s = normalize_afm(value)
    if s is None:
        return False

    # "000000000" passes the pure arithmetic but is not a real AFM.
    if int(s) == 0:
        return False

    total = sum(int(d) * w for d, w in zip(s[:8], _WEIGHTS))
    check_digit = (total % 11) % 10
    return check_digit == int(s[8])


class AfmProcess(BaseTextProcess):
    slug = "afm"
    name = "AFM Detection"
    description = (
        "Detect Greek tax numbers (ΑΦΜ) using the official checksum "
        "algorithm, with the 'ΑΦΜ' keyword proximity as an extra signal."
    )
    methods = ("regex",)
    color = "#9C27B0"  # purple

    def detect(self, text: str, method: str = "regex", **params) -> TextProcessResult:
        if not text:
            return TextProcessResult(spans=[], success=True)

        window = int(params.get("window", _DEFAULT_WINDOW))
        require_keyword = bool(params.get("require_keyword", False))

        # Pure inputs only — the process never touches the database.  The
        # caller (recovery service) resolves these in one query and passes them
        # in as plain sets/dicts.
        known_afms = set(params.get("known_afms") or ())
        seen_counts = dict(params.get("seen_counts") or {})
        org_afm = normalize_afm(params.get("org_afm"))
        context_keywords = tuple(
            params.get("context_keywords") or DEFAULT_CONTEXT_KEYWORDS
        )
        keyword_res = [
            (kw, re.compile(re.escape(kw), re.IGNORECASE))
            for kw in context_keywords
            if kw
        ]

        spans: list[TextSpanData] = []
        rejected: list[dict] = []
        iban_spans = _iban_spans(text)
        for m in _CANDIDATE_RE.finditer(text):
            raw_candidate = m.group(1)
            candidate = normalize_afm(raw_candidate)
            if candidate is None or not is_valid_afm(candidate):
                continue
            if _is_placeholder_afm(candidate):
                continue

            start, end = m.start(1), m.end(1)
            context = text[max(0, start - window) : min(len(text), end + window)]
            keyword_match = _KEYWORD_RE.search(context)
            role_keywords = [kw for kw, rx in keyword_res if rx.search(context)]

            if require_keyword and not keyword_match:
                continue

            strong_context = keyword_match is not None and bool(role_keywords)
            if not strong_context:
                reason = _amount_context_reason(
                    text, start, end
                ) or _identifier_context_reason(text, start, end)
                if reason is None and any(
                    start < iban_end and end > iban_start
                    for iban_start, iban_end in iban_spans
                ):
                    reason = "iban"
                if reason is not None:
                    rejected.append(
                        {
                            "raw_afm": raw_candidate,
                            "afm": candidate,
                            "start": start,
                            "end": end,
                            "reason": reason,
                        }
                    )
                    continue

            known = candidate in known_afms
            is_org = bool(org_afm) and (
                candidate == org_afm
                or (
                    len(org_afm) >= 8
                    and candidate.startswith(org_afm)
                )
            )

            confidence = 0.95 if keyword_match else 0.85
            if known:
                confidence += 0.03
            if role_keywords:
                confidence += min(0.06, 0.02 * len(role_keywords))
            if int(seen_counts.get(candidate, 0) or 0) > 1:
                confidence += 0.01
            confidence = min(round(confidence, 4), 0.99)

            spans.append(
                TextSpanData(
                    label="afm",
                    start=start,
                    end=end,
                    text_snippet=raw_candidate,
                    value={
                        "afm": candidate,
                        "raw_afm": raw_candidate,
                        "near_keyword": keyword_match is not None,
                        "keyword": (
                            keyword_match.group(0).upper()
                            if keyword_match
                            else None
                        ),
                        "role_keywords": role_keywords,
                        "known_in_db": known,
                        "seen_count": int(seen_counts.get(candidate, 0) or 0),
                        "is_org_afm": is_org,
                    },
                    confidence=confidence,
                )
            )

        spans.sort(key=lambda s: s.start)
        return TextProcessResult(
            spans=spans,
            meta={
                "detected_count": len(spans),
                "rejected": rejected,
                "rejected_count": len(rejected),
            },
            success=True,
        )
