from django.contrib.postgres.operations import RemoveIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    """Drop six ``core_decision`` indexes with no query-path readers.

    Counters are lifetime values from ``pg_stat_user_indexes`` (this database
    has never had ``stats_reset``), against a table whose primary key records
    27.6M scans. Each index below records 0 scans:

    * ``financial_year`` — only projected for display; never filtered or
      sorted. Year grouping reads ``core_decisionamountsummary``.
    * ``ada … _like`` and ``status … _like`` — ``varchar_pattern_ops``
      companions. ``ada`` searches use equality / ``IN`` / range or
      ``icontains`` (which cannot use a btree); ``status`` is a fixed choice
      set. Neither has a ``startswith`` reader.
    * ``core_decision_created_idx`` — an untracked duplicate of the Meta
      ``created_at`` index (``core_decisi_created_980735_idx``, 60 scans).
    * ``(organization, issue_date_month)`` and ``(organization,
      issue_date_year)`` — no org-scoped month/year query. The admin year
      summary reads ``DateCoverage``; entity charts read the amount-summary
      table.

    Unlinking an index does not scan or rewrite the table. Concurrent drops
    avoid the ``ACCESS EXCLUSIVE`` lock a plain ``DROP INDEX`` would take.
    """

    atomic = False

    dependencies = [
        ("core", "0117_remove_dead_decision_financial_indexes"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decision_financial_year_1218273e"
            ],
            reverse_sql=[
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decision_financial_year_1218273e "
                "ON core_decision (financial_year)"
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="decision",
                    name="financial_year",
                    field=models.IntegerField(
                        blank=True,
                        help_text=("Extracted from extraFieldValues.financialYear"),
                        null=True,
                        verbose_name="Financial Year",
                    ),
                )
            ],
        ),
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS " "core_decision_ada_9abafbae_like",
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decision_status_10e3701a_like",
                "DROP INDEX CONCURRENTLY IF EXISTS core_decision_created_idx",
            ],
            reverse_sql=[
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decision_ada_9abafbae_like "
                "ON core_decision (ada varchar_pattern_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decision_status_10e3701a_like "
                "ON core_decision (status varchar_pattern_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decision_created_idx ON core_decision (created_at)",
            ],
        ),
        RemoveIndexConcurrently(
            model_name="decision",
            name="core_decisi_organiz_42e7d6_idx",
        ),
        RemoveIndexConcurrently(
            model_name="decision",
            name="core_decisi_organiz_e31958_idx",
        ),
    ]
