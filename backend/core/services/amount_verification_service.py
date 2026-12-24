"""
Amount Verification Service

Post-import service that verifies monetary amounts in high-value decisions
by reading the actual document text.  Designed to catch data-entry errors
where the person typing the amount into Diavgeia misplaces the decimal
separator (e.g. a decision worth €30,000.00 ends up recorded as €3,000,000).

Architecture
------------
Amount verification is a *text process* (``process="amount"``).  Each run is
anchored to a *DocumentExtraction* (the exact text it was verified against)
and stored as a ``TextProcessRun``, keyed by (extraction, process, method,
provider, model, version) — so the regex heuristic and any number of AI
models can coexist and be compared for the same document.  The raw amounts
found in the text are persisted as ``TextSpan`` rows (label="amount") by the
``amount`` text process; the decision-level verdict lives in
``TextProcessResolution``.

Resolution policy ("exact match wins")
---------------------------------------
For each ``DecisionAmountField`` amount ``D``, the regex method applies:

1. ``D`` appears verbatim in the text  →  ``D`` is CONFIRMED (winner).
   A non-round number appearing in the document is effectively impossible by
   coincidence, so an exact match is trusted even if other amounts are present.
2. else a ×100/÷100 clone of ``D`` is found  →  ``D`` is SHIFTED → discrepancy.
3. else  →  ``D`` is MISSING → discrepancy.

If *every* ``D`` is confirmed, the decision is consistent (no discrepancy) and
the verified amount is the calculated total.  If any field is shifted or
missing, a discrepancy is flagged and the text's primary amount is reported.
"""

from collections import Counter
from decimal import Decimal
from typing import Any

from loguru import logger

from core.models.decisions import Decision
from core.models.document_analysis import (
    DocumentExtraction,
    ProcessingStatus,
    TextProcessResolution,
    TextProcessRun,
    TextProcessStatus,
    TextSpan,
)
from core.services.amount_text_detection import (
    DetectedAmount,
    verify_amounts_in_text,
)
from core.services.financial_calculation_service import financial_service
from core.services.grouped_amount_detection import (
    GroupedAmount,
    verify_amounts_against_grouped,
)
from core.services.non_monetary_value_guard import (
    DISCREPANCY_REASON_AFM,
    DISCREPANCY_REASON_KAE,
    build_afm_note,
    build_kae_note,
    build_self_counterpart_note,
    collect_counterpart_afms,
    collect_kae_codes,
    collect_self_counterparts,
    extract_afm_amount_spans,
    match_afm_amount,
    match_kae_amount,
)
from core.services.text_process_service import TextProcessService
from core.services.text_processes.base import TextSpanData

PROCESS_SLUG = "amount"


# ── Prompt templates ────────────────────────────────────────────────────────
AMOUNT_VERIFICATION_SYSTEM_PROMPT = """\
You are a financial auditor reviewing Greek government decisions (Διαύγεια).
Your ONLY task is to find the primary monetary amount in the document text.

Rules:
1. Look for amounts near keywords like "ποσό", "amount", "δαπάνη", "expense",
   "προϋπολογισμός", "budget", "αξία", "value", "συνολική", "total", "ΦΠΑ", "VAT".
2. If you find an amount WITH VAT (με ΦΠΑ), that's the primary amount.
3. Return ONLY the number as a plain decimal (e.g. "30000.00").  Do NOT include
   currency symbols, thousand separators, or any other text.
4. If the amount appears with a comma as decimal separator (e.g. "30.000,00"),
   interpret it in European format: the comma is the decimal point.
5. If you cannot determine the amount with confidence, return "UNKNOWN".
6. Do NOT guess — only return amounts that are explicitly stated in the text."""

AMOUNT_VERIFICATION_PROMPT_TEMPLATE = """\
Extract the primary monetary amount from this Greek government decision.
Return ONLY the number (e.g. "30000.00") or "UNKNOWN".

Document text:
{{ text }}"""


# ── Threshold ───────────────────────────────────────────────────────────────
# Decisions whose calculated total exceeds this amount (in EUR) are verified.
#
# Must stay aligned with ``amount_correction_service.DEFAULT_CORRECTION_THRESHOLD``
# (and the detectors' ``default_min_amount``): the post-import fan-out uses this
# service's candidate query to decide which decisions reach
# ``verify_correct_decision_batch`` — the only caller of the correction
# detectors.  A higher value here silently skips decisions the detector is
# supposed to repair (real case: €986,500 recorded as €9,865.00 was never
# fanned out while this was €1M).
DEFAULT_HIGH_VALUE_THRESHOLD = Decimal("100000.00")  # €100,000


