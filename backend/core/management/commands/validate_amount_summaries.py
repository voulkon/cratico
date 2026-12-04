"""Reconcile the amount-summary tables against the live amount rows.

The command is read-only and detects drift. It never repairs: after a mismatch,
run ``backfill_amount_summaries --recompute-all`` (or the scoped equivalent).
It is the go/no-go gate before triggers are enabled and the periodic check after
the read path switches, so it survives the eventual fallback removal.

The comparison drives from the parent tables (not from the summary), which is
what lets it detect a completely missing summary row as ``stored=0 vs live>0``.
"""

import math
import time
from dataclasses import dataclass

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core.services.amount_summary_sql import (
    AMOUNT_TABLE,
    DECISION_PARENT_TABLE,
    DECISION_SUMMARY_TABLE,
    EFFECTIVE_AMOUNT_SQL,
    RELATIONSHIP_PARENT_TABLE,
    RELATIONSHIP_SUMMARY_TABLE,
)


@dataclass(frozen=True)
class Batch:
    """One parent-id batch; the filter is applied column by column."""

    id_filter: str
    params: list
    span: int


class Command(BaseCommand):
    help = (
        "Compare DecisionAmountSummary and RelationshipAmountSummary against "
        "the live amount aggregates and report drift. Read-only."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--sample-size",
            type=int,
            default=1000,
            help=(
                "Number of parents to sample per table. Use 0 for a full-table "
                "comparison (default: 1000)."
            ),
        )
        parser.add_argument(
            "--sample-seed",
            type=int,
            default=0,
            help="Deterministic sample phase (default: 0).",
        )
        parser.add_argument(
            "--organization",
            type=str,
            help="Only compare rows belonging to this organization uid.",
        )
        parser.add_argument(
            "--cross-check",
            action="store_true",
            help=(
                "Also cross-check each compared decision's total against the "
                "sum of its relationship summaries plus unlinked amounts."
            ),
        )
        parser.add_argument(
            "--fail-on-drift",
            action="store_true",
            help="Exit non-zero when any mismatch is found.",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=50000,
            help="Parent ids per batch (default: 50000).",
        )
        parser.add_argument(
            "--mismatch-limit",
            type=int,
            default=100,
            help="Maximum mismatch examples to print (default: 100).",
        )

    def handle(self, *args, **options):
        self.sample_size = options["sample_size"]
        self.sample_seed = options["sample_seed"]
        self.organization = options["organization"]
        self.batch_size = options["batch_size"]
        self.mismatch_limit = options["mismatch_limit"]

        if self.sample_size < 0:
            raise CommandError("--sample-size cannot be negative.")
        if self.batch_size < 1:
            raise CommandError("--batch-size must be at least 1.")
        if self.mismatch_limit < 1:
            raise CommandError("--mismatch-limit must be at least 1.")

        decision_batches, decision_mode = self._decision_batches()
        relationship_batches, relationship_mode = self._relationship_batches()

        self.stdout.write(self.style.MIGRATE_HEADING("Amount summary validation"))
        self.stdout.write(f"decisions: {decision_mode}")
        self.stdout.write(f"relationships: {relationship_mode}")
        if self.organization:
            self.stdout.write(f"organization scope: {self.organization}")

        decision_mismatches, decision_examples = self._compare(
            "decision", decision_batches, self._decision_sql
        )
        relationship_mismatches, relationship_examples = self._compare(
            "relationship", relationship_batches, self._relationship_sql
        )

        cross_check_mismatches = 0
        cross_check_examples = []
        if options["cross_check"]:
            cross_check_mismatches, cross_check_examples = self._compare(
                "cross-check", decision_batches, self._cross_check_sql
            )

        total = decision_mismatches + relationship_mismatches + cross_check_mismatches
        self._print_examples("decision", decision_examples)
        self._print_examples("relationship", relationship_examples)
        if options["cross_check"]:
            self._print_examples("cross-check", cross_check_examples)

        self.stdout.write(
            "SUMMARY "
            f"decision_mismatches={decision_mismatches} "
            f"relationship_mismatches={relationship_mismatches} "
            f"cross_check_mismatches={cross_check_mismatches} "
            f"total_mismatches={total}"
        )

        if total and options["fail_on_drift"]:
            raise CommandError(f"amount summary drift detected: {total} mismatch(es)")

    # ------------------------------------------------------------------
    # Scope and batching
    # ------------------------------------------------------------------

    def _decision_batches(self):
        from_sql = f"FROM {DECISION_PARENT_TABLE} AS d"
        where_sql = "WHERE d.organization_id = %s" if self.organization else ""
        where_params = [self.organization] if self.organization else []
        return self._prepare_batches(
            id_expr="d.id",
            from_sql=from_sql,
            where_sql=where_sql,
            where_params=where_params,
        )

    def _relationship_batches(self):
        from_sql = f"FROM {RELATIONSHIP_PARENT_TABLE} AS r"
        where_sql = ""
        where_params = []
        if self.organization:
            from_sql += f" JOIN {DECISION_PARENT_TABLE} AS d ON d.id = r.decision_id"
            where_sql = "WHERE d.organization_id = %s"
            where_params = [self.organization]
        return self._prepare_batches(
            id_expr="r.id",
            from_sql=from_sql,
            where_sql=where_sql,
            where_params=where_params,
        )

    def _prepare_batches(self, id_expr, from_sql, where_sql, where_params):
        count = self._scalar(f"SELECT COUNT(*) {from_sql} {where_sql}", where_params)

        if self.sample_size <= 0 or count <= self.sample_size:
            min_id, max_id = self._scalar(
                f"SELECT MIN({id_expr}), MAX({id_expr}) {from_sql} {where_sql}",
                where_params,
            )
            if min_id is None:
                return [], "no parents in scope"
            batches = [
                Batch(
                    id_filter="BETWEEN %s AND %s",
                    params=[start, end],
                    span=end - start + 1,
                )
                for start, end in self._ranges(min_id, max_id, self.batch_size)
            ]
            return batches, f"full table ({count:,} parents, {len(batches):,} batches)"

        stride = max(1, math.ceil(count / self.sample_size))
        phase = self.sample_seed % stride
        sample_sql = (
            f"SELECT {id_expr} {from_sql} {where_sql} "
            f"{'AND' if where_sql else 'WHERE'} ({id_expr} %% %s) = %s "
            f"ORDER BY {id_expr} LIMIT %s"
        )
        ids = self._column(sample_sql, [*where_params, stride, phase, self.sample_size])
        batches = [
            Batch(id_filter="= ANY(%s)", params=[chunk], span=len(chunk))
            for chunk in self._chunks(ids, self.batch_size)
        ]
        return (
            batches,
            f"sample {len(ids):,} of {count:,} parents "
            f"(stride {stride:,}, seed {self.sample_seed})",
        )

    @staticmethod
    def _ranges(lo, hi, size):
        current = lo
        while current <= hi:
            end = min(current + size - 1, hi)
            yield current, end
            current = end + 1

    @staticmethod
    def _chunks(values, size):
        for index in range(0, len(values), size):
            yield values[index : index + size]

    @staticmethod
    def _scalar(sql, params):
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            row = cursor.fetchone()
        if row is None:
            return 0
        if len(row) == 1:
            return row[0]
        return row

    @staticmethod
    def _column(sql, params):
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return [row[0] for row in cursor.fetchall()]

    # ------------------------------------------------------------------
    # Comparison SQL
    # ------------------------------------------------------------------

    def _decision_sql(self, batch):
        org_filter = "AND d.organization_id = %s" if self.organization else ""
        sql = f"""
            WITH live AS (
                SELECT decision_id, {EFFECTIVE_AMOUNT_SQL} AS total
                FROM {AMOUNT_TABLE}
                WHERE decision_id {batch.id_filter}
                GROUP BY decision_id
            )
            SELECT d.id AS parent_id,
                   COALESCE(s.total_amount, 0) AS stored_total,
                   COALESCE(live.total, 0) AS live_total,
                   COUNT(*) OVER () AS mismatch_count
            FROM {DECISION_PARENT_TABLE} AS d
            LEFT JOIN {DECISION_SUMMARY_TABLE} AS s ON s.decision_id = d.id
            LEFT JOIN live ON live.decision_id = d.id
            WHERE d.id {batch.id_filter}
              {org_filter}
              AND COALESCE(s.total_amount, 0) <> COALESCE(live.total, 0)
            ORDER BY d.id
            LIMIT %s
        """
        params = [*batch.params, *batch.params]
        if self.organization:
            params.append(self.organization)
        params.append(self.mismatch_limit)
        return sql, params

    def _relationship_sql(self, batch):
        org_join = (
            f"JOIN {DECISION_PARENT_TABLE} AS d ON d.id = r.decision_id"
            if self.organization
            else ""
        )
        org_filter = "AND d.organization_id = %s" if self.organization else ""
        sql = f"""
            WITH live AS (
                SELECT associated_relationship_id AS relationship_id,
                       {EFFECTIVE_AMOUNT_SQL} AS total
                FROM {AMOUNT_TABLE}
                WHERE associated_relationship_id {batch.id_filter}
                GROUP BY associated_relationship_id
            )
            SELECT r.id AS parent_id,
                   COALESCE(s.total_amount, 0) AS stored_total,
                   COALESCE(live.total, 0) AS live_total,
                   COUNT(*) OVER () AS mismatch_count
            FROM {RELATIONSHIP_PARENT_TABLE} AS r
            {org_join}
            LEFT JOIN {RELATIONSHIP_SUMMARY_TABLE} AS s ON s.relationship_id = r.id
            LEFT JOIN live ON live.relationship_id = r.id
            WHERE r.id {batch.id_filter}
              {org_filter}
              AND COALESCE(s.total_amount, 0) <> COALESCE(live.total, 0)
            ORDER BY r.id
            LIMIT %s
        """
        params = [*batch.params, *batch.params]
        if self.organization:
            params.append(self.organization)
        params.append(self.mismatch_limit)
        return sql, params

    def _cross_check_sql(self, batch):
        org_filter = "AND d.organization_id = %s" if self.organization else ""
        sql = f"""
            WITH rel AS (
                SELECT r.decision_id,
                       SUM(COALESCE(s.total_amount, 0)) AS total
                FROM {RELATIONSHIP_PARENT_TABLE} AS r
                LEFT JOIN {RELATIONSHIP_SUMMARY_TABLE} AS s
                  ON s.relationship_id = r.id
                WHERE r.decision_id {batch.id_filter}
                GROUP BY r.decision_id
            ),
            unlinked AS (
                SELECT decision_id, {EFFECTIVE_AMOUNT_SQL} AS total
                FROM {AMOUNT_TABLE}
                WHERE decision_id {batch.id_filter}
                  AND associated_relationship_id IS NULL
                GROUP BY decision_id
            )
            SELECT d.id AS parent_id,
                   COALESCE(ds.total_amount, 0) AS decision_total,
                   COALESCE(rel.total, 0) + COALESCE(unlinked.total, 0)
                     AS components_total,
                   COUNT(*) OVER () AS mismatch_count
            FROM {DECISION_PARENT_TABLE} AS d
            LEFT JOIN {DECISION_SUMMARY_TABLE} AS ds ON ds.decision_id = d.id
            LEFT JOIN rel ON rel.decision_id = d.id
            LEFT JOIN unlinked ON unlinked.decision_id = d.id
            WHERE d.id {batch.id_filter}
              {org_filter}
              AND COALESCE(ds.total_amount, 0)
                  <> COALESCE(rel.total, 0) + COALESCE(unlinked.total, 0)
            ORDER BY d.id
            LIMIT %s
        """
        params = [*batch.params, *batch.params, *batch.params]
        if self.organization:
            params.append(self.organization)
        params.append(self.mismatch_limit)
        return sql, params

    # ------------------------------------------------------------------
    # Execution and reporting
    # ------------------------------------------------------------------

    def _compare(self, label, batches, sql_builder):
        if not batches:
            self.stdout.write(f"{label}: no parents in scope")
            return 0, []

        started = time.monotonic()
        mismatches = 0
        examples = []
        for index, batch in enumerate(batches, 1):
            sql, params = sql_builder(batch)
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchall()
            if rows:
                mismatches += rows[0][3]
                for row in rows:
                    if len(examples) < self.mismatch_limit:
                        examples.append(row[:3])
            if rows or index == len(batches) or index % 20 == 0:
                elapsed = time.monotonic() - started
                self.stdout.write(
                    f"{label}: batch {index}/{len(batches)} "
                    f"({batch.span:,} ids, mismatches so far: {mismatches:,}, "
                    f"{elapsed:.1f}s)"
                )

        elapsed = time.monotonic() - started
        self.stdout.write(
            self.style.SUCCESS(
                f"{label}: {mismatches:,} mismatch(es) in {elapsed:.1f}s"
            )
            if not mismatches
            else self.style.ERROR(
                f"{label}: {mismatches:,} mismatch(es) in {elapsed:.1f}s"
            )
        )
        return mismatches, examples

    def _print_examples(self, label, examples):
        for parent_id, stored, live in examples:
            if label == "cross-check":
                detail = f"decision_total={stored} components_total={live}"
            else:
                detail = f"stored={stored} live={live}"
            self.stdout.write(f"  {label} parent_id={parent_id} {detail}")
