from django.conf import settings


def is_email_verification_required() -> bool:
    setting = getattr(settings, "DJANGO_EMAIL_VERIFICATION_REQUIRED", None)
    if setting is None:
        return not settings.DEBUG
    return bool(setting)


def user_requires_email_verification(user) -> bool:
    """True when an authenticated Django user has not verified their email."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if not is_email_verification_required():
        return False
    if getattr(user, "clerk_id", None):
        return False
    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return False
    return not getattr(user, "email_verified", False)
