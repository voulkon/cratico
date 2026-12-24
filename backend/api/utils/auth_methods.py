"""
Auth method resolution.

Single source of truth for which authentication providers this deployment
currently supports. Consumed by the public /api/system/config/auth/ endpoint
so the frontend can decide at runtime which login UI to render, instead of
relying on build-time environment variables.
"""

from functools import lru_cache

from django.conf import settings
from loguru import logger

from diavgeia_project.settings.orchestrator_utils import validate_clerk_config


@lru_cache(maxsize=8)
def _validate_clerk_config(
    use_clerk_auth: bool,
    jwt_public_key: str,
    secret_key: str,
    publishable_key: str,
    jwt_audience: str,
) -> tuple[str | None, tuple[str, ...]]:
    formatted_public_key, issues = validate_clerk_config(
        use_clerk_auth=use_clerk_auth,
        jwt_public_key=jwt_public_key or None,
        secret_key=secret_key or None,
        publishable_key=publishable_key or None,
        jwt_audience=jwt_audience or None,
    )
    if not use_clerk_auth:
        return formatted_public_key, tuple(issues)
    if issues:
        for issue in issues:
            logger.warning("[AUTH] Clerk disabled: {}", issue)
    else:
        logger.debug("[OK] Clerk JWT public key loaded")
    return formatted_public_key, tuple(issues)


def get_clerk_config() -> tuple[str | None, list[str]]:
    """Return ``(formatted_jwt_public_key, issues)`` for the current settings."""
    formatted_public_key, issues = _validate_clerk_config(
        bool(getattr(settings, "USE_CLERK_AUTH", False)),
        getattr(settings, "CLERK_JWT_PUBLIC_KEY", None) or "",
        getattr(settings, "CLERK_SECRET_KEY", None) or "",
        getattr(settings, "CLERK_PUBLISHABLE_KEY", None) or "",
        getattr(settings, "CLERK_JWT_AUDIENCE", None) or "",
    )
    return formatted_public_key, list(issues)


def get_clerk_expected_issuer() -> str:
    """Configured Clerk Frontend API URL (the ``iss`` claim), normalized."""
    return (getattr(settings, "CLERK_JWT_AUDIENCE", None) or "").strip().rstrip("/")


def clerk_config_issues() -> list[str]:
    """Every reason Clerk cannot be used right now (empty when usable/disabled)."""
    if not getattr(settings, "USE_CLERK_AUTH", False):
        return []
    return get_clerk_config()[1]


def get_clerk_jwt_public_key() -> str | None:
    """Formatted JWT public key when Clerk is fully usable, else None."""
    if not getattr(settings, "USE_CLERK_AUTH", False):
        return None
    formatted_public_key, issues = get_clerk_config()
    if issues:
        return None
    return formatted_public_key


def clerk_is_fully_configured() -> bool:
    """
    True only when Clerk auth is enabled AND fully configured.

    Mirrors the guard in api.authentication.ClerkAuthentication (feature flag
    + JWT public key) and additionally requires valid secret and publishable
    keys, so the advertised auth methods can never disagree with the
    credentials the backend actually accepts.
    """
    if not getattr(settings, "USE_CLERK_AUTH", False):
        return False
    formatted_public_key, issues = get_clerk_config()
    return not issues and bool(formatted_public_key)


def get_auth_methods() -> list[str]:
    """
    Ordered list of active auth providers, e.g. ["clerk", "django"].

    "django" is always present and always last: token/session authentication
    is unconditionally registered in DRF's DEFAULT_AUTHENTICATION_CLASSES
    (diavgeia_project/settings/rest_framework.py).
    """
    methods: list[str] = []
    if clerk_is_fully_configured():
        methods.append("clerk")
    methods.append("django")
    return methods


def get_clerk_publishable_key() -> str | None:
    """
    Publishable key to hand to the frontend, or None when Clerk is not
    active. Never expose a key that isn't usable.
    """
    if not clerk_is_fully_configured():
        return None
    return getattr(settings, "CLERK_PUBLISHABLE_KEY", None) or None
