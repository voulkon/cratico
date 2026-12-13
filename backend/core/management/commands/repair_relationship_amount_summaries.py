"""Repair ``RelationshipAmountSummary`` rows after entity re-pointing.

Counterpart recovery repoints an existing relationship to the AFM read from
the document. The summary is now kept in sync by a database trigger for every
new re-point, but rows repaired before that trigger existed can still point at
the old (self) entity, and a relationship that was inserted without its
summary row (for example before a restore) has none at all.

This command is idempotent: it fixes stale ``entity_id`` values, inserts the
missing summary rows for relationships that have amounts, recomputes their
totals from ``core_decisionamountfield``, and refreshes ``AFMEntityStats`` for
every old and new entity it touched. A second run finds nothing to do.

Examples
--------
    # Inspect without writing
    python manage.py repair_relationship_amount_summaries --dry-run

    # Repair at most 500 stale rows and 500 missing rows
    python manage.py repair_relationship_amount_summaries --limit 500
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import F

from core.models import RelationshipAmountSummary
from core.models.entities import DecisionEntityRelationship
from core.services.amount_summary_sql import (
    AMOUNT_TABLE,
    EFFECTIVE_AMOUNT_SQL,
    RELATIONSHIP_SUMMARY_TABLE,
)

BATCH_SIZE = 500


class Command(BaseCommand):
    help = (
        "Repair RelationshipAmountSummary.entity_id drift and missing summary "
        "rows, then recompute the affected entity stats."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would change without writing anything.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Max rows to repair per table (0 = no limit).",
        )

    def handle(self, *args, **options):
        limit = options["limit"]
        if limit < 0:
            raise CommandError("--limit cannot be negative.")
        self.dry_run = options["dry_run"]
        self.limit = limit

        stale_fixed, stale_entities = self._fix_stale()
        missing_inserted, missing_entities = self._insert_missing()

        affected = stale_entities | missing_entities
        stats_recomputed = 0
        if not self.dry_run and affected:
            from core.services.afm_entity_stats_service import (
                AFMEntityStatsService,
            )

            AFMEntityStatsService().compute_entities(affected)
            stats_recomputed = len(affected)

        result = {
            "stale_fixed": stale_fixed,
            "missing_inserted": missing_inserted,
            "stats_recomputed": stats_recomputed,
            "dry_run": self.dry_run,
        }
        style = self.style.WARNING if self.dry_run else self.style.SUCCESS
        self.stdout.write(style(f"Done: {result}"))

    # ------------------------------------------------------------------
    # Stale entity ids
    # ------------------------------------------------------------------

    def _fix_stale(self) -> tuple[int, set[int]]:
        qs = (
            RelationshipAmountSummary.objects.exclude(
                entity_id=F("relationship__entity_id")
            )
            .select_related("relationship")
            .order_by("relationship_id")
        )
        if self.limit:
            qs = qs[: self.limit]

        fixed = 0
        affected: set[int] = set()
        batch: list[RelationshipAmountSummary] = []

        def flush():
            nonlocal fixed
            if not batch:
                return
            if not self.dry_run:
                with transaction.atomic():
                    for summary in batch:
                        RelationshipAmountSummary.objects.filter(
                            relationship_id=summary.relationship_id
                        ).update(entity_id=summary.relationship.entity_id)
            fixed += len(batch)
            batch.clear()

        for summary in qs.iterator(chunk_size=BATCH_SIZE):
            affected.add(summary.entity_id)
            affected.add(summary.relationship.entity_id)
            batch.append(summary)
            if len(batch) >= BATCH_SIZE:
                flush()
        flush()
        return fixed, affected

    # ------------------------------------------------------------------
    # Missing rows
    # ------------------------------------------------------------------

    def _insert_missing(self) -> tuple[int, set[int]]:
        qs = (
            DecisionEntityRelationship.objects.filter(
                linked_amounts__isnull=False
            )
            .exclude(
                pk__in=RelationshipAmountSummary.objects.values(
                    "relationship_id"
                )
            )
            .select_related("decision")
            .order_by("id")
            .distinct()
        )
        if self.limit:
            qs = qs[: self.limit]

        inserted = 0
        affected: set[int] = set()
        batch: list[DecisionEntityRelationship] = []

        def flush():
            nonlocal inserted
            if not batch:
                return
            relationship_ids = [rel.id for rel in batch]
            if not self.dry_run:
                rows = [
                    RelationshipAmountSummary(
                        relationship_id=rel.id,
                        total_amount=0,
                        organization_id=rel.decision.organization_id,
                        entity_id=rel.entity_id,
                        decision_id=rel.decision_id,
                        decision_type_id=rel.decision.decision_type_id,
                        issue_date_day=rel.decision.issue_date_day,
                        issue_date_month=rel.decision.issue_date_month,
                        issue_date_year=rel.decision.issue_date_year,
                    )
                    for rel in batch
                ]
                with transaction.atomic():
                    RelationshipAmountSummary.objects.bulk_create(
                        rows, ignore_conflicts=True
                    )
                    self._recompute_totals(relationship_ids)
            inserted += len(batch)
            affected.update(rel.entity_id for rel in batch)
            batch.clear()

        for rel in qs.iterator(chunk_size=BATCH_SIZE):
            batch.append(rel)
            if len(batch) >= BATCH_SIZE:
                flush()
        flush()
        return inserted, affected

    def _recompute_totals(self, relationship_ids: list[int]) -> None:
        """Mirror the ``0116`` delta aggregate for the inserted rows."""
        sql = f"""
            WITH sums AS (
                SELECT associated_relationship_id AS relationship_id,
                       {EFFECTIVE_AMOUNT_SQL} AS total
                FROM {AMOUNT_TABLE}
                WHERE associated_relationship_id = ANY(%s)
                GROUP BY associated_relationship_id
            )
            UPDATE {RELATIONSHIP_SUMMARY_TABLE} AS s
            SET total_amount = COALESCE(sums.total, 0)
            FROM sums
            WHERE s.relationship_id = sums.relationship_id
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [relationship_ids])
