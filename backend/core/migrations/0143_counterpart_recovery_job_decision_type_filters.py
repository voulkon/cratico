from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0142_relationship_payment_source_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="counterpartrecoveryjob",
            name="decision_type_uids",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="counterpartrecoveryjob",
            name="exclude_decision_type_uids",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
