import os
import sys

import diavgeia_project.otel_init as otel_init_module
from celery import Celery
from celery.schedules import crontab
from celery.signals import (
    beat_init,
    task_postrun,
    task_prerun,
    worker_process_init,
)
from opentelemetry import trace
from opentelemetry.instrumentation.celery import CeleryInstrumentor

from .otel_init import initialize_otel

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "diavgeia_project.settings")

# OpenTelemetry Initialization Logic
# We avoid initializing in the Worker Parent process to prevent gRPC fork-safety issues.
# Instead, we initialize in the child process via signals.

is_celery_worker = len(sys.argv) > 1 and "worker" in sys.argv
is_celery_beat = len(sys.argv) > 1 and "beat" in sys.argv


# Initialize for Beat (Single process)
@beat_init.connect
def init_beat_tracing(*args, **kwargs):
    from django.conf import settings
    from loguru import logger

    if not settings.TRANSMIT_TO_JAEGER:
        logger.info("[Beat] Jaeger tracing disabled (TRANSMIT_TO_JAEGER=false)")
        return
    try:
        initialize_otel("diavgeia-celery-beat")
        CeleryInstrumentor().instrument()
        logger.info("[Beat] OpenTelemetry initialized")
    except Exception as e:
        logger.error(f"[Beat] Failed to initialize OpenTelemetry: {e}")


# If we are NOT a worker and NOT beat (e.g. Django web, management command, etc.)
# We invoke instrumentation. We assume the TracerProvider is configured elsewhere (e.g. settings/wsgi)
# or via initialize_otel called by other means.
if not is_celery_worker and not is_celery_beat:
    try:
        # We can try to instrument using existing provider if available
        CeleryInstrumentor().instrument()
    except Exception:
        pass

# Configure Loguru for JSON logging BEFORE any Loguru imports
from diavgeia_project.logging.loguru_config import configure_loguru

configure_loguru()

# Create Celery app
app = Celery("diavgeia_project")
app.config_from_object("django.conf:settings", namespace="CELERY")

# Disable Celery's logging setup to use Django's configuration
from celery.signals import setup_logging


@setup_logging.connect
def config_loggers(*args, **kwargs):
    """Prevent Celery from overriding Django's logging configuration"""
    pass  # Do nothing, let Django handle logging


# Task-duration logging.  Worker lifecycle logging gives every task a start and
# finish line with task_name/duration_s/task_status.  A task that crosses the
# long-running threshold emits CeleryTaskLongRunning, which the Grafana alert
# watches.  Keep every handler exception-safe: logging must never break work.
_task_start_times: dict[str, float] = {}


def _celery_long_task_threshold() -> float:
    import os

    try:
        return float(os.environ.get("CELERY_LONG_TASK_WARNING_SECONDS", "1200"))
    except (TypeError, ValueError):
        return 1200.0


def _task_name_for(sender, task) -> str:
    return getattr(task, "name", None) or getattr(sender, "name", "unknown")


@task_prerun.connect(weak=False)
def log_task_prerun(sender=None, task_id=None, task=None, **kwargs):
    try:
        import time

        from loguru import logger

        _task_start_times[task_id] = time.perf_counter()
        name = _task_name_for(sender, task)
        logger.bind(task_name=name, task_status="started").info(
            f"[task] {name} started (id={task_id})"
        )
    except Exception:
        pass


@task_postrun.connect(weak=False)
def log_task_postrun(sender=None, task_id=None, task=None, retval=None, state=None, **kwargs):
    try:
        import time

        from loguru import logger

        started = _task_start_times.pop(task_id, None)
        duration_s = time.perf_counter() - started if started is not None else 0.0
        name = _task_name_for(sender, task)
        task_status = state or "UNKNOWN"
        logger.bind(
            task_name=name,
            duration_s=round(duration_s, 3),
            task_status=task_status,
        ).info(
            f"[task] {name} finished in {duration_s:.1f}s status={task_status}"
        )
        threshold = _celery_long_task_threshold()
        if duration_s >= threshold:
            logger.bind(
                task_name=name,
                duration_s=round(duration_s, 3),
                task_status=task_status,
            ).warning(
                f"CeleryTaskLongRunning task={name} duration_s={duration_s:.1f} "
                f"status={task_status} threshold_s={threshold:.0f}"
            )
    except Exception:
        pass


