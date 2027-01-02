"""
Counterpart-recovery backfill job models.

A job snapshots the repairable self-counterpart pool for a bounded filter
(org(s), import window, optional limit), orders it by linked value / recency,
and stores one result row per decision.  The Celery dispatcher advances one
or more results at a time; progress counters on the job feed the admin and
the finalizer refreshes AFM stats/caches once when every result is terminal.
"""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class RecoveryJobMode(models.TextChoices):
    AUDIT = "audit", _("Audit (dry-run)")
    APPLY = "apply", _("Apply")


class RecoveryJobStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    RUNNING = "running", _("Running")
    PAUSED = "paused", _("Paused")
    COMPLETED = "completed", _("Completed")
    FAILED = "failed", _("Failed")
    CANCELLED = "cancelled", _("Cancelled")


class RecoveryJobPauseReason(models.TextChoices):
    IMPORT = "import", _("Active import")
    MANUAL = "manual", _("Paused by operator")


class RecoveryJobOrderBy(models.TextChoices):
    VALUE_RECENT = "value_recent", _("Highest value, then most recent")
    RECENT_VALUE = "recent_value", _("Most recent, then highest value")
    VALUE = "value", _("Highest value")
    RECENT = "recent", _("Most recent")


class RecoveryJobResultStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    DISPATCHED = "dispatched", _("Dispatched")
    RUNNING = "running", _("Running")
    WOULD_APPLY = "would_apply", _("Would apply (audit)")
    RECOVERED = "recovered", _("Recovered")
    NEEDS_REVIEW = "needs_review", _("Needs review")
    NEEDS_OCR = "needs_ocr", _("Needs OCR")
    NO_CANDIDATE = "no_candidate", _("No candidate")
    NO_TEXT = "no_text", _("No usable text")
    ALREADY_RECOVERED = "already_recovered", _("Already recovered")
    SKIPPED = "skipped", _("Skipped")
    RETRY = "retry", _("Retry scheduled")
    ERROR = "error", _("Error")


TERMINAL_RESULT_STATUSES = {
    RecoveryJobResultStatus.WOULD_APPLY,
    RecoveryJobResultStatus.RECOVERED,
    RecoveryJobResultStatus.NEEDS_REVIEW,
    RecoveryJobResultStatus.NEEDS_OCR,
    RecoveryJobResultStatus.NO_CANDIDATE,
    RecoveryJobResultStatus.NO_TEXT,
    RecoveryJobResultStatus.ALREADY_RECOVERED,
    RecoveryJobResultStatus.SKIPPED,
    RecoveryJobResultStatus.ERROR,
}

ACTIVE_JOB_STATUSES = (
    RecoveryJobStatus.PENDING,
    RecoveryJobStatus.RUNNING,
    RecoveryJobStatus.PAUSED,
)


