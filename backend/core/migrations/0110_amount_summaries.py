import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0109_requestprofilerun"),
    ]

    operations = [
        migrations.CreateModel(
            name="DecisionAmountSummary",
            fields=[
                (
                    "decision",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="amount_summary",
                        serialize=False,
                        to="core.decision",
                    ),
                ),
                (
                    "total_amount",
                    models.DecimalField(decimal_places=2, default=0, max_digits=15),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RelationshipAmountSummary",
            fields=[
                (
                    "relationship",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="amount_summary",
                        serialize=False,
                        to="core.decisionentityrelationship",
                    ),
                ),
                (
                    "total_amount",
                    models.DecimalField(decimal_places=2, default=0, max_digits=15),
                ),
            ],
        ),
        migrations.RunSQL(
            sql=(
                "ALTER TABLE core_decisionamountsummary SET (fillfactor = 70);"
                "ALTER TABLE core_relationshipamountsummary SET (fillfactor = 70);"
            ),
            reverse_sql=(
                "ALTER TABLE core_decisionamountsummary RESET (fillfactor);"
                "ALTER TABLE core_relationshipamountsummary RESET (fillfactor);"
            ),
        ),
    ]
