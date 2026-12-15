"""
Read-only admin for counterpart-recovery backfill jobs and per-decision
results, with pause / resume / cancel actions on jobs.
"""

from django.contrib import admin, messages
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from core.models.counterpart_recovery_job import (
    CounterpartRecoveryJob,
    CounterpartRecoveryJobResult,
    RecoveryJobPauseReason,
    RecoveryJobStatus,
)
from core.tasks.tasks_counterpart_recovery import (
    dispatch_counterpart_recovery_job,
    release_job_lock,
)


class CounterpartRecoveryJobAdmin(admin.ModelAdmin):
    list_display = (
        "job_id_short",
        "mode",
        "allow_ocr",
        "order_by",
        "status_colored",
        "progress_display",
        "recovered",
        "would_apply",
        "needs_review",
        "needs_ocr",
        "no_candidate",
        "no_text",
        "errors",
        "created_at",
    )
    list_filter = ("status", "mode", "allow_ocr", "order_by", "created_at")
    search_fields = ("job_id", "created_by__username", "org_uid")
    ordering = ("-created_at",)
    actions = ("pause_jobs", "resume_jobs", "cancel_jobs")

    readonly_fields = (
        "job_id",
        "created_by",
        "mode",
        "allow_ocr",
        "limit",
        "min_amount",
        "imported_since",
        "imported_until",
        "org_uid",
        "org_uids",
        "order_by",
        "cooldown_seconds",
        "max_inflight",
        "last_decision_id",
        "chain_window_days",
        "chain_floor",
        "chain_ocr",
        "parent_job",
        "status",
        "paused_reason",
        "celery_task_id",
        "total_candidates",
        "processed_count",
        "fetched",
        "recovered",
        "would_apply",
        "needs_review",
        "needs_ocr",
        "no_candidate",
        "no_text",
        "already_recovered",
        "skipped",
        "errors",
        "ocr_runs",
        "retries",
        "started_at",
        "completed_at",
        "last_error",
        "created_at",
        "updated_at",
        "results_link",
    )

    fieldsets = (
        (
            "Job",
            {
                "fields": (
                    "job_id",
                    "created_by",
                    "parent_job",
                    "mode",
                    "allow_ocr",
                    "status",
                    "paused_reason",
                    "celery_task_id",
                )
            },
        ),
        (
            "Scope & ordering",
            {
                "fields": (
                    "org_uid",
                    "org_uids",
                    "imported_since",
                    "imported_until",
                    "min_amount",
                    "limit",
                    "last_decision_id",
                    "chain_window_days",
                    "chain_floor",
                    "chain_ocr",
                    "order_by",
                    "cooldown_seconds",
                    "max_inflight",
                )
            },
        ),
        (
            "Progress",
            {
                "fields": (
                    "total_candidates",
                    "processed_count",
                    "fetched",
                    "recovered",
                    "would_apply",
                    "needs_review",
                    "needs_ocr",
                    "no_candidate",
                    "no_text",
                    "already_recovered",
                    "skipped",
                    "errors",
                    "ocr_runs",
                    "retries",
                    "results_link",
                )
            },
        ),
        (
            "Timing",
            {
                "fields": (
                    "started_at",
                    "completed_at",
                    "last_error",
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )

    @admin.display(description="Job")
    def job_id_short(self, obj):
        return str(obj.job_id)[:8]

    @admin.display(description="Status")
    def status_colored(self, obj):
        colors = {
            "running": "#0d6efd",
            "paused": "#b8860b",
            "completed": "#198754",
            "failed": "#dc3545",
            "cancelled": "#6c757d",
            "pending": "#6c757d",
        }
        return format_html(
            '<strong style="color:{}">{}</strong>',
            colors.get(obj.status, "inherit"),
            obj.status,
        )

    @admin.display(description="Progress")
    def progress_display(self, obj):
        if not obj.total_candidates:
            return f"{obj.processed_count}/0"
        return (
            f"{obj.processed_count}/{obj.total_candidates} "
            f"({obj.progress_percentage}%)"
        )

    @admin.display(description="Results")
    def results_link(self, obj):
        try:
            url = reverse("admin:core_counterpartrecoveryjobresult_changelist")
        except Exception:
            return "-"
        return format_html(
            '<a href="{}?job__id__exact={}">View results</a>', url, obj.pk
        )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        # Fields are read-only; change permission is needed only so the
        # pause/resume/cancel actions appear in the changelist.
        return bool(request.user and request.user.is_active and request.user.is_staff)

    @admin.action(description="Pause selected jobs")
    def pause_jobs(self, request, queryset):
        paused = 0
        for job in queryset.filter(
            status__in=(RecoveryJobStatus.PENDING, RecoveryJobStatus.RUNNING)
        ):
            job.status = RecoveryJobStatus.PAUSED
            job.paused_reason = RecoveryJobPauseReason.MANUAL
            job.save(update_fields=["status", "paused_reason", "updated_at"])
            paused += 1
        self.message_user(request, f"Paused {paused} job(s).", messages.SUCCESS)

    @admin.action(description="Resume selected jobs")
    def resume_jobs(self, request, queryset):
        resumed = 0
        for job in queryset.filter(status=RecoveryJobStatus.PAUSED):
            job.status = RecoveryJobStatus.RUNNING
            job.paused_reason = None
            job.save(update_fields=["status", "paused_reason", "updated_at"])
            dispatch_counterpart_recovery_job.delay(str(job.job_id))
            resumed += 1
        self.message_user(request, f"Resumed {resumed} job(s).", messages.SUCCESS)

    @admin.action(description="Cancel selected jobs")
    def cancel_jobs(self, request, queryset):
        cancelled = 0
        for job in queryset.exclude(
            status__in=(
                RecoveryJobStatus.COMPLETED,
                RecoveryJobStatus.CANCELLED,
                RecoveryJobStatus.FAILED,
            )
        ):
            job.status = RecoveryJobStatus.CANCELLED
            job.paused_reason = None
            job.completed_at = timezone.now()
            job.save(
                update_fields=["status", "paused_reason", "completed_at", "updated_at"]
            )
            release_job_lock(str(job.job_id))
            cancelled += 1
        self.message_user(request, f"Cancelled {cancelled} job(s).", messages.SUCCESS)


class CounterpartRecoveryJobResultAdmin(admin.ModelAdmin):
    list_display = (
        "job_id_short",
        "decision_link",
        "status_colored",
        "reason",
        "priority_value",
        "priority_date",
        "chosen_afm",
        "needs_ocr",
        "ocr_used",
        "retry_count",
        "finished_at",
    )
    list_filter = ("status", "needs_ocr", "ocr_used", "job__mode")
    search_fields = (
        "job__job_id",
        "decision__ada",
        "chosen_afm",
        "reason",
    )
    ordering = ("id",)
    list_select_related = ("job", "decision")
    readonly_fields = (
        "job",
        "decision",
        "status",
        "reason",
        "chosen_afm",
        "original_entity_id",
        "chosen_entity_id",
        "candidate_afms",
        "candidate_count",
        "needs_ocr",
        "ocr_used",
        "retry_count",
        "next_retry_at",
        "error",
        "priority_value",
        "priority_date",
        "created_at",
        "dispatched_at",
        "finished_at",
    )

    @admin.display(description="Job")
    def job_id_short(self, obj):
        return str(obj.job.job_id)[:8]

    @admin.display(description="Decision")
    def decision_link(self, obj):
        try:
            url = reverse("admin:core_decision_change", args=[obj.decision_id])
        except Exception:
            return obj.decision.ada
        return format_html('<a href="{}">{}</a>', url, obj.decision.ada)

    @admin.display(description="Status")
    def status_colored(self, obj):
        colors = {
            "recovered": "#198754",
            "would_apply": "#0d6efd",
            "needs_ocr": "#b8860b",
            "needs_review": "#b8860b",
            "error": "#dc3545",
        }
        return format_html(
            '<strong style="color:{}">{}</strong>',
            colors.get(obj.status, "inherit"),
            obj.status,
        )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return bool(request.user and request.user.is_active and request.user.is_staff)
