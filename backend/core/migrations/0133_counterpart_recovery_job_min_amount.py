from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0132_counterpart_recovery_job_chain"),
    ]

    operations = [
        migrations.AddField(
            model_name="counterpartrecoveryjob",
            name="min_amount",
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=15, null=True
            ),
        ),
    ]
