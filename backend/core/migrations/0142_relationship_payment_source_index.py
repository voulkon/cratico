from django.db import migrations, models


class Migration(migrations.Migration):
    """Idempotent partial date index for the payment rollup refresh source.

    ``refresh_payment_summaries`` reads one date window at a time from
    ``RelationshipAmountSummary``.  The existing indexes lead with
    ``organization_id``, so a date-only filter would seq scan the whole summary
    table on every import.  The partial index covers only Β.2.2 rows and
    includes the rollup columns.

    ``CREATE INDEX CONCURRENTLY IF NOT EXISTS`` lets production pre-build the
    index in a tmux session before this migration runs.  The entrypoint
    migration then records the state without rebuilding the index.
    """

    atomic = False

    dependencies = [
        ("core", "0141_payment_scope_summaries"),
    ]

    operations = [
        migrations.RunSQL(
            sql="SET statement_timeout = 0;",
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    sql=(
                        "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                        "core_ras_pay_day_src_idx "
                        "ON core_relationshipamountsummary (issue_date_day) "
                        "INCLUDE (organization_id, entity_id, total_amount) "
                        "WHERE decision_type_id = 'Β.2.2';"
                    ),
                    reverse_sql=(
                        "DROP INDEX CONCURRENTLY IF EXISTS "
                        "core_ras_pay_day_src_idx;"
                    ),
                ),
            ],
            state_operations=[
                migrations.AddIndex(
                    model_name="relationshipamountsummary",
                    index=models.Index(
                        fields=["issue_date_day"],
                        condition=models.Q(decision_type_id="Β.2.2"),
                        include=(
                            "organization_id",
                            "entity_id",
                            "total_amount",
                        ),
                        name="core_ras_pay_day_src_idx",
                    ),
                ),
            ],
        ),
    ]
