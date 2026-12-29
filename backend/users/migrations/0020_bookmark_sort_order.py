from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0019_hash_api_keys"),
    ]

    operations = [
        migrations.AddField(
            model_name="bookmark",
            name="sort_order",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterModelOptions(
            name="bookmark",
            options={"ordering": ["sort_order", "-updated_at"]},
        ),
    ]
