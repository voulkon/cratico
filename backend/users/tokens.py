"""One-time email verification, password reset, and API key token helpers.

Raw tokens are only ever placed in the outgoing email or shown once to the
caller. The database stores a SHA-256 digest so a database leak does not yield
usable tokens or API keys.
"""

import hashlib
import secrets

TOKEN_BYTES = 32
MAX_TOKEN_LENGTH = 256
API_KEY_BYTES = 32
API_KEY_PREFIX_LENGTH = 8


def generate_token() -> str:
    """Return a cryptographically random URL-safe token."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """Return the hex SHA-256 digest stored for a raw token."""
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def is_valid_token_format(token) -> bool:
    return (
        isinstance(token, str)
        and 0 < len(token) <= MAX_TOKEN_LENGTH
        and token.strip() == token
    )


def generate_api_key() -> str:
    """Return a cryptographically random URL-safe API key."""
    return secrets.token_urlsafe(API_KEY_BYTES)


def hash_api_key(api_key: str) -> str:
    """Return the hex SHA-256 digest stored for a raw API key."""
    return hashlib.sha256(str(api_key).encode("utf-8")).hexdigest()


def api_key_prefix(api_key: str) -> str:
    """Return the non-secret display prefix stored alongside the hash."""
    return str(api_key)[:API_KEY_PREFIX_LENGTH]
