"""
Chunk-level recovery for import jobs.

Two independent failure modes are handled here:

1. **Surviving payloads** — a chunk task was lost but its Redis payload
   still exists.  The chunk is redispatched with at-least-once semantics.
2. **Lost payloads** — the payload is gone (consumed by a task that never
   reported, or expired).  The chunk is recorded as failed so the job can
   reach a terminal state instead of blocking the import queue forever.

The DB chunk counters are never trusted as the source of truth: per-chunk
outcomes recorded by :class:`RedisDecisionCache` are reconciled into them.
"""

import os
import time
from typing import Any, Dict, List, Optional

from core.models.import_jobs import ImportJob
from core.services.redis_decision_cache import RedisDecisionCache, parse_chunk_index
from loguru import logger

# A repaired job must not re-create the original connection storm.  Stagger
# redispatches and cap how many chunks one watchdog tick hands out per job;
# the next tick continues the remainder.
CHUNK_REDISPATCH_MAX_PER_JOB = 50
CHUNK_REDISPATCH_STAGGER_SECONDS = 0.5
CHUNK_REDISPATCH_MAX_DELAY_SECONDS = 60.0

# A dispatched chunk is given this long to finish before the watchdog treats
# it as lost and redispatches it.  Must be longer than a normal chunk run.
CHUNK_DISPATCH_LEASE_SECONDS = 1800


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _redispatch_max_per_job() -> int:
    return max(1, _env_int("IMPORT_CHUNK_REDISPATCH_MAX", CHUNK_REDISPATCH_MAX_PER_JOB))


def _dispatch_lease_seconds() -> int:
    return max(
        1,
        _env_int("IMPORT_CHUNK_DISPATCH_LEASE_SECONDS", CHUNK_DISPATCH_LEASE_SECONDS),
    )


