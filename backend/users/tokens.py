"""One-time email verification and password reset token helpers.

Raw tokens are only ever placed in the outgoing email. The database stores a
SHA-256 digest so a database leak does not yield usable reset/verification
links.
"""

import hashlib
import secrets

TOKEN_BYTES = 32
MAX_TOKEN_LENGTH = 256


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