# Fix for "ValueError: Cannot invoke RPC on closed channel!"
# This ensures each forked worker process gets a FRESH OpenTelemetry exporter
@worker_process_init.connect(weak=False)
def init_celery_tracing(*args, **kwargs):
    """
    Re-initialize OpenTelemetry in the worker child process.
    This is critical because gRPC channels (used by the OTLP exporter)
    are not fork-safe and break when inherited from the parent process.
    """
    from django.conf import settings
    from loguru import logger

    if not settings.TRANSMIT_TO_JAEGER:
        logger.info("[Worker Child] Jaeger tracing disabled (TRANSMIT_TO_JAEGER=false)")
        return
    try:
        # 1. Force reset the global state in otel_init module
        otel_init_module._global_initialized = False
        otel_init_module._services_initialized.clear()

        # 2. FORCE reset the global TracerProvider
        # This is required because opentelemetry-api refuses to overwrite the provider
        # if one is already set. We must clear it to allow the new provider (with fresh exporter)
        # to be registered.
        trace._TRACER_PROVIDER = None

        # 3. Re-initialize with a fresh gRPC channel
        # Brief sleep to let the old gRPC channel drain before creating a new one.
        # On Docker-for-Mac (flaky gRPC/FUSE), failing to drain can cause "transport
        # closed by client" errors and worker crash loops.
        import time

        time.sleep(0.5)
        logger.info("[Worker Child] Re-initializing OpenTelemetry for fork safety")
        initialize_otel("diavgeia-celery")

        # 4. Ensure instrumentation is active for this process
        # We explicitly instrument here for the worker child logic
        CeleryInstrumentor().instrument()
        logger.info("[Worker Child] OpenTelemetry re-initialized successfully")
    except Exception as e:
        logger.error(f"[Worker Child] Failed to re-initialize OpenTelemetry: {e}")


@worker_process_init.connect(weak=False)
def jitter_db_connection_lifetime(*args, **kwargs):
    """Desynchronise child DB connection expiry after a fork.

    All prefork children inherit the same ``CONN_MAX_AGE``.  After a long fetch
    their connections expire together and every child re-dials in the same two
    seconds — the connection storm that dropped 14 chunk tasks on 2026-11-17.
    A per-child random reduction spreads the reconnects out.
    """
    import random

    from django.db import connections

    try:
        connection = connections["default"]
        base_age = connection.settings_dict.get("CONN_MAX_AGE") or 0
        if base_age:
            jitter = random.uniform(0, base_age * 0.25)
            connection.settings_dict["CONN_MAX_AGE"] = max(1, int(base_age - jitter))
    except Exception as e:  # never prevent the worker from booting
        from loguru import logger

        logger.warning(f"[Worker Child] Could not jitter DB connection lifetime: {e}")


# Instrumentation is now handled via signals (worker_process_init, beat_init)
# or conditionally at the top of the file for other processes.


app.autodiscover_tasks()


# Import logging utilities after Django setup

# Task execution tracking - DISABLED FOR TESTING HANG ISSUE
# task_start_times = {}

# DISABLED: These signal handlers might be causing the worker hang
# @task_prerun.connect
# def task_prerun_handler(sender=None, task_id=None, task=None, args=None, kwargs=None, **kwds):
#     """Log task start and store start time"""
#     task_start_times[task_id] = time.time()
#     task_logger.log_task_start(sender.name, task_id, args, kwargs)

# @task_postrun.connect
# def task_postrun_handler(sender=None, task_id=None, task=None, args=None, kwargs=None, retval=None, state=None, **kwds):
#     """Log task completion"""
#     start_time = task_start_times.pop(task_id, time.time())
#     duration_s = time.time() - start_time
#
#     if state == 'SUCCESS':
#         task_logger.log_task_success(sender.name, task_id, duration_s, retval)
#     # Note: failures are handled by task_failure signal

# @task_failure.connect
# def task_failure_handler(sender=None, task_id=None, exception=None, traceback=None, einfo=None, **kwds):
#     """Log task failure"""
#     start_time = task_start_times.pop(task_id, time.time())
#     duration_s = time.time() - start_time
#     task_logger.log_task_failure(sender.name, task_id, duration_s, exception)

