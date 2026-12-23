import hashlib

from django.db import migrations, models


def hash_tokens_and_backfill_verified(apps, schema_editor):
    CustomUser = apps.get_model("users", "CustomUser")

    for user in CustomUser.objects.iterator():
        update_fields = []
        if user.email_verification_token:
            user.email_verification_token = hashlib.sha256(
                str(user.email_verification_token).encode("utf-8")
            ).hexdigest()
            update_fields.append("email_verification_token")
        if user.password_reset_token:
            user.password_reset_token = hashlib.sha256(
                str(user.password_reset_token).encode("utf-8")
            ).hexdigest()
            update_fields.append("password_reset_token")
        # Existing active accounts created before verification existed should
        # not be locked out; pending signups remain inactive and get cleared
        # below if they have no pending verification token.
        if (
            user.is_active
            and not user.email_verified
            and not user.email_verification_token
        ):
            user.email_verified = True
            update_fields.append("email_verified")
        if update_fields:
            user.save(update_fields=update_fields)


def clear_tokens(apps, schema_editor):
    CustomUser = apps.get_model("users", "CustomUser")
    CustomUser.objects.update(
        email_verification_token=None,
        email_verification_token_expires=None,
        password_reset_token=None,
        password_reset_token_expires=None,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("users", "0017_alter_bookmark_title"),
    ]

    operations = [
        migrations.AlterField(
            model_name="customuser",
            name="email_verification_token",
            field=models.CharField(
                blank=True,
                help_text="SHA-256 hash of the email verification token",
                max_length=64,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="customuser",
            name="password_reset_token",
            field=models.CharField(
                blank=True,
                help_text="SHA-256 hash of the password reset token",
                max_length=64,
                null=True,
            ),
        ),
        migrations.RunPython(hash_tokens_and_backfill_verified, clear_tokens),
    ]
