"""Backfill the amount summary tables from the live amount rows.

The command is restartable and idempotent. It has two phases per table:

1. a zero-row pass that inserts one summary row for every parent and repairs
   the immutable predicate columns (organization, issue date, entity) on
   existing rows when they differ from the parent. This is what makes adding a
   new predicate column a rerun of this command rather than an ad-hoc UPDATE;
2. a totals pass that groups ``core_decisionamountfield`` in parent-id batches
   and writes the D1 canonical total (verified-aware, KAE and invalid rows
   excluded).

Batches are committed one transaction at a time so a killed run can resume with
``--start-id`` / ``--relationship-start-id`` and no single transaction spans the
whole table.  The two passes are separate, so ``--phase rows`` / ``--phase
totals`` lets a run that died between them finish the other pass without
rescoping the id range.  A transient dropped connection is retried for the same
batch; the batch transaction is atomic, so a retry cannot double-apply.
"""

import time
from dataclasses import dataclass
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connection, transaction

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
    """One parent-id batch; ``where`` is the operator clause without a column."""

    where: str
    amount_column: str
    params: list
    span: int

    @property
    def parent_where(self):
        return f"id {self.where}"

    @property
    def amount_where(self):
        return f"{self.amount_column} {self.where}"


class Command(BaseCommand):
    help = (
        "Backfill DecisionAmountSummary and RelationshipAmountSummary from "
        "core_decisionamountfield. Idempotent, restartable, and repairs "
        "predicate columns on existing summary rows."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--decision-batch-size",
            type=int,
            default=50000,
            help="Decision ids per batch (default: 50000).",
        )
        parser.add_argument(
            "--relationship-batch-size",
            type=int,
            default=50000,
            help="Relationship ids per batch (default: 50000).",
        )
        parser.add_argument(
            "--start-id",
            type=int,
            default=0,
            help="First decision id to process (0 = min id).",
        )
        parser.add_argument(
            "--end-id",
            type=int,
            default=0,
            help="Last decision id to process (0 = max id).",
        )
        parser.add_argument(
            "--relationship-start-id",
            type=int,
            default=0,
            help="First relationship id to process (0 = min id).",
        )
        parser.add_argument(
            "--relationship-end-id",
            type=int,
            default=0,
            help="Last relationship id to process (0 = max id).",
        )
        parser.add_argument(
            "--ids",
            type=str,
            help="Comma-separated decision ids to process instead of a range.",
        )
        parser.add_argument(
            "--relationship-ids",
            type=str,
            help="Comma-separated relationship ids instead of a range.",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=0.1,
            help="Seconds to sleep between batches (default: 0.1).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print the batch plan without writing anything.",
        )
        parser.add_argument(
            "--recompute-all",
            action="store_true",
            help=(
                "Reset every summary total in scope to zero before recomputing. "
                "Required to repair a parent whose amounts were all deleted."
            ),
        )
        parser.add_argument(
            "--skip-zero-rows",
            action="store_true",
            help="Do not update summaries whose recomputed total is zero.",
        )
        parser.add_argument(
            "--phase",
            choices=("all", "rows", "totals"),
            default="all",
            help=(
                "all (default), rows (insert/repair summary rows only), or "
                "totals (recompute totals only; summary rows must exist)."
            ),
        )
        parser.add_argument(
            "--max-retries",
            type=int,
            default=3,
            help="Retries for a batch whose connection drops (default: 3).",
        )
        parser.add_argument(
            "--retry-delay",
            type=float,
            default=5.0,
            help="Base seconds between retries; grows linearly (default: 5).",
        )
        scope = parser.add_mutually_exclusive_group()
        scope.add_argument(
            "--decisions-only",
            action="store_true",
            help="Only process the decision summary.",
        )
        scope.add_argument(
            "--relationships-only",
            action="store_true",
            help="Only process the relationship summary.",
        )

    def handle(self, *args, **options):
        self.dry_run = options["dry_run"]
        self.recompute_all = options["recompute_all"]
        self.skip_zero_rows = options["skip_zero_rows"]
        self.sleep = options["sleep"]
        self.phase = options["phase"]
        self.max_retries = options["max_retries"]
        self.retry_delay = options["retry_delay"]
        self.decision_batch_size = options["decision_batch_size"]
        self.relationship_batch_size = options["relationship_batch_size"]
        self.decision_ids = self._parse_ids(options["ids"], "--ids")
        self.relationship_ids = self._parse_ids(
            options["relationship_ids"], "--relationship-ids"
        )

        if self.sleep < 0:
            raise CommandError("--sleep cannot be negative.")
        if self.max_retries < 0:
            raise CommandError("--max-retries cannot be negative.")
        if self.retry_delay < 0:
            raise CommandError("--retry-delay cannot be negative.")
        if self.decision_batch_size < 1:
            raise CommandError("--decision-batch-size must be at least 1.")
        if self.relationship_batch_size < 1:
            raise CommandError("--relationship-batch-size must be at least 1.")

        run_decisions = not options["relationships_only"]
        run_relationships = not options["decisions_only"]

        decision_batches = (
            self._scope_batches(
                DECISION_PARENT_TABLE,
                "decision_id",
                self.decision_ids,
                options["start_id"],
                options["end_id"],
                self.decision_batch_size,
                "--ids",
                "--start-id/--end-id",
            )
            if run_decisions
            else []
        )
        relationship_batches = (
            self._scope_batches(
                RELATIONSHIP_PARENT_TABLE,
                "associated_relationship_id",
                self.relationship_ids,
                options["relationship_start_id"],
                options["relationship_end_id"],
                self.relationship_batch_size,
                "--relationship-ids",
                "--relationship-start-id/--relationship-end-id",
            )
            if run_relationships
            else []
        )

        if self.dry_run:
            self._print_plan(decision_batches, relationship_batches)
            return

        if run_decisions:
            if self.phase in ("all", "rows"):
                self._zero_rows(
                    "decision", decision_batches, self._decision_zero_rows_sql
                )
            if self.phase in ("all", "totals"):
                self._totals(
                    "decision",
                    "decision_id",
                    DECISION_SUMMARY_TABLE,
                    decision_batches,
                    self._decision_totals_sql,
                )

        if run_relationships:
            if self.phase in ("all", "rows"):
                self._zero_rows(
                    "relationship",
                    relationship_batches,
                    self._relationship_zero_rows_sql,
                )
            if self.phase in ("all", "totals"):
                self._totals(
                    "relationship",
                    "relationship_id",
                    RELATIONSHIP_SUMMARY_TABLE,
                    relationship_batches,
                    self._relationship_totals_sql,
                )

        self.stdout.write(self.style.SUCCESS("Amount summary backfill complete."))

    # ------------------------------------------------------------------
    # Scope and batching
    # ------------------------------------------------------------------

    def _parse_ids(self, raw, option):
        if not raw:
            return None

        ids = []
        for chunk in raw.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                value = int(chunk)
            except ValueError as exc:
                raise CommandError(
                    f"{option} expects integers, got {chunk!r}."
                ) from exc
            if value < 1:
                raise CommandError(f"{option} ids must be positive, got {value}.")
            ids.append(value)

        if not ids:
            raise CommandError(f"{option} did not contain any ids.")
        return sorted(set(ids))

    def _scope_batches(
        self,
        table,
        amount_column,
        explicit_ids,
        start_id,
        end_id,
        size,
        ids_option,
        range_options,
    ):
        """Return the parent-id batches for one pass."""
        if explicit_ids:
            if start_id or end_id:
                raise CommandError(
                    f"{ids_option} cannot be combined with {range_options}."
                )
            return [
                Batch(
                    where="= ANY(%s)",
                    amount_column=amount_column,
                    params=[chunk],
                    span=len(chunk),
                )
                for chunk in self._chunks(explicit_ids, size)
            ]

        if end_id and start_id and end_id < start_id:
            raise CommandError(f"{range_options}: end id is before start id.")

        min_id, max_id = self._table_range(table)
        if min_id is None:
            return []

        lo = max(min_id, start_id) if start_id else min_id
        hi = min(max_id, end_id) if end_id else max_id
        if lo > hi:
            return []

        return [
            Batch(
                where="BETWEEN %s AND %s",
                amount_column=amount_column,
                params=[batch_start, batch_end],
                span=batch_end - batch_start + 1,
            )
            for batch_start, batch_end in self._ranges(lo, hi, size)
        ]

    @staticmethod
    def _chunks(values, size):
        for index in range(0, len(values), size):
            yield values[index : index + size]

    @staticmethod
    def _ranges(lo, hi, size):
        current = lo
        while current <= hi:
            end = min(current + size - 1, hi)
            yield current, end
            current = end + 1

    @staticmethod
    def _table_range(table):
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT MIN(id), MAX(id) FROM {table}")
            return cursor.fetchone()

    # ------------------------------------------------------------------
    # SQL builders
    # ------------------------------------------------------------------

    @staticmethod
    def _decision_zero_rows_sql(where):
        return f"""
            INSERT INTO {DECISION_SUMMARY_TABLE}
                (decision_id, total_amount, organization_id,
                 issue_date_day, issue_date_month, issue_date_year)
            SELECT d.id, 0, d.organization_id,
                   d.issue_date_day, d.issue_date_month, d.issue_date_year
            FROM {DECISION_PARENT_TABLE} AS d
            WHERE d.{where}
            ON CONFLICT (decision_id) DO UPDATE SET
                organization_id = EXCLUDED.organization_id,
                issue_date_day = EXCLUDED.issue_date_day,
                issue_date_month = EXCLUDED.issue_date_month,
                issue_date_year = EXCLUDED.issue_date_year
            WHERE ({DECISION_SUMMARY_TABLE}.organization_id,
                   {DECISION_SUMMARY_TABLE}.issue_date_day,
                   {DECISION_SUMMARY_TABLE}.issue_date_month,
                   {DECISION_SUMMARY_TABLE}.issue_date_year)
                IS DISTINCT FROM
                  (EXCLUDED.organization_id, EXCLUDED.issue_date_day,
                   EXCLUDED.issue_date_month, EXCLUDED.issue_date_year)
        """

    @staticmethod
    def _relationship_zero_rows_sql(where):
        return f"""
            INSERT INTO {RELATIONSHIP_SUMMARY_TABLE}
                (relationship_id, total_amount, organization_id, entity_id,
                 decision_id, decision_type_id,
                 issue_date_day, issue_date_month, issue_date_year)
            SELECT r.id, 0, d.organization_id, r.entity_id,
                   r.decision_id, d.decision_type_id,
                   d.issue_date_day, d.issue_date_month, d.issue_date_year
            FROM {RELATIONSHIP_PARENT_TABLE} AS r
            JOIN {DECISION_PARENT_TABLE} AS d ON d.id = r.decision_id
            WHERE r.{where}
            ON CONFLICT (relationship_id) DO UPDATE SET
                organization_id = EXCLUDED.organization_id,
                entity_id = EXCLUDED.entity_id,
                decision_id = EXCLUDED.decision_id,
                decision_type_id = EXCLUDED.decision_type_id,
                issue_date_day = EXCLUDED.issue_date_day,
                issue_date_month = EXCLUDED.issue_date_month,
                issue_date_year = EXCLUDED.issue_date_year
            WHERE ({RELATIONSHIP_SUMMARY_TABLE}.organization_id,
                   {RELATIONSHIP_SUMMARY_TABLE}.entity_id,
                   {RELATIONSHIP_SUMMARY_TABLE}.decision_id,
                   {RELATIONSHIP_SUMMARY_TABLE}.decision_type_id,
                   {RELATIONSHIP_SUMMARY_TABLE}.issue_date_day,
                   {RELATIONSHIP_SUMMARY_TABLE}.issue_date_month,
                   {RELATIONSHIP_SUMMARY_TABLE}.issue_date_year)
                IS DISTINCT FROM
                  (EXCLUDED.organization_id, EXCLUDED.entity_id,
                   EXCLUDED.decision_id, EXCLUDED.decision_type_id,
                   EXCLUDED.issue_date_day, EXCLUDED.issue_date_month,
                   EXCLUDED.issue_date_year)
        """

    @staticmethod
    def _decision_totals_sql(where, skip_zero):
        skip = "AND COALESCE(sums.total, 0) <> 0" if skip_zero else ""
        return f"""
            WITH sums AS (
                SELECT decision_id, {EFFECTIVE_AMOUNT_SQL} AS total
                FROM {AMOUNT_TABLE}
                WHERE {where}
                GROUP BY decision_id
            )
            UPDATE {DECISION_SUMMARY_TABLE} AS s
            SET total_amount = COALESCE(sums.total, 0)
            FROM sums
            WHERE s.decision_id = sums.decision_id
            {skip}
        """

    @staticmethod
    def _relationship_totals_sql(where, skip_zero):
        skip = "AND COALESCE(sums.total, 0) <> 0" if skip_zero else ""
        return f"""
            WITH sums AS (
                SELECT associated_relationship_id AS relationship_id,
                       {EFFECTIVE_AMOUNT_SQL} AS total
                FROM {AMOUNT_TABLE}
                WHERE {where}
                GROUP BY associated_relationship_id
            )
            UPDATE {RELATIONSHIP_SUMMARY_TABLE} AS s
            SET total_amount = COALESCE(sums.total, 0)
            FROM sums
            WHERE s.relationship_id = sums.relationship_id
            {skip}
        """

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    def _print_plan(self, decision_batches, relationship_batches):
        self.stdout.write(self.style.WARNING("DRY RUN - no rows will be written."))

        if decision_batches:
            parents = sum(batch.span for batch in decision_batches)
            self.stdout.write(
                f"decision summary: {parents:,} parents in "
                f"{len(decision_batches):,} batch(es), "
                f"ids {self._scope_label(decision_batches)}"
            )
        else:
            self.stdout.write("decision summary: no parents in scope")

        if relationship_batches:
            parents = sum(batch.span for batch in relationship_batches)
            self.stdout.write(
                f"relationship summary: {parents:,} parents in "
                f"{len(relationship_batches):,} batch(es), "
                f"ids {self._scope_label(relationship_batches)}"
            )
        else:
            self.stdout.write("relationship summary: no parents in scope")

    @staticmethod
    def _scope_label(batches):
        first = batches[0]
        last = batches[-1]
        if first.where.startswith("= ANY"):
            return f"ids={first.params[0][0]:,}..{last.params[0][-1]:,}"
        return f"{first.params[0]:,}..{last.params[1]:,}"

    def _zero_rows(self, label, batches, sql_builder):
        if not batches:
            self.stdout.write(f"{label}: no parents in scope")
            return

        total = sum(batch.span for batch in batches)
        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f"{label}: inserting/repairing summary rows for {total:,} parents"
            )
        )
        processed = 0
        started = time.monotonic()

        for batch in batches:
            batch_started = time.monotonic()

            def run_batch(cursor, batch=batch):
                cursor.execute(sql_builder(batch.parent_where), batch.params)
                return cursor.rowcount

            inserted = self._execute_batch(label, "zero-rows", batch, run_batch)
            processed += batch.span
            self._log_progress(
                label,
                "zero-rows",
                processed,
                total,
                batch.span,
                inserted,
                started,
                batch_started,
                batch_ids=self._scope_label([batch]),
            )
            self._pause()

    def _totals(self, label, pk_column, summary_table, batches, sql_builder):
        if not batches:
            return

        total = sum(batch.span for batch in batches)
        action = "recomputing totals" if self.recompute_all else "updating totals"
        self.stdout.write(
            self.style.MIGRATE_HEADING(f"{label}: {action} for {total:,} parents")
        )
        processed = 0
        started = time.monotonic()

        for batch in batches:
            batch_started = time.monotonic()

            def run_batch(cursor, batch=batch):
                if self.recompute_all:
                    cursor.execute(
                        f"UPDATE {summary_table} SET total_amount = 0 "
                        f"WHERE {pk_column} {batch.where}",
                        batch.params,
                    )
                cursor.execute(
                    sql_builder(batch.amount_where, self.skip_zero_rows), batch.params
                )
                return cursor.rowcount

            updated = self._execute_batch(label, "totals", batch, run_batch)
            processed += batch.span
            self._log_progress(
                label,
                "totals",
                processed,
                total,
                batch.span,
                updated,
                started,
                batch_started,
                batch_ids=self._scope_label([batch]),
            )
            self._pause()

    def _execute_batch(self, label, phase, batch, operation):
        """Run one atomic batch, retrying a dropped/restarted connection.

        The batch transaction is atomic and both passes are idempotent, so a
        retry after an ambiguous commit cannot double-apply the work.
        """
        attempts = self.max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                with transaction.atomic(), connection.cursor() as cursor:
                    return operation(cursor)
            except OperationalError as exc:
                if attempt >= attempts or not self._is_transient(exc):
                    raise
                try:
                    connection.close()
                except Exception:
                    pass
                delay = self.retry_delay * attempt
                self.stderr.write(
                    self.style.WARNING(
                        f"{label} {phase}: connection lost "
                        f"(ids {self._scope_label([batch])}), "
                        f"retry {attempt}/{self.max_retries} in {delay:.1f}s"
                    )
                )
                time.sleep(delay)

    @staticmethod
    def _is_transient(exc):
        message = str(exc).lower()
        return any(
            marker in message
            for marker in (
                "server closed the connection unexpectedly",
                "connection already closed",
                "connection is closed",
                "terminating connection due to administrator command",
                "connection reset by peer",
                "no connection to the server",
                "could not connect",
                "connection refused",
            )
        )

    def _pause(self):
        if self.sleep:
            time.sleep(self.sleep)

    def _log_progress(
        self,
        label,
        phase,
        processed,
        total,
        span,
        rows,
        started,
        batch_started,
        batch_ids="",
    ):
        elapsed = time.monotonic() - started
        rate = processed / elapsed if elapsed else 0
        remaining = total - processed
        eta = timedelta(seconds=remaining / rate) if rate else None
        eta_text = self._format_duration(eta) if eta is not None else "?"
        batch_elapsed = time.monotonic() - batch_started
        ids_text = f", ids {batch_ids}" if batch_ids else ""
        self.stdout.write(
            f"  {label} {phase}: {processed:,}/{total:,} parents "
            f"({span:,} ids, {rows:,} rows{ids_text}, {batch_elapsed:.2f}s, "
            f"{rate:,.0f} parents/s, ETA {eta_text})"
        )

    @staticmethod
    def _format_duration(delta):
        total_seconds = int(delta.total_seconds())
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}h{minutes:02d}m"
        if minutes:
            return f"{minutes}m{seconds:02d}s"
        return f"{seconds}s"