# Configure result backend to store task results
app.conf.update(
    result_backend="django-db",  # Store results in Django's database
    task_track_started=False,  # Track when task starts (stored in result backend)
    result_expires=86400,  # Results expire after 1 day (in seconds)
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    worker_prefetch_multiplier=1,  # Fetch 1 task per worker process (concurrency * 1)
    # Queue classes:
    #   celery (default) = always-available control work (beat tasks,
    #     watchdogs, sweepers, notifications, security log).  Never route
    #     bulk or long-running work here, or recovery tasks stall.
    #   import_chunks = bulk import phase and post-import chain.
    #   pipeline / counterpart_recovery = long-running heavy work, consumed by
    #     the same heavy worker.
    task_routes={
        # Control overrides must come before the post-import wildcard.
        "core.tasks.tasks_post_import.reap_stale_document_extractions": {
            "queue": "celery"
        },
        "core.tasks.tasks_post_import.invalidate_browse_cache": {"queue": "celery"},
        "core.tasks.tasks_post_import.*": {"queue": "import_chunks"},
        "core.tasks.tasks_maintenance.*": {"queue": "import_chunks"},
        "core.tasks.tasks_counterpart_recovery.*": {"queue": "counterpart_recovery"},
        "core.tasks.tasks_decisions_import.store_decisions_from_redis": {
            "queue": "import_chunks"
        },
        "core.tasks.tasks_decisions_import.fetch_daily_decisions_to_redis": {
            "queue": "import_chunks"
        },
        "core.tasks.tasks_decisions_import.fetch_hourly_decisions_to_redis": {
            "queue": "import_chunks"
        },
        "core.tasks.tasks_decisions_import.fetch_daily_decisions_distributed": {
            "queue": "import_chunks"
        },
        "core.tasks.tasks_documents.*": {"queue": "pipeline"},
        "core.tasks.tasks_decision_ai.*": {"queue": "pipeline"},
        "core.tasks.tasks_opensearch.*": {"queue": "pipeline"},
    },
)


# Helper to get auto import schedule time from environment
def get_auto_import_time():
    """
    Get the scheduled time for auto daily import from environment variable.

    Note: Cannot use feature_flags here because Django apps aren't loaded yet
    at module import time (when beat schedule is defined).

    The feature flag AUTO_DAILY_IMPORT_TIME has requires_restart=True for this reason.
    Set via environment variable: AUTO_DAILY_IMPORT_TIME="03:00"

    Falls back to: Environment variable → Default "00:30"
    """
    import os

    time_str = os.environ.get("AUTO_DAILY_IMPORT_TIME", "00:30")
    try:
        hour, minute = time_str.split(":")
        return int(hour), int(minute)
    except (ValueError, AttributeError):
        return 0, 30  # Default to 00:30


auto_import_hour, auto_import_minute = get_auto_import_time()


# Helper to get the minute-of-hour for the auto hourly import from environment
def get_auto_hourly_import_minute():
    """
    Minute-of-hour for the auto hourly import beat entry.

    Note: Cannot use feature_flags here because Django apps aren't loaded yet
    at module import time (when the beat schedule is defined). The feature flag
    AUTO_HOURLY_IMPORT_MINUTE has requires_restart=True for this reason.

    Set via environment variable: AUTO_HOURLY_IMPORT_MINUTE="10"

    Falls back to: 10
    """
    minute_str = os.environ.get("AUTO_HOURLY_IMPORT_MINUTE", "10")
    try:
        return int(minute_str)
    except (ValueError, TypeError):
        return 10


auto_hourly_import_minute = get_auto_hourly_import_minute()


