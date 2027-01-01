from datetime import timedelta
from urllib.parse import urlparse

import jwt
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone
from loguru import logger
from rest_framework import authentication, exceptions
from rest_framework.authtoken.models import Token

from api.redis_keys import TOKEN_AUTH_CACHE_TTL, get_token_auth_cache_key
from api.utils.auth_methods import (
    clerk_config_issues,
    get_clerk_expected_issuer,
    get_clerk_jwt_public_key,
)
from api.utils.email_verification import user_requires_email_verification
from diavgeia_project.security_tracing import get_client_ip, security_tracer
from users.models import CustomUser
from users.tokens import hash_api_key


def _resolve_clerk_user(clerk_id: str, payload: dict) -> CustomUser:
    """
    Resolve (link or provision) the CustomUser for a verified Clerk identity.

    Identity-linking rules (unified-auth step 06):
    1. Match on clerk_id first — the fast path for returning Clerk users.
    2. Otherwise LINK to an existing Django-registered account with the same
       verified email (case-insensitive). The `email_verified` claim must be
       explicitly true; an absent or false claim never links. Prefer verified
       rows, tie-break oldest-first for determinism when legacy duplicates
       exist.
    3. Otherwise provision a new user with a collision-safe username.

    Race-safe: provisioning runs in a transaction with an IntegrityError
    retry, so two concurrent first-logins with the same new email produce
    exactly one row (the loser re-resolves via clerk_id/email lookup).
    """
    email = (payload.get("email") or "").strip().lower()
    # Explicit opt-in only: a missing claim is unverified, never trusted.
    email_verified = payload.get("email_verified") is True

    # 1. Fast path: existing Clerk-linked user.
    user = CustomUser.objects.filter(clerk_id=clerk_id).first()
    if user:
        # Keep email_verified in sync with Clerk's claim (e.g. the user
        # verified their Django email via Clerk in the meantime).
        if email and email_verified and not user.email_verified:
            user.email_verified = True
            user.save(update_fields=["email_verified"])
        return user

    # 2. Link to an existing same-email Django account before creating a new
    #    row — this is what keeps bookmarks/subscription/AI spend unified.
    #    Only a verified Clerk email may link.
    if email and email_verified:
        existing = (
            CustomUser.objects.filter(email__iexact=email)
            .order_by("-email_verified", "date_joined")
            .first()
        )
        if existing:
            if existing.clerk_id and existing.clerk_id != clerk_id:
                # Different Clerk identity already bound to this email — do
                # not silently steal the link; provision a separate user.
                logger.warning(
                    f"Email {email} already linked to clerk_id {existing.clerk_id}; "
                    f"provisioning separate user for {clerk_id}"
                )
            else:
                existing.clerk_id = clerk_id
                existing.email_verified = True
                existing.save(update_fields=["clerk_id", "email_verified"])
                logger.info(f"Linked Clerk identity {clerk_id} to user {existing.pk}")
                return existing

    # 3. Provision a new user (collision-safe username, race-safe).
    username = email or f"user_{clerk_id}"
    for attempt in range(3):
        try:
            with transaction.atomic():
                if CustomUser.objects.filter(username=username).exists():
                    username = (
                        f"{username}_{clerk_id[-8:]}"
                        if attempt == 0
                        else f"{username}_{attempt}"
                    )
                user = CustomUser.objects.create(
                    username=username,
                    email=email,
                    clerk_id=clerk_id,
                    email_verified=email_verified,
                )
                logger.info(
                    f"Provisioned new user {user.pk} from Clerk identity {clerk_id}"
                )
                return user
        except IntegrityError:
            # Concurrent login created the row first — re-resolve and return.
            user = CustomUser.objects.filter(clerk_id=clerk_id).first()
            if not user and email and email_verified:
                candidate = CustomUser.objects.filter(email__iexact=email).first()
                if candidate and (
                    not candidate.clerk_id or candidate.clerk_id == clerk_id
                ):
                    user = candidate
            if user:
                return user
    raise exceptions.AuthenticationFailed("Could not resolve Clerk identity")


SPA_AUTH_MODE_HEADER = "X-Auth-Mode"
SPA_AUTH_MODE_TOKEN = "token"


