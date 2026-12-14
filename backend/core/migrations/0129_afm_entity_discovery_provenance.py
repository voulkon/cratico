from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models

import django.db.models.deletion


class Migration(migrations.Migration):
    """Record how an ``AFMEntity`` was first discovered.

    Both columns are nullable with no default and no backfill: a null reads as
    "unknown / pre-existing".  The partial indexes are built concurrently so
    the large entity table stays writable.
    """

    atomic = False

    dependencies = [
        ("core", "0128_decisionhealthcheck_index_cleanup"),
    ]

    operations = [
        migrations.AddField(
            model_name="afmentity",
            name="discovery_source",
            field=models.CharField(max_length=32, null=True, blank=True),
        ),
        migrations.AddField(
            model_name="afmentity",
            name="first_discovered_decision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="discovered_afm_entities",
                to="core.decision",
            ),
        ),
        AddIndexConcurrently(
            model_name="afmentity",
            index=models.Index(
                fields=["discovery_source"],
                name="core_afment_disc_src_partial",
                condition=models.Q(discovery_source__isnull=False),
            ),
        ),
        AddIndexConcurrently(
            model_name="afmentity",
            index=models.Index(
                fields=["first_discovered_decision"],
                name="core_afment_first_disc_partial",
                condition=models.Q(first_discovered_decision__isnull=False),
            ),
        ),
    ]
