from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    """Cover the unbounded organization year chart from the summary table.

    The date-range endpoint has no date filter on first load. For a large
    organization this grouped by ``issue_date_year`` and read the summary heap
    for every row because ``core_das_org_day_idx`` does not carry
    ``total_amount``. The covering year index keeps the plan index-only.
    """

    atomic = False

    dependencies = [
        ("core", "0119_drop_duplicate_and_pattern_indexes"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="decisionamountsummary",
            index=models.Index(
                fields=["organization_id", "issue_date_year"],
                name="core_das_org_year_idx",
                include=["total_amount"],
            ),
        ),
    ]
