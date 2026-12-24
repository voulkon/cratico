"""Redaction helpers for analytics and forensic request storage."""

SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "api-key",
        "apikey",
        "token",
        "access_token",
        "refresh_token",
        "verification_token",
        "reset_token",
        "email_verification_token",
        "password_reset_token",
        "password",
        "new_password",
        "old_password",
        "current_password",
        "secret",
        "otp",
        "verification_code",
    }
)

REDACTED = "[REDACTED]"


def is_sensitive_key(key) -> bool:
    return str(key).strip().lower() in SENSITIVE_KEYS


def redact_mapping(data):
    """Return a plain dict copy with sensitive values replaced.

    Handles Django QueryDicts (list-valued entries), nested dicts, and
    sensitive keys in any letter case.
    """
    if not data:
        return {}
    result = {}
    items = data.lists() if hasattr(data, "lists") else data.items()
    for key, value in items:
        if is_sensitive_key(key):
            result[key] = REDACTED
        elif isinstance(value, dict) or hasattr(value, "items"):
            result[key] = redact_mapping(value)
        elif isinstance(value, (list, tuple)):
            result[key] = [
                (
                    redact_mapping(item)
                    if isinstance(item, dict) or hasattr(item, "items")
                    else item
                )
                for item in value
            ]
        else:
            result[key] = value
    return result
