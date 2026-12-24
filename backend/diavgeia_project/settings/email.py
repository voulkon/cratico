import os

from .base import DEBUG, _running_test_settings

EMAIL_BACKEND = "django_ses.SESBackend"
AWS_SES_ACCESS_KEY_ID = os.getenv("AWS_SES_ACCESS_KEY_ID", "YOUR-ACCESS-KEY-ID")
AWS_SES_SECRET_ACCESS_KEY = os.getenv(
    "AWS_SES_SECRET_ACCESS_KEY", "YOUR-SECRET-ACCESS-KEY"
)
AWS_SES_REGION_NAME = os.getenv("AWS_SES_REGION_NAME", "eu-north-1")
AWS_SES_REGION_ENDPOINT = f"email.{AWS_SES_REGION_NAME}.amazonaws.com"

# Default email configuration
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@crati.co")
SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL)

# Application-specific email settings
APP_NAME = os.getenv("APP_NAME", "Crati.Co")

# Email verification for Django-registered users. Required by default outside
# DEBUG/tests so public deployments do not hand out tokens to unverified
# signups. Clerk handles email verification for Clerk users automatically.
_default_verification_required = not (DEBUG or _running_test_settings)
DJANGO_EMAIL_VERIFICATION_REQUIRED = (
    os.getenv(
        "DJANGO_EMAIL_VERIFICATION_REQUIRED",
        "true" if _default_verification_required else "false",
    ).lower()
    == "true"
)
