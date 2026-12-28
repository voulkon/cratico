"""
Read-only profiler for stored counterpart recovery attempts.

The command answers distribution questions over ``CounterpartRecoveryAttempt``
rows without writing any row and without running OCR or AI:

* attempt and decision totals, duplicate run signatures, missing extractions;
* status, method, reason, and error-message distribution;
* candidate counts, scores, signal sets, `near_amount` noise, self matches,
  and AFM-shaped amounts;
* extraction state cross-tab for no-text and no-candidate attempts;
* decision type, role, organization, and amount distribution;
* payment-template anchor hits.

Examples
--------
    python manage.py profile_counterpart_attempts

    python manage.py profile_counterpart_attempts \
        --since 2026-01-01 --every 10 --examples 5 \
        --json /tmp/attempts.json --csv /tmp/attempts.csv
"""

from __future__ import annotations

import csv
import json
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from itertools import islice

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.models.counterpart_recovery import (
    CounterpartRecoveryAttempt,
    RecoveryStatus,
)
from core.models.document_analysis import ProcessingStatus
from core.services.grouped_amount_detection import extract_grouped_amounts
from core.services.non_monetary_value_guard import (
    collect_org_afm,
    is_self_counterpart,
    match_afm_amount,
)
from core.services.recovery_outcomes import (
    LEGACY_NO_USABLE_TEXT,
    NO_CANDIDATE_REASONS,
    NO_TEXT_REASONS,
)
from core.services.text_processes.afm import AfmProcess, normalize_afm

OUTPUT_COLUMNS = (
    "attempt_id",
    "decision_id",
    "ada",
    "status",
    "method",
    "reason",
    "error_message",
    "extraction_id",
    "extraction_status",
    "text_len",
    "page_count",
    "ocr_applied",
    "scanned",
    "org_afm",
    "original_afm",
    "original_role",
    "decision_type_uid",
    "decision_type_label",
    "amount",
    "candidate_count",
    "top_afm",
    "top_score",
    "top_signals",
    "near_amount_only",
    "candidate_eq_org",
    "candidate_eq_original",
    "has_non_org_afm",
    "only_org_afm",
    "template_hit",
    "template_keys",
    "run_signature",
)

TEMPLATE_ANCHORS = (
    "ΚΩΔΙΚΟΣ ΕΡΓΟΥ",
    "ΤΙΤΛΟΣ ΕΡΓΟΥ",
    "IBAN ΧΡΕΩΣΗΣ",
    "ΚΩΔΙΚΟΣ ΥΠΟΕΡΓΟΥ",
    "ΤΙΤΛΟΣ ΥΠΟΕΡΓΟΥ",
)

CANDIDATE_COUNT_BUCKETS = ("0", "1", "2-4", "5+")
SCORE_BUCKETS = ("<=0.4", "0.401-0.6", "0.601-0.8", "0.801-0.85", ">0.85")
TEXT_LEN_BUCKETS = ("0", "1-49", "50-200", "201-1000", "1001-5000", "5001+")
ROW_HIST_BUCKETS = ("1", "2-5", "6-10", ">10")
AMOUNT_BUCKETS = ("<100", "100-1000", "1000-10000", "10000-100000", ">=100000", "null")

SECTION_MAP = {
    "summary": ("totals", "outcomes"),
    "candidates": ("candidates", "self_match"),
    "text": ("text",),
    "types": ("types",),
    "template": ("template",),
}


def _aware(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CommandError(f"Invalid ISO date/datetime: {value}") from exc
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def _digits_only(value) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _afm_key(value) -> str | None:
    normalized = normalize_afm(value)
    if normalized:
        return normalized
    digits = _digits_only(value)
    return digits or None


def _normalized_anchor_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.upper().split())


def template_keys_in_text(text: str | None) -> list[str]:
    if not text:
        return []
    normalized = _normalized_anchor_text(text)
    return [anchor for anchor in TEMPLATE_ANCHORS if anchor in normalized]


def text_has_greek(text: str | None) -> bool:
    return any(
        "\u0370" <= ch <= "\u03ff" or "\u1f00" <= ch <= "\u1fff" for ch in (text or "")
    )


def text_len_bucket(length: int | None) -> str:
    size = length or 0
    if size <= 0:
        return "0"
    if size <= 49:
        return "1-49"
    if size <= 200:
        return "50-200"
    if size <= 1000:
        return "201-1000"
    if size <= 5000:
        return "1001-5000"
    return "5001+"


