from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    """Cover date-bounded organization charts.

    The date-range endpoint groups by month for 32 days–5 years and by day for
    shorter windows, always filtering ``issue_date_day``. ``core_das_org_day_idx``
    carries only the filter columns, so those groups still fetch the summary
    heap. This covering index keeps the bounded month/day plans index-only.
    """

    atomic = False

    dependencies = [
        ("core", "0120_decision_summary_org_year_cover"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="decisionamountsummary",
            index=models.Index(
                fields=["organization_id", "issue_date_day"],
                name="core_das_org_day_cover_idx",
                include=[
                    "issue_date_month",
                    "issue_date_year",
                    "total_amount",
                ],
            ),
        ),
    ]
