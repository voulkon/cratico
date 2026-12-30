from django.db import migrations


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0137_missing_entity"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_afmentity_first_letter",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_afmentity_display_letter "
                "ON core_afmentity ("
                "UPPER(immutable_unaccent("
                "LEFT(COALESCE(NULLIF(name, ''), 'AFM ' || afm), 1)"
                "))"
                ")",
            ],
            reverse_sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_afmentity_display_letter",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_afmentity_first_letter "
                "ON core_afmentity (UPPER(immutable_unaccent(LEFT(name, 1))))",
            ],
        ),
    ]
