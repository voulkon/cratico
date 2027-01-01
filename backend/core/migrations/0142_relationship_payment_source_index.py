from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    """Partial date index for the payment rollup refresh source query.

    ``refresh_payment_summaries`` reads one date window at a time from
    ``RelationshipAmountSummary``.  The existing indexes lead with
    ``organization_id``, so a date-only filter would seq scan the whole summary
    table on every import.  The partial index covers only Β.2.2 rows and
    includes the rollup columns.

    Build concurrently so the summary table stays writable.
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
        AddIndexConcurrently(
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
    ]
