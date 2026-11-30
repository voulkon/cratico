"""Run the sampled amount-summary validation outside the request path.

This is the periodic dual-read: it invokes
``validate_amount_summaries`` on a sample, records the mismatch counts (and a
few parent ids) in the cache, and logs a single structured line. It deliberately
does not run from a request handler and does not raise on drift unless
``--fail-on-drift`` is passed.
"""

import io
import re

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from loguru import logger

DUAL_READ_METRICS_CACHE_KEY = "amount_summaries:dual_read:last"
DUAL_READ_METRICS_TTL = 60 * 60 * 24 * 30

SUMMARY_RE = re.compile(
    r"decision_mismatches=(?P<decision>\d+)\s+"
    r"relationship_mismatches=(?P<relationship>\d+)\s+"
    r"cross_check_mismatches=(?P<cross_check>\d+)\s+"
    r"total_mismatches=(?P<total>\d+)"
)
PARENT_ID_RE = re.compile(r"(?:decision|relationship|cross-check) parent_id=(\d+)")


class Command(BaseCommand):
    help = (
        "Run a sampled amount-summary validation outside the request path and "
        "record the mismatch count and parent ids."
    )

    def add_arguments(self, parser):
        parser.add_argument("--sample-size", type=int, default=1000)
        parser.add_argument("--sample-seed", type=int, default=0)
        parser.add_argument("--organization", type=str)
        parser.add_argument("--cross-check", action="store_true")
        parser.add_argument("--batch-size", type=int, default=50000)
        parser.add_argument("--mismatch-limit", type=int, default=20)
        parser.add_argument(
            "--fail-on-drift",
            action="store_true",
            help="Exit non-zero when the sampled run finds drift.",
        )

    def handle(self, *args, **options):
        output = io.StringIO()
        call_command(
            "validate_amount_summaries",
            sample_size=options["sample_size"],
            sample_seed=options["sample_seed"],
            organization=options["organization"],
            cross_check=options["cross_check"],
            batch_size=options["batch_size"],
            mismatch_limit=options["mismatch_limit"],
            stdout=output,
            stderr=output,
        )
        text = output.getvalue()

        metrics = self._parse_metrics(
            text,
            sample_size=options["sample_size"],
            sample_seed=options["sample_seed"],
            organization=options["organization"],
            cross_check=options["cross_check"],
        )
        cache.set(DUAL_READ_METRICS_CACHE_KEY, metrics, DUAL_READ_METRICS_TTL)

        logger.info(
            "AMOUNT_SUMMARY_DUAL_READ "
            "decision_mismatches={} relationship_mismatches={} "
            "cross_check_mismatches={} total_mismatches={} parent_ids={}",
            metrics["decision_mismatches"],
            metrics["relationship_mismatches"],
            metrics["cross_check_mismatches"],
            metrics["total_mismatches"],
            metrics["parent_ids"],
        )

        self.stdout.write(
            "DUAL READ "
            f"decision_mismatches={metrics['decision_mismatches']} "
            f"relationship_mismatches={metrics['relationship_mismatches']} "
            f"cross_check_mismatches={metrics['cross_check_mismatches']} "
            f"total_mismatches={metrics['total_mismatches']} "
            f"parent_ids={metrics['parent_ids']} "
            f"recorded_at={metrics['recorded_at']}"
        )

        if options["fail_on_drift"] and metrics["total_mismatches"]:
            raise CommandError(
                "amount summary drift detected: "
                f"{metrics['total_mismatches']} mismatch(es)"
            )

    @staticmethod
    def _parse_metrics(text, *, sample_size, sample_seed, organization, cross_check):
        match = SUMMARY_RE.search(text)
        if match is None:
            raise CommandError(
                "validate_amount_summaries produced no SUMMARY line; "
                "cannot record dual-read metrics"
            )

        parent_ids = sorted({int(value) for value in PARENT_ID_RE.findall(text)})
        return {
            "recorded_at": timezone.now().isoformat(),
            "sample_size": sample_size,
            "sample_seed": sample_seed,
            "organization": organization,
            "cross_check": cross_check,
            "decision_mismatches": int(match.group("decision")),
            "relationship_mismatches": int(match.group("relationship")),
            "cross_check_mismatches": int(match.group("cross_check")),
            "total_mismatches": int(match.group("total")),
            "parent_ids": parent_ids,
        }
