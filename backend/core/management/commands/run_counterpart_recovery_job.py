"""
Create and enqueue a counterpart-recovery backfill job.

The job snapshots the repairable self-counterpart pool, orders it by value /
recency (or recent / value only), and processes it asynchronously on the
``counterpart_recovery`` queue.  Progress and per-decision results are visible
in the admin and via ``--wait --csv``.

Examples
--------
    # Read-only audit of one org, highest value then most recent first
    python manage.py run_counterpart_recovery_job \\
        --mode audit --org-uid 99222005 --order-by value_recent

    # Fetch + native parse + apply for the digital cohort (no OCR)
    python manage.py run_counterpart_recovery_job \\
        --mode apply --org-uid 99222005 --no-ocr --concurrency 4

    # OCR pass over the decisions a no-OCR job marked needs_ocr
    python manage.py run_counterpart_recovery_job \\
        --mode apply --from-job <job_id> --ocr --wait --csv /tmp/ocr_results.csv

    # Unattended backfill from newest to oldest in 1-day windows, with an
    # automatic OCR follow-up for each window's needs_ocr results
    python manage.py run_counterpart_recovery_job \\
        --mode apply --no-ocr --imported-since 2025-01-01 \\
        --window-days 1 --chain-ocr --concurrency 2 --force
"""

from __future__ import annotations

import csv
import os
import time
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from core.models.counterpart_recovery_job import (
    ACTIVE_JOB_STATUSES,
    CounterpartRecoveryJob,
    CounterpartRecoveryJobResult,
    RecoveryJobMode,
    RecoveryJobOrderBy,
    RecoveryJobResultStatus,
    RecoveryJobStatus,
)
from core.models.organizations import Organization
from core.models.types import ActType
from core.services.counterpart_recovery_pool import (
    ORDER_BY_CHOICES,
    merge_org_uids,
    min_recovery_amount,
    normalize_uid_list,
)
from core.services.feature_flag_service import feature_flags
from core.tasks.tasks_counterpart_recovery import (
    JOB_LOCK_KEY,
    run_counterpart_recovery_job,
)

User = get_user_model()

CSV_COLUMNS = (
    "job_id",
    "decision_id",
    "ada",
    "status",
    "reason",
    "priority_value",
    "priority_date",
    "chosen_afm",
    "original_entity_id",
    "chosen_entity_id",
    "candidate_count",
    "needs_ocr",
    "ocr_used",
    "retry_count",
    "error",
    "created_at",
    "finished_at",
)