class AmountVerificationService:
    """
    Amount verification for high-value decisions (regex-first, AI optional).

    Usage:
        svc = AmountVerificationService()
        result = svc.verify_decision(decision)                  # regex
        result = svc.verify_decision(decision, method="ai")    # LLM
        # or batch:
        results = svc.verify_high_value_decisions()
    """

    def __init__(self, threshold: Decimal | None = None):
        self.threshold = threshold or DEFAULT_HIGH_VALUE_THRESHOLD

    # ------------------------------------------------------------------
    # Candidate resolution (shared by batch + fan-out task)
    # ------------------------------------------------------------------

    def get_high_value_candidates(
        self,
        imported_since=None,
        imported_until=None,
        limit: int | None = None,
    ) -> list:
        """
        Resolve the high-value candidate pool WITHOUT running verification.

        Single source of truth for candidate selection: the batch method
        (``verify_high_value_decisions``) and the post-import fan-out parent
        (``tasks_post_import.verify_high_value_amounts``) both use this, so
        the query shape can never drift between them.

        The heavy aggregate (join + GROUP BY + HAVING) runs exactly once and
        is materialised under ``limit`` — never over the whole table.  The
        ``created_at`` range filter is index-backed (migration 0098).
        """
        from core.services.decision_facets import amount_sum_excluding_kae

        candidates = (
            Decision.objects.annotate(calc_total=amount_sum_excluding_kae())
            .filter(calc_total__gte=self.threshold)
            .exclude(
                text_process_resolutions__process=PROCESS_SLUG,
                text_process_resolutions__winning_run__status=(
                    TextProcessStatus.COMPLETED
                ),
            )
            .order_by("-calc_total")
        )

        if imported_since is not None:
            candidates = candidates.filter(created_at__gte=imported_since)
        if imported_until is not None:
            candidates = candidates.filter(created_at__lt=imported_until)

        # Apply the limit BEFORE materialising.  ``candidates.count()`` on
        # the un-sliced queryset executes the whole join + GROUP BY + HAVING
        # as ``SELECT COUNT(*) FROM (…)`` — that is what turned a post-import
        # run into a 16h query (holding a snapshot + AccessShareLock that
        # wedged migration 0096 and every reader of
        # ``core_decisionamountfield``).  See
        # ``docs/lessons_learnt/runaway_query_lock_pileup.md``.
        if limit:
            candidates = candidates[:limit]
        return list(candidates)

    # ------------------------------------------------------------------
    # Batch entry point (called by post-import task)
    # ------------------------------------------------------------------

    def verify_high_value_decisions(
        self,
        method: str = "regex",
        provider: str = "OPENROUTER",
        model: str = "qwen/qwen3.7-flash",
        limit: int | None = None,
        imported_since=None,
        imported_until=None,
    ) -> dict[str, Any]:
        """
        Find all decisions whose calculated total exceeds the threshold
        and run amount verification on each.

        Args:
            method: "regex" (default, free) or "ai" (LLM-based).
            provider: AI provider (only used when method="ai").
            model: Model name (only used when method="ai").
            limit: Optional cap on how many decisions to verify (for cost control).
            imported_since: Optional date/datetime — only decisions *imported*
                (``Decision.created_at``) on/after this point. This is what
                scopes the post-import run to "today's new decisions" instead
                of the entire historical backlog.
            imported_until: Optional date/datetime upper bound for created_at.

        Returns:
            Summary dict with counts.
        """
        from django.db.models import Sum

        # Decisions with a calculated total > threshold, excluding already-verified.
        # A decision is "verified" once its resolution points at a COMPLETED run.
        # NOTE: sums ALL amount fields (linked + unlinked) to stay consistent
        # with verify_decision(), which uses include_unlinked=True.
        decisions = self.get_high_value_candidates(
            imported_since=imported_since,
            imported_until=imported_until,
            limit=limit,
        )
        total_candidates = len(decisions)
        logger.info(
            f"Amount verification: {total_candidates} decisions above "
            f"€{self.threshold:,.2f} threshold"
        )

        verified = 0
        skipped = 0
        failed = 0
        discrepancies = 0
        afm_as_amount_discrepancies = 0
        kae_as_amount_discrepancies = 0

        for decision in decisions:
            try:
                result = self.verify_decision(
                    decision, method=method, provider=provider, model=model
                )
                if result["status"] == "completed":
                    verified += 1
                    if result.get("has_discrepancy"):
                        discrepancies += 1
                        if result.get("discrepancy_reason") == DISCREPANCY_REASON_AFM:
                            afm_as_amount_discrepancies += 1
                        elif result.get("discrepancy_reason") == DISCREPANCY_REASON_KAE:
                            kae_as_amount_discrepancies += 1
                elif result["status"] == "skipped":
                    skipped += 1
                else:
                    failed += 1
            except Exception as exc:
                logger.error(
                    f"Amount verification failed for decision {decision.id}: {exc}",
                    exc_info=True,
                )
                failed += 1

        summary = {
            "total_candidates": total_candidates,
            "verified": verified,
            "skipped": skipped,
            "failed": failed,
            "discrepancies": discrepancies,
            "afm_as_amount_discrepancies": afm_as_amount_discrepancies,
            "kae_as_amount_discrepancies": kae_as_amount_discrepancies,
        }
        logger.info(f"Amount verification batch complete: {summary}")
        return summary

    # ------------------------------------------------------------------
    # Single-decision verification
    # ------------------------------------------------------------------

    def verify_decision(
        self,
        decision: Decision,
        method: str = "regex",
        provider: str = "OPENROUTER",
        model: str = "qwen/qwen3.7-flash",
        version: str = "1.0",
    ) -> dict[str, Any]:
        """
        Verify the amount of a single decision against its document text.

        Delegates span detection to the ``amount`` text process (which
        persists a ``TextProcessRun`` + ``TextSpan`` rows), then computes the
        resolution (exact-match-wins / clone detection) and upserts the
        decision-level ``TextProcessResolution``.

        Args:
            decision: The Decision instance.
            method: "regex" (default, heuristics) or "ai" (LLM).
            provider: AI provider (only used when method="ai").
            model: Model name (only used when method="ai").
            version: Version tag for the run, so results can evolve.

        Returns:
            Dict with status, amounts, and discrepancy info.
        """
        # --- Step 1: Get the extracted text ---
        extraction = self._ensure_text_extraction(decision)
        if not extraction or not extraction.raw_text:
            logger.warning(
                f"Decision {decision.id}: no text available for verification"
            )
            return {
                "status": "skipped",
                "reason": "no_text",
            }

        # --- Step 2: Compute the accurate amount ---
        calculated_amount = financial_service.get_decision_total_amount(
            decision, include_unlinked=True
        )
        raw_amount = decision.amount

        # --- Step 2b: Non-monetary-value-as-amount guard -------------------
        # Collect non-monetary values (sponsor VAT numbers / budget KAE
        # codes) and check whether the recorded amount(s) are actually one of
        # them.  Such a value must NEVER be reported as confirmed — even when
        # the text contains it verbatim (the amount field holds a code, e.g.
        # Ψ0Α74690Β9-52Ρ).
        counterpart_afms = collect_counterpart_afms(decision)
        counterpart_kaes = collect_kae_codes(decision)
        self_counterparts = collect_self_counterparts(decision)

        # --- Step 3: Detect the amount in the text (regex or AI) ---
        # The AI path calls the LLM here and returns a single amount; the
        # regex path delegates span detection to the amount text process.
        if method == "ai":
            run_provider = provider
            run_model = model
            ai_result = self._call_ai_for_amount(
                text=extraction.raw_text,
                provider=provider,
                model=model,
            )
        else:
            ai_result = self._detect_amounts_with_regex(
                decision=decision,
                text=extraction.raw_text,
                calculated_amount=calculated_amount,
            )
            run_provider = "REGEX"
            run_model = "greek-amount-v1"

        spans = self._candidates_to_spans(ai_result.get("candidates", []))

        # --- Step 4: Get-or-create the generic run, persist spans ---
        run, created = TextProcessRun.objects.get_or_create(
            extraction=extraction,
            process=PROCESS_SLUG,
            method=method,
            provider=run_provider,
            model=run_model,
            version=version,
            defaults={"status": TextProcessStatus.PENDING},
        )
        if not created and run.status == TextProcessStatus.COMPLETED:
            logger.debug(f"Decision {decision.id}: already verified, skipping")
            return {
                "status": "skipped",
                "reason": "already_completed",
                "run_id": run.id,
            }

        # Persist run-level audit data + spans via the process service
        run.meta = {
            "raw_amount": str(raw_amount) if raw_amount is not None else None,
            "calculated_amount": (
                str(calculated_amount) if calculated_amount is not None else None
            ),
            "raw_response": ai_result.get("raw_response", ""),
            "ai_verified_amount": (
                str(ai_result.get("amount"))
                if ai_result.get("amount") is not None
                else None
            ),
        }
        run.input_tokens = ai_result.get("input_tokens")
        run.output_tokens = ai_result.get("output_tokens")
        run.cost_usd = ai_result.get("cost_usd")

        TextProcessService()._save_spans(run, spans)

        # --- Step 5: Status + discrepancy ---
        verified_amount = ai_result.get("amount")
        discrepancy_reason = None  # e.g. "afm_as_amount"
        if verified_amount is not None:
            if method == "ai":
                has_discrepancy = self._has_significant_discrepancy(
                    text_amount=verified_amount,
                    calculated_amount=calculated_amount,
                    raw_amount=raw_amount,
                )
            else:
                has_discrepancy = ai_result.get("has_discrepancy", False)

            discrepancy_note = self._build_discrepancy_note(
                text_amount=verified_amount,
                calculated_amount=calculated_amount,
                raw_amount=raw_amount,
            )

            # --- Non-monetary-value-as-amount guard (never report confirmed) --
            # Even when the text "confirms" the value verbatim, if the
            # verified amount equals a counterpart AFM or a budget KAE the
            # amount is bogus: the field holds a non-monetary value.  Gate on
            # the presence of counterpart values (not on the DB amount being
            # a hit) so the guard also fires when the DB amount is wrong in
            # some other way.
            #
            # Self-as-counterpart is decision-level, NOT an amount verdict:
            # there the amount is believed and only the counterpart is
            # unknown — it is recorded as an audit note and left to the
            # detail API / a future counterpart-recovery pass.
            self_counterpart_afm = None
            self_counterpart_note = None
            if self_counterparts:
                self_counterpart_afm = sorted(self_counterparts)[0]
                self_counterpart_note = build_self_counterpart_note(
                    self_counterpart_afm
                )
            counterpart_afm = None
            counterpart_kae = None
            if counterpart_afms or counterpart_kaes:
                counterpart_afm = match_afm_amount(verified_amount, counterpart_afms)
                counterpart_kae = (
                    None
                    if counterpart_afm is not None
                    else match_kae_amount(verified_amount, counterpart_kaes)
                )
                if counterpart_afm is not None or counterpart_kae is not None:
                    has_discrepancy = True
                    if counterpart_afm is not None:
                        discrepancy_reason = DISCREPANCY_REASON_AFM
                        code_note = build_afm_note(counterpart_afm, verified_amount)
                        detail = f"equals counterpart AFM {counterpart_afm}"
                    else:
                        discrepancy_reason = DISCREPANCY_REASON_KAE
                        code_note = build_kae_note(counterpart_kae, verified_amount)
                        detail = f"equals budget KAE {counterpart_kae}"
            if discrepancy_reason:
                discrepancy_note = (
                    f"{code_note} | {discrepancy_note}"
                    if discrepancy_note
                    else code_note
                )
                logger.warning(
                    f"Decision {decision.id} ({decision.ada}): "
                    f"non-monetary value recorded as amount detected — "
                    f"verified={verified_amount} {detail}"
                )
            # Append unconditionally: a decision can carry BOTH a
            # self-counterpart signal and an AFM/KAE amount anomaly — the note
            # must not be dropped just because a real discrepancy was found
            # (the grouped path records it in raw_response the same way).
            if self_counterpart_note:
                discrepancy_note = (
                    f"{discrepancy_note} | {self_counterpart_note}"
                    if discrepancy_note
                    else self_counterpart_note
                )

            run.status = TextProcessStatus.COMPLETED
            run.error_message = None
            run.meta["has_discrepancy"] = has_discrepancy
            if discrepancy_reason:
                run.meta["discrepancy_reason"] = discrepancy_reason
            if self_counterpart_afm is not None:
                run.meta["self_counterpart_afm"] = self_counterpart_afm
            if counterpart_afm is not None:
                run.meta["counterpart_afm"] = counterpart_afm
            if counterpart_kae is not None:
                run.meta["counterpart_kae"] = counterpart_kae
            run.meta["discrepancy_note"] = discrepancy_note

            logger.info(
                f"Decision {decision.id} ({decision.ada}): "
                f"verified={verified_amount}, "
                f"calc={calculated_amount}, "
                f"raw={raw_amount}, "
                f"discrepancy={has_discrepancy}"
            )
        else:
            run.status = TextProcessStatus.FAILED
            run.error_message = ai_result.get("error") or (
                "Could not determine amount from text"
            )
            has_discrepancy = False
            discrepancy_note = None
            logger.warning(
                f"Decision {decision.id}: could not determine amount from text"
            )

        run.save()

        # --- Step 6: Upsert the decision-level resolution (completed only) ---
        resolution_id = None
        if run.status == TextProcessStatus.COMPLETED:
            chosen_span = TextSpan.objects.filter(
                run=run, value__amount=str(verified_amount)
            ).first()
            resolution, _ = TextProcessResolution.objects.update_or_create(
                decision=decision,
                process=PROCESS_SLUG,
                defaults={
                    "winning_run": run,
                    "chosen_span": chosen_span,
                    "value": {"amount": str(verified_amount)},
                    "has_discrepancy": has_discrepancy,
                    "note": discrepancy_note,
                },
            )
            resolution_id = resolution.id

        return {
            "status": (
                "completed" if run.status == TextProcessStatus.COMPLETED else "failed"
            ),
            "run_id": run.id,
            "resolution_id": resolution_id,
            "ai_amount": str(verified_amount) if verified_amount else None,
            "calculated_amount": str(calculated_amount),
            "raw_amount": str(raw_amount) if raw_amount else None,
            "has_discrepancy": has_discrepancy,
            "discrepancy_reason": discrepancy_reason,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _ensure_text_extraction(self, decision: Decision) -> DocumentExtraction | None:
        """Get or trigger text extraction for a decision."""
        extraction = getattr(decision, "text_extraction", None)

        if extraction and extraction.extraction_status == ProcessingStatus.COMPLETED:
            if extraction.raw_text:
                return extraction

        # Trigger extraction synchronously for verification
        try:
            from core.tasks.tasks_decision_ai import extract_decision_text

            result = extract_decision_text(decision.id)
            if result.get("status") in ("extracted", "already_extracted"):
                decision.refresh_from_db()
                return getattr(decision, "text_extraction", None)
        except Exception as exc:
            logger.warning(f"Decision {decision.id}: text extraction failed: {exc}")

        return extraction

    @staticmethod
    def _candidates_to_spans(candidates: list[DetectedAmount]) -> list[TextSpanData]:
        """
        Convert ``DetectedAmount`` results into ``TextSpanData`` rows.

        Dedupes by amount *value* (not by position): repeated occurrences of
        the same amount collapse into one span pointing at the first
        occurrence, with ``occurrence_count`` set — matching the original
        ``TextAmountCandidate`` semantics (one row per unique amount).
        """
        counter = Counter(c.amount for c in candidates)
        first: dict[Decimal, DetectedAmount] = {}
        for c in candidates:
            first.setdefault(c.amount, c)

        return [
            TextSpanData(
                label="amount",
                start=first[amount].position,
                end=first[amount].position + len(first[amount].raw),
                text_snippet=first[amount].raw,
                value={
                    "amount": str(amount),
                    "near_keyword": first[amount].near_keyword,
                },
                occurrence_count=counter[amount],
            )
            for amount in counter
        ]

    def _detect_amounts_with_regex(
        self,
        decision: Decision,
        text: str,
        calculated_amount: Decimal | None,
    ) -> dict[str, Any]:
        """
        Regex/heuristic amount detection — no AI involved.

        Implements the "exact match wins" policy:

        - Every DB amount found verbatim in the text → decision is consistent;
          the verified amount is the calculated total, no discrepancy.
        - Some DB amount found only as a ×100/÷100 clone → decimal-shift
          discrepancy; the verified amount is the text's primary amount.
        - Otherwise → the verified amount is the text's primary amount (or
          None if nothing was found) and a discrepancy is flagged.

        Returns a dict shaped like the AI result so the caller can treat both
        methods uniformly, plus the raw detected amounts as ``candidates``.
        """
        db_amounts = [
            f.amount
            for f in decision.amount_fields.all()
            if f.amount is not None and f.amount > 0
        ]

        if not db_amounts:
            return {
                "raw_response": "",
                "amount": None,
                "candidates": [],
                "input_tokens": None,
                "output_tokens": None,
                "cost_usd": None,
                "success": False,
                "error": "no_db_amounts",
            }

        result = verify_amounts_in_text(text, db_amounts)

        # Build an audit trail for the raw response field
        audit_lines = [
            f"DB amount: {m.db_amount} → "
            + (
                "FOUND"
                if m.found_exact
                else (
                    f"CLONE {m.clone_matched} (×{m.clone_factor})"
                    if m.clone_matched is not None
                    else "NOT FOUND"
                )
            )
            for m in result.matches
        ]
        raw_response = (
            f"Detected {len(result.detected_amounts)} amounts in text: "
            f"{[str(d.amount) for d in result.detected_amounts]}\n"
            + "\n".join(audit_lines)
        )

        if result.all_found:
            # Every DB amount confirmed verbatim → trust the DB total.
            verified_amount = calculated_amount
            has_discrepancy = False
            success = True
        elif result.any_clone:
            # Text confirms a shifted value → decimal-shift discrepancy.
            verified_amount = result.primary_amount
            has_discrepancy = True
            success = True
        else:
            # Genuine mismatch (or nothing found) → flag it, report what we can.
            verified_amount = result.primary_amount
            has_discrepancy = True
            success = verified_amount is not None

        # --- Cross-check with cents-based detector ---
        # The cents-based detector is more conservative (only matches amounts
        # with 2 decimal places — the defining signal of money in Greek docs).
        # If it finds a discrepancy that the broad detector missed, upgrade
        # the confidence.
        grouped_result = verify_amounts_against_grouped(text, db_amounts)
        grouped_primary = grouped_result.primary_grouped_amount
        grouped_has_discrepancy = (
            not grouped_result.all_found if grouped_result.matches else False
        )

        # If cents detector found amounts, prefer its primary as it's more
        # reliable (no false positives from bare integers like protocol numbers)
        if grouped_primary is not None and (grouped_has_discrepancy or has_discrepancy):
            verified_amount = grouped_primary
            has_discrepancy = True
            raw_response += (
                f"\n[CENTS] Detected {len(grouped_result.grouped_amounts)} "
                f"cents-bearing amounts: "
                f"{[str(g.amount) for g in grouped_result.grouped_amounts]}\n"
            )
            raw_response += "\n".join(
                f"  Grouped vs DB {m.db_amount}: "
                + (
                    "FOUND"
                    if m.found_exact
                    else (
                        f"CLONE {m.matched_text_amount} (×{m.clone_factor})"
                        if m.clone_factor
                        else "NOT FOUND"
                    )
                )
                for m in grouped_result.matches
            )

        # Merge grouped candidates into the candidates list for span rendering
        all_candidates = list(result.detected_amounts)
        seen_amounts = {d.amount for d in all_candidates}
        for g in grouped_result.grouped_amounts:
            if g.amount not in seen_amounts:
                all_candidates.append(
                    DetectedAmount(
                        amount=g.amount,
                        raw=g.raw,
                        position=g.position,
                        near_keyword=g.near_keyword,
                    )
                )
                seen_amounts.add(g.amount)

        return {
            "raw_response": raw_response,
            "amount": verified_amount,
            "candidates": all_candidates,
            "input_tokens": None,
            "output_tokens": None,
            "cost_usd": None,
            "success": success,
            "has_discrepancy": has_discrepancy,
        }

    # ------------------------------------------------------------------
    # Cents-based verification (high-precision discrepancy detection)
    # ------------------------------------------------------------------

    def verify_with_grouped(
        self,
        decision: Decision,
        version: str = "1.0",
    ) -> dict[str, Any]:
        """
        Verify using *only* the cents-based detector.

        Because this detector only matches amounts with 2 decimal places
        (cents — the defining signal of monetary values in Greek documents),
        false positives are near-zero.  A cents-bearing amount in the text
        that does NOT match the DB is almost certainly a data-entry error.

        Returns the same dict shape as ``verify_decision()``.
        """
        extraction = self._ensure_text_extraction(decision)
        if not extraction or not extraction.raw_text:
            return {"status": "skipped", "reason": "no_text"}

        calculated_amount = financial_service.get_decision_total_amount(
            decision, include_unlinked=True
        )
        raw_amount = decision.amount
        text = extraction.raw_text

        db_amounts = [
            f.amount
            for f in decision.amount_fields.all()
            if f.amount is not None and f.amount > 0
        ]

        if not db_amounts:
            return {
                "status": "skipped",
                "reason": "no_db_amounts",
            }

        grouped_result = verify_amounts_against_grouped(text, db_amounts)
        grouped_primary = grouped_result.primary_grouped_amount

        audit_lines = [
            f"DB amount: {m.db_amount} → "
            + (
                "FOUND"
                if m.found_exact
                else (
                    f"CLONE {m.matched_text_amount} (×{m.clone_factor})"
                    if m.clone_factor
                    else "NOT FOUND"
                )
            )
            for m in grouped_result.matches
        ]
        raw_response = (
            f"[CENTS-ONLY] Detected {len(grouped_result.grouped_amounts)} "
            f"cents-bearing amounts in text: "
            f"{[str(g.amount) for g in grouped_result.grouped_amounts]}\n"
            + "\n".join(audit_lines)
        )

        if grouped_result.all_found:
            verified_amount = calculated_amount
            has_discrepancy = False
            success = True
        elif grouped_result.any_clone:
            verified_amount = grouped_primary
            has_discrepancy = True
            success = True
        else:
            verified_amount = grouped_primary
            has_discrepancy = True
            success = verified_amount is not None

        # ── Non-monetary-value-as-amount guard ─────────────────────────────
        # Even when the cents detector confirms the value, an amount equal
        # to a counterpart AFM or a budget KAE is bogus and must be flagged.
        # Self-as-counterpart is decision-level (amount believed, counterpart
        # unknown) — recorded as a note, never as an amount discrepancy.
        counterpart_afms = collect_counterpart_afms(decision)
        counterpart_kaes = collect_kae_codes(decision)
        self_counterparts = collect_self_counterparts(decision)
        discrepancy_reason = None
        counterpart_afm = None
        counterpart_kae = None
        self_counterpart_afm = None
        if self_counterparts:
            self_counterpart_afm = sorted(self_counterparts)[0]
            raw_response += "\n" + build_self_counterpart_note(self_counterpart_afm)
        if verified_amount is not None and (counterpart_afms or counterpart_kaes):
            counterpart_afm = match_afm_amount(verified_amount, counterpart_afms)
            counterpart_kae = (
                None
                if counterpart_afm is not None
                else match_kae_amount(verified_amount, counterpart_kaes)
            )
            if counterpart_afm is not None or counterpart_kae is not None:
                has_discrepancy = True
                if counterpart_afm is not None:
                    discrepancy_reason = DISCREPANCY_REASON_AFM
                    raw_response += "\n" + build_afm_note(
                        counterpart_afm, verified_amount
                    )
                    # Also flag AFM spans found in the text itself
                    for hit in extract_afm_amount_spans(text, counterpart_afms):
                        raw_response += (
                            f"\n[AFM] text span {hit['raw']} @ "
                            f"{hit['position']} = AFM {hit['afm']}"
                        )
                else:
                    discrepancy_reason = DISCREPANCY_REASON_KAE
                    raw_response += "\n" + build_kae_note(
                        counterpart_kae, verified_amount
                    )

        # Convert GroupedAmount → DetectedAmount for span persistence
        candidates = [
            DetectedAmount(
                amount=g.amount,
                raw=g.raw,
                position=g.position,
                near_keyword=g.near_keyword,
            )
            for g in grouped_result.grouped_amounts
        ]

        # Persist as a text process run + resolution
        spans = self._candidates_to_spans(candidates)
        run, _ = TextProcessRun.objects.get_or_create(
            extraction=extraction,
            process=PROCESS_SLUG,
            method="regex",
            provider="REGEX",
            model="cents-amount-v1",
            version=version,
            defaults={"status": TextProcessStatus.PENDING},
        )

        run.meta = {
            "raw_amount": str(raw_amount) if raw_amount is not None else None,
            "calculated_amount": (
                str(calculated_amount) if calculated_amount is not None else None
            ),
            "raw_response": raw_response,
            "has_discrepancy": has_discrepancy,
            "detector": "cents-based",
        }
        if discrepancy_reason:
            run.meta["discrepancy_reason"] = discrepancy_reason
        if self_counterpart_afm is not None:
            run.meta["self_counterpart_afm"] = self_counterpart_afm
        if counterpart_afm is not None:
            run.meta["counterpart_afm"] = counterpart_afm
        if counterpart_kae is not None:
            run.meta["counterpart_kae"] = counterpart_kae
        TextProcessService()._save_spans(run, spans)

        discrepancy_note = (
            self._build_discrepancy_note(
                text_amount=verified_amount or Decimal("0"),
                calculated_amount=calculated_amount,
                raw_amount=raw_amount,
            )
            if has_discrepancy
            else None
        )

        if success:
            run.status = TextProcessStatus.COMPLETED
        else:
            run.status = TextProcessStatus.FAILED
            run.error_message = "No grouped-thousands amounts found in text"
        run.save()

        # Upsert resolution (only on success)
        resolution_id = None
        if run.status == TextProcessStatus.COMPLETED and verified_amount is not None:
            chosen_span = TextSpan.objects.filter(
                run=run, value__amount=str(verified_amount)
            ).first()
            resolution, _ = TextProcessResolution.objects.update_or_create(
                decision=decision,
                process=PROCESS_SLUG,
                defaults={
                    "winning_run": run,
                    "chosen_span": chosen_span,
                    "value": {"amount": str(verified_amount)},
                    "has_discrepancy": has_discrepancy,
                    "note": discrepancy_note,
                },
            )
            resolution_id = resolution.id

        return {
            "status": "completed" if success else "failed",
            "run_id": run.id,
            "resolution_id": resolution_id,
            "ai_amount": str(verified_amount) if verified_amount else None,
            "calculated_amount": str(calculated_amount),
            "raw_amount": str(raw_amount) if raw_amount else None,
            "has_discrepancy": has_discrepancy,
            "discrepancy_reason": discrepancy_reason,
        }

    def _call_ai_for_amount(
        self,
        text: str,
        provider: str = "OPENROUTER",
        model: str = "qwen/qwen3.7-flash",
    ) -> dict[str, Any]:
        """
        Call the AI to extract the amount from document text.

        Truncates very long texts to control cost — the financial amount is
        usually near the beginning of Greek government decisions.
        """
        from core.ai_services.factory import get_provider
        from core.services.ai_guard import AICallGuardError, guard_ai_call

        # Truncate to control token usage (amount is usually in first ~15k chars)
        max_chars = 15000
        if len(text) > max_chars:
            text = text[:max_chars]
            logger.debug(f"Truncated text to {max_chars} chars for amount verification")

        # Render prompt
        prompt_text = AMOUNT_VERIFICATION_PROMPT_TEMPLATE.replace("{{ text }}", text)

        try:
            access = guard_ai_call(
                None,
                provider=provider,
                model=model,
                max_tokens=50,
                system=True,
                trigger="amount_verification",
            )
        except AICallGuardError as exc:
            return {
                "raw_response": "",
                "amount": None,
                "candidates": [],
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": Decimal("0"),
                "success": False,
                "error": str(exc),
            }

        llm = get_provider(provider, model, api_key=access.api_key)
        result = llm.invoke(
            text=prompt_text,
            prompt=AMOUNT_VERIFICATION_SYSTEM_PROMPT,
            temperature=0.0,  # deterministic — we want factual extraction
            max_tokens=access.max_tokens,
        )

        raw_response = (result.get("text") or "").strip()
        parsed = self._parse_amount(raw_response)
        candidates = (
            [
                DetectedAmount(
                    amount=parsed,
                    raw=raw_response.strip()[:50],
                    position=0,
                    near_keyword=True,
                )
            ]
            if parsed is not None
            else []
        )

        return {
            "raw_response": raw_response,
            "amount": parsed,
            "candidates": candidates,
            "input_tokens": result.get("input_tokens"),
            "output_tokens": result.get("output_tokens"),
            "cost_usd": result.get("actual_cost_usd"),
            "success": result.get("success", False),
        }

    def _parse_amount(self, raw: str) -> Decimal | None:
        """
        Parse the AI response into a Decimal amount.

        Handles:
        - Plain numbers: "30000.00"
        - European format: "30.000,00" → 30000.00
        - UNKNOWN → None
        """
        if not raw or raw.upper() == "UNKNOWN":
            return None

        # Strip any currency symbols, whitespace, quotes
        cleaned = (
            raw.strip()
            .strip('"')
            .strip("'")
            .replace("€", "")
            .replace("EUR", "")
            .replace("$", "")
        )
        cleaned = cleaned.strip()

        try:
            # Detect European format: periods as thousand separators, comma as decimal
            if "," in cleaned and "." in cleaned:
                # e.g. "30.000,00" or "30,000.00"
                if cleaned.rfind(",") > cleaned.rfind("."):
                    # Comma is decimal: "30.000,00"
                    cleaned = cleaned.replace(".", "").replace(",", ".")
                else:
                    # Period is decimal: "30,000.00"
                    cleaned = cleaned.replace(",", "")
            elif "," in cleaned and "." not in cleaned:
                # Only commas: could be "30000,00" (decimal) or "30,000" (thousands)
                # Heuristic: if comma followed by exactly 2 digits at end, it's decimal
                if (
                    len(cleaned.split(",")[-1]) == 2
                    and cleaned.rfind(",") > len(cleaned) - 4
                ):
                    cleaned = cleaned.replace(",", ".")
                else:
                    cleaned = cleaned.replace(",", "")
            # else: plain number like "30000.00" or "30000"

            return Decimal(cleaned)
        except Exception:
            logger.warning(f"Could not parse AI amount response: {raw!r}")
            return None

    def _has_significant_discrepancy(
        self,
        text_amount: Decimal,
        calculated_amount: Decimal | None,
        raw_amount: Decimal | None,
        tolerance: Decimal = Decimal("0.05"),  # 5% tolerance
    ) -> bool:
        """
        Determine if the text-detected amount differs significantly from the DB.

        A discrepancy is flagged only when the text amount differs by more than
        *tolerance* (5%) from BOTH the calculated and raw amounts.  If the text
        agrees with either DB value, the decision's own data is consistent with
        the document and no discrepancy is flagged.
        """
        agrees_with_calc = False
        agrees_with_raw = False

        if calculated_amount and calculated_amount > 0:
            ratio = abs(text_amount - calculated_amount) / calculated_amount
            agrees_with_calc = ratio <= tolerance

        if raw_amount and raw_amount > 0:
            ratio = abs(text_amount - raw_amount) / raw_amount
            agrees_with_raw = ratio <= tolerance

        # No usable DB reference → cannot judge, don't flag
        if not (calculated_amount and calculated_amount > 0) and not (
            raw_amount and raw_amount > 0
        ):
            return False

        return not (agrees_with_calc or agrees_with_raw)

    def _build_discrepancy_note(
        self,
        text_amount: Decimal,
        calculated_amount: Decimal | None,
        raw_amount: Decimal | None,
    ) -> str | None:
        """Build a human-readable discrepancy note."""
        parts = [f"Text found: €{text_amount:,.2f}"]
        if calculated_amount is not None:
            parts.append(f"Calculated (DecisionAmountField): €{calculated_amount:,.2f}")
        if raw_amount is not None:
            parts.append(f"Raw (Diavgeia): €{raw_amount:,.2f}")

        # Check for common decimal-shift patterns
        if calculated_amount and calculated_amount > 0:
            ratio = text_amount / calculated_amount
            if 0.009 <= ratio <= 0.011:
                parts.append(
                    "[WARN] Text amount is ~100× smaller — possible decimal shift"
                )
            elif 90 <= ratio <= 110 and ratio != 1:
                parts.append(
                    "[WARN] Text amount is ~100× larger — possible decimal shift"
                )
            elif 0.09 <= ratio <= 0.11:
                parts.append(
                    "[WARN] Text amount is ~10× smaller — possible decimal shift"
                )
            elif 9 <= ratio <= 11 and ratio != 1:
                parts.append(
                    "[WARN] Text amount is ~10× larger — possible decimal shift"
                )

        return " | ".join(parts)
