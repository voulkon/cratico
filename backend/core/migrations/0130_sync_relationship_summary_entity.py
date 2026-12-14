from django.db import migrations


class Migration(migrations.Migration):
    """Keep ``RelationshipAmountSummary.entity_id`` in sync with the live row.

    Counterpart recovery repoints an existing ``DecisionEntityRelationship``
    row to the AFM read from the document.  The summary's denormalized
    ``entity_id`` was written only at insert, so it kept pointing at the old
    self entity and left both the old and new counterpart aggregates wrong.
    The trigger copies the new entity id whenever the relationship is
    re-pointed; the amount totals are already handled by the ``0116`` delta
    trigger.
    """

    dependencies = [
        ("core", "0129_afm_entity_discovery_provenance"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION core_sync_relationship_summary_entity()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.entity_id IS DISTINCT FROM OLD.entity_id THEN
                    UPDATE core_relationshipamountsummary
                       SET entity_id = NEW.entity_id
                     WHERE relationship_id = NEW.id;
                END IF;
                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS core_decisionentityrelationship_sync_entity
                ON core_decisionentityrelationship;
            CREATE TRIGGER core_decisionentityrelationship_sync_entity
            AFTER UPDATE OF entity_id ON core_decisionentityrelationship
            FOR EACH ROW EXECUTE FUNCTION core_sync_relationship_summary_entity();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS core_decisionentityrelationship_sync_entity
                ON core_decisionentityrelationship;
            DROP FUNCTION IF EXISTS core_sync_relationship_summary_entity();
            """,
        ),
    ]