class EmailVerifiedSessionAuthentication(authentication.SessionAuthentication):
    """Session authentication with CSRF enforcement and email verification.

    The SPA authenticates with a DRF token in localStorage and never relies on
    the Django session cookie.  Browser session cookies (for example a Django
    admin session used in another tab) must not silently authenticate the SPA,
    otherwise a signed-out SPA request shows that other account's data.  The
    SPA marks its requests with ``X-Auth-Mode: token`` so session
    authentication is skipped for them; admin pages and the browsable API keep
    working with session authentication and CSRF enforcement.
    """

    def authenticate(self, request):
        auth_mode = request.headers.get(SPA_AUTH_MODE_HEADER, "")
        if auth_mode.strip().lower() == SPA_AUTH_MODE_TOKEN:
            return None
        result = super().authenticate(request)
        if result is None:
            return None
        user, auth = result
        if user_requires_email_verification(user):
            raise exceptions.AuthenticationFailed("Email not verified.")
        return result


DEFAULT_AUTH_TOKEN_TTL_SECONDS = 30 * 24 * 60 * 60


def _token_cache_ttl() -> int:
    return int(getattr(settings, "TOKEN_AUTH_CACHE_TTL", TOKEN_AUTH_CACHE_TTL))


def get_auth_token_ttl_seconds() -> int:
    try:
        return int(
            getattr(settings, "AUTH_TOKEN_TTL_SECONDS", DEFAULT_AUTH_TOKEN_TTL_SECONDS)
        )
    except (TypeError, ValueError):
        return DEFAULT_AUTH_TOKEN_TTL_SECONDS


def is_auth_token_expired(token) -> bool:
    ttl = get_auth_token_ttl_seconds()
    if ttl <= 0:
        return False
    created = getattr(token, "created", None)
    if created is None:
        return False
    return timezone.now() >= created + timedelta(seconds=ttl)


def issue_auth_token(user) -> Token:
    """Return a valid token for ``user``, rotating an expired one."""
    token = Token.objects.filter(user=user).first()
    if token is None:
        try:
            return Token.objects.create(user=user)
        except IntegrityError:
            token = Token.objects.get(user=user)
    if is_auth_token_expired(token):
        invalidate_user_token_cache(user)
        Token.objects.filter(pk=token.pk).delete()
        try:
            return Token.objects.create(user=user)
        except IntegrityError:
            return Token.objects.get(user=user)
    return token


def rotate_auth_token(user) -> Token:
    """Revoke every token for ``user`` and issue a fresh one."""
    invalidate_user_token_cache(user)
    Token.objects.filter(user=user).delete()
    return Token.objects.create(user=user)


def _cache_get(key: str):
    """Read from cache, treating an unavailable cache as a miss."""
    try:
        return cache.get(key)
    except Exception as exc:
        # Auth must keep working when Redis is down; the DB remains the source
        # of truth. Never log the token (only this generic error is logged).
        logger.debug(f"Token auth cache read failed, falling back to DB: {exc}")
        return None


def _cache_set(key: str, value, ttl: int) -> None:
    try:
        cache.set(key, value, ttl)
    except Exception as exc:
        logger.debug(f"Token auth cache write failed: {exc}")


def _cache_delete(key: str) -> None:
    try:
        cache.delete(key)
    except Exception as exc:
        logger.debug(f"Token auth cache delete failed: {exc}")


def invalidate_token_cache(token_key: str | None) -> None:
    """Drop the cached auth pair for a raw DRF token key."""
    if not token_key:
        return
    _cache_delete(get_token_auth_cache_key(token_key))


def invalidate_user_token_cache(user) -> None:
    """Drop the cached auth pair for every token belonging to ``user``."""
    try:
        token_keys = list(Token.objects.filter(user=user).values_list("key", flat=True))
    except Exception as exc:
        logger.debug(f"Token auth cache user lookup failed: {exc}")
        return

    for token_key in token_keys:
        invalidate_token_cache(token_key)


