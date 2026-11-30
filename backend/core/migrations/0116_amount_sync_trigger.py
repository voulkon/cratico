from django.db import migrations


class Migration(migrations.Migration):
    """Keep the amount summaries in sync with ``core_decisionamountfield``.

    One row-level trigger on the amount table applies the D1 canonical delta to
    the decision summary and, when the row is linked, to the relationship
    summary. Triggers are used instead of Django signals because the writers
    that change amounts use ``bulk_update``, ``QuerySet.update()`` and raw SQL,
    which bypass signals.

    The trigger never writes the summary tables through application code, so
    the summary tables themselves stay trigger-free (Task 06 / §5.3).
    """

    dependencies = [
        ("core", "0115_amount_summary_init_triggers"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION core_sync_amount_summary()
            RETURNS trigger LANGUAGE plpgsql AS $$
            DECLARE
                old_eff numeric := 0;
                new_eff numeric := 0;
            BEGIN
                IF TG_OP <> 'INSERT' THEN
                    old_eff := CASE
                        WHEN OLD.invalid_amount_reason IS NULL
                         AND OLD.parent_key_path NOT LIKE 'amountWithKae%'
                        THEN COALESCE(OLD.verified_amount, OLD.amount, 0)
                        ELSE 0
                    END;
                END IF;

                IF TG_OP <> 'DELETE' THEN
                    new_eff := CASE
                        WHEN NEW.invalid_amount_reason IS NULL
                         AND NEW.parent_key_path NOT LIKE 'amountWithKae%'
                        THEN COALESCE(NEW.verified_amount, NEW.amount, 0)
                        ELSE 0
                    END;
                END IF;

                IF TG_OP = 'INSERT' THEN
                    IF new_eff <> 0 THEN
                        UPDATE core_decisionamountsummary
                           SET total_amount = total_amount + new_eff
                         WHERE decision_id = NEW.decision_id;
                    END IF;
                    IF NEW.associated_relationship_id IS NOT NULL
                       AND new_eff <> 0 THEN
                        UPDATE core_relationshipamountsummary
                           SET total_amount = total_amount + new_eff
                         WHERE relationship_id = NEW.associated_relationship_id;
                    END IF;

                ELSIF TG_OP = 'DELETE' THEN
                    IF old_eff <> 0 THEN
                        UPDATE core_decisionamountsummary
                           SET total_amount = total_amount - old_eff
                         WHERE decision_id = OLD.decision_id;
                    END IF;
                    IF OLD.associated_relationship_id IS NOT NULL
                       AND old_eff <> 0 THEN
                        UPDATE core_relationshipamountsummary
                           SET total_amount = total_amount - old_eff
                         WHERE relationship_id = OLD.associated_relationship_id;
                    END IF;

                ELSE
                    IF OLD.decision_id IS DISTINCT FROM NEW.decision_id THEN
                        IF old_eff <> 0 THEN
                            UPDATE core_decisionamountsummary
                               SET total_amount = total_amount - old_eff
                             WHERE decision_id = OLD.decision_id;
                        END IF;
                        IF new_eff <> 0 THEN
                            UPDATE core_decisionamountsummary
                               SET total_amount = total_amount + new_eff
                             WHERE decision_id = NEW.decision_id;
                        END IF;
                    ELSIF new_eff <> old_eff THEN
                        UPDATE core_decisionamountsummary
                           SET total_amount = total_amount + (new_eff - old_eff)
                         WHERE decision_id = NEW.decision_id;
                    END IF;

                    IF OLD.associated_relationship_id
                       IS DISTINCT FROM NEW.associated_relationship_id THEN
                        IF OLD.associated_relationship_id IS NOT NULL
                           AND old_eff <> 0 THEN
                            UPDATE core_relationshipamountsummary
                               SET total_amount = total_amount - old_eff
                             WHERE relationship_id = OLD.associated_relationship_id;
                        END IF;
                        IF NEW.associated_relationship_id IS NOT NULL
                           AND new_eff <> 0 THEN
                            UPDATE core_relationshipamountsummary
                               SET total_amount = total_amount + new_eff
                             WHERE relationship_id = NEW.associated_relationship_id;
                        END IF;
                    ELSIF NEW.associated_relationship_id IS NOT NULL
                          AND new_eff <> old_eff THEN
                        UPDATE core_relationshipamountsummary
                           SET total_amount = total_amount + (new_eff - old_eff)
                         WHERE relationship_id = NEW.associated_relationship_id;
                    END IF;
                END IF;

                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS core_decisionamountfield_sync_summary
                ON core_decisionamountfield;
            CREATE TRIGGER core_decisionamountfield_sync_summary
            AFTER INSERT OR UPDATE OR DELETE
            ON core_decisionamountfield
            FOR EACH ROW EXECUTE FUNCTION core_sync_amount_summary();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS core_decisionamountfield_sync_summary
                ON core_decisionamountfield;
            DROP FUNCTION IF EXISTS core_sync_amount_summary();
            """,
        ),
    ]
