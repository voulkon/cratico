from django.db import migrations, models


class Migration(migrations.Migration):
    """Drop the two discovery-source indexes without locking ``core_decision``.

    The field-level ``db_index=False`` keeps ``makemigrations`` from recreating
    them; the ``RunSQL`` performs the concurrent physical drop. Neither index
    has a product reader (Task 15, §14.4).
    """

    atomic = False

    dependencies = [
        ("core", "0110_amount_summaries"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "DROP INDEX CONCURRENTLY IF EXISTS core_decision_first_discovery_source_35da5bb1",
                "DROP INDEX CONCURRENTLY IF EXISTS core_decision_first_discovery_source_35da5bb1_like",
            ],
            reverse_sql=migrations.RunSQL.noop,
            state_operations=[
                migrations.AlterField(
                    model_name="decision",
                    name="first_discovery_source",
                    field=models.CharField(
                        blank=True,
                        help_text=(
                            "The type of the first source that discovered this "
                            "decision"
                        ),
                        max_length=50,
                        null=True,
                        verbose_name="First Discovery Source",
                    ),
                ),
            ],
        ),
    ]