class CounterpartRecoveryJob(models.Model):
    """Durable snapshot + progress tracker for a historical backfill."""

    job_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="counterpart_recovery_jobs",
    )

    # ── Configuration ──────────────────────────────────────────────
    mode = models.CharField(
        max_length=16, choices=RecoveryJobMode.choices, default=RecoveryJobMode.AUDIT
    )
    allow_ocr = models.BooleanField(default=False)
    limit = models.PositiveIntegerField(null=True, blank=True)
    #: Minimum effective decision amount (EUR) to include in the snapshot.
    min_amount = models.DecimalField(
        max_digits=15, decimal_places=2, null=True, blank=True
    )
    imported_since = models.DateTimeField(null=True, blank=True)
    imported_until = models.DateTimeField(null=True, blank=True)
    org_uid = models.CharField(max_length=64, null=True, blank=True)
    org_uids = models.JSONField(default=list, blank=True)
    #: Optional include filter on ``Decision.decision_type_id`` (ActType.uid).
    decision_type_uids = models.JSONField(default=list, blank=True)
    #: Optional exclude filter on ``Decision.decision_type_id`` (ActType.uid).
    exclude_decision_type_uids = models.JSONField(default=list, blank=True)
    order_by = models.CharField(
        max_length=20,
        choices=RecoveryJobOrderBy.choices,
        default=RecoveryJobOrderBy.VALUE_RECENT,
    )
    cooldown_seconds = models.PositiveIntegerField(default=0)
    max_inflight = models.PositiveIntegerField(default=1)
    #: Lower-bound candidate filter (``decision_id > last_decision_id``).
    last_decision_id = models.BigIntegerField(null=True, blank=True)
    #: Automatic import-window chaining (walking backwards from
    #: ``imported_until`` down to ``chain_floor`` in ``chain_window_days``
    #: steps).  The next window job is created when this one completes.
    chain_window_days = models.PositiveIntegerField(null=True, blank=True)
    chain_floor = models.DateTimeField(null=True, blank=True)
    #: When set, a no-OCR apply job auto-enqueues an OCR follow-up job for its
    #: needs_ocr results before advancing to the next window.
    chain_ocr = models.BooleanField(default=False)
    parent_job = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="followup_jobs",
        help_text=_(
            "When set, only the parent job's needs_ocr results are processed "
            "(used for a follow-up OCR pass)."
        ),
    )

    # ── Status / progress ─────────────────────────────────────────
    status = models.CharField(
        max_length=16,
        choices=RecoveryJobStatus.choices,
        default=RecoveryJobStatus.PENDING,
    )
    paused_reason = models.CharField(
        max_length=16,
        choices=RecoveryJobPauseReason.choices,
        null=True,
        blank=True,
    )
    celery_task_id = models.CharField(max_length=255, null=True, blank=True)

    total_candidates = models.PositiveIntegerField(default=0)
    processed_count = models.PositiveIntegerField(default=0)
    fetched = models.PositiveIntegerField(default=0)
    recovered = models.PositiveIntegerField(default=0)
    would_apply = models.PositiveIntegerField(default=0)
    needs_review = models.PositiveIntegerField(default=0)
    needs_ocr = models.PositiveIntegerField(default=0)
    no_candidate = models.PositiveIntegerField(default=0)
    no_text = models.PositiveIntegerField(default=0)
    already_recovered = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    errors = models.PositiveIntegerField(default=0)
    ocr_runs = models.PositiveIntegerField(default=0)
    retries = models.PositiveIntegerField(default=0)

    # ── Timing ────────────────────────────────────────────────────
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
        ]

    def __str__(self):
        return f"CounterpartRecoveryJob {self.job_id} ({self.status})"

    @property
    def is_active(self):
        return self.status in ACTIVE_JOB_STATUSES

    @property
    def progress_percentage(self):
        if not self.total_candidates:
            return 0
        return round((self.processed_count / self.total_candidates) * 100, 1)

    def effective_org_uids(self):
        values = []
        if self.org_uid:
            values.append(self.org_uid)
        for value in self.org_uids or []:
            if value and value not in values:
                values.append(value)
        return values

    def mark_started(self, celery_task_id=None):
        self.status = RecoveryJobStatus.RUNNING
        self.started_at = self.started_at or timezone.now()
        if celery_task_id:
            self.celery_task_id = celery_task_id
        self.save(
            update_fields=["status", "started_at", "celery_task_id", "updated_at"]
        )

    def mark_completed(self):
        self.status = RecoveryJobStatus.COMPLETED
        self.completed_at = timezone.now()
        self.paused_reason = None
        self.save(
            update_fields=["status", "completed_at", "paused_reason", "updated_at"]
        )

    def mark_failed(self, error_message):
        self.status = RecoveryJobStatus.FAILED
        self.last_error = str(error_message)[:2000]
        self.completed_at = timezone.now()
        self.save(update_fields=["status", "last_error", "completed_at", "updated_at"])


class CounterpartRecoveryJobResult(models.Model):
    """Per-decision outcome for a backfill job."""

    job = models.ForeignKey(
        CounterpartRecoveryJob, on_delete=models.CASCADE, related_name="results"
    )
    decision = models.ForeignKey(
        "core.Decision",
        on_delete=models.CASCADE,
        related_name="counterpart_recovery_job_results",
    )

    status = models.CharField(
        max_length=20,
        choices=RecoveryJobResultStatus.choices,
        default=RecoveryJobResultStatus.PENDING,
    )
    reason = models.CharField(max_length=255, blank=True, default="")

    chosen_afm = models.CharField(max_length=20, null=True, blank=True)
    original_entity_id = models.BigIntegerField(null=True, blank=True)
    chosen_entity_id = models.BigIntegerField(null=True, blank=True)
    candidate_afms = models.JSONField(default=list, blank=True)
    candidate_count = models.IntegerField(null=True, blank=True)
    needs_ocr = models.BooleanField(default=False)
    ocr_used = models.BooleanField(default=False)

    retry_count = models.PositiveIntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(null=True, blank=True)

    #: Priority snapshot used to order the job's results.
    priority_value = models.DecimalField(
        max_digits=15, decimal_places=2, null=True, blank=True
    )
    priority_date = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["job", "decision"],
                name="uniq_counterpart_recovery_job_decision",
            )
        ]
        indexes = [
            models.Index(fields=["job", "status"]),
            models.Index(fields=["job", "decision"]),
            models.Index(fields=["job", "dispatched_at"]),
        ]

    def __str__(self):
        return f"{self.decision_id}: {self.status}"
