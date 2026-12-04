"""Post-schema maintenance for the amount-denormalization work.

Runs the statements that cannot execute inside a migration transaction:

- ``VACUUM (ANALYZE) core_decision`` — refresh planner stats after the
  index/column cleanup (Phase 0) and, if the measured covering index from
  Task 02 is built later, enable index-only scans on it.
- ``ANALYZE core_decisionamountfield`` — fresh stats for the summary backfill
  and the live reconciliation queries.

Usage:
    python manage.py refresh_amount_denorm_stats
    python manage.py refresh_amount_denorm_stats --skip-vacuum
"""

import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = (
        "Refresh planner statistics for core_decision (VACUUM ANALYZE) and "
        "core_decisionamountfield (ANALYZE)"
    )

    TABLES = {
        "decision": "core_decision",
        "amount": "core_decisionamountfield",
    }

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-vacuum",
            action="store_true",
            help="Skip VACUUM ANALYZE on core_decision.",
        )
        parser.add_argument(
            "--skip-analyze",
            action="store_true",
            help="Skip ANALYZE on core_decisionamountfield.",
        )

    def handle(self, *args, **options):
        if not connection.get_autocommit():
            raise CommandError(
                "VACUUM cannot run inside a transaction; call this command "
                "outside atomic blocks."
            )

        connection.ensure_connection()

        with connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = 0")

            if not options["skip_vacuum"]:
                self._run(
                    cursor,
                    "VACUUM (ANALYZE) core_decision",
                    self.TABLES["decision"],
                )

            if not options["skip_analyze"]:
                self._run(
                    cursor,
                    "ANALYZE core_decisionamountfield",
                    self.TABLES["amount"],
                )

    def _run(self, cursor, sql, table):
        started = time.monotonic()
        self.stdout.write(f"Running: {sql}")
        cursor.execute(sql)
        elapsed = time.monotonic() - started
        self.stdout.write(self.style.SUCCESS(f"Done: {table} in {elapsed:.2f}s"))