app.conf.beat_schedule = {
    "persist-analytics-daily": {
        "task": "api.tasks.analytics.persist_analytics_task",
        "schedule": crontab(
            minute=5, hour="*/4"
        ),  # Run at 5 minutes past every 4th hour
    },
    # NOTE: persist_endpoint_access_log is NOT a periodic task. It is a per-request
    # task fired from api/middleware/security_monitoring.py with the fields of a
    # single access log. Scheduling it via beat with no args only produces failing
    # tasks (missing required arguments). Do not re-add it here.
    # 'import-ministry-decisions-daily': {
    #     'task': 'core.tasks.import_ministry_decisions_task',
    #     'schedule': crontab(hour=3, minute=0),  # Run at 3am daily
    #     'args': ('ministries', None),
    # },
    # 'process-new-documents': {
    #     'task': 'core.tasks.process_documents_task',
    #     'schedule': crontab(hour=5, minute=0),  # Run at 5am daily
    #     'kwargs': {'from_date': 'yesterday', 'limit': 500, 'unprocessed_only': True},
    # },
    # # Add a weekly task to catch any missed documents
    # 'process-missed-documents-weekly': {
    #     'task': 'core.tasks.process_documents_task',
    #     'schedule': crontab(hour=2, minute=0, day_of_week=0),  # Sunday at 2am
    #     'kwargs': {'limit': 1000, 'unprocessed_only': True},  # No date filter = all unprocessed
    # },
    # 'reset-usage-counters-monthly': {
    #     'task': 'users.tasks.reset_monthly_usage',
    #     'schedule': crontab(0, 0, day_of_month='1'),  # First day of month
    # },
    # 'daily-decisions-sync': {
    #     'task': 'core.tasks.daily_decisions_sync_task',
    #     'schedule': crontab(hour=2, minute=30),  # Run at 2:30 AM daily
    #     'kwargs': {'incremental': True},
    # },
    # Optional: Half-hourly incremental sync during business hours
    # 'incremental-decisions-sync': {
    #     'task': 'core.tasks.daily_decisions_sync_task',
    #     'schedule': crontab(minute='*/30', hour='8-18'),  # Every 30 min, 8AM-6PM
    #     'kwargs': {'incremental': True},
    # },
    # 'fetch-company-data-hourly': {
    #     'task': 'core.tasks.process_entities_needing_company_data',
    #     'schedule': crontab(minute=0),  # Every hour
    #     'kwargs': {'limit': 20}  # Process 20 entities per hour
    # },
    # 'verify-entity-extraction-daily': {
    #     'task': 'core.tasks.verify_entity_extraction_status',
    #     'schedule': crontab(hour=2, minute=0),  # Daily at 2 AM
    # },
    # Health Check Tasks - Keep admin data fresh automatically
    # "health-check-recent-decisions": {
    #     "task": "core.tasks.health_check_tasks.check_recent_decisions_health",
    #     "schedule": crontab(minute="0"),  # Every hour
    # },
    # "refresh-problematic-decisions": {
    #     "task": "core.tasks.health_check_tasks.refresh_problematic_decisions",
    #     "schedule": crontab(minute="30"),  # Every hour at :30
    # },
    # "auto-fix-simple-issues": {
    #     "task": "core.tasks.health_check_tasks.auto_fix_simple_issues",
    #     "schedule": crontab(hour="*/6", minute=15),  # Every 6 hours
    # },
    # "cleanup-old-health-checks": {
    #     "task": "core.tasks.health_check_tasks.cleanup_old_health_checks",
    #     "schedule": crontab(
    #         hour=1, minute=0, day_of_week=0
    #     ),  # Weekly on Sunday at 1 AM
    # },
    # Auto Daily Import (Fresh Data) - Runs at configurable time (default 00:30)
    # Time configured via AUTO_DAILY_IMPORT_TIME feature flag
    "auto-daily-import": {
        "task": "core.tasks.tasks_auto_import.auto_daily_import_task",
        "schedule": crontab(hour=auto_import_hour, minute=auto_import_minute),
    },
    # Auto Hourly Import (Fresh Data) — heartbeat fired every hour at a
    # configurable minute (default :10).  The entry is unconditional; the task
    # self-gates on AUTO_HOURLY_IMPORT_ENABLED (default off → harmless no-op),
    # so enabling the feature does not require a beat restart.
    "auto-hourly-import": {
        "task": "core.tasks.tasks_auto_import.auto_hourly_import_task",
        "schedule": crontab(minute=auto_hourly_import_minute),  # every hour at :MM
    },
    # Hourly digest dispatcher: each user whose local digest hour is now gets
    # one email containing every un-emailed batch.  Batches are marked
    # email_sent after a successful send, so later runs are no-ops.
    "notification-digests": {
        "task": "notifications.tasks.notification_tasks.send_notification_digests",
        "schedule": crontab(minute=5),  # every hour at :05
    },
    # Daily hourly-coverage reconciliation — report-only safety net that
    # compares our yesterday publish_date_day count against the official
    # Diavgeia submission-date count.  Runs at 01:00 UTC, after the 00:30
    # daily submission-date import has settled.  Self-gates on
    # AUTO_HOURLY_IMPORT_ENABLED.
    "reconcile-hourly-coverage": {
        "task": "core.tasks.tasks_auto_import.reconcile_hourly_coverage_task",
        "schedule": crontab(hour=1, minute=0),  # daily, after 00:30 daily import
    },
    # Import chunk watchdog — every 5 minutes, reconciles PROCESSING jobs whose
    # chunk counters stopped advancing.  Redispatches surviving chunk payloads
    # and closes jobs whose payloads are gone, so one lost task cannot wedge the
    # single-slot import queue for hours.
    "recover-stalled-import-jobs": {
        "task": "core.tasks.tasks_auto_import.recover_stalled_import_jobs_task",
        "schedule": crontab(minute="*/5"),
    },
    # Document extraction reaper — every 15 minutes, resets rows stuck in
    # PROCESSING after a worker died mid-extraction so they are retried
    # instead of showing up as permanently processing.
    "reap-stale-document-extractions": {
        "task": "core.tasks.tasks_post_import.reap_stale_document_extractions",
        "schedule": crontab(minute="*/15"),
    },
    # Auto Company GEMI Import — virtuous-cycle recovery heartbeat (daily at 02:00)
    # The cycle is self-sustaining once started (chains itself via Celery link);
    # this beat entry only restarts the chain if it died unexpectedly.
    # Start/stop is controlled entirely by the AUTO_COMPANY_GEMI_IMPORT_ENABLED flag.
    "auto-company-gemi-import": {
        "task": "core.tasks.tasks_auto_import.trigger_next_company_gemi_batch",
        "schedule": crontab(hour=2, minute=0),
    },
    # Amount-correction finaliser sweeper — every 10 minutes, marks every
    # RUNNING AmountCorrectionJob whose per-decision results are all settled
    # as completed (and invalidates the amount-dependent caches once).
    #
    # Amount correction itself is NOT scheduled: post-import verification
    # (``tasks_post_import.verify_high_value_amounts``) corrects each job's own
    # decisions right after the fetch.  ``amount_correction.daily`` was
    # removed from beat so the same decisions are never corrected twice.
    "amount-correction-finalize-sweeper": {
        "task": "amount_correction.sweep_jobs",
        "schedule": crontab(minute="*/10"),
    },
    # Counterpart-recovery backfill sweeper — every 5 minutes, recovers stuck
    # dispatches / due retries for active jobs.  No beat entry starts a job.
    "counterpart-recovery-sweeper": {
        "task": "core.tasks.tasks_counterpart_recovery.sweep_counterpart_recovery_jobs",
        "schedule": crontab(minute="*/5"),
    },
    # Ops status snapshot: every 5 minutes, emits one OPS_STATUS JSON line
    # with active/pending import goals, the next backfill target, and
    # counterpart job window/rate/ETA/pause reason.
    "ops-status-snapshot": {
        "task": "core.tasks.tasks_ops_status.ops_status_snapshot_task",
        "schedule": crontab(minute="*/5"),
    },
    # Day-rollover analytics pre-warm — hourly tick, self-gated: acts only
    # during the operational day-start hour (06:00 Athens by default), once
    # per operational day.  Warms the new anchor's week/month/year windows
    # before morning traffic.  Hourly self-gating keeps it DST-safe.
    "warm-day-rollover": {
        "task": "core.tasks.tasks_maintenance.warm_day_rollover_task",
        "schedule": crontab(minute=5),
    },
    # Quiet-window maintenance (local midnight → day start) — hourly tick,
    # self-gated: runs once per night on the first tick after local midnight.
    "nightly-maintenance": {
        "task": "core.tasks.tasks_maintenance.nightly_maintenance_task",
        "schedule": crontab(minute=20),
    },
}
