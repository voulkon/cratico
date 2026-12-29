from django.db import migrations


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0138_browse_afmentity_display_letter_index"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_org_label_trgm "
                "ON core_organization USING GIN (label gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_unit_label_trgm "
                "ON core_unit USING GIN (label gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_signer_last_name_trgm "
                "ON core_signer USING GIN (last_name gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_signer_first_name_trgm "
                "ON core_signer USING GIN (first_name gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_company_co_name_el_trgm "
                "ON companies USING GIN (co_name_el gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_company_co_names_en_trgm "
                "ON companies USING GIN ((co_names_en::text) gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_companyperson_name_trgm "
                "ON company_persons USING GIN (person_name gin_trgm_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_browse_afmentity_display_trgm "
                "ON core_afmentity USING GIN ("
                "(COALESCE(NULLIF(name, ''), 'AFM ' || afm)) gin_trgm_ops"
                ")",
            ],
            reverse_sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_org_label_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_unit_label_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_signer_last_name_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_signer_first_name_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_company_co_name_el_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_company_co_names_en_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_companyperson_name_trgm",
                "DROP INDEX CONCURRENTLY IF EXISTS idx_browse_afmentity_display_trgm",
            ],
        ),
    ]
