"""
Read-only census of the self-as-counterpart recovery pool.

Answers, before any writes, how big the pool is and what it costs:

* how many repairable decisions exist and what extraction stage each is in
  (no extraction, failed, in flight, vision/corrupt, short text, scorable);
* of the short-text stage, how many need OCR now, need a retry, already
  exhausted OCR, or were skipped because the OCR lane was busy;
* for scorable text, how many distinct checksum-valid, non-org AFMs were found
  (0 = no candidate, 1 = auto-apply candidate, >= 2 = ambiguous);
* the structured-answer gate (Gate 0): whether a valid non-self AFM already
  exists in the decision's relationships or raw Diavgeia JSON, so no text is
  needed at all;
* repair context: target entity missing, amount linked, stale relationship
  summary, latest attempt status;
* a projected fetch / OCR / GEMI-enrichment / scoring cost model.

The command is strictly read-only.  It never creates ``counterpartrecoveryattempt``
``CounterpartRecoveryAttempt`` / ``TextProcessRun`` / ``TextSpan`` rows, never
creates ``AFMEntity`` rows, never runs OCR, never calls the AI resolver and
never calls ``extract_decision_text``.  ``--score-sample`` only exercises the
service's truly read-only ``dry_run=True`` path.

Examples
--------
    # 2% deterministic sample of a bounded import window, plus CSV export
    python manage.py audit_counterpart_recovery \
        --every 50 --imported-since 2026-01-01 \
        --csv /tmp/counterpart_audit.csv

    # Structured-answer gate over a whole window, including JSON-only self refs
    python manage.py audit_counterpart_recovery \
        --limit 0 --imported-since 2026-01-01 --include-raw-json-only

    # Validate the would_apply / needs_review split on 500 scorable decisions
    python manage.py audit_counterpart_recovery --score-sample 500
"""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db.models import ExpressionWrapper, F, IntegerField
from django.utils import timezone

from core.models.amount_summaries import RelationshipAmountSummary
from core.models.counterpart_recovery import (
    CounterpartRecoveryAttempt,
    RecoveryStatus,
)
from core.models.decisions import Attachment, Decision
from core.models.document_analysis import DocumentExtraction, ProcessingStatus
from core.models.entities import (
    AFMEntity,
    DecisionAmountField,
    DecisionEntityRelationship,
    EntityRole,
)
from core.models.organizations import Organization
from core.services.afm_readonly_scan import collect_afm_spans
from core.services.counterpart_recovery_service import (
    DEFAULT_CANDIDATE_LIMIT,
    MIN_USABLE_TEXT_CHARS,
    CounterpartRecoveryService,
)
from core.services.non_monetary_value_guard import (
    collect_counterpart_afms,
    collect_org_afm,
    is_self_counterpart,
)
from core.services.text_processes.afm import is_valid_afm, normalize_afm

STAGE_NO_EXTRACTION = "s1_no_extraction"
STAGE_EXTRACTION_FAILED = "s2_extraction_failed"
STAGE_IN_FLIGHT = "s3_in_flight"
STAGE_VISION_OR_CORRUPT = "s4_vision_or_corrupt"
STAGE_COMPLETED_SHORT = "s5_completed_short"
STAGE_SCORABLE = "s6_scorable"

STAGES = (
    STAGE_NO_EXTRACTION,
    STAGE_EXTRACTION_FAILED,
    STAGE_IN_FLIGHT,
    STAGE_VISION_OR_CORRUPT,
    STAGE_COMPLETED_SHORT,
    STAGE_SCORABLE,
)

OCR_PENDING_SCANNED = "pending_scanned"
OCR_RETRY_NOT_SCANNED = "retry_not_scanned"
OCR_EXHAUSTED = "exhausted"

# Candidate distribution labels for scorable text.
CANDIDATE_NONE = "no_candidate"
CANDIDATE_SINGLE = "single_candidate"
CANDIDATE_AMBIGUOUS = "ambiguous"

# Output columns shared by CSV and JSON (Gate 0/context extras appended after
# the contract columns from the packet document).
OUTPUT_COLUMNS = (
    "decision_id",
    "ada",
    "organization_uid",
    "stage",
    "text_len",
    "page_count",
    "retry_count",
    "scanned",
    "ocr_applied",
    "ocr_skipped",
    "ocr_split",
    "fetch_now",
    "pipeline_retry",
    "fetchable",
    "has_attachment",
    "candidate_count",
    "candidate_afms",
    "near_keyword",
    "best_score",
    "status",
    "target_entity_exists",
    "amount_linked",
    "stale_summary",
    "latest_attempt",
    "structured_answer",
    "relationship_other",
    "json_only_other",
    "self_json_only",
    "self_match_role",
)

# Cost-model defaults.  These are audit-only knobs; the real OCR limits live in
# ``core/services/extractors/tesseract.py`` and are read from the same env vars.
DEFAULT_AVG_DOWNLOAD_PARSE_SECONDS = 5.0
DEFAULT_AVG_OCR_SECONDS_PER_PAGE = 5.0
GEMI_REQUESTS_PER_MINUTE = 6.0


