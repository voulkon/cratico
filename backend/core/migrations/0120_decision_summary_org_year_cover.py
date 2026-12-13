from django.db import migrations, models


class Migration(migrations.Migration):
    """Cover the unbounded organization year chart from the summary table.

    The date-range endpoint has no date filter on first load. For a large
    organization this grouped by ``issue_date_year`` and read the summary heap
    for every row because ``core_das_org_day_idx`` does not carry
    ``total_amount``. The covering year index keeps the plan index-only.

    ``IF NOT EXISTS`` makes this safe to prebuild on a live database and then
    let the deployment's startup ``migrate`` record it.
    """

    atomic = False

    dependencies = [
        ("core", "0119_drop_duplicate_and_pattern_indexes"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddIndex(
                    model_name="decisionamountsummary",
                    index=models.Index(
                        fields=["organization_id", "issue_date_year"],
                        name="core_das_org_year_idx",
                        include=["total_amount"],
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    sql=(
                        'CREATE INDEX CONCURRENTLY IF NOT EXISTS '
                        '"core_das_org_year_idx" '
                        'ON "core_decisionamountsummary" '
                        '("organization_id", "issue_date_year") '
                        'INCLUDE ("total_amount");'
                    ),
                    reverse_sql=(
                        'DROP INDEX CONCURRENTLY IF EXISTS '
                        '"core_das_org_year_idx";'
                    ),
                ),
            ],
        ),
    ]
