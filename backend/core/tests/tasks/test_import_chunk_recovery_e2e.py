"""End-to-end watchdog recovery for lost chunk deliveries."""

from datetime import date, timedelta
from unittest.mock import patch

import pytest
from api.redis_keys import IMPORT_CHUNK_PREFIX
from core.models.import_jobs import ImportJob, ImportJobStatus
from core.services.import_chunk_recovery import ImportChunkRecoveryService
from core.tasks.tasks_auto_import import recover_stalled_import_jobs_task
from core.tests.services._chunk_test_helpers import FakeRedis, make_cache
from django.utils import timezone


@pytest.mark.django_db
def test_stalled_job_dispatches_lost_chunks_and_completes():
    job = ImportJob.objects.create(
        start_date=date(2026, 12, 26),
        end_date=date(2026, 12, 26),
        status=ImportJobStatus.PROCESSING,
        total_chunks=2,
        chunks_completed=0,
        last_progress_at=timezone.now() - timedelta(minutes=30),
    )
    fake = FakeRedis(
        keys=[
            f"{IMPORT_CHUNK_PREFIX}{job.id}_chunk_0",
            f"{IMPORT_CHUNK_PREFIX}{job.id}_chunk_1",
        ]
    )
    cache = make_cache(fake)

    with (
        patch(
            "core.services.import_chunk_recovery.RedisDecisionCache",
            return_value=cache,
        ),
        patch(
            "core.tasks.tasks_decisions_import.store_decisions_from_redis"
        ) as task,
    ):
        result = recover_stalled_import_jobs_task()

    assert result["examined"] == 1
    assert result["results"][0]["status"] == "redispatched"
    assert task.delay.call_count == 2

    # Simulate both dispatched chunks completing shortly afterwards.
    cache.mark_chunk_state(job.id, 0, "completed")
    cache.mark_chunk_state(job.id, 1, "completed")

    service = ImportChunkRecoveryService(cache=cache)
    final = service.recover_job(job)
    job.refresh_from_db()

    assert final["status"] == "reconciled"
    assert job.status == ImportJobStatus.COMPLETED
    assert job.chunks_completed == 2
