from django.db import migrations


class Migration(migrations.Migration):
    """Create the parent-init triggers for the amount summaries.

    Every new ``Decision`` / ``DecisionEntityRelationship`` gets a zero summary
    row in the same transaction, so the delta trigger (Task 06) always has a row
    to update. The rows are additive and idempotent: ``ON CONFLICT DO NOTHING``
    leaves an explicitly created summary untouched.

    The immutable predicate/group columns are populated here, once, from the
    parent. For relationships ``organization_id`` comes from the parent decision
    because the relationship itself has no organization column.
    """

    dependencies = [
        ("core", "0114_relationship_amount_summary_org_entity_index"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION core_init_decision_amount_summary()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                INSERT INTO core_decisionamountsummary
                    (decision_id, total_amount, organization_id, issue_date_day,
                     issue_date_month, issue_date_year)
                VALUES
                    (NEW.id, 0, NEW.organization_id, NEW.issue_date_day,
                     NEW.issue_date_month, NEW.issue_date_year)
                ON CONFLICT (decision_id) DO NOTHING;
                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS core_decision_amount_summary_init
                ON core_decision;
            CREATE TRIGGER core_decision_amount_summary_init
            AFTER INSERT ON core_decision
            FOR EACH ROW EXECUTE FUNCTION core_init_decision_amount_summary();

            CREATE OR REPLACE FUNCTION core_init_relationship_amount_summary()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                INSERT INTO core_relationshipamountsummary
                    (relationship_id, total_amount, organization_id, entity_id)
                SELECT NEW.id, 0, d.organization_id, NEW.entity_id
                FROM core_decision d
                WHERE d.id = NEW.decision_id
                ON CONFLICT (relationship_id) DO NOTHING;
                RETURN NULL;
            END;
            $$;

            DROP TRIGGER IF EXISTS core_relationship_amount_summary_init
                ON core_decisionentityrelationship;
            CREATE TRIGGER core_relationship_amount_summary_init
            AFTER INSERT ON core_decisionentityrelationship
            FOR EACH ROW EXECUTE FUNCTION core_init_relationship_amount_summary();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS core_decision_amount_summary_init
                ON core_decision;
            DROP TRIGGER IF EXISTS core_relationship_amount_summary_init
                ON core_decisionentityrelationship;
            DROP FUNCTION IF EXISTS core_init_decision_amount_summary();
            DROP FUNCTION IF EXISTS core_init_relationship_amount_summary();
            """,
        ),
    ]