class CachedTokenAuthentication(authentication.TokenAuthentication):
    """
    TokenAuthentication with a short-lived token -> (user, token) cache.

    DRF's TokenAuthentication joins ``authtoken_token`` to ``users_customuser``
    on every request. A page visit fires dozens of requests with the same
    token, so that repeated lookup dominates auth DB time. Cache the resolved
    pair (already ``select_related("user")`` via the parent implementation)
    under the token's SHA-256 for ``TOKEN_AUTH_CACHE_TTL`` seconds.

    Staleness is bounded by the TTL, and ``is_active`` is still checked on the
    cached user before it is returned. Logout, token rotation and password
    reset invalidate eagerly. Expired tokens are rejected on both cache paths.
    """

    def authenticate_credentials(self, key):
        cache_key = get_token_auth_cache_key(key)
        cached = _cache_get(cache_key)
        if isinstance(cached, tuple) and len(cached) == 2:
            user, token = cached
            if is_auth_token_expired(token):
                invalidate_token_cache(key)
                raise exceptions.AuthenticationFailed("Token expired.")
            if not user.is_active:
                raise exceptions.AuthenticationFailed("User inactive or deleted.")
            if user_requires_email_verification(user):
                raise exceptions.AuthenticationFailed("Email not verified.")
            return (user, token)

        user, token = super().authenticate_credentials(key)
        if is_auth_token_expired(token):
            invalidate_token_cache(key)
            raise exceptions.AuthenticationFailed("Token expired.")
        if user_requires_email_verification(user):
            raise exceptions.AuthenticationFailed("Email not verified.")
        _cache_set(cache_key, (user, token), _token_cache_ttl())
        return (user, token)


def _clerk_allowed_audiences() -> set[str]:
    """
    Values accepted for a Clerk token's `aud`/`azp` claims.

    Clerk session tokens carry the app origin in `azp` and normally omit `aud`;
    custom templates may emit `aud`. Accept configured frontend origins (with
    and without scheme) plus the configured instance URL for legacy templates.
    """
    allowed: set[str] = set()
    for domain in getattr(settings, "FRONTEND_DOMAINS", None) or []:
        raw = (domain or "").strip().rstrip("/")
        if not raw:
            continue
        allowed.add(raw)
        host = urlparse(raw).netloc
        if host:
            allowed.add(host)
    issuer = get_clerk_expected_issuer()
    if issuer:
        allowed.add(issuer)
    return allowed


def _validate_clerk_audience(payload: dict) -> None:
    """Require the token to be bound to this app's allowed audience/origin."""
    allowed = _clerk_allowed_audiences()
    aud = payload.get("aud")
    azp = payload.get("azp")

    if aud is not None:
        if isinstance(aud, str):
            aud_values = [aud]
        elif isinstance(aud, (list, tuple)):
            aud_values = [str(v) for v in aud]
        else:
            aud_values = []
        if not any(v.rstrip("/") in allowed for v in aud_values if v):
            raise jwt.InvalidAudienceError("Token audience is not allowed")

    if azp is not None:
        if not isinstance(azp, str) or azp.rstrip("/") not in allowed:
            raise jwt.InvalidAudienceError("Token authorized party is not allowed")

    if aud is None and azp is None:
        raise jwt.InvalidAudienceError("Token is missing audience claims")


class ClerkAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        # Skip Clerk authentication if feature flag is disabled
        use_clerk = getattr(settings, "USE_CLERK_AUTH", False)
        if not use_clerk:
            logger.debug("Clerk authentication disabled by feature flag, skipping")
            return None

        # Skip Clerk authentication if not fully configured. The exact issues
        # are logged once by api.utils.auth_methods when config is validated.
        clerk_public_key = get_clerk_jwt_public_key()
        if not clerk_public_key:
            logger.debug(
                "Clerk authentication enabled but not configured ({}), skipping",
                "; ".join(clerk_config_issues()),
            )
            return None

        logger.debug(f"ClerkAuthentication.authenticate called for {request.path}")
        auth_header = request.META.get("HTTP_AUTHORIZATION")
        logger.debug(f"Auth header present: {bool(auth_header)}")
        if not auth_header or not auth_header.startswith("Bearer "):
            # Anonymous requests are a supported flow (free read-only access),
            # so this is expected on most calls — keep it out of WARNING.
            logger.debug("No Bearer token found, skipping Clerk auth")
            return None  # No token provided, let other auth methods try

        token = auth_header.split(" ")[1]
        logger.debug(f"Token extracted: {token[:20]}...")

        try:
            logger.debug("Attempting JWT decode...")
            expected_issuer = get_clerk_expected_issuer()
            if not expected_issuer:
                raise jwt.InvalidTokenError("Missing Clerk issuer configuration")
            # Verify signature, expiry, nbf, and issuer against the configured
            # Clerk instance. Audience/azp is validated below (PyJWT cannot
            # fall back to Clerk's `azp` claim for audience binding).
            payload = jwt.decode(
                token,
                clerk_public_key,
                algorithms=["RS256"],
                issuer=expected_issuer,
                options={
                    "verify_exp": True,
                    "verify_aud": False,
                    "verify_iss": True,
                },
            )
            _validate_clerk_audience(payload)
            logger.debug(f"JWT decoded successfully, sub: {payload.get('sub')}")

            clerk_id = payload.get("sub")
            if not clerk_id:
                security_tracer.log_security_event(
                    "authentication.clerk.invalid",
                    {"reason": "missing_sub_claim"},
                    ip=get_client_ip(request),
                    severity="WARNING",
                )
                raise exceptions.AuthenticationFailed("Invalid token")

            # Resolve (link or provision) the user for this Clerk identity.
            user = _resolve_clerk_user(clerk_id, payload)

            # Log successful authentication
            security_tracer.log_security_event(
                "authentication.clerk.success",
                {"email": payload.get("email", "")},
                user=user,
                ip=get_client_ip(request),
            )

            return (user, token)

        except jwt.ExpiredSignatureError:
            security_tracer.log_security_event(
                "authentication.clerk.expired",
                {"token_preview": token[:10] + "..."},
                clerk_id=payload.get("sub") if "payload" in locals() else None,
                ip=get_client_ip(request),
                severity="WARNING",
            )
            raise exceptions.AuthenticationFailed("Token expired")
        except jwt.InvalidTokenError as e:

            logger.error(f"JWT validation failed: {str(e)}")
            security_tracer.log_security_event(
                "authentication.clerk.invalid",
                {"token_preview": token[:10] + "...", "error": str(e)},
                ip=get_client_ip(request),
                severity="WARNING",
            )
            raise exceptions.AuthenticationFailed("Invalid token")
        except Exception as e:

            logger.error(f"Unexpected auth error: {str(e)}")
            security_tracer.log_security_event(
                "authentication.clerk.error",
                {"error": str(e)},
                ip=get_client_ip(request),
                severity="ERROR",
            )
            raise exceptions.AuthenticationFailed(f"Authentication failed: {str(e)}")