def score_bucket(score: float | None) -> str:
    if score is None:
        return "none"
    if score <= 0.4:
        return "<=0.4"
    if score <= 0.6:
        return "0.401-0.6"
    if score <= 0.8:
        return "0.601-0.8"
    if score <= 0.85:
        return "0.801-0.85"
    return ">0.85"


def candidate_count_bucket(count: int) -> str:
    if count <= 0:
        return "0"
    if count == 1:
        return "1"
    if count <= 4:
        return "2-4"
    return "5+"


def rows_per_decision_bucket(count: int) -> str:
    if count <= 1:
        return "1"
    if count <= 5:
        return "2-5"
    if count <= 10:
        return "6-10"
    return ">10"


def amount_bucket(amount) -> str:
    if amount is None:
        return "null"
    try:
        value = Decimal(amount)
    except (InvalidOperation, TypeError, ValueError):
        return "null"
    if value < 100:
        return "<100"
    if value < 1000:
        return "100-1000"
    if value < 10000:
        return "1000-10000"
    if value < 100000:
        return "10000-100000"
    return ">=100000"


def text_cross_tab_key(
    reason: str,
    extraction_state: str,
    length_bucket: str,
    has_non_org_afm: bool,
    only_org_afm: bool,
) -> str:
    return (
        f"{reason}|{extraction_state}|{length_bucket}"
        f"|has_non_org_afm={has_non_org_afm}|only_org_afm={only_org_afm}"
    )


def signal_set_key(signals) -> str:
    items = sorted(str(signal) for signal in (signals or []))
    return "+".join(items) if items else "<none>"


def _error_key(message: str | None) -> str:
    normalized = " ".join((message or "").split())
    return normalized or "<none>"


def _candidate_entries(raw) -> list[dict]:
    entries: list[dict] = []
    if not isinstance(raw, list):
        return entries
    for item in raw:
        if not isinstance(item, dict):
            continue
        signals = item.get("signals") or []
        if not isinstance(signals, (list, tuple)):
            signals = [signals]
        raw_score = item.get("score")
        try:
            score = float(raw_score) if raw_score is not None else None
        except (TypeError, ValueError):
            score = None
        entries.append(
            {
                "afm": _afm_key(item.get("afm")),
                "score": score,
                "signals": [str(signal) for signal in signals],
            }
        )
    return entries


def _bucket_counter(buckets: tuple[str, ...]) -> dict[str, int]:
    return {bucket: 0 for bucket in buckets}


def _top_dict(counter: Counter, limit: int) -> dict[str, int]:
    ordered = sorted(counter.items(), key=lambda item: (-item[1], str(item[0])))
    return {str(key): value for key, value in ordered[:limit]}


