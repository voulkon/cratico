"""
Recover the real counterpart of self-as-counterpart decisions.

Diavgeia sometimes records the issuing organization's own VAT number (ΑΦΜ) as
the counterpart.  This command reads the document text (OCR if needed), scores
the AFMs found there, and — with ``--apply`` — repoints the live relationship
row, preserving the replaced state in ``CounterpartRecoveryAttempt``.

Examples
--------
    # Inspect one decision (no writes)
    python manage.py recover_counterparts --ada 6ΧΩΜ469ΗΣΥ-ΒΗ4 --dry-run

    # Recover and apply for one decision
    python manage.py recover_counterparts --ada 6ΧΩΜ469ΗΣΥ-ΒΗ4 --apply

    # Bounded backfill for an import window
    python manage.py recover_counterparts \
        --imported-since 2026-11-01 --imported-until 2026-11-02 --limit 50 --apply
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from core.models.decisions import Decision
from core.services.counterpart_recovery_service import (
    DEFAULT_CANDIDATE_LIMIT,
    CounterpartRecoveryService,
)
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


def _aware(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


class Command(BaseCommand):
    help = "Recover self-as-counterpart decisions from document text."

    def add_arguments(self, parser):
        parser.add_argument("--ada", default=None, help="Single decision ADA.")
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
            "--limit",
            type=int,
            default=DEFAULT_CANDIDATE_LIMIT,
            help=f"Max decisions to process (default {DEFAULT_CANDIDATE_LIMIT}).",
        )
        parser.add_argument(
            "--min-amount",
            default=None,
            metavar="EUR",
            help=(
                "Minimum decision amount to consider for the window "
                "(default COUNTERPART_RECOVERY_MIN_AMOUNT or 100; 0 disables)."
            ),
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Apply high-confidence matches (requires the apply flag unless --force).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Score and report without writing anything.",
        )
        parser.add_argument(
            "--ocr",
            action="store_true",
            dest="ocr",
            default=True,
            help="Allow OCR (default).",
        )
        parser.add_argument(
            "--no-ocr",
            action="store_false",
            dest="ocr",
            help="Never run OCR.",
        )
        parser.add_argument(
            "--ai",
            action="store_true",
            dest="ai",
            default=None,
            help="Allow the AI resolver.",
        )
        parser.add_argument(
            "--no-ai",
            action="store_false",
            dest="ai",
            help="Disable the AI resolver.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Bypass the COUNTERPART_RECOVERY_ENABLED master flag.",
        )

    def handle(self, *args, **options):
        imported_since = _aware(options["imported_since"])
        imported_until = _aware(options["imported_until"])
        min_amount = None
        if options["min_amount"] is not None:
            try:
                min_amount = Decimal(str(options["min_amount"]).strip())
            except InvalidOperation as exc:
                raise CommandError(
                    f"Invalid --min-amount: {options['min_amount']!r}"
                ) from exc
            if min_amount < 0:
                raise CommandError("--min-amount must be >= 0")
        service = CounterpartRecoveryService()

        if options["ada"]:
            raw_ada = options["ada"].strip()
            ada_variants = {raw_ada, raw_ada.upper(), raw_ada.lower()}
            decision = (
                Decision.objects.select_related("organization")
                .filter(ada__in=ada_variants)
                .first()
            )
            if decision is None:
                raise CommandError(f"Decision {options['ada']} not found")
            decisions = [decision]
        else:
            decisions = service.get_candidates(
                imported_since=imported_since,
                imported_until=imported_until,
                limit=options["limit"],
                min_amount=min_amount,
            )

        if not decisions:
            self.stdout.write(self.style.WARNING("No self-counterpart candidates."))
            return

        self.stdout.write(f"Processing {len(decisions)} decision(s)...")

        totals = {
            "recovered": 0,
            "needs_review": 0,
            "no_candidate": 0,
            "already_recovered": 0,
            "would_apply": 0,
            "skipped": 0,
            "errors": 0,
        }

        affected_entity_ids: set[int] = set()

        for decision in decisions:
            try:
                before_ids = set(
                    decision.entity_relationships.values_list("entity_id", flat=True)
                )
                result = service.recover_decision(
                    decision,
                    apply=True if options["apply"] else None,
                    allow_ocr=options["ocr"],
                    allow_ai=options["ai"],
                    dry_run=options["dry_run"],
                    force=options["force"],
                )
            except Exception as exc:  # keep going; report at the end
                totals["errors"] += 1
                self.stderr.write(f"{decision.ada}: ERROR {exc}")
                continue

            after_ids = set(
                decision.entity_relationships.values_list("entity_id", flat=True)
            )
            affected_entity_ids |= before_ids | after_ids
            result_ids = result.get("entity_ids") or {}
            for key in ("original", "chosen"):
                entity_id = result_ids.get(key)
                if entity_id is not None:
                    affected_entity_ids.add(entity_id)

            status = result.get("status", "unknown")
            totals[status] = totals.get(status, 0) + 1
            self.stdout.write(
                f"{decision.ada}: {status}"
                + (
                    f" → {result.get('chosen_afm')} " f"({result.get('confidence')})"
                    if result.get("chosen_afm")
                    else ""
                )
                + (f" [{result.get('reason')}]" if result.get("reason") else "")
            )

        if affected_entity_ids and not options["dry_run"]:
            # Import lazily: a management command -> task import cycle is easy
            # to introduce later, and the command only needs this once.
            from core.tasks.tasks_post_import import (
                run_counterpart_recovery_maintenance,
            )

            run_counterpart_recovery_maintenance(affected_entity_ids)

        self.stdout.write(self.style.SUCCESS(f"Done: {totals}"))
