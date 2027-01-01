from django.db import migrations, models
from django.db.models import Max, Min


def backfill_publish_bounds(apps, schema_editor):
    NotificationBatchGroup = apps.get_model("notifications", "NotificationBatchGroup")
    groups = NotificationBatchGroup.objects.annotate(
        publish_start=Min("batches__batch_decisions__decision__publish_timestamp"),
        publish_end=Max("batches__batch_decisions__decision__publish_timestamp"),
    )
    chunk = []
    for group in groups.iterator(chunk_size=500):
        group.decision_publish_start = group.publish_start
        group.decision_publish_end = group.publish_end
        chunk.append(group)
        if len(chunk) >= 500:
            NotificationBatchGroup.objects.bulk_update(
                chunk, ["decision_publish_start", "decision_publish_end"]
            )
            chunk.clear()
    if chunk:
        NotificationBatchGroup.objects.bulk_update(
            chunk, ["decision_publish_start", "decision_publish_end"]
        )


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0018_notificationpreference_digest_hours"),
    ]

    operations = [
        migrations.AddField(
            model_name="notificationbatchgroup",
            name="decision_publish_start",
            field=models.DateTimeField(
                blank=True,
                null=True,
                verbose_name="First decision publish time",
            ),
        ),
        migrations.AddField(
            model_name="notificationbatchgroup",
            name="decision_publish_end",
            field=models.DateTimeField(
                blank=True,
                null=True,
                verbose_name="Last decision publish time",
            ),
        ),
        migrations.AddIndex(
            model_name="notificationbatchgroup",
            index=models.Index(
                fields=["user", "period_end"], name="nbg_user_period_end_idx"
            ),
        ),
        migrations.RunPython(backfill_publish_bounds, reverse_noop),
    ]
