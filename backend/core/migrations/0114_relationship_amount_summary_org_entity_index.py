from django.db import migrations, models


class Migration(migrations.Migration):
    """Index the relationship summary for counterpart aggregates.

    The dominant counterpart shape is "top counterparts for an organization":
    filter ``organization_id``, group by ``entity_id``. An additive migration
    (``0113`` is already applied in lower environments). The columns are
    immutable, so the index never changes on a ``total_amount`` delta and
    updates stay HOT.
    """

    dependencies = [
        ("core", "0113_amount_summary_predicate_columns"),
    ]

    operations = [
        migrations.AddIndex(
            model_name="relationshipamountsummary",
            index=models.Index(
                fields=["organization_id", "entity_id"],
                name="core_ras_org_entity_idx",
            ),
        ),
    ]
