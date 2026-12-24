from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0133_alter_featureflag_category_ai"),
    ]

    operations = [
        migrations.AddField(
            model_name="useraimodelpreference",
            name="skip_ai_confirmation",
            field=models.BooleanField(
                default=False,
                help_text="When enabled, AI actions run without an extra confirmation prompt.",
            ),
        ),
    ]