def _aware(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _normalize_org_vat(value) -> str | None:
    """Digit-only, plausible org VAT, matching ``collect_org_afm``."""
    afm = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not afm or len(set(afm)) <= 1:
        return None
    return afm


class Command(BaseCommand):
    help = (
        "Read-only census of self-as-counterpart decisions: stages, OCR split, "
        "structured-answer gate, candidate distribution and projected cost."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=DEFAULT_CANDIDATE_LIMIT,
            help=(
                "Maximum decisions to report (default "
                f"{DEFAULT_CANDIDATE_LIMIT}; 0 = no limit)."
            ),
        )
        parser.add_argument(
            "--batch",
            type=int,
            default=DEFAULT_CANDIDATE_LIMIT,
            help="Cursor fetch size / scan window (default 200).",
        )
        parser.add_argument(
            "--since-id",
            type=int,
            default=None,
            help="Resume after this decision id (exclusive cursor).",
        )
        parser.add_argument(
            "--offset",
            type=int,
            default=0,
            help="Skip the first N sampled decisions.",
        )
        parser.add_argument(
            "--every",
            type=int,
            default=1,
            metavar="N",
            help="Deterministic sample: only decisions whose id is divisible by N.",
        )
        parser.add_argument(
            "--imported-since",
            default=None,
            help="Only decisions imported on/after this ISO date/datetime.",
        )
        parser.add_argument(
            "--imported-until",
            default=None,
            help="Only decisions imported before this ISO date/datetime.",
        )
        parser.add_argument(
            "--org-uid",
            default=None,
            help="Restrict to one issuing organization (uid).",
        )
        parser.add_argument(
            "--include-raw-json-only",
            action="store_true",
            help=(
                "Also scan decisions (not just relationship rows) for self AFMs "
                "that exist only in the raw JSON.  Counts only, never scored."
            ),
        )
        parser.add_argument(
            "--score-sample",
            type=int,
            default=0,
            metavar="N",
            help=(
                "Run the real read-only dry-run scorer for the first N scorable "
                "decisions and report would_apply / needs_review."
            ),
        )
        parser.add_argument(
            "--csv",
            default=None,
            dest="csv_path",
            help="Write one row per decision as CSV.",
        )
        parser.add_argument(
            "--json",
            default=None,
            dest="json_path",
            help="Write the census (summary + rows) as JSON.",
        )

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def handle(self, *args, **options):
        every = options["every"]
        if every < 1:
            raise CommandError("--every must be >= 1")
        batch = options["batch"]
        if batch < 1:
            raise CommandError("--batch must be >= 1")
        if options["limit"] < 0:
            raise CommandError("--limit must be >= 0")
        if options["offset"] < 0:
            raise CommandError("--offset must be >= 0")
        if options["score_sample"] < 0:
            raise CommandError("--score-sample must be >= 0")

        imported_since = _aware(options["imported_since"])
        imported_until = _aware(options["imported_until"])

        self.service = CounterpartRecoveryService()

        rows, scorable = self._collect_rows(
            imported_since=imported_since,
            imported_until=imported_until,
            org_uid=options["org_uid"],
            since_id=options["since_id"],
            offset=options["offset"],
            every=every,
            limit=options["limit"],
            batch=batch,
        )

        sample_wall_seconds = None
        sample_evaluated = 0
        sample_statuses: dict[str, int] = {}
        if options["score_sample"] and scorable:
            (
                sample_wall_seconds,
                sample_evaluated,
                sample_statuses,
            ) = self._score_sample(rows, scorable, options["score_sample"])

        raw_json_stats = None
        if options["include_raw_json_only"]:
            raw_json_stats = self._audit_raw_json_only(
                imported_since=imported_since,
                imported_until=imported_until,
                org_uid=options["org_uid"],
                since_id=options["since_id"],
                offset=options["offset"],
                every=every,
                limit=options["limit"],
                batch=batch,
            )

        summary = self._summarize(rows)
        cost_model = self._cost_model(
            summary, rows, sample_evaluated, sample_wall_seconds
        )

        payload = {
            "generated_at": timezone.now().isoformat(),
            "filters": {
                "limit": options["limit"],
                "batch": batch,
                "since_id": options["since_id"],
                "offset": options["offset"],
                "every": every,
                "imported_since": options["imported_since"],
                "imported_until": options["imported_until"],
                "org_uid": options["org_uid"],
                "score_sample": options["score_sample"],
            },
            "self_decisions": len(rows),
            "summary": summary,
            "score_sample": {
                "requested": options["score_sample"],
                "evaluated": sample_evaluated,
                "statuses": sample_statuses,
                "wall_seconds": (
                    round(sample_wall_seconds, 3)
                    if sample_wall_seconds is not None
                    else None
                ),
            },
            "raw_json_only": raw_json_stats,
            "cost_model": cost_model,
            "decisions": rows,
        }

        self._print_report(payload)

        if options["csv_path"]:
            self._write_csv(options["csv_path"], rows)
            self.stdout.write(f"CSV written to {options['csv_path']}")
        if options["json_path"]:
            self._write_json(options["json_path"], payload)
            self.stdout.write(f"JSON written to {options['json_path']}")

    # ------------------------------------------------------------------
    # Candidate iteration
    # ------------------------------------------------------------------

    def _self_match_maps(self, org_uid: str | None):
        """Map each org to the entity ids that equal / prefix its VAT.

        Built from the tiny organization table and the entity catalogue
        instead of joining every relationship in SQL, which keeps the scan
        index-friendly on prod-sized databases.  Semantics mirror
        ``CounterpartRecoveryService.get_candidates`` (``collect_org_afm`` +
        ``normalize_afm`` + ``is_self_counterpart``).
        """
        orgs_qs = Organization.objects.exclude(vat_number__isnull=True)
        if org_uid is not None:
            if not Organization.objects.filter(uid=org_uid).exists():
                raise CommandError(
                    f"Organization uid {org_uid!r} not found "
                    "(pass the organization uid, not its VAT number)."
                )
            orgs_qs = orgs_qs.filter(uid=org_uid)

        org_by_afm: dict[str, set[str]] = defaultdict(set)
        for uid, vat_number in orgs_qs.values_list("uid", "vat_number").iterator(
            chunk_size=2000
        ):
            afm = _normalize_org_vat(vat_number)
            if afm:
                org_by_afm[afm].add(uid)

        entity_ids_by_afm: dict[str, set[int]] = defaultdict(set)
        entity_ids_by_prefix8: dict[str, set[int]] = defaultdict(set)
        for entity_id, afm in AFMEntity.objects.values_list("id", "afm").iterator(
            chunk_size=5000
        ):
            normalized = normalize_afm(afm)
            if not normalized:
                continue
            entity_ids_by_afm[normalized].add(entity_id)
            # ``normalize_afm`` only returns 9-digit values, so a truncated
            # org VAT can only be an 8-digit prefix.
            if len(normalized) > 8:
                entity_ids_by_prefix8[normalized[:8]].add(entity_id)

        entity_ids_by_org: dict[str, set[int]] = defaultdict(set)
        for org_afm, uids in org_by_afm.items():
            if len(org_afm) == 9:
                matched = entity_ids_by_afm.get(org_afm)
            elif len(org_afm) == 8:
                matched = entity_ids_by_prefix8.get(org_afm)
            else:
                matched = None
            if not matched:
                continue
            for uid in uids:
                entity_ids_by_org[uid].update(matched)

        all_entity_ids = sorted(
            {eid for eids in entity_ids_by_org.values() for eid in eids}
        )
        all_org_uids = sorted(entity_ids_by_org)
        return entity_ids_by_org, all_entity_ids, all_org_uids

    def _coarse_candidate_ids(
        self,
        *,
        all_entity_ids,
        all_org_uids,
        since_id,
        imported_since,
        imported_until,
        every,
        limit,
    ):
        """Return up to *limit* candidate decision ids in ascending order.

        Uses the composite ``(decision_id, entity_id, ...)`` index so the
        database streams relationship rows by ``decision_id`` and stops early.
        """
        # ``org``-role rows point at the issuing organization itself, not a
        # counterpart (the importer skips them).  Historical ones are false
        # positives to exclude from the repairable set, not recover.
        queryset = (
            DecisionEntityRelationship.objects.filter(
                entity_id__in=all_entity_ids,
                decision__organization_id__in=all_org_uids,
            )
            .exclude(role=EntityRole.ORGANIZATION)
            .order_by("decision_id")
        )
        if since_id is not None:
            queryset = queryset.filter(decision_id__gt=since_id)
        if imported_since is not None:
            queryset = queryset.filter(decision__created_at__gte=imported_since)
        if imported_until is not None:
            queryset = queryset.filter(decision__created_at__lt=imported_until)
        if every > 1:
            queryset = queryset.annotate(
                _sample_mod=ExpressionWrapper(
                    F("decision_id") % every, output_field=IntegerField()
                )
            ).filter(_sample_mod=0)
        queryset = queryset.values_list("decision_id", flat=True).distinct()
        return list(queryset[:limit])

    @staticmethod
    def _recovered_original_afms(decision_ids) -> dict[int, set[str]]:
        recovered: dict[int, set[str]] = defaultdict(set)
        for decision_id, afm in CounterpartRecoveryAttempt.objects.filter(
            decision_id__in=decision_ids,
            status=RecoveryStatus.APPLIED,
            original_afm__isnull=False,
        ).values_list("decision_id", "original_afm"):
            if afm:
                recovered[decision_id].add(afm)
        return recovered

    @staticmethod
    def _self_afms_for_decision(decision: Decision, recovered: set[str]) -> set[str]:
        """Batched equivalent of ``collect_self_counterparts``."""
        org_afm = collect_org_afm(decision)
        if org_afm is None:
            return set()
        return {
            afm
            for afm in collect_counterpart_afms(decision)
            if afm not in recovered and is_self_counterpart(org_afm, afm)
        }

    def _collect_rows(
        self,
        *,
        imported_since,
        imported_until,
        org_uid,
        since_id,
        offset,
        every,
        limit,
        batch,
    ):
        entity_ids_by_org, all_entity_ids, all_org_uids = self._self_match_maps(org_uid)
        if not all_entity_ids:
            return [], []

        rows: list[dict] = []
        scorable: list[Decision] = []
        skipped = offset
        selected_count = 0
        cursor = since_id
        fetch_size = max(batch, 1)

        while True:
            if limit and selected_count >= limit:
                break

            decision_ids = self._coarse_candidate_ids(
                all_entity_ids=all_entity_ids,
                all_org_uids=all_org_uids,
                since_id=cursor,
                imported_since=imported_since,
                imported_until=imported_until,
                every=every,
                limit=fetch_size,
            )
            if not decision_ids:
                break
            cursor = decision_ids[-1]

            decisions = list(
                Decision.objects.select_related("organization")
                .prefetch_related("entity_relationships__entity")
                .filter(id__in=decision_ids)
            )
            decisions.sort(key=lambda d: d.id)
            recovered = self._recovered_original_afms(decision_ids)

            self_afms_by_decision: dict[int, set[str]] = {}
            confirmed: list[Decision] = []
            for decision in decisions:
                org_entity_ids = entity_ids_by_org.get(decision.organization_id)
                if not org_entity_ids:
                    continue
                self_afms = self._self_afms_for_decision(
                    decision, recovered.get(decision.id, set())
                )
                self_afms_by_decision[decision.id] = self_afms
                if not self_afms:
                    continue
                # The coarse query keeps org/entity sets global; confirm that
                # this decision actually links to one of *its own* self
                # entities (drops cross-organization false positives) and that
                # the link is a counterpart row, not the issuer's ``org`` row.
                if not any(
                    rel.role != EntityRole.ORGANIZATION
                    and rel.entity_id in org_entity_ids
                    and (rel.entity.afm or "").strip() in self_afms
                    for rel in decision.entity_relationships.all()
                ):
                    continue
                if skipped:
                    skipped -= 1
                    continue
                if limit and selected_count >= limit:
                    break
                confirmed.append(decision)
                selected_count += 1

            if confirmed:
                chunk_rows, chunk_scorable = self._classify_chunk(
                    confirmed,
                    self_afms_by_decision={
                        decision.id: self_afms_by_decision[decision.id]
                        for decision in confirmed
                    },
                )
                rows.extend(chunk_rows)
                scorable.extend(chunk_scorable)

            if len(decision_ids) < fetch_size:
                break

        return rows, scorable

    def _classify_chunk(
        self,
        decisions: list[Decision],
        self_afms_by_decision: dict[int, set[str]] | None = None,
    ):
        ids = [d.id for d in decisions]

        extractions = {
            e.decision_id: e
            for e in DocumentExtraction.objects.filter(decision_id__in=ids)
        }
        attachment_decision_ids = set(
            Attachment.objects.filter(decision_id__in=ids).values_list(
                "decision_id", flat=True
            )
        )

        latest_attempts: dict[int, CounterpartRecoveryAttempt] = {}
        for attempt in (
            CounterpartRecoveryAttempt.objects.filter(decision_id__in=ids)
            .order_by("decision_id", "-created_at", "-id")
            .iterator(chunk_size=len(ids))
        ):
            latest_attempts.setdefault(attempt.decision_id, attempt)

        # Self relationship rows are the rows a repair would repoint, so they
        # are the ones the SQL funnel checks for linked amounts and stale
        # relationship summaries.
        if self_afms_by_decision is None:
            recovered = self._recovered_original_afms(ids)
            self_afms_by_decision = {
                decision.id: self._self_afms_for_decision(
                    decision, recovered.get(decision.id, set())
                )
                for decision in decisions
            }
        self_rel_entity: dict[int, int] = {}
        for decision in decisions:
            self_afms = self_afms_by_decision.get(decision.id, set())
            if not self_afms:
                continue
            for rel in decision.entity_relationships.all():
                afm = (rel.entity.afm or "").strip()
                if afm in self_afms:
                    self_rel_entity[rel.id] = rel.entity_id

        amount_linked_rel_ids = set(
            DecisionAmountField.objects.filter(
                associated_relationship_id__in=self_rel_entity.keys()
            ).values_list("associated_relationship_id", flat=True)
        )
        summary_entity_by_rel = dict(
            RelationshipAmountSummary.objects.filter(
                relationship_id__in=self_rel_entity.keys()
            ).values_list("relationship_id", "entity_id")
        )

        rows: list[dict] = []
        scorable: list[Decision] = []
        target_afms: dict[int, str] = {}

        for decision in decisions:
            extraction = extractions.get(decision.id)
            org_afm = collect_org_afm(decision)
            self_afms = self_afms_by_decision.get(decision.id, set())
            gate0 = self._gate0(decision, org_afm, self_afms)

            stage = self._stage(extraction)
            text_len = (
                len((extraction.raw_text or "").strip())
                if extraction is not None
                else 0
            )

            ocr_split = None
            page_count = extraction.page_count if extraction else None
            retry_count = extraction.retry_count if extraction else None
            scanned = extraction.is_scanned_document if extraction else None
            ocr_applied = bool(extraction.ocr_applied) if extraction else False
            ocr_skipped = (
                (extraction.preprocessing_metadata or {}).get("ocr_skipped")
                if extraction
                else None
            )
            if stage == STAGE_COMPLETED_SHORT:
                ocr_split = self._ocr_split(extraction)

            fetch_now = stage in (STAGE_NO_EXTRACTION, STAGE_EXTRACTION_FAILED)
            pipeline_retry = stage in (STAGE_IN_FLIGHT, STAGE_VISION_OR_CORRUPT)
            fetchable = decision.document_url_or_fallback is not None

            candidate_count = None
            candidate_afms: list[str] = []
            candidate_class = None
            near_keyword = None
            if stage == STAGE_SCORABLE:
                spans = collect_afm_spans(extraction, org_afm)
                candidate_afms, near_keyword = self._candidate_afms(
                    spans, org_afm, self_afms
                )
                candidate_count = len(candidate_afms)
                if candidate_count == 0:
                    candidate_class = CANDIDATE_NONE
                elif candidate_count == 1:
                    candidate_class = CANDIDATE_SINGLE
                    target_afms[decision.id] = candidate_afms[0]
                else:
                    candidate_class = CANDIDATE_AMBIGUOUS
                scorable.append(decision)

            latest = latest_attempts.get(decision.id)
            if decision.id not in target_afms and latest and latest.chosen_afm:
                target_afms[decision.id] = latest.chosen_afm

            self_rel_ids = [
                rel.id
                for rel in decision.entity_relationships.all()
                if (rel.entity.afm or "").strip() in self_afms
            ]
            amount_linked = any(
                rel_id in amount_linked_rel_ids for rel_id in self_rel_ids
            )
            # A summary is stale when it points at the old entity, or when a
            # relationship that carries amounts has no summary row at all (the
            # repair command inserts those).  A missing summary for an
            # amount-less relationship is not a repair.
            stale_summary = any(
                (
                    rel_id in summary_entity_by_rel
                    and summary_entity_by_rel[rel_id] != self_rel_entity.get(rel_id)
                )
                or (
                    rel_id not in summary_entity_by_rel
                    and rel_id in amount_linked_rel_ids
                )
                for rel_id in self_rel_ids
            )

            rows.append(
                {
                    "decision_id": decision.id,
                    "ada": decision.ada,
                    "organization_uid": decision.organization_id,
                    "stage": stage,
                    "text_len": text_len,
                    "page_count": page_count,
                    "retry_count": retry_count,
                    "scanned": scanned,
                    "ocr_applied": ocr_applied,
                    "ocr_skipped": ocr_skipped,
                    "ocr_split": ocr_split,
                    "fetch_now": fetch_now,
                    "pipeline_retry": pipeline_retry,
                    "fetchable": fetchable,
                    "has_attachment": decision.id in attachment_decision_ids,
                    "candidate_count": candidate_count,
                    "candidate_afms": candidate_afms,
                    "near_keyword": near_keyword,
                    "best_score": None,
                    "status": None,
                    "target_entity_exists": None,
                    "amount_linked": amount_linked,
                    "stale_summary": stale_summary,
                    "latest_attempt": latest.status if latest else None,
                    "structured_answer": gate0["structured_answer"],
                    "relationship_other": gate0["relationship_other"],
                    "json_only_other": gate0["json_only_other"],
                    "self_json_only": gate0["self_json_only"],
                    "self_match_role": gate0["self_match_role"],
                    "candidate_class": candidate_class,
                }
            )

        existing_afms = set(
            AFMEntity.objects.filter(afm__in=set(target_afms.values())).values_list(
                "afm", flat=True
            )
        )
        for row in rows:
            target_afm = target_afms.get(row["decision_id"])
            row["target_entity_exists"] = (
                target_afm in existing_afms if target_afm else None
            )

        return rows, scorable

    # ------------------------------------------------------------------
    # Classification helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _stage(extraction: DocumentExtraction | None) -> str:
        if extraction is None:
            return STAGE_NO_EXTRACTION
        status = extraction.extraction_status
        if status == ProcessingStatus.FAILED:
            return STAGE_EXTRACTION_FAILED
        if status in (ProcessingStatus.PENDING, ProcessingStatus.PROCESSING):
            return STAGE_IN_FLIGHT
        if status in (
            ProcessingStatus.NEEDS_VISION,
            ProcessingStatus.CORRUPTED_CONTENT,
        ):
            return STAGE_VISION_OR_CORRUPT
        if status == ProcessingStatus.COMPLETED:
            text_len = len((extraction.raw_text or "").strip())
            if text_len < MIN_USABLE_TEXT_CHARS:
                return STAGE_COMPLETED_SHORT
            return STAGE_SCORABLE
        return STAGE_EXTRACTION_FAILED

    @staticmethod
    def _ocr_split(extraction: DocumentExtraction | None) -> str:
        if extraction is None:
            return OCR_EXHAUSTED
        if extraction.ocr_applied:
            return OCR_EXHAUSTED
        if extraction.is_scanned_document is True:
            return OCR_PENDING_SCANNED
        return OCR_RETRY_NOT_SCANNED

    @staticmethod
    def _gate0(decision: Decision, org_afm: str | None, self_afms: set[str]) -> dict:
        structured = collect_counterpart_afms(decision)
        rel_afms = {
            (rel.entity.afm or "").strip()
            for rel in decision.entity_relationships.all()
            if (rel.entity.afm or "").strip().isdigit()
        }
        valid_others = {
            afm
            for afm in structured - self_afms
            if afm != org_afm and is_valid_afm(afm)
        }

        relationship_others = valid_others & rel_afms
        json_only_others = valid_others - rel_afms
        count = len(valid_others)
        if count == 0:
            structured_answer = "none"
        elif count == 1:
            structured_answer = "one"
        else:
            structured_answer = "two_plus"

        self_roles = sorted(
            {
                rel.role
                for rel in decision.entity_relationships.all()
                if (rel.entity.afm or "").strip() in self_afms
            }
        )

        return {
            "structured_answer": structured_answer,
            "relationship_other": len(relationship_others),
            "json_only_other": len(json_only_others),
            "self_json_only": bool(self_afms) and not (self_afms & rel_afms),
            "self_match_role": self_roles,
        }

    @staticmethod
    def _candidate_afms(spans, org_afm: str, self_afms: set[str]):
        """Distinct normalized, checksum-valid, non-org, non-self AFMs.

        Mirrors ``CounterpartRecoveryService._score_candidates`` filtering
        without computing scores (that only happens under ``--score-sample``).
        """
        by_afm: dict[str, list] = defaultdict(list)
        for span in spans:
            afm = normalize_afm(span.value.get("afm"))
            if not afm or afm == org_afm or afm in self_afms:
                continue
            if not is_valid_afm(afm):
                continue
            by_afm[afm].append(span)

        afms = sorted(by_afm)
        if len(afms) == 1:
            near_keyword = any(
                span.value.get("near_keyword") for span in by_afm[afms[0]]
            )
        else:
            near_keyword = None
        return afms, near_keyword

    # ------------------------------------------------------------------
    # Score sample (real read-only dry-run path)
    # ------------------------------------------------------------------

    def _score_sample(
        self, rows: list[dict], scorable: list[Decision], sample_size: int
    ) -> tuple[float, int, dict[str, int]]:
        row_by_id = {row["decision_id"]: row for row in rows}
        sample = scorable[:sample_size]
        statuses: Counter[str] = Counter()
        started = timezone.now()
        for decision in sample:
            result = self.service.recover_decision(
                decision,
                dry_run=True,
                allow_ocr=False,
                allow_ai=False,
                force=True,
            )
            status = result.get("status") or "unknown"
            statuses[status] += 1
            row = row_by_id.get(decision.id)
            if row is None:
                continue
            row["best_score"] = result.get("confidence")
            row["status"] = status
        elapsed = (timezone.now() - started).total_seconds()
        return elapsed, len(sample), dict(statuses)

    # ------------------------------------------------------------------
    # Raw-JSON-only pass
    # ------------------------------------------------------------------

    def _audit_raw_json_only(
        self,
        *,
        imported_since,
        imported_until,
        org_uid,
        since_id,
        offset,
        every,
        limit,
        batch,
    ) -> dict:
        queryset = (
            Decision.objects.select_related("organization")
            .prefetch_related("entity_relationships__entity")
            .filter(organization__isnull=False)
            .order_by("id")
        )
        if imported_since is not None:
            queryset = queryset.filter(created_at__gte=imported_since)
        if imported_until is not None:
            queryset = queryset.filter(created_at__lt=imported_until)
        if org_uid is not None:
            queryset = queryset.filter(organization__uid=org_uid)
        if every > 1:
            queryset = queryset.annotate(
                _sample_mod=ExpressionWrapper(
                    F("id") % every, output_field=IntegerField()
                )
            ).filter(_sample_mod=0)

        evaluated = 0
        skipped = offset
        self_total = 0
        repairable = 0
        self_json_only = 0
        cursor = since_id
        page_size = max(batch, 1)

        while True:
            if limit and evaluated >= limit:
                break
            page_qs = queryset
            if cursor is not None:
                page_qs = page_qs.filter(id__gt=cursor)
            page = list(page_qs[:page_size])
            if not page:
                break
            cursor = page[-1].id
            recovered = self._recovered_original_afms([d.id for d in page])

            for decision in page:
                if skipped:
                    skipped -= 1
                    continue
                if limit and evaluated >= limit:
                    break
                evaluated += 1
                self_afms = self._self_afms_for_decision(
                    decision, recovered.get(decision.id, set())
                )
                if not self_afms:
                    continue
                self_total += 1
                rel_afms = {
                    (rel.entity.afm or "").strip()
                    for rel in decision.entity_relationships.all()
                }
                if self_afms & rel_afms:
                    repairable += 1
                else:
                    self_json_only += 1

            if len(page) < page_size:
                break

        return {
            "evaluated": evaluated,
            "self_decisions": self_total,
            "repairable": repairable,
            "self_json_only": self_json_only,
        }

    # ------------------------------------------------------------------
    # Summary and cost model
    # ------------------------------------------------------------------

    @staticmethod
    def _summarize(rows: list[dict]) -> dict:
        stages = Counter(row["stage"] for row in rows)
        candidate_classes = Counter(
            row["candidate_class"] for row in rows if row["stage"] == STAGE_SCORABLE
        )
        ocr_splits = Counter(
            row["ocr_split"]
            for row in rows
            if row["stage"] == STAGE_COMPLETED_SHORT and row["ocr_split"]
        )
        structured = Counter(row["structured_answer"] for row in rows)
        roles = Counter(role for row in rows for role in (row["self_match_role"] or []))
        latest = Counter(row["latest_attempt"] for row in rows if row["latest_attempt"])

        def _count(predicate):
            return sum(1 for row in rows if predicate(row))

        return {
            "stages": {stage: stages.get(stage, 0) for stage in STAGES},
            "ocr_split": {
                OCR_PENDING_SCANNED: ocr_splits.get(OCR_PENDING_SCANNED, 0),
                OCR_RETRY_NOT_SCANNED: ocr_splits.get(OCR_RETRY_NOT_SCANNED, 0),
                OCR_EXHAUSTED: ocr_splits.get(OCR_EXHAUSTED, 0),
            },
            "ocr_busy_transient": _count(
                lambda row: row["stage"] == STAGE_COMPLETED_SHORT
                and row["ocr_skipped"] == "busy"
            ),
            "candidates": {
                CANDIDATE_NONE: candidate_classes.get(CANDIDATE_NONE, 0),
                CANDIDATE_SINGLE: candidate_classes.get(CANDIDATE_SINGLE, 0),
                CANDIDATE_AMBIGUOUS: candidate_classes.get(CANDIDATE_AMBIGUOUS, 0),
            },
            "gate0": {
                "structured_none": structured.get("none", 0),
                "structured_one": structured.get("one", 0),
                "structured_two_plus": structured.get("two_plus", 0),
                "relationship_other": _count(
                    lambda row: (row["relationship_other"] or 0) > 0
                ),
                "json_only_other": _count(
                    lambda row: (row["json_only_other"] or 0) > 0
                ),
                "self_json_only": _count(lambda row: bool(row["self_json_only"])),
                "self_match_roles": dict(roles),
            },
            "repair": {
                "target_entity_exists": _count(
                    lambda row: row["target_entity_exists"] is True
                ),
                "target_entity_missing": _count(
                    lambda row: row["target_entity_exists"] is False
                ),
                "single_candidate_target_missing": _count(
                    lambda row: row["candidate_class"] == CANDIDATE_SINGLE
                    and row["target_entity_exists"] is False
                ),
                "amount_linked": _count(lambda row: bool(row["amount_linked"])),
                "stale_summary": _count(lambda row: bool(row["stale_summary"])),
                "latest_attempt": dict(latest),
            },
            "fetch": {
                "fetch_now": _count(lambda row: bool(row["fetch_now"])),
                "no_extraction_with_attachment": _count(
                    lambda row: row["stage"] == STAGE_NO_EXTRACTION
                    and bool(row["has_attachment"])
                ),
                "no_extraction_no_attachment": _count(
                    lambda row: row["stage"] == STAGE_NO_EXTRACTION
                    and not row["has_attachment"]
                ),
            },
        }

    def _cost_model(
        self,
        summary: dict,
        rows: list[dict],
        sample_evaluated: int,
        sample_wall_seconds: float | None,
    ) -> dict:
        stages = summary["stages"]
        fetch_count = stages[STAGE_NO_EXTRACTION] + stages[STAGE_EXTRACTION_FAILED]
        avg_fetch = _env_float(
            "AUDIT_AVG_DOWNLOAD_PARSE_SECONDS",
            DEFAULT_AVG_DOWNLOAD_PARSE_SECONDS,
        )
        fetch_seconds = fetch_count * avg_fetch

        ocr_candidates = (
            summary["ocr_split"][OCR_PENDING_SCANNED]
            + summary["ocr_split"][OCR_RETRY_NOT_SCANNED]
        )
        max_pages = int(os.environ.get("OCR_MAX_PAGES", "20"))
        max_seconds = _env_float("OCR_MAX_SECONDS_PER_DOCUMENT", 300.0)
        avg_per_page = _env_float(
            "AUDIT_AVG_OCR_SECONDS_PER_PAGE", DEFAULT_AVG_OCR_SECONDS_PER_PAGE
        )
        concurrency = max(1, int(os.environ.get("OCR_MAX_CONCURRENT", "2")))

        ocr_cpu_seconds = 0.0
        for row in rows:
            if row["stage"] != STAGE_COMPLETED_SHORT:
                continue
            if row["ocr_split"] not in (OCR_PENDING_SCANNED, OCR_RETRY_NOT_SCANNED):
                continue
            pages = row["page_count"] or max_pages
            ocr_cpu_seconds += min(pages * avg_per_page, max_seconds)

        estimated_pages = 0
        for row in rows:
            if row["stage"] != STAGE_COMPLETED_SHORT:
                continue
            if row["ocr_split"] not in (OCR_PENDING_SCANNED, OCR_RETRY_NOT_SCANNED):
                continue
            estimated_pages += row["page_count"] or max_pages

        ocr_wall_seconds = ocr_cpu_seconds / concurrency

        target_missing = summary["repair"]["single_candidate_target_missing"]
        gemi_minutes = target_missing / GEMI_REQUESTS_PER_MINUTE

        scorable = stages[STAGE_SCORABLE]
        scoring_note = (
            f"{scorable} scorable decisions x (2 AFM detections + 1 entity query)"
        )
        scoring_wall_seconds = None
        if sample_wall_seconds is not None and sample_evaluated:
            per_decision = sample_wall_seconds / sample_evaluated
            scoring_wall_seconds = per_decision * scorable

        return {
            "fetch_count": fetch_count,
            "fetch_seconds": round(fetch_seconds, 1),
            "ocr_candidates": ocr_candidates,
            "ocr_estimated_pages": estimated_pages,
            "ocr_wall_seconds": round(ocr_wall_seconds, 1),
            "ocr_concurrency": concurrency,
            "gemi_new_entities": target_missing,
            "gemi_minutes": round(gemi_minutes, 1),
            "gemi_hours": round(gemi_minutes / 60.0, 1),
            "scorable": scorable,
            "scoring_note": scoring_note,
            "scoring_sample_wall_seconds": (
                round(sample_wall_seconds, 3)
                if sample_wall_seconds is not None
                else None
            ),
            "scoring_wall_seconds": (
                round(scoring_wall_seconds, 1)
                if scoring_wall_seconds is not None
                else None
            ),
        }

    # ------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------

    def _print_report(self, payload: dict) -> None:
        total = payload["self_decisions"]
        summary = payload["summary"]

        def pct(count: int) -> str:
            if not total:
                return "  -  "
            return f"{100.0 * count / total:5.1f}%"

        self.stdout.write("")
        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f"Counterpart recovery audit — {total} repairable self decision(s)"
            )
        )
        filters = payload.get("filters") or {}
        every = filters.get("every") or 1
        if every > 1:
            self.stdout.write(
                f"Deterministic sample: every {every} decision id "
                "(counts/costs below are for the audited sample, not the full pool)."
            )
        limit = filters.get("limit") or 0
        if limit and total >= limit:
            self.stdout.write(
                f"Note: --limit {limit} reached; the sample is truncated and the "
                "full pool is larger (use --limit 0 for the whole sample)."
            )
        self.stdout.write("Stage funnel (mutually exclusive):")
        for stage in STAGES:
            count = summary["stages"][stage]
            self.stdout.write(f"  {stage:<28} {count:>7}  {pct(count)}")

        self.stdout.write("Gate 0 — structured answer already present:")
        gate0 = summary["gate0"]
        self.stdout.write(
            f"  structured_none={gate0['structured_none']} "
            f"structured_one={gate0['structured_one']} "
            f"structured_two_plus={gate0['structured_two_plus']}"
        )
        self.stdout.write(
            f"  relationship_other={gate0['relationship_other']} "
            f"json_only_other={gate0['json_only_other']} "
            f"self_json_only={gate0['self_json_only']}"
        )
        self.stdout.write(f"  self_match_role={gate0['self_match_roles'] or '{}'}")

        self.stdout.write("OCR split (s5_completed_short):")
        for name, count in summary["ocr_split"].items():
            self.stdout.write(f"  {name:<28} {count:>7}  {pct(count)}")
        busy = summary["ocr_busy_transient"]
        self.stdout.write(f"  {'ocr_busy_transient (overlap)':<28} {busy:>7}")

        self.stdout.write("Candidate distribution (s6_scorable):")
        for name, count in summary["candidates"].items():
            self.stdout.write(f"  {name:<28} {count:>7}")

        self.stdout.write("Repair context:")
        repair = summary["repair"]
        self.stdout.write(
            f"  target_entity_exists={repair['target_entity_exists']} "
            f"target_entity_missing={repair['target_entity_missing']}"
        )
        self.stdout.write(
            f"  amount_linked={repair['amount_linked']} "
            f"stale_summary={repair['stale_summary']}"
        )
        self.stdout.write(f"  latest_attempt={repair['latest_attempt'] or '{}'}")

        score_sample = payload.get("score_sample") or {}
        if score_sample.get("evaluated"):
            statuses = score_sample["statuses"] or {}
            self.stdout.write(
                f"Score sample ({score_sample['evaluated']} scorable decision(s)):"
            )
            self.stdout.write(
                f"  would_apply={statuses.get('would_apply', 0)} "
                f"needs_review={statuses.get('needs_review', 0)} "
                f"statuses={statuses}"
            )

        if payload.get("raw_json_only") is not None:
            raw = payload["raw_json_only"]
            self.stdout.write("Raw-JSON-only pass (include-raw-json-only):")
            self.stdout.write(
                f"  evaluated={raw['evaluated']} "
                f"self_decisions={raw['self_decisions']} "
                f"repairable={raw['repairable']} "
                f"self_json_only={raw['self_json_only']}"
            )

        cost = payload["cost_model"]
        self.stdout.write("Projected cost for the audited set:")
        self.stdout.write(
            f"  fetch: {cost['fetch_count']} document(s) "
            f"≈ {cost['fetch_seconds']} s "
            f"({cost['fetch_seconds'] / 3600.0:.2f} h)"
        )
        self.stdout.write(
            f"  OCR: {cost['ocr_candidates']} document(s), "
            f"≈ {cost['ocr_estimated_pages']} page(s), "
            f"≈ {cost['ocr_wall_seconds']} s wall at concurrency "
            f"{cost['ocr_concurrency']} "
            f"({cost['ocr_wall_seconds'] / 3600.0:.2f} h)"
        )
        self.stdout.write(
            f"  GEMI enrichment: {cost['gemi_new_entities']} new entity(ies), "
            f"≈ {cost['gemi_minutes']} min ({cost['gemi_hours']:.1f} h) "
            f"at {GEMI_REQUESTS_PER_MINUTE:g} req/min"
        )
        self.stdout.write(f"  scoring: {cost['scoring_note']}")
        if cost["scoring_sample_wall_seconds"] is not None:
            self.stdout.write(
                f"    sampled wall time: {cost['scoring_sample_wall_seconds']} s; "
                f"projected: {cost['scoring_wall_seconds']} s"
            )
        self.stdout.write("")

    @staticmethod
    def _json_safe(value):
        if isinstance(value, (list, tuple, set)):
            return [Command._json_safe(v) for v in value]
        if isinstance(value, dict):
            return {str(k): Command._json_safe(v) for k, v in value.items()}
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
                        record[column] = ",".join(str(v) for v in value)
                    elif value is None:
                        record[column] = ""
                    else:
                        record[column] = value
                writer.writerow(record)

    def _write_json(self, path: str, payload: dict) -> None:
        clean = dict(payload)
        clean["decisions"] = [
            {column: row.get(column) for column in OUTPUT_COLUMNS}
            for row in payload["decisions"]
        ]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(self._json_safe(clean), handle, indent=2, default=str)
