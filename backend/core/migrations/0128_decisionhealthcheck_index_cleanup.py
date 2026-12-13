from django.contrib.postgres.operations import (
    AddIndexConcurrently,
    RemoveIndexConcurrently,
)
from django.db import migrations, models


class Migration(migrations.Migration):
    """Replace the three boolean health indexes with one partial index.

    ``has_errors`` and ``has_warnings`` each carry an implicit
    ``db_index`` index and are also the leading/trailing columns of the Meta
    ``(has_errors, has_warnings)`` index, so PostgreSQL maintains three
    full-table indexes for two low-cardinality booleans. The admin and the
    refresh task only ever read problem rows, so a partial index keyed by
    ``last_checked_at`` is enough.

    Drops are concurrent, and the build is concurrent, so the 22M-row table
    stays writable. Per-table autovacuum settings replace the defaults that let
    dead tuples accumulate on this update-heavy table.

    ``SET statement_timeout = 0`` applies to this migration session because a
    concurrent build or drop on this table outlives the production timeout.
    """

    atomic = False

    dependencies = [
        ("core", "0127_relationship_summary_day_index"),
    ]

    operations = [
        migrations.RunSQL(
            sql="SET statement_timeout = 0;",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            sql=[
                "ALTER TABLE core_decisionhealthcheck SET ("
                "fillfactor = 80, "
                "autovacuum_vacuum_scale_factor = 0.02, "
                "autovacuum_vacuum_cost_limit = 2000, "
                "autovacuum_analyze_scale_factor = 0.05)"
            ],
            reverse_sql=[
                "ALTER TABLE core_decisionhealthcheck RESET ("
                "fillfactor, "
                "autovacuum_vacuum_scale_factor, "
                "autovacuum_vacuum_cost_limit, "
                "autovacuum_analyze_scale_factor)"
            ],
        ),
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decisionhealthcheck_has_errors_5432f66d"
            ],
            reverse_sql=[
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decisionhealthcheck_has_errors_5432f66d "
                "ON core_decisionhealthcheck (has_errors)"
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="decisionhealthcheck",
                    name="has_errors",
                    field=models.BooleanField(
                        default=False,
                        help_text="True if any component has ERROR status",
                    ),
                )
            ],
        ),
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decisionhealthcheck_has_warnings_9b7c970b"
            ],
            reverse_sql=[
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decisionhealthcheck_has_warnings_9b7c970b "
                "ON core_decisionhealthcheck (has_warnings)"
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="decisionhealthcheck",
                    name="has_warnings",
                    field=models.BooleanField(
                        default=False,
                        help_text="True if any component has WARNING status",
                    ),
                )
            ],
        ),
        RemoveIndexConcurrently(
            model_name="decisionhealthcheck",
            name="core_decisi_has_err_085414_idx",
        ),
        AddIndexConcurrently(
            model_name="decisionhealthcheck",
            index=models.Index(
                fields=["last_checked_at"],
                name="dch_problems_idx",
                condition=models.Q(has_errors=True) | models.Q(has_warnings=True),
            ),
        ),
    ]