class ApiKeyAuthentication(authentication.BaseAuthentication):
    """Authenticate with an API key supplied in a request header.

    Accepted headers: ``X-API-Key: <key>`` and
    ``Authorization: Api-Key <key>`` (also ``Bearer <key>``). Keys in the
    query string are ignored so they cannot leak into logs or browser history.
    """

    AUTHORIZATION_SCHEMES = frozenset({"api-key", "api_key", "apikey", "bearer"})

    @classmethod
    def _extract_api_key(cls, request):
        header_key = (request.META.get("HTTP_X_API_KEY") or "").strip()
        if header_key:
            return header_key

        auth_header = (request.META.get("HTTP_AUTHORIZATION") or "").strip()
        if not auth_header:
            return None
        parts = auth_header.split(None, 1)
        if len(parts) != 2:
            return None
        scheme, credential = parts[0].lower(), parts[1].strip()
        if scheme in cls.AUTHORIZATION_SCHEMES and credential:
            return credential
        return None

    def authenticate(self, request):
        api_key = self._extract_api_key(request)
        if not api_key:
            if "api_key" in request.GET:
                security_tracer.log_security_event(
                    "authentication.api_key.query_param_rejected",
                    {"path": getattr(request, "path", "")},
                    ip=get_client_ip(request),
                    severity="WARNING",
                )
            return None

        key_fingerprint = hash_api_key(api_key)[:12]
        try:
            user = CustomUser.objects.get(api_key_hash=hash_api_key(api_key))

            if not user.is_active:
                security_tracer.log_security_event(
                    "authentication.api_key.inactive",
                    {"api_key_fingerprint": key_fingerprint},
                    user=user,
                    ip=get_client_ip(request),
                    severity="WARNING",
                )
                raise exceptions.AuthenticationFailed("User inactive or deleted.")

            if user_requires_email_verification(user):
                raise exceptions.AuthenticationFailed("Email not verified.")

            # Check if subscription is still valid
            if not user.has_active_subscription:
                security_tracer.log_security_event(
                    "authentication.api_key.expired_subscription",
                    {"api_key_fingerprint": key_fingerprint},
                    user=user,
                    ip=get_client_ip(request),
                    severity="WARNING",
                )
                raise exceptions.AuthenticationFailed("Subscription expired")

            # Log successful API key authentication
            security_tracer.log_security_event(
                "authentication.api_key.success",
                {"api_key_prefix": user.api_key_prefix},
                user=user,
                ip=get_client_ip(request),
            )

            return (user, api_key)
        except CustomUser.DoesNotExist:
            security_tracer.log_security_event(
                "authentication.api_key.invalid",
                {"api_key_fingerprint": key_fingerprint},
                ip=get_client_ip(request),
                severity="WARNING",
            )
            return None
