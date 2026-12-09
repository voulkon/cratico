from django.db import migrations, models


class Migration(migrations.Migration):
    """Cover organization date-window decision reads.

    Decision lists, decision-type groups, and top-counterpart queries filter
    ``core_decision`` on ``(organization_id, issue_date_day)`` and only need
    ``id`` / ``decision_type_id``. The existing index fetches the heap for every
    row; this covering index keeps those plans index-only.

    ``IF NOT EXISTS`` allows prebuilding the index before deployment.
    """

    atomic = False

    dependencies = [
        ("core", "0121_decision_summary_org_day_cover"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddIndex(
                    model_name="decision",
                    index=models.Index(
                        fields=["organization", "issue_date_day"],
                        name="core_dec_org_day_cover_idx",
                        include=["id", "decision_type"],
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql=(
                        'CREATE INDEX CONCURRENTLY IF NOT EXISTS '
                        '"core_dec_org_day_cover_idx" '
                        'ON "core_decision" '
                        '("organization_id", "issue_date_day") '
                        'INCLUDE ("id", "decision_type_id");'
                    ),
                    reverse_sql=(
                        'DROP INDEX CONCURRENTLY IF EXISTS '
                        '"core_dec_org_day_cover_idx";'
                    ),
                ),
            ],
        ),
    ]
