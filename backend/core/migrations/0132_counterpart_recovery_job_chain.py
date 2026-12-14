from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0131_counterpart_recovery_jobs"),
    ]

    operations = [
        migrations.AddField(
            model_name="counterpartrecoveryjob",
            name="chain_window_days",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="counterpartrecoveryjob",
            name="chain_floor",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="counterpartrecoveryjob",
            name="chain_ocr",
            field=models.BooleanField(default=False),
        ),
    ]
