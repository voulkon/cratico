"""Tests for the manual retry_import_chunks management command."""

from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from api.redis_keys import IMPORT_CHUNK_PREFIX, get_import_chunk_key
from core.models.import_jobs import ImportJob, ImportJobStatus
from core.tests.services._chunk_test_helpers import FakeRedis, make_cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone


def _job(**kwargs):
    defaults = dict(
        start_date=date(2026, 12, 26),
        end_date=date(2026, 12, 26),
        status=ImportJobStatus.PROCESSING,
        total_chunks=3,
        chunks_completed=0,
        chunks_failed=0,
        last_progress_at=timezone.now() - timedelta(minutes=30),
    )
    defaults.update(kwargs)
    return ImportJob.objects.create(**defaults)


def _fake_cache(job, indexes, missing_indexes=()):
    keys = [f"{IMPORT_CHUNK_PREFIX}{job.id}_chunk_{index}" for index in indexes]
    values = {
        get_import_chunk_key(f"{job.id}_chunk_{index}"): "payload"
        for index in indexes
        if index not in missing_indexes
    }
    return make_cache(FakeRedis(keys=keys, values=values))


@pytest.mark.django_db
class TestRetryImportChunksCommand:
    def test_dispatches_all_recoverable_chunks_with_zero_delay(self):
        job = _job()
        cache = _fake_cache(job, [0, 1, 2])

        with (
            patch(
                "core.management.commands.retry_import_chunks.RedisDecisionCache",
                return_value=cache,
            ),
            patch(
                "core.management.commands.retry_import_chunks.store_decisions_from_redis"
            ) as task,
        ):
            task.delay.return_value.id = "task-id-1234"
            call_command(
                "retry_import_chunks", job.id, "--all-missing", stdout=StringIO()
            )

        assert task.delay.call_count == 3
        for call in task.delay.call_args_list:
            assert call.kwargs["delay_seconds"] == 0

    def test_respects_limit_and_dry_run(self):
        job = _job()
        cache = _fake_cache(job, [0, 1, 2])

        with (
            patch(
                "core.management.commands.retry_import_chunks.RedisDecisionCache",
                return_value=cache,
            ),
            patch(
                "core.management.commands.retry_import_chunks.store_decisions_from_redis"
            ) as task,
        ):
            task.delay.return_value.id = "task-id-1234"
            call_command(
                "retry_import_chunks",
                job.id,
                "--all-missing",
                "--limit",
                "2",
                stdout=StringIO(),
            )
            assert task.delay.call_count == 2

            task.reset_mock()
            call_command(
                "retry_import_chunks",
                job.id,
                "--all-missing",
                "--dry-run",
                stdout=StringIO(),
            )
            assert task.delay.call_count == 0

        with pytest.raises(CommandError):
            call_command(
                "retry_import_chunks", job.id, "--all-missing", "--limit", "0",
                stdout=StringIO(),
            )

    def test_skips_chunks_without_payloads(self):
        job = _job()
        cache = _fake_cache(job, [0, 1], missing_indexes=(1,))

        with (
            patch(
                "core.management.commands.retry_import_chunks.RedisDecisionCache",
                return_value=cache,
            ),
            patch(
                "core.management.commands.retry_import_chunks.store_decisions_from_redis"
            ) as task,
        ):
            task.delay.return_value.id = "task-id-1234"
            call_command(
                "retry_import_chunks", job.id, "--all-missing", stdout=StringIO()
            )

        assert task.delay.call_count == 1
        assert task.delay.call_args.kwargs["chunk_id"] == f"{job.id}_chunk_0"

    def test_reopens_failed_chunk_exactly_once(self):
        job = _job(total_chunks=1, chunks_completed=0, chunks_failed=1)
        fake = FakeRedis(
            keys=[f"{IMPORT_CHUNK_PREFIX}{job.id}_chunk_0"],
            values={get_import_chunk_key(f"{job.id}_chunk_0"): "payload"},
            states={f"import:chunk_state:{job.id}": {"0": "failed"}},
        )
        cache = make_cache(fake)

        with (
            patch(
                "core.management.commands.retry_import_chunks.RedisDecisionCache",
                return_value=cache,
            ),
            patch(
                "core.management.commands.retry_import_chunks.store_decisions_from_redis"
            ) as task,
        ):
            task.delay.return_value.id = "task-id-1234"
            call_command(
                "retry_import_chunks", job.id, "--all-missing", stdout=StringIO()
            )
            job.refresh_from_db()
            assert job.chunks_failed == 0
            assert cache.get_chunk_state(job.id, 0) is None

            # A later run must not reopen the already-reopened chunk.
            call_command(
                "retry_import_chunks", job.id, "--all-missing", stdout=StringIO()
            )
            job.refresh_from_db()
            assert job.chunks_failed == 0
