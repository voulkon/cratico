"""Rebuild the daily Β.2.2 payment rollup tables from the relationship summary."""

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from core.services.payment_summary_service import (
    rebuild_payment_summaries,
    resolve_entity_ids,
)


class Command(BaseCommand):
    help = (
        "Rebuild EntityPaymentSummary, OrganizationPaymentSummary and "
        "PairPaymentSummary from RelationshipAmountSummary."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--start-date",
            type=date.fromisoformat,
            help="First issue date to rebuild (YYYY-MM-DD).",
        )
        parser.add_argument(
            "--end-date",
            type=date.fromisoformat,
            help="Last issue date to rebuild (YYYY-MM-DD).",
        )
        parser.add_argument(
            "--organization-ids",
            type=str,
            help="Comma-separated organization UIDs to rebuild.",
        )
        parser.add_argument(
            "--afms",
            type=str,
            help="Comma-separated AFM values to resolve and rebuild.",
        )
        parser.add_argument(
            "--chunk-days",
            type=int,
            default=31,
            help="Days per rebuild transaction (default: 31).",
        )

    def handle(self, *args, **options):
        start_date = options["start_date"]
        end_date = options["end_date"]
        if start_date and end_date and start_date > end_date:
            raise CommandError("--start-date must be on or before --end-date.")

        organization_ids = self._split(options["organization_ids"])
        afms = self._split(options["afms"])
        entity_ids = resolve_entity_ids(afms=afms) if afms else None
        if afms and not entity_ids:
            raise CommandError("No AFM entity matched --afms.")

        result = rebuild_payment_summaries(
            start_date=start_date,
            end_date=end_date,
            organization_ids=organization_ids,
            entity_ids=entity_ids,
            chunk_days=options["chunk_days"],
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Refreshed {result['days_refreshed']} day(s), "
                f"wrote {result['rows_written']} rollup row(s)."
            )
        )

    @staticmethod
    def _split(value):
        if not value:
            return None
        values = [item.strip() for item in value.split(",") if item.strip()]
        return values or None
