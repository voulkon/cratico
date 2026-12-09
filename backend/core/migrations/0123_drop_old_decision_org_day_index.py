from django.contrib.postgres.operations import RemoveIndexConcurrently
from django.db import migrations


class Migration(migrations.Migration):
    """Remove the superseded non-covering org/day decision index.

    ``core_dec_org_day_cover_idx`` has the same key columns and additionally
    carries ``id`` / ``decision_type_id`` for index-only scans. Prebuild the
    covering index before applying this migration.
    """

    atomic = False

    dependencies = [
        ("core", "0122_decision_org_day_cover"),
    ]

    operations = [
        RemoveIndexConcurrently(
            model_name="decision",
            name="core_decisi_organiz_7b4cb8_idx",
        ),
    ]
