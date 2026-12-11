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
WARM_STATEMENT_TIMEOUT_ENV = "ANALYTICS_WARM_STATEMENT_TIMEOUT"
DEFAULT_WARM_STATEMENT_TIMEOUT = "300s"


@contextlib.contextmanager
def extended_statement_timeout(timeout: str | None = None):
    """
    Raise the DB ``statement_timeout`` for a heavy warm query.

    ``SET LOCAL`` is issued inside an explicit transaction so the override is
    scoped to this block: it cannot leak onto another client's connection under
    PgBouncer transaction pooling (unlike a plain ``SET``), and the role default
    applies again as soon as the block exits.

    Override the ceiling with ``ANALYTICS_WARM_STATEMENT_TIMEOUT`` (e.g. 300s,
    5min; '0' disables). No-op on non-PostgreSQL backends (tests).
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

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = %s", [value])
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