class Command(BaseCommand):
    help = (
        "Read-only profile of stored counterpart recovery attempts: outcome, "
        "candidate, text, decision, and template distributions."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--since",
            default=None,
            help="Only attempts created on/after this ISO date/datetime.",
        )
        parser.add_argument(
            "--until",
            default=None,
            help="Only attempts created on/before this ISO date/datetime.",
        )
        parser.add_argument(
            "--status",
            action="append",
            default=None,
            help="Repeatable attempt status filter.",
        )
        parser.add_argument(
            "--method",
            action="append",
            default=None,
            help="Repeatable attempt method filter.",
        )
        parser.add_argument(
            "--since-id",
            type=int,
            default=None,
            help="Resume after this attempt id (exclusive cursor).",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Maximum attempt rows to inspect (0 = all).",
        )
        parser.add_argument(
            "--every",
            type=int,
            default=1,
            metavar="N",
            help="Deterministic sample: only attempts whose id is divisible by N.",
        )
        parser.add_argument(
            "--examples",
            type=int,
            default=0,
            metavar="N",
            help="Print up to N example attempt ids for each large bucket.",
        )
        parser.add_argument(
            "--csv",
            default=None,
            dest="csv_path",
            help="Write one row per attempt as CSV.",
        )
        parser.add_argument(
            "--json",
            default=None,
            dest="json_path",
            help="Write the profile (summary + rows) as JSON.",
        )
        parser.add_argument(
            "--section",
            default=None,
            help=(
                "Comma-separated summary sections to include: "
                "summary,candidates,text,types,template."
            ),
        )

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 0:
            raise CommandError("--limit must be >= 0")
        every = options["every"]
        if every < 1:
            raise CommandError("--every must be >= 1")
        examples_limit = options["examples"]
        if examples_limit < 0:
            raise CommandError("--examples must be >= 0")

        sections = self._parse_sections(options["section"])
        since = _aware(options["since"])
        until = _aware(options["until"])

        queryset = self._build_queryset(
            since=since,
            until=until,
            statuses=options["status"],
            methods=options["method"],
            since_id=options["since_id"],
        )

        state = self._new_state(examples_limit)
        rows: list[dict] = []
        attempted = 0

        stream = queryset.iterator(chunk_size=2000)
        if limit:
            stream = islice(stream, limit)
        for attempt in stream:
            if every > 1 and attempt.id % every != 0:
                continue
            attempted += 1
            row, context = self._profile_row(attempt, state)
            rows.append(row)
            self._accumulate(state, row, context)

        payload = self._build_payload(
            state=state,
            rows=rows,
            sections=sections,
            options=options,
            since=since,
            until=until,
            attempted=attempted,
        )

        if options["csv_path"]:
            self._write_csv(options["csv_path"], rows)
        if options["json_path"]:
            self._write_json(options["json_path"], payload)

        self._print_report(payload, options, sections)
        if options["examples"] and state["examples"]:
            self._print_examples(state["examples"])

    # ------------------------------------------------------------------
    # Query and state
    # ------------------------------------------------------------------

    def _build_queryset(self, *, since, until, statuses, methods, since_id):
        queryset = CounterpartRecoveryAttempt.objects.select_related(
            "decision",
            "decision__organization",
            "decision__decision_type",
            "extraction",
            "original_relationship",
        )
        if since is not None:
            queryset = queryset.filter(created_at__gte=since)
        if until is not None:
            queryset = queryset.filter(created_at__lte=until)
        if statuses:
            queryset = queryset.filter(status__in=statuses)
        if methods:
            queryset = queryset.filter(method__in=methods)
        if since_id is not None:
            queryset = queryset.filter(id__gt=since_id)
        return queryset.order_by("id")

    def _new_state(self, examples_limit: int) -> dict:
        return {
            "examples_limit": examples_limit,
            "examples": {},
            "decision_counts": Counter(),
            "signature_counts": Counter(),
            "rows_without_extraction": 0,
            "by_status": Counter(),
            "by_method": Counter(),
            "by_reason": Counter(),
            "error_messages": Counter(),
            "needs_review_empty_candidates": 0,
            "needs_review_with_candidates": 0,
            "candidate_count_buckets": _bucket_counter(CANDIDATE_COUNT_BUCKETS),
            "score_buckets": _bucket_counter(SCORE_BUCKETS),
            "scores_missing": 0,
            "signal_sets": Counter(),
            "near_amount_only_candidates": 0,
            "near_amount_only_top": 0,
            "candidate_eq_org": 0,
            "candidate_self_match": 0,
            "candidate_eq_original": 0,
            "candidate_afm_amount_match": 0,
            "text_rows": 0,
            "text_extraction_status": Counter(),
            "text_len_buckets": _bucket_counter(TEXT_LEN_BUCKETS),
            "text_ocr_applied": Counter(),
            "text_scanned": Counter(),
            "text_page_count": Counter(),
            "text_provider": Counter(),
            "text_has_non_org_afm": Counter(),
            "text_has_any_afm": Counter(),
            "text_only_org_afm": Counter(),
            "text_has_greek": Counter(),
            "text_cross_tab": Counter(),
            "decision_types": Counter(),
            "decision_type_labels": {},
            "decision_types_needs_review": Counter(),
            "original_roles": Counter(),
            "original_parent_key_paths": Counter(),
            "organizations": Counter(),
            "amount_buckets": _bucket_counter(AMOUNT_BUCKETS),
            "template_hit": 0,
            "template_miss": 0,
            "template_keys": Counter(),
            "template_by_status": defaultdict(lambda: {"hit": 0, "miss": 0}),
            "template_by_decision_type": defaultdict(lambda: {"hit": 0, "miss": 0}),
            "extraction_cache": {},
            "afm_process": AfmProcess(),
        }

    def _record_example(self, state: dict, key: str, attempt_id: int) -> None:
        limit = state["examples_limit"]
        if limit <= 0:
            return
        bucket = state["examples"].setdefault(key, [])
        if len(bucket) < limit:
            bucket.append(attempt_id)

    # ------------------------------------------------------------------
    # Row profiling
    # ------------------------------------------------------------------

    def _extraction_metrics(self, extraction, org_afm: str | None, state: dict) -> dict:
        if extraction is None:
            return {
                "text_len": None,
                "template_keys": [],
                "text_has_greek": False,
                "afm": {
                    "has_any": False,
                    "has_non_org": False,
                    "only_org": False,
                },
                "amount_tokens": None,
            }

        key = (extraction.id, org_afm)
        cache = state["extraction_cache"]
        if key in cache:
            return cache[key]

        text = extraction.raw_text or ""
        has_any = False
        has_non_org = False
        only_org = False

        if extraction.extraction_status == ProcessingStatus.COMPLETED and text:
            spans = state["afm_process"].detect(text, org_afm=org_afm or None).spans
            afms = {
                _afm_key(span.value.get("afm"))
                for span in spans
                if span.value.get("afm")
            }
            afms.discard(None)
            has_any = bool(afms)
            self_afms = {
                afm
                for afm in afms
                if org_afm and (afm == org_afm or is_self_counterpart(org_afm, afm))
            }
            has_non_org = bool(afms - self_afms)
            only_org = has_any and not has_non_org

        metrics = {
            "text_len": len(text),
            "template_keys": template_keys_in_text(text),
            "text_has_greek": text_has_greek(text),
            "afm": {
                "has_any": has_any,
                "has_non_org": has_non_org,
                "only_org": only_org,
            },
            "amount_tokens": None,
        }
        cache[key] = metrics
        return metrics

    def _amount_tokens(self, extraction, key, metrics, state) -> list[tuple]:
        if extraction is None:
            return []
        if metrics["amount_tokens"] is None:
            text = extraction.raw_text or ""
            metrics["amount_tokens"] = [
                (token.amount, token.raw) for token in extract_grouped_amounts(text)
            ]
            state["extraction_cache"][key] = metrics
        return metrics["amount_tokens"]

    def _profile_row(self, attempt, state: dict) -> tuple[dict, dict]:
        decision = attempt.decision
        extraction = attempt.extraction
        evidence = attempt.evidence if isinstance(attempt.evidence, dict) else {}
        raw_reason = evidence.get("reason")
        reason = str(raw_reason) if raw_reason is not None else None
        org_afm = collect_org_afm(decision)

        metrics = self._extraction_metrics(extraction, org_afm, state)
        extraction_status = (
            extraction.extraction_status if extraction is not None else None
        )
        text = extraction.raw_text if extraction is not None else ""

        candidates = _candidate_entries(attempt.candidate_afms)
        top = (
            max(
                candidates,
                key=lambda item: (item["score"] if item["score"] is not None else -1.0),
            )
            if candidates
            else None
        )

        near_amount_only_any = any(
            sorted(candidate["signals"]) == ["near_amount"] for candidate in candidates
        )
        top_near_amount_only = bool(top and sorted(top["signals"]) == ["near_amount"])

        candidate_afms = {
            candidate["afm"] for candidate in candidates if candidate["afm"]
        }
        candidate_eq_org = bool(org_afm and org_afm in candidate_afms)
        candidate_self_match = bool(
            org_afm and any(is_self_counterpart(org_afm, afm) for afm in candidate_afms)
        )
        original_afm = _afm_key(attempt.original_afm)
        candidate_eq_original = bool(original_afm and original_afm in candidate_afms)

        amount_match = False
        if candidate_afms:
            if attempt.span_text and match_afm_amount(
                None, candidate_afms, raw_span=attempt.span_text
            ):
                amount_match = True
            if not amount_match:
                key = (extraction.id, org_afm) if extraction is not None else None
                tokens = (
                    self._amount_tokens(extraction, key, metrics, state)
                    if key is not None
                    else []
                )
                for amount, raw in tokens:
                    if match_afm_amount(amount, candidate_afms, raw_span=raw):
                        amount_match = True
                        break

        decision_type = decision.decision_type if decision is not None else None
        decision_type_uid = decision_type.uid if decision_type else None
        decision_type_label = decision_type.label if decision_type else None
        organization = decision.organization if decision is not None else None
        organization_uid = organization.uid if organization else None
        amount = decision.amount if decision is not None else None

        template_keys = metrics["template_keys"]
        template_hit = bool(template_keys)

        row = {
            "attempt_id": attempt.id,
            "decision_id": attempt.decision_id,
            "ada": decision.ada if decision is not None else None,
            "status": attempt.status,
            "method": attempt.method,
            "reason": reason,
            "error_message": attempt.error_message,
            "extraction_id": attempt.extraction_id,
            "extraction_status": extraction_status,
            "text_len": metrics["text_len"],
            "page_count": (extraction.page_count if extraction is not None else None),
            "ocr_applied": (extraction.ocr_applied if extraction is not None else None),
            "scanned": (
                extraction.is_scanned_document if extraction is not None else None
            ),
            "org_afm": org_afm,
            "original_afm": original_afm,
            "original_role": attempt.original_role,
            "decision_type_uid": decision_type_uid,
            "decision_type_label": decision_type_label,
            "amount": str(amount) if amount is not None else None,
            "candidate_count": len(candidates),
            "top_afm": top["afm"] if top else None,
            "top_score": top["score"] if top else None,
            "top_signals": (signal_set_key(top["signals"]) if top else None),
            "near_amount_only": near_amount_only_any,
            "candidate_eq_org": candidate_eq_org,
            "candidate_eq_original": candidate_eq_original,
            "has_non_org_afm": metrics["afm"]["has_non_org"],
            "only_org_afm": metrics["afm"]["only_org"],
            "template_hit": template_hit,
            "template_keys": template_keys,
            "run_signature": evidence.get("run_signature"),
        }

        context = {
            "candidates": candidates,
            "top": top,
            "reason": reason,
            "extraction_status": extraction_status,
            "extraction_provider": (
                extraction.extraction_provider if extraction is not None else None
            ),
            "text": text,
            "text_node": metrics,
            "top_near_amount_only": top_near_amount_only,
            "candidate_self_match": candidate_self_match,
            "amount_match": amount_match,
            "decision_type_uid": decision_type_uid,
            "decision_type_label": decision_type_label,
            "organization_uid": organization_uid,
            "original_parent_key_path": attempt.original_parent_key_path,
            "scanned": row["scanned"],
            "ocr_applied": row["ocr_applied"],
            "page_count": row["page_count"],
            "template_keys": template_keys,
        }
        return row, context

    # ------------------------------------------------------------------
    # Aggregation
    # ------------------------------------------------------------------

    def _accumulate(self, state: dict, row: dict, context: dict) -> None:
        attempt_id = row["attempt_id"]
        status = row["status"]
        method = row["method"]
        reason_key = row["reason"] or "<none>"

        state["decision_counts"][row["decision_id"]] += 1
        signature = row["run_signature"]
        if signature:
            state["signature_counts"][(row["decision_id"], signature)] += 1
        if row["extraction_id"] is None:
            state["rows_without_extraction"] += 1

        state["by_status"][status] += 1
        self._record_example(state, f"status:{status}", attempt_id)
        state["by_method"][method] += 1
        self._record_example(state, f"method:{method}", attempt_id)
        state["by_reason"][reason_key] += 1
        self._record_example(state, f"reason:{reason_key}", attempt_id)
        state["error_messages"][_error_key(row["error_message"])] += 1

        candidates = context["candidates"]
        if status == RecoveryStatus.NEEDS_REVIEW:
            if candidates:
                state["needs_review_with_candidates"] += 1
            else:
                state["needs_review_empty_candidates"] += 1

        count_bucket = candidate_count_bucket(len(candidates))
        state["candidate_count_buckets"][count_bucket] += 1
        self._record_example(state, f"candidate_count:{count_bucket}", attempt_id)

        for candidate in candidates:
            bucket = score_bucket(candidate["score"])
            if bucket in state["score_buckets"]:
                state["score_buckets"][bucket] += 1
            else:
                state["scores_missing"] += 1
            signal_key = signal_set_key(candidate["signals"])
            state["signal_sets"][signal_key] += 1
            self._record_example(state, f"signal:{signal_key}", attempt_id)
            if sorted(candidate["signals"]) == ["near_amount"]:
                state["near_amount_only_candidates"] += 1

        if context["top_near_amount_only"]:
            state["near_amount_only_top"] += 1
            self._record_example(state, "near_amount_top", attempt_id)

        if row["candidate_eq_org"]:
            state["candidate_eq_org"] += 1
        if context["candidate_self_match"]:
            state["candidate_self_match"] += 1
        if row["candidate_eq_original"]:
            state["candidate_eq_original"] += 1
        if context["amount_match"]:
            state["candidate_afm_amount_match"] += 1

        in_text_scope = (
            reason_key == LEGACY_NO_USABLE_TEXT
            or reason_key in NO_TEXT_REASONS
            or status == RecoveryStatus.NO_CANDIDATE
            or reason_key in NO_CANDIDATE_REASONS
        )
        if in_text_scope:
            self._accumulate_text(state, row, context, reason_key)

        self._accumulate_decision_and_template(state, row, context, status, attempt_id)

    def _accumulate_text(
        self, state: dict, row: dict, context: dict, reason_key: str
    ) -> None:
        state["text_rows"] += 1
        extraction_state = context["extraction_status"] or "no_extraction"
        length_bucket = text_len_bucket(row["text_len"])
        afm = context["text_node"]["afm"]

        state["text_extraction_status"][extraction_state] += 1
        state["text_len_buckets"][length_bucket] += 1
        state["text_ocr_applied"][str(context["ocr_applied"])] += 1
        state["text_scanned"][str(context["scanned"])] += 1
        state["text_page_count"][
            "none" if context["page_count"] is None else str(context["page_count"])
        ] += 1
        state["text_provider"][context["extraction_provider"] or "none"] += 1
        state["text_has_non_org_afm"][str(afm["has_non_org"])] += 1
        state["text_has_any_afm"][str(afm["has_any"])] += 1
        state["text_only_org_afm"][str(afm["only_org"])] += 1
        state["text_has_greek"][str(context["text_node"]["text_has_greek"])] += 1

        cell = text_cross_tab_key(
            reason_key,
            extraction_state,
            length_bucket,
            afm["has_non_org"],
            afm["only_org"],
        )
        state["text_cross_tab"][cell] += 1
        self._record_example(state, f"text_cell:{cell}", row["attempt_id"])

    def _accumulate_decision_and_template(
        self, state, row, context, status, attempt_id
    ) -> None:
        type_uid = context["decision_type_uid"] or "<none>"
        if context["decision_type_label"] is not None:
            state["decision_type_labels"][type_uid] = context["decision_type_label"]
        state["decision_types"][type_uid] += 1
        if status == RecoveryStatus.NEEDS_REVIEW:
            state["decision_types_needs_review"][type_uid] += 1

        state["original_roles"][row["original_role"] or "<none>"] += 1
        state["original_parent_key_paths"][
            context["original_parent_key_path"] or "<none>"
        ] += 1
        state["organizations"][context["organization_uid"] or "<none>"] += 1
        state["amount_buckets"][amount_bucket(row["amount"])] += 1

        template_keys = context["template_keys"]
        if template_keys:
            state["template_hit"] += 1
            for anchor in template_keys:
                state["template_keys"][anchor] += 1
            self._record_example(state, "template_hit", attempt_id)
        else:
            state["template_miss"] += 1

        flag = "hit" if template_keys else "miss"
        state["template_by_status"][status][flag] += 1
        state["template_by_decision_type"][type_uid][flag] += 1

    # ------------------------------------------------------------------
    # Payload
    # ------------------------------------------------------------------

    def _parse_sections(self, raw: str | None) -> list[str]:
        if not raw:
            return list(SECTION_MAP)
        requested = [part.strip() for part in raw.split(",") if part.strip()]
        unknown = [name for name in requested if name not in SECTION_MAP]
        if unknown:
            raise CommandError(
                "Unknown --section value(s): "
                + ", ".join(unknown)
                + ". Valid: "
                + ",".join(SECTION_MAP)
            )
        return requested

    def _build_payload(
        self,
        *,
        state: dict,
        rows: list[dict],
        sections: list[str],
        options: dict,
        since,
        until,
        attempted: int,
    ) -> dict:
        rows_per_decision = _bucket_counter(ROW_HIST_BUCKETS)
        for count in state["decision_counts"].values():
            rows_per_decision[rows_per_decision_bucket(count)] += 1
        duplicate_groups = sum(
            1 for count in state["signature_counts"].values() if count > 1
        )
        duplicate_extra = sum(
            count - 1 for count in state["signature_counts"].values() if count > 1
        )

        totals = {
            "attempt_rows": len(rows),
            "distinct_decisions": len(state["decision_counts"]),
            "rows_per_decision_histogram": rows_per_decision,
            "duplicate_run_signature_groups": duplicate_groups,
            "duplicate_run_signature_extra_rows": duplicate_extra,
            "attempts_without_extraction": state["rows_without_extraction"],
        }
        outcomes = {
            "by_status": _top_dict(state["by_status"], len(state["by_status"])),
            "by_method": _top_dict(state["by_method"], len(state["by_method"])),
            "by_reason": _top_dict(state["by_reason"], len(state["by_reason"])),
            "top_error_messages": _top_dict(state["error_messages"], 20),
            "needs_review_without_candidates": state["needs_review_empty_candidates"],
            "needs_review_with_candidates": state["needs_review_with_candidates"],
        }
        candidates = {
            "candidate_count_buckets": dict(state["candidate_count_buckets"]),
            "score_buckets": dict(state["score_buckets"]),
            "scores_missing": state["scores_missing"],
            "top_signal_sets": _top_dict(state["signal_sets"], 20),
            "near_amount_only_candidates": state["near_amount_only_candidates"],
            "near_amount_only_top": state["near_amount_only_top"],
            "candidate_afm_matches_amount": state["candidate_afm_amount_match"],
        }
        self_match = {
            "candidate_eq_org": state["candidate_eq_org"],
            "candidate_self_match": state["candidate_self_match"],
            "candidate_eq_original": state["candidate_eq_original"],
        }
        text = {
            "considered_rows": state["text_rows"],
            "by_extraction_status": _top_dict(
                state["text_extraction_status"],
                len(state["text_extraction_status"]),
            ),
            "text_len_buckets": dict(state["text_len_buckets"]),
            "ocr_applied": dict(state["text_ocr_applied"]),
            "is_scanned_document": dict(state["text_scanned"]),
            "page_count": _top_dict(
                state["text_page_count"], len(state["text_page_count"])
            ),
            "extraction_provider": _top_dict(
                state["text_provider"], len(state["text_provider"])
            ),
            "has_non_org_afm": dict(state["text_has_non_org_afm"]),
            "has_any_afm": dict(state["text_has_any_afm"]),
            "only_org_afm": dict(state["text_only_org_afm"]),
            "text_has_greek": dict(state["text_has_greek"]),
            "cross_tab": _top_dict(
                state["text_cross_tab"], len(state["text_cross_tab"])
            ),
        }

        decision_types = []
        ordered_types = sorted(
            state["decision_types"].items(),
            key=lambda item: (-item[1], str(item[0])),
        )
        for uid, count in ordered_types[:30]:
            decision_types.append(
                {
                    "uid": uid,
                    "label": state["decision_type_labels"].get(uid),
                    "count": count,
                }
            )
        decision_types_needs_review = []
        ordered_review_types = sorted(
            state["decision_types_needs_review"].items(),
            key=lambda item: (-item[1], str(item[0])),
        )
        for uid, count in ordered_review_types[:30]:
            decision_types_needs_review.append(
                {
                    "uid": uid,
                    "label": state["decision_type_labels"].get(uid),
                    "count": count,
                }
            )
        types = {
            "by_decision_type": decision_types,
            "by_decision_type_needs_review": decision_types_needs_review,
            "by_original_role": _top_dict(state["original_roles"], 30),
            "by_original_parent_key_path": _top_dict(
                state["original_parent_key_paths"], 30
            ),
            "by_organization_uid": _top_dict(state["organizations"], 20),
            "decision_amount_buckets": dict(state["amount_buckets"]),
        }
        template = {
            "hit": state["template_hit"],
            "miss": state["template_miss"],
            "matched_anchors": _top_dict(state["template_keys"], len(TEMPLATE_ANCHORS)),
            "by_status": {
                str(status): dict(counts)
                for status, counts in state["template_by_status"].items()
            },
            "by_decision_type": {
                str(uid): dict(counts)
                for uid, counts in state["template_by_decision_type"].items()
            },
        }

        payload = {
            "filters": {
                "since": since.isoformat() if since else None,
                "until": until.isoformat() if until else None,
                "status": options["status"],
                "method": options["method"],
                "since_id": options["since_id"],
                "limit": options["limit"],
                "every": options["every"],
                "attempts_considered": attempted,
            },
            "totals": totals,
            "outcomes": outcomes,
            "candidates": candidates,
            "self_match": self_match,
            "text": text,
            "types": types,
            "template": template,
            "examples": state["examples"] if options["examples"] else {},
            "rows": rows,
        }

        if options["section"]:
            keep = {"filters", "examples", "rows"}
            for section in sections:
                keep.update(SECTION_MAP[section])
            payload = {key: value for key, value in payload.items() if key in keep}
        return payload

    # ------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------

    def _print_report(self, payload: dict, options: dict, sections: list[str]) -> None:
        out = self.stdout
        filters = payload["filters"]
        out.write(
            f"Profiled attempts: rows={filters['attempts_considered']} "
            f"filters={filters}"
        )
        out.write("")

        if "summary" in sections and "totals" in payload:
            totals = payload["totals"]
            outcomes = payload["outcomes"]
            out.write(
                f"Totals: attempt_rows={totals['attempt_rows']} "
                f"distinct_decisions={totals['distinct_decisions']} "
                f"without_extraction={totals['attempts_without_extraction']}"
            )
            out.write(f"  rows_per_decision={totals['rows_per_decision_histogram']}")
            out.write(
                "  duplicate_run_signatures="
                f"{totals['duplicate_run_signature_groups']} groups "
                f"({totals['duplicate_run_signature_extra_rows']} extra rows)"
            )
            out.write(f"  status={outcomes['by_status']}")
            out.write(f"  method={outcomes['by_method']}")
            out.write(f"  reason={outcomes['by_reason']}")
            out.write("  error_messages=" f"{outcomes['top_error_messages']}")
            out.write(
                "  needs_review_empty_candidates="
                f"{outcomes['needs_review_without_candidates']} "
                "needs_review_with_candidates="
                f"{outcomes['needs_review_with_candidates']}"
            )
            out.write("")

        if "candidates" in sections and "candidates" in payload:
            cand = payload["candidates"]
            match = payload["self_match"]
            out.write(
                f"Candidates: count_buckets={cand['candidate_count_buckets']} "
                f"scores={cand['score_buckets']}"
            )
            out.write(f"  top_signal_sets={cand['top_signal_sets']}")
            out.write(
                f"  near_amount_only_candidates="
                f"{cand['near_amount_only_candidates']} "
                f"near_amount_top={cand['near_amount_only_top']}"
            )
            out.write(
                "  candidate_afm_matches_amount="
                f"{cand['candidate_afm_matches_amount']}"
            )
            out.write(
                f"  self_match: eq_org={match['candidate_eq_org']} "
                f"is_self={match['candidate_self_match']} "
                f"eq_original={match['candidate_eq_original']}"
            )
            out.write("")

        if "text" in sections and "text" in payload:
            text = payload["text"]
            out.write(
                f"Text (no-text/no-candidate rows): considered={text['considered_rows']} "
                f"extraction_status={text['by_extraction_status']}"
            )
            out.write(f"  text_len_buckets={text['text_len_buckets']}")
            out.write(
                f"  has_non_org_afm={text['has_non_org_afm']} "
                f"has_any_afm={text['has_any_afm']} "
                f"only_org_afm={text['only_org_afm']} "
                f"has_greek={text['text_has_greek']}"
            )
            out.write(f"  cross_tab={text['cross_tab']}")
            out.write("")

        if "types" in sections and "types" in payload:
            types = payload["types"]
            out.write("Decision types (top by count):")
            for entry in types["by_decision_type"][:10]:
                out.write(f"  {entry['uid']} ({entry['label']}): {entry['count']}")
            out.write(
                "  needs_review_top=" f"{types['by_decision_type_needs_review'][:10]}"
            )
            out.write(f"  original_role={types['by_original_role']}")
            out.write(
                f"  original_parent_key_path=" f"{types['by_original_parent_key_path']}"
            )
            out.write(f"  organization_uid={types['by_organization_uid']}")
            out.write(
                f"  decision_amount_buckets=" f"{types['decision_amount_buckets']}"
            )
            out.write("")

        if "template" in sections and "template" in payload:
            template = payload["template"]
            out.write(
                f"Template: hit={template['hit']} miss={template['miss']} "
                f"anchors={template['matched_anchors']}"
            )
            out.write(f"  by_status={template['by_status']}")
            out.write(f"  by_decision_type={template['by_decision_type']}")
            out.write("")

    def _print_examples(self, examples: dict) -> None:
        self.stdout.write("Examples:")
        for key in sorted(examples):
            self.stdout.write(f"  {key}: {examples[key]}")

    @staticmethod
    def _json_safe(value):
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, (list, tuple, set)):
            return [Command._json_safe(item) for item in value]
        if isinstance(value, dict):
            return {str(key): Command._json_safe(item) for key, item in value.items()}
        if isinstance(value, datetime):
            return value.isoformat()
        return value

    def _write_csv(self, path: str, rows: list[dict]) -> None:
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=OUTPUT_COLUMNS, extrasaction="ignore"
            )
            writer.writeheader()
            for row in rows:
                record = {}
                for column in OUTPUT_COLUMNS:
                    value = row.get(column)
                    if isinstance(value, (list, tuple)):
                        record[column] = ",".join(str(item) for item in value)
                    elif value is None:
                        record[column] = ""
                    else:
                        record[column] = value
                writer.writerow(record)

    def _write_json(self, path: str, payload: dict) -> None:
        clean = dict(payload)
        clean["rows"] = [
            {column: row.get(column) for column in OUTPUT_COLUMNS}
            for row in payload["rows"]
        ]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(self._json_safe(clean), handle, indent=2, default=str)
