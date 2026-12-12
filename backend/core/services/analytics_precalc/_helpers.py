"""
Shared helpers for analytics pre-calculation.

Used by all domain modules to convert dates into timezone-aware
datetimes and access the shared response cache.
"""

import contextlib
import os
from datetime import date, datetime

from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

from core.services.response_cache_service import response_cache

__all__ = [
    "_make_aware_start",
    "_make_aware_end",
    "_validate_dates",
    "parse_date",
    "response_cache",
    "extended_statement_timeout",
]

# The application role carries a 30s ``statement_timeout`` (migration 0101).
# The yearly analytics windows are the only warmup queries heavy enough to
# cross it; the role-level 30s ceiling stays in place for web requests, and the
# warm path raises it only for the duration of each query.
#
# Warm queries also disable parallel workers by default.  A parallel worker that
# is OOM-killed (signal 9) makes the whole cluster reinitialize — the exact
# failure mode seen on 2026-12-12 — and parallel hash/sort multiplies peak
# memory.  Serial + ``work_mem`` spilling bounds it instead.  The warm path is
# background work, so the extra wall time is acceptable.
WARM_STATEMENT_TIMEOUT_ENV = "ANALYTICS_WARM_STATEMENT_TIMEOUT"
DEFAULT_WARM_STATEMENT_TIMEOUT = "300s"
WARM_MAX_PARALLEL_WORKERS_ENV = "ANALYTICS_WARM_MAX_PARALLEL_WORKERS"
DEFAULT_WARM_MAX_PARALLEL_WORKERS = "0"


@contextlib.contextmanager
def extended_statement_timeout(timeout: str | None = None):
    """
    Bound a heavy warm query's time and memory.

    ``SET LOCAL`` is issued inside an explicit transaction so both overrides
    are scoped to this block: they cannot leak onto another client's connection
    under PgBouncer transaction pooling (unlike a plain ``SET``), and the role
    defaults apply again as soon as the block exits.

    - ``statement_timeout``: default 300s, override with
      ``ANALYTICS_WARM_STATEMENT_TIMEOUT`` ('0' disables).
    - ``max_parallel_workers_per_gather``: default 0 (serial, spillable),
      override with ``ANALYTICS_WARM_MAX_PARALLEL_WORKERS``.

    No-op on non-PostgreSQL backends (tests).
    """
    if connection.vendor != "postgresql":
        yield
        return

    value = (
        timeout
        or os.environ.get(
            WARM_STATEMENT_TIMEOUT_ENV, DEFAULT_WARM_STATEMENT_TIMEOUT
        )
    ).strip()
    if value.lower() in ("", "0", "0s", "off", "none"):
        yield
        return

    try:
        parallel_workers = int(
            os.environ.get(
                WARM_MAX_PARALLEL_WORKERS_ENV,
                DEFAULT_WARM_MAX_PARALLEL_WORKERS,
            ).strip()
        )
    except ValueError:
        parallel_workers = int(DEFAULT_WARM_MAX_PARALLEL_WORKERS)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = %s", [value])
            cursor.execute(
                "SET LOCAL max_parallel_workers_per_gather = %s",
                [str(max(parallel_workers, 0))],
            )
        yield


def _make_aware_start(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, datetime.min.time()))


def _make_aware_end(d: date) -> datetime:
    return timezone.make_aware(datetime.combine(d, datetime.max.time()))


def _validate_dates(start_date_str: str, end_date_str: str, caller: str) -> None:
    """Raise ValueError if either date string fails to parse."""
    if not parse_date(start_date_str) or not parse_date(end_date_str):
        raise ValueError(
            f"{caller}: invalid date strings "
            f"({start_date_str!r}, {end_date_str!r})"
        )