class ImportChunkRecoveryService:
    """Inspect and repair a job whose chunk counters are not advancing."""

    def __init__(self, cache: Optional[RedisDecisionCache] = None):
        self.cache = cache or RedisDecisionCache()

    def inspect_job(self, job: ImportJob) -> Dict[str, Any]:
        """Return the recoverability picture without changing anything."""
        total = job.total_chunks
        missing = total - job.chunks_completed - job.chunks_failed
        if total <= 0 or missing <= 0:
            return {
                "job_id": job.id,
                "missing": max(missing, 0),
                "recoverable": [],
                "in_flight": [],
                "lost": [],
                "accounted": {},
            }

        states = self.cache.get_job_chunk_states(job.id)
        chunk_ids = self.cache.list_job_chunk_ids(job.id)
        key_indexes = {
            index
            for index in (parse_chunk_index(chunk_id) for chunk_id in chunk_ids)
            if index is not None and 0 <= index < total
        }

        reported = job.chunks_completed + job.chunks_failed

        # Jobs created before per-chunk state existed have an empty hash even
        # though most chunks are already counted.  Never infer that every
        # unrecorded index is lost: the counter gap is the only trustworthy
        # number of missing chunks.  Recorded-but-uncounted chunks (a worker
        # died between the Redis write and the DB update) reduce the gap
        # without needing action.
        recorded_unreported = max(0, len(states) - reported)

        pending_indexes = sorted(index for index in key_indexes if index not in states)
        dispatched = self.cache.get_job_chunk_dispatched(job.id)
        now = time.time()
        lease = _dispatch_lease_seconds()
        in_flight = [
            index
            for index in pending_indexes
            if index in dispatched and (now - dispatched[index]) < lease
        ]
        in_flight_set = set(in_flight)
        recoverable_budget = max(0, missing - len(in_flight))
        recoverable = [
            index for index in pending_indexes if index not in in_flight_set
        ][:recoverable_budget]

        lost_candidates = [
            index
            for index in range(total)
            if index not in states and index not in key_indexes
        ]
        lost_count = max(
            0,
            missing - len(recoverable) - len(in_flight) - recorded_unreported,
        )
        lost = lost_candidates[:lost_count]

        return {
            "job_id": job.id,
            "missing": missing,
            "reported": reported,
            "recorded_unreported": recorded_unreported,
            "recoverable": recoverable,
            "in_flight": in_flight,
            "lost": lost,
            "accounted": states,
        }

    def recover_job(self, job: ImportJob, dispatch: bool = True) -> Dict[str, Any]:
        """Repair one job: redispatch survivors, account for lost chunks.

        Returns a summary suitable for logging and admin messages.
        """
        snapshot = self.inspect_job(job)
        if snapshot["missing"] <= 0:
            return {
                "status": "ok",
                "job_id": job.id,
                "missing": 0,
                "dispatched": [],
                "in_flight": [],
            }

        recoverable: List[int] = snapshot["recoverable"]
        in_flight: List[int] = snapshot.get("in_flight", [])
        lost: List[int] = snapshot["lost"]

        # Account for payloads that can never be recovered.  Recording the
        # failure in the chunk-state hash (not incrementing per chunk) keeps
        # this idempotent when the watchdog runs again.
        newly_lost = 0
        for index in lost:
            if self.cache.mark_chunk_state(job.id, index, "failed"):
                newly_lost += 1

        # Nothing to redispatch, no in-flight chunk left, and at least one
        # payload is gone: close the job with an explicit reason before
        # reconciling counters.  This keeps the failure visible instead of
        # silently becoming a normal completion.
        if newly_lost and not recoverable and not in_flight:
            reason = (
                f"Chunk watchdog: {len(lost)} chunk(s) have no recoverable "
                f"payload in Redis"
            )
            status = job.mark_chunks_abandoned(reason)
            states = self.cache.get_job_chunk_states(job.id)
            job.reconcile_chunk_counters(
                completed=sum(
                    1 for outcome in states.values() if outcome == "completed"
                ),
                failed=sum(1 for outcome in states.values() if outcome == "failed"),
            )
            job.refresh_from_db()
            logger.error(
                f"IMPORT_ALERT ImportChunkRecovery: Job #{job.id} abandoned as "
                f"{status}: {reason}"
            )
            return {
                "status": "abandoned",
                "job_id": job.id,
                "terminal_status": status,
                "lost": lost,
                "newly_lost": newly_lost,
            }

        if newly_lost:
            # Make the loss visible in the counters immediately; the job still
            # cannot finalise while recoverable or in-flight chunks remain.
            states = self.cache.get_job_chunk_states(job.id)
            job.reconcile_chunk_counters(
                completed=sum(
                    1 for outcome in states.values() if outcome == "completed"
                ),
                failed=sum(1 for outcome in states.values() if outcome == "failed"),
            )
            job.refresh_from_db()

        dispatched_chunk_ids: List[str] = []

        if recoverable and dispatch:
            to_dispatch = recoverable[:_redispatch_max_per_job()]

            from core.tasks.tasks_decisions_import import store_decisions_from_redis

            # Selection excludes chunks dispatched within the lease window, so
            # each tick advances to new chunks without repeating in-flight work.
            # last_progress_at is intentionally untouched: only a completed or
            # failed chunk may reset the stall clock.
            now = time.time()
            for position, index in enumerate(to_dispatch):
                chunk_id = f"{job.id}_chunk_{index}"
                delay_seconds = min(
                    position * CHUNK_REDISPATCH_STAGGER_SECONDS,
                    CHUNK_REDISPATCH_MAX_DELAY_SECONDS,
                )
                store_decisions_from_redis.delay(
                    chunk_id=chunk_id,
                    job_id=job.id,
                    delay_seconds=delay_seconds,
                )
                self.cache.mark_chunk_dispatched(job.id, index, now)
                dispatched_chunk_ids.append(chunk_id)

            logger.warning(
                f"IMPORT_ALERT ImportChunkRecovery: Job #{job.id} redispatched "
                f"{len(dispatched_chunk_ids)}/{len(recoverable)} surviving chunks "
                f"({len(in_flight)} in flight, {len(lost)} lost, "
                f"{job.chunks_completed + job.chunks_failed}"
                f"/{job.total_chunks} reported)"
            )
            return {
                "status": "redispatched",
                "job_id": job.id,
                "dispatched": dispatched_chunk_ids,
                "remaining": len(recoverable) - len(to_dispatch),
                "in_flight": len(in_flight),
                "lost": lost,
                "newly_lost": newly_lost,
            }

        # Nothing to dispatch now, but chunks are still in flight within their
        # lease: wait for them instead of declaring the job abandoned.
        if in_flight:
            return {
                "status": "waiting",
                "job_id": job.id,
                "in_flight": len(in_flight),
                "recoverable": recoverable,
                "lost": lost,
                "newly_lost": newly_lost,
            }

        # Nothing left to dispatch.  Reconcile the counters from the recorded
        # outcomes; if the remaining chunks are still unaccounted for, the job
        # is wedged and must be closed so the queue advances.
        if recoverable and not dispatch:
            return {
                "status": "pending",
                "job_id": job.id,
                "recoverable": recoverable,
                "lost": lost,
                "newly_lost": newly_lost,
            }

        states = self.cache.get_job_chunk_states(job.id)
        completed = sum(1 for outcome in states.values() if outcome == "completed")
        failed = sum(1 for outcome in states.values() if outcome == "failed")
        job.reconcile_chunk_counters(completed=completed, failed=failed)
        job.refresh_from_db()

        if not job.is_complete:
            reason = (
                f"Chunk watchdog: {job.total_chunks - job.chunks_completed - job.chunks_failed} "
                f"chunk(s) have no recoverable payload in Redis"
            )
            status = job.mark_chunks_abandoned(reason)
            logger.error(
                f"IMPORT_ALERT ImportChunkRecovery: Job #{job.id} abandoned as "
                f"{status}: {reason}"
            )
            return {
                "status": "abandoned",
                "job_id": job.id,
                "terminal_status": status,
                "lost": lost,
                "newly_lost": newly_lost,
            }

        logger.warning(
            f"IMPORT_ALERT ImportChunkRecovery: Job #{job.id} counters reconciled "
            f"from chunk state ({completed} completed, {failed} failed)"
        )
        return {
            "status": "reconciled",
            "job_id": job.id,
            "completed": completed,
            "failed": failed,
            "newly_lost": newly_lost,
        }
