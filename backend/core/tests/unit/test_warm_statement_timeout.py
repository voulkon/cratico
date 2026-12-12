"""Tests for the warm-query guard (timeout + serial execution).

The yearly analytics warm queries exceed the application role's 30s
``statement_timeout`` (migration 0101), so the warm path raises the ceiling for
the duration of each query with a transaction-scoped ``SET LOCAL``.  It also
disables parallel workers: a parallel worker that is OOM-killed makes the whole
cluster reinitialize, and serial execution spills to disk instead of multiplying
peak memory.

These tests pin the behaviours that keep the guard safe: it is a no-op off
PostgreSQL, and on PostgreSQL it actually applies both settings.
"""

import pytest

from core.services.analytics_precalc._helpers import extended_statement_timeout


def _pg_setting(name: str) -> str:
    """Read the current session value of a PostgreSQL GUC."""
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT setting FROM pg_settings WHERE name = %s", [name]
        )
        return cursor.fetchone()[0]


@pytest.mark.django_db
def test_context_manager_yields():
    """The block always executes, whether or not a SET LOCAL is issued."""
    ran = False
    with extended_statement_timeout("60s"):
        ran = True
    assert ran


@pytest.mark.requires_postgresql
@pytest.mark.django_db
def test_raises_statement_timeout_inside_block():
    with extended_statement_timeout("300s"):
        # pg_settings reports the session value in milliseconds, avoiding GUC
        # display-unit normalisation (e.g. 300s vs 5min).
        assert _pg_setting("statement_timeout") == "300000"


@pytest.mark.requires_postgresql
@pytest.mark.django_db
def test_disables_parallel_workers_inside_block():
    with extended_statement_timeout("300s"):
        assert _pg_setting("max_parallel_workers_per_gather") == "0"


@pytest.mark.requires_postgresql
@pytest.mark.django_db
def test_parallel_workers_env_override(monkeypatch):
    monkeypatch.setenv("ANALYTICS_WARM_MAX_PARALLEL_WORKERS", "2")
    with extended_statement_timeout("300s"):
        assert _pg_setting("max_parallel_workers_per_gather") == "2"
