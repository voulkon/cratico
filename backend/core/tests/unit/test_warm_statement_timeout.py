"""Tests for the warm-path statement-timeout override.

The yearly analytics warm queries exceed the application role's 30s
``statement_timeout`` (migration 0101), so the warm path raises the ceiling for
the duration of each query with a transaction-scoped ``SET LOCAL``.  These tests
pin the two behaviours that keep the override safe: it is a no-op off
PostgreSQL, and on PostgreSQL it actually raises ``statement_timeout``.
"""

import pytest

from core.services.analytics_precalc._helpers import extended_statement_timeout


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
    from django.db import connection

    with extended_statement_timeout("300s"):
        with connection.cursor() as cursor:
            # pg_settings reports the session value in milliseconds, avoiding
            # GUC display-unit normalisation (e.g. 300s vs 5min).
            cursor.execute(
                "SELECT setting FROM pg_settings WHERE name = 'statement_timeout'"
            )
            assert cursor.fetchone()[0] == "300000"
