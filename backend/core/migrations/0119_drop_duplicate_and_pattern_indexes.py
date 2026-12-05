from django.contrib.postgres.operations import RemoveIndexConcurrently
from django.db import migrations


class Migration(migrations.Migration):
    """Drop duplicate Meta indexes and unused varchar pattern-ops indexes.

    ``pg_index`` exposes six exact duplicate pairs: a Meta ``Index`` shadows
    the implicit index that ``db_index=True`` / the FK already creates on the
    same column, same operator class, no predicate. The implicit twin is kept
    (it is recreated from the field flag), so only the Meta copy is dropped:

    * ``decisionhealthcheck.overall_status`` — 50 MB
    * ``decisionentityrelationship.decision`` — 13 MB
    * ``decisionentityrelationship.entity`` — 10 MB
    * ``decisionamountkae.kae`` — 5.4 MB
    * ``documentextraction.extraction_status`` — 5.2 MB
    * ``afmentityscore.fetch_priority`` — 3.7 MB

    A second implicit index, ``varchar_pattern_ops``, is created for every
    varchar column with ``db_index``/``unique``. It only helps case-sensitive
    prefix ``LIKE``; each column below is a fixed choice set with no prefix
    reader (0 lifetime scans, 5–50 MB each):

    * ``decisionhealthcheck.overall_status``
    * ``decisionclassification.detection_method``
    * ``decisionamountkae.kae``
    * ``documentextraction.extraction_status``

    Drops run concurrently so they do not take ``ACCESS EXCLUSIVE`` on the
    tables.
    """

    atomic = False

    dependencies = [
        ("core", "0118_drop_unused_decision_indexes"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decisionhealthcheck_overall_status_8327572c_like",
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decisionclassification_detection_method_e6feda5e_like",
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_decisionamountkae_kae_1816b5e5_like",
                "DROP INDEX CONCURRENTLY IF EXISTS "
                "core_documentextraction_extraction_status_57d11521_like",
            ],
            reverse_sql=[
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decisionhealthcheck_overall_status_8327572c_like "
                "ON core_decisionhealthcheck (overall_status varchar_pattern_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decisionclassification_detection_method_e6feda5e_like "
                "ON core_decisionclassification "
                "(detection_method varchar_pattern_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_decisionamountkae_kae_1816b5e5_like "
                "ON core_decisionamountkae (kae varchar_pattern_ops)",
                "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
                "core_documentextraction_extraction_status_57d11521_like "
                "ON core_documentextraction (extraction_status varchar_pattern_ops)",
            ],
        ),
        RemoveIndexConcurrently(
            model_name="decisionhealthcheck",
            name="core_decisi_overall_23e59b_idx",
        ),
        RemoveIndexConcurrently(
            model_name="decisionentityrelationship",
            name="core_decisi_decisio_6163ec_idx",
        ),
        RemoveIndexConcurrently(
            model_name="decisionentityrelationship",
            name="core_decisi_entity__7f1f39_idx",
        ),
        RemoveIndexConcurrently(
            model_name="decisionamountkae",
            name="core_decisi_kae_00f017_idx",
        ),
        RemoveIndexConcurrently(
            model_name="documentextraction",
            name="core_docume_extract_5ec532_idx",
        ),
        RemoveIndexConcurrently(
            model_name="afmentityscore",
            name="core_afment_fetch_p_28e769_idx",
        ),
    ]