def _aware(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CommandError(f"Invalid ISO date/datetime: {value!r}") from exc
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _default_concurrency(mode: str, allow_ocr: bool) -> int:
    if mode == RecoveryJobMode.APPLY and not allow_ocr:
        return max(1, _env_int("COUNTERPART_RECOVERY_FETCH_CONCURRENCY", 4))
    if mode == RecoveryJobMode.APPLY and allow_ocr:
        return max(1, _env_int("COUNTERPART_RECOVERY_OCR_CONCURRENCY", 1))
    return 1


def _default_cooldown(mode: str, allow_ocr: bool) -> int:
    if mode == RecoveryJobMode.APPLY and allow_ocr:
        return max(0, _env_int("COUNTERPART_RECOVERY_OCR_COOLDOWN_SECONDS", 30))
    return 0


class Command(BaseCommand):
    help = (
        "Create and enqueue a counterpart-recovery backfill job (audit or "
        "apply), ordered by linked value and recency."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--mode", required=True, choices=[m.value for m in RecoveryJobMode]
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum candidates to snapshot (0 = no limit).",
        )
        parser.add_argument(
            "--min-amount",
            default=None,
            metavar="EUR",
            help=(
                "Minimum effective amount to include "
                "(default COUNTERPART_RECOVERY_MIN_AMOUNT or 100). "
                "Use 0 to disable the cap."
            ),
        )
        parser.add_argument("--imported-since", default=None)
        parser.add_argument("--imported-until", default=None)
        parser.add_argument(
            "--org-uid",
            action="append",
            default=None,
            metavar="UID",
            help="Organization uid; repeatable or comma-separated.",
        )
        parser.add_argument(
            "--decision-type",
            action="append",
            default=None,
            metavar="UID",
            help=(
                "Only include decisions with this act-type uid "
                "(for example Β.2.2); repeatable or comma-separated."
            ),
        )
        parser.add_argument(
            "--exclude-decision-type",
            action="append",
            default=None,
            metavar="UID",
            help=(
                "Exclude decisions with this act-type uid; repeatable or "
                "comma-separated."
            ),
        )
        ocr_group = parser.add_mutually_exclusive_group()
        ocr_group.add_argument(
            "--ocr",
            dest="allow_ocr",
            action="store_true",
            help="Allow the OCR fallback (apply mode only).",
        )
        ocr_group.add_argument(
            "--no-ocr",
            dest="allow_ocr",
            action="store_false",
            help="Fetch/parse native text only; scanned docs become needs_ocr.",
        )
        parser.set_defaults(allow_ocr=False)
        parser.add_argument(
            "--cooldown-seconds",
            type=int,
            default=None,
            help="Delay between dispatches (default 0 audit, 30 OCR apply).",
        )
        parser.add_argument(
            "--concurrency",
            type=int,
            default=None,
            help=(
                "Max in-flight results (default 1 audit/OCR; "
                f"{_default_concurrency('apply', False)} for apply --no-ocr)."
            ),
        )
        parser.add_argument(
            "--order-by",
            choices=list(ORDER_BY_CHOICES),
            default=RecoveryJobOrderBy.VALUE_RECENT.value,
            help="Candidate priority ordering (default value_recent).",
        )
        parser.add_argument(
            "--since-id",
            type=int,
            default=None,
            help="Only candidates with decision_id greater than this.",
        )
        parser.add_argument(
            "--from-job",
            default=None,
            metavar="JOB_ID",
            help=(
                "Apply OCR only to needs_ocr results of a previous job "
                "(requires --mode apply --ocr)."
            ),
        )
        parser.add_argument(
            "--window-days",
            type=int,
            default=None,
            metavar="N",
            help=(
                "Auto-chain import windows of N days, walking backwards from "
                "--imported-until (default now) down to --imported-since. "
                "Each completed job creates and enqueues the next window job."
            ),
        )
        parser.add_argument(
            "--chain-ocr",
            action="store_true",
            help=(
                "With --window-days and --mode apply --no-ocr, auto-enqueue "
                "an OCR follow-up job for each window's needs_ocr results "
                "before advancing to the next window."
            ),
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Allow apply mode without COUNTERPART_RECOVERY_APPLY_ENABLED.",
        )
        parser.add_argument(
            "--csv",
            dest="csv_path",
            default=None,
            metavar="PATH",
            help="Write per-decision results after --wait completes.",
        )
        parser.add_argument(
            "--wait",
            action="store_true",
            help="Poll until the job reaches a terminal status.",
        )

    def handle(self, *args, **options):
        mode = options["mode"]
        allow_ocr = bool(options["allow_ocr"])
        limit = options["limit"]
        if limit is not None:
            if limit < 0:
                raise CommandError("--limit must be >= 0")
            if limit == 0:
                limit = None
        cooldown = options["cooldown_seconds"]
        if cooldown is not None and cooldown < 0:
            raise CommandError("--cooldown-seconds must be >= 0")
        concurrency = options["concurrency"]
        if concurrency is not None and concurrency < 1:
            raise CommandError("--concurrency must be >= 1")
        if options["csv_path"] and not options["wait"]:
            raise CommandError("--csv requires --wait")
        if options["from_job"] and options["since_id"] is not None:
            raise CommandError("--from-job cannot be combined with --since-id")

        imported_since = _aware(options["imported_since"])
        imported_until = _aware(options["imported_until"])
        org_uids = merge_org_uids(org_uids=options["org_uid"]) or []
        decision_type_uids = normalize_uid_list(options["decision_type"])
        excluded_decision_type_uids = normalize_uid_list(
            options["exclude_decision_type"]
        )
        overlap_types = set(decision_type_uids) & set(excluded_decision_type_uids)
        if overlap_types:
            raise CommandError(
                "Decision type uid(s) both included and excluded: "
                + ", ".join(sorted(overlap_types))
            )
        window_days = options["window_days"]
        chain_ocr = bool(options["chain_ocr"])
        if options["min_amount"] is None:
            min_amount = min_recovery_amount()
        else:
            try:
                min_amount = Decimal(str(options["min_amount"]).strip())
            except InvalidOperation as exc:
                raise CommandError(
                    f"Invalid --min-amount: {options['min_amount']!r}"
                ) from exc
            if min_amount < 0:
                raise CommandError("--min-amount must be >= 0")

        if mode == RecoveryJobMode.AUDIT:
            if allow_ocr:
                raise CommandError("audit mode is read-only; use --no-ocr")
            allow_ocr = False

        if window_days is not None:
            if window_days < 1:
                raise CommandError("--window-days must be >= 1")
            if options["from_job"]:
                raise CommandError("--window-days cannot be combined with --from-job")
            if imported_since is None:
                raise CommandError("--window-days requires --imported-since")
            if imported_until is None:
                imported_until = timezone.now()
            if imported_since >= imported_until:
                raise CommandError("--imported-since must be before --imported-until")
        if chain_ocr:
            if mode != RecoveryJobMode.APPLY or allow_ocr:
                raise CommandError("--chain-ocr requires --mode apply --no-ocr")
            if window_days is None:
                raise CommandError("--chain-ocr requires --window-days")

        chain_floor = imported_since if window_days is not None else None
        window_until = imported_until
        window_since = imported_since
        if window_days is not None:
            window_since = max(
                imported_since,
                imported_until - timedelta(days=window_days),
            )
        if (
            concurrency is not None
            and concurrency > 1
            and (mode == RecoveryJobMode.AUDIT or allow_ocr)
        ):
            raise CommandError("--concurrency > 1 is only supported for apply --no-ocr")

        parent_job = None
        if options["from_job"]:
            if decision_type_uids or excluded_decision_type_uids:
                raise CommandError(
                    "--decision-type/--exclude-decision-type cannot be combined "
                    "with --from-job"
                )
            if mode != RecoveryJobMode.APPLY or not allow_ocr:
                raise CommandError("--from-job requires --mode apply --ocr")
            try:
                parent_uuid = uuid.UUID(str(options["from_job"]))
            except ValueError as exc:
                raise CommandError(
                    f"Invalid --from-job id: {options['from_job']!r}"
                ) from exc
            parent_job = CounterpartRecoveryJob.objects.filter(
                job_id=parent_uuid
            ).first()
            if parent_job is None:
                raise CommandError(f"Job {options['from_job']} not found")
            if not parent_job.results.filter(
                status=RecoveryJobResultStatus.NEEDS_OCR
            ).exists():
                raise CommandError(
                    f"Job {options['from_job']} has no needs_ocr results"
                )
        else:
            if not org_uids and not imported_since and not imported_until:
                raise CommandError(
                    "Bound the job with --org-uid or an import window "
                    "(--imported-since/--imported-until), or use --from-job."
                )
            if org_uids:
                found = set(
                    Organization.objects.filter(uid__in=org_uids).values_list(
                        "uid", flat=True
                    )
                )
                missing = [uid for uid in org_uids if uid not in found]
                if missing:
                    raise CommandError(
                        "Unknown organization uid(s): " + ", ".join(missing)
                    )
            requested_types = set(decision_type_uids) | set(
                excluded_decision_type_uids
            )
            if requested_types:
                found_types = set(
                    ActType.objects.filter(uid__in=requested_types).values_list(
                        "uid", flat=True
                    )
                )
                missing_types = sorted(requested_types - found_types)
                if missing_types:
                    raise CommandError(
                        "Unknown decision type uid(s): "
                        + ", ".join(missing_types)
                    )

        if (
            mode == RecoveryJobMode.APPLY
            and not options["force"]
            and not feature_flags.is_enabled("COUNTERPART_RECOVERY_APPLY_ENABLED")
        ):
            raise CommandError(
                "COUNTERPART_RECOVERY_APPLY_ENABLED is off; enable it or pass "
                "--force to run apply mode."
            )

        active = CounterpartRecoveryJob.objects.filter(
            status__in=ACTIVE_JOB_STATUSES
        ).first()
        if active is not None:
            raise CommandError(
                "Another counterpart recovery job is active: "
                f"{active.job_id} ({active.status})"
            )

        job_uuid = uuid.uuid4()
        self._acquire_lock(job_uuid)

        if concurrency is not None:
            max_inflight = concurrency
        else:
            max_inflight = _default_concurrency(mode, allow_ocr)
        if cooldown is None:
            cooldown = _default_cooldown(mode, allow_ocr)

        if parent_job is not None:
            order_by = parent_job.order_by
            max_inflight = 1
        else:
            order_by = options["order_by"]

        try:
            job = CounterpartRecoveryJob.objects.create(
                job_id=job_uuid,
                created_by=User.objects.filter(is_superuser=True).first(),
                mode=mode,
                allow_ocr=allow_ocr,
                limit=limit,
                min_amount=min_amount,
                imported_since=window_since,
                imported_until=window_until,
                org_uid=org_uids[0] if len(org_uids) == 1 else None,
                org_uids=org_uids,
                decision_type_uids=decision_type_uids,
                exclude_decision_type_uids=excluded_decision_type_uids,
                order_by=order_by,
                cooldown_seconds=cooldown,
                max_inflight=max_inflight,
                last_decision_id=options["since_id"],
                parent_job=parent_job,
                chain_window_days=window_days,
                chain_floor=chain_floor,
                chain_ocr=chain_ocr,
            )
        except Exception:
            self._release_lock(job_uuid)
            raise

        try:
            async_result = run_counterpart_recovery_job.delay(str(job.job_id))
            task_id = getattr(async_result, "id", None)
            if task_id:
                CounterpartRecoveryJob.objects.filter(pk=job.pk).update(
                    celery_task_id=task_id
                )
                job.celery_task_id = task_id
        except Exception as exc:
            job.mark_failed(f"Failed to enqueue job: {exc}")
            self._release_lock(job_uuid)
            raise CommandError(f"Failed to enqueue job: {exc}") from exc

        admin_url = self._admin_url(job)
        self.stdout.write(
            f"Queued counterpart recovery job {job.job_id} "
            f"(mode={job.mode}, allow_ocr={job.allow_ocr}, "
            f"order_by={job.order_by}, min_amount={job.min_amount}, "
            f"org_uids={job.effective_org_uids() or '[]'}, "
            f"decision_types={job.decision_type_uids or '[]'}, "
            f"exclude_decision_types={job.exclude_decision_type_uids or '[]'})"
        )
        if admin_url:
            self.stdout.write(f"Admin: {admin_url}")

        if options["wait"]:
            job = self._wait_for_job(job)
            self._print_summary(job)
            if options["csv_path"]:
                self._write_csv(job, options["csv_path"])
                self.stdout.write(f"CSV written to {options['csv_path']}")
            if job.status == RecoveryJobStatus.FAILED:
                raise CommandError(f"Job failed: {job.last_error or 'unknown error'}")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _acquire_lock(job_uuid) -> None:
        if cache.add(JOB_LOCK_KEY, str(job_uuid), 86400):
            return
        # Stale lock from a job that is no longer active.
        current = cache.get(JOB_LOCK_KEY)
        if current:
            still_active = CounterpartRecoveryJob.objects.filter(
                job_id=current, status__in=ACTIVE_JOB_STATUSES
            ).exists()
            if not still_active:
                cache.delete(JOB_LOCK_KEY)
                if cache.add(JOB_LOCK_KEY, str(job_uuid), 86400):
                    return
        raise CommandError("Could not acquire the counterpart recovery job lock")

    @staticmethod
    def _release_lock(job_uuid) -> None:
        try:
            if cache.get(JOB_LOCK_KEY) == str(job_uuid):
                cache.delete(JOB_LOCK_KEY)
        except Exception:
            pass

    @staticmethod
    def _admin_url(job):
        try:
            return reverse("admin:core_counterpartrecoveryjob_change", args=[job.pk])
        except NoReverseMatch:
            return None

    def _wait_for_job(self, job):
        poll_seconds = max(1, _env_int("COUNTERPART_RECOVERY_WAIT_POLL_SECONDS", 2))
        while True:
            job.refresh_from_db()
            if job.status in (
                RecoveryJobStatus.COMPLETED,
                RecoveryJobStatus.FAILED,
                RecoveryJobStatus.CANCELLED,
            ):
                return job
            time.sleep(poll_seconds)

    def _print_summary(self, job) -> None:
        self.stdout.write(
            f"Job {job.job_id} {job.status}: "
            f"{job.processed_count}/{job.total_candidates} processed; "
            f"recovered={job.recovered} would_apply={job.would_apply} "
            f"needs_review={job.needs_review} needs_ocr={job.needs_ocr} "
            f"no_candidate={job.no_candidate} no_text={job.no_text} "
            f"already_recovered={job.already_recovered} "
            f"skipped={job.skipped} errors={job.errors} "
            f"fetched={job.fetched} ocr_runs={job.ocr_runs} retries={job.retries}"
        )

    def _write_csv(self, job, path: str) -> None:
        results = (
            CounterpartRecoveryJobResult.objects.filter(job=job)
            .select_related("decision")
            .order_by("id")
        )
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            for result in results.iterator(chunk_size=2000):
                writer.writerow(
                    {
                        "job_id": str(job.job_id),
                        "decision_id": result.decision_id,
                        "ada": result.decision.ada,
                        "status": result.status,
                        "reason": result.reason or "",
                        "priority_value": (
                            result.priority_value
                            if result.priority_value is not None
                            else ""
                        ),
                        "priority_date": (
                            result.priority_date.isoformat()
                            if result.priority_date
                            else ""
                        ),
                        "chosen_afm": result.chosen_afm or "",
                        "original_entity_id": (
                            result.original_entity_id
                            if result.original_entity_id is not None
                            else ""
                        ),
                        "chosen_entity_id": (
                            result.chosen_entity_id
                            if result.chosen_entity_id is not None
                            else ""
                        ),
                        "candidate_count": (
                            result.candidate_count
                            if result.candidate_count is not None
                            else ""
                        ),
                        "needs_ocr": result.needs_ocr,
                        "ocr_used": result.ocr_used,
                        "retry_count": result.retry_count,
                        "error": result.error or "",
                        "created_at": (
                            result.created_at.isoformat() if result.created_at else ""
                        ),
                        "finished_at": (
                            result.finished_at.isoformat() if result.finished_at else ""
                        ),
                    }
                )
