from django.db import migrations, models


class Migration(migrations.Migration):
    """Add the immutable predicate/group columns to the amount summaries.

    The bare satellite (``decision_id`` PK + ``total_amount``) repeated the
    amount table's mistake: the org aggregate cannot filter it by
    ``organization_id``, so it was forced into a full scan or ~316k random PK
    probes. These denormalized copies let the organization aggregate drive from
    ``core_das_org_day_idx`` instead of ``core_decision``. The index leads with
    ``organization_id`` then ``issue_date_day`` so one index serves the
    day/month/year groupings and the ``issue_date_day`` date-range filter. The
    columns are written once at insert and never updated, and the index
    excludes ``total_amount``, so amount deltas stay HOT.

    Additive on purpose: migration ``0110`` is already applied in lower
    environments, so this ships as a new migration rather than an in-place
    edit. Both summary tables are empty (no backfill / init triggers yet), so
    the non-null ``entity_id`` needs no default.
    """

    dependencies = [
        ("core", "0112_remove_duplicate_decision_indexes"),
    ]

    operations = [
        migrations.AddField(
            model_name="decisionamountsummary",
            name="organization_id",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="decisionamountsummary",
            name="issue_date_day",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="decisionamountsummary",
            name="issue_date_month",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="decisionamountsummary",
            name="issue_date_year",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="relationshipamountsummary",
            name="organization_id",
            field=models.CharField(blank=True, max_length=255, null=True),
        ),
        migrations.AddField(
            model_name="relationshipamountsummary",
            name="entity_id",
            field=models.BigIntegerField(),
        ),
        migrations.AddIndex(
            model_name="decisionamountsummary",
            index=models.Index(
                fields=["organization_id", "issue_date_day"],
                name="core_das_org_day_idx",
            ),
        ),
    ]
