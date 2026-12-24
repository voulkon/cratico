"""Redaction helpers for analytics and forensic request storage."""

SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "api-key",
        "apikey",
        "x-api-key",
        "api_secret",
        "apisecret",
        "secret_key",
        "client_secret",
        "private_key",
        "access_key",
        "token",
        "access_token",
        "refresh_token",
        "verification_token",
        "reset_token",
        "email_verification_token",
        "password_reset_token",
        "session_token",
        "id_token",
        "session",
        "sessionid",
        "cookie",
        "authorization",
        "password",
        "new_password",
        "old_password",
        "current_password",
        "secret",
        "otp",
        "verification_code",
        "code",
        "csrfmiddlewaretoken",
        "email",
        "e-mail",
        "phone",
        "mobile",
        "afm",
        "vat",
        "vat_number",
        "tax_id",
        "signature",
        "sig",
    }
)

REDACTED = "[REDACTED]"


def is_sensitive_key(key) -> bool:
    return str(key).strip().lower() in SENSITIVE_KEYS


def _truncate_value(value, max_value_length):
    if max_value_length is None:
        return value
    if isinstance(value, str):
        return value[:max_value_length]
    return value


def redact_mapping(data, *, max_items=None, max_value_length=None):
    """Return a plain dict copy with sensitive values replaced.

    Handles Django QueryDicts (list-valued entries), nested dicts, and
    sensitive keys in any letter case.  Optional ``max_items`` and
    ``max_value_length`` bound the size of stored analytics payloads.
    """
    if not data:
        return {}
    result = {}
    items = data.lists() if hasattr(data, "lists") else data.items()
    for index, (key, value) in enumerate(items):
        if max_items is not None and index >= max_items:
            break
        if is_sensitive_key(key):
            result[key] = REDACTED
        elif isinstance(value, dict) or hasattr(value, "items"):
            result[key] = redact_mapping(
                value,
                max_items=max_items,
                max_value_length=max_value_length,
            )
        elif isinstance(value, (list, tuple)):
            result[key] = [
                (
                    redact_mapping(
                        item,
                        max_items=max_items,
                        max_value_length=max_value_length,
                    )
                    if isinstance(item, dict) or hasattr(item, "items")
                    else _truncate_value(item, max_value_length)
                )
                for item in value
            ]
        else:
            result[key] = _truncate_value(value, max_value_length)
    return result
