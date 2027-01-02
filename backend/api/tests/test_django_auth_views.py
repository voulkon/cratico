"""
Tests for api/views/django_auth.py — Django-native registration, login,
email verification and password-reset flows.

These endpoints are the "django" leg advertised by /api/system/config/auth/
(see api/utils/auth_methods.py), so they must stay fully covered: any
deployment without Clerk relies on them exclusively.

Run explicitly (api/tests is not in pytest.ini testpaths):
    cd backend && pytest api/tests/test_django_auth_views.py -v
"""

import secrets
import string
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIRequestFactory

from api.authentication import CachedTokenAuthentication
from users.tokens import hash_token

User = get_user_model()


def generate_strong_password(length=16):
    """Return a random letters-and-digits password.

    This only needs to satisfy the backend validators: at least
    ``MIN_PASSWORD_LENGTH``, not common, and not entirely numeric. Each call
    returns a fresh value; callers that must reuse the exact same password
    (e.g. register then log in) should share one result.
    """
    pools = (
        string.ascii_letters,
        string.digits,
    )
    alphabet = "".join(pools)
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(max(length, 12)))
        if all(any(char in pool for char in candidate) for pool in pools):
            return candidate


# One generated password shared across the module so register/login pairs and
# pre-seeded users all agree on the same value.
STRONG_PASSWORD = generate_strong_password()
WRONG_PASSWORD = generate_strong_password()
while WRONG_PASSWORD == STRONG_PASSWORD:
    WRONG_PASSWORD = generate_strong_password()
COMMON_PASSWORD = "".join(("pass", "word"))


def generate_short_password(length=None):
    if length is None:
        length = settings.MIN_PASSWORD_LENGTH - 1
    return "".join(secrets.choice(string.ascii_letters) for _ in range(max(0, length)))


def generate_numeric_password():
    length = max(settings.MIN_PASSWORD_LENGTH, 8)
    return "".join(secrets.choice(string.digits) for _ in range(length))


REGISTER_URL = "/api/auth/register/"
LOGIN_URL = "/api/auth/login/"
LOGOUT_URL = "/api/auth/logout/"
VERIFY_EMAIL_URL = "/api/auth/verify-email/"
VERIFY_EMAIL_CHECK_URL = "/api/auth/verify-email/check/"
ME_URL = "/api/auth/me/"
REQUEST_RESET_URL = "/api/auth/request-password-reset/"
RESET_PASSWORD_URL = "/api/auth/reset-password/"
VERIFY_RESET_TOKEN_URL = "/api/auth/verify-reset-token/"

# Hermetic: pin the feature-flag singleton used by stealth/security middleware.
FF_PATH = "core.services.feature_flag_service.feature_flags.is_enabled"


def _post(api_client, url, payload, **kwargs):
    with patch(FF_PATH, side_effect=lambda _name: False):
        return api_client.post(url, payload, format="json", **kwargs)


def _get(api_client, url):
    with patch(FF_PATH, side_effect=lambda _name: False):
        return api_client.get(url)


def _get_with_query(api_client, url, query):
    with patch(FF_PATH, side_effect=lambda _name: False):
        return api_client.get(f"{url}?{query}")


def _store_reset_token(user, raw_token, expires=None):
    user.password_reset_token = hash_token(raw_token)
    user.password_reset_token_expires = (
        expires if expires is not None else timezone.now() + timezone.timedelta(hours=1)
    )
    user.save(update_fields=["password_reset_token", "password_reset_token_expires"])


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestRegister:
    def test_register_without_verification_returns_token(self, api_client):
        response = _post(
            api_client,
            REGISTER_URL,
            {"email": "newuser@example.com", "password": STRONG_PASSWORD},
        )
        assert response.status_code == 201
        payload = response.json()
        assert payload["verification_required"] is False
        assert payload["token"]
        assert payload["user"]["email"] == "newuser@example.com"
        assert Token.objects.filter(user__email="newuser@example.com").exists()

    def test_register_with_optional_username(self, api_client):
        response = _post(
            api_client,
            REGISTER_URL,
            {
                "email": "named@example.com",
                "password": STRONG_PASSWORD,
                "username": "named",
            },
        )
        assert response.status_code == 201
        assert response.json()["user"]["username"] == "named"

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_register_with_verification_creates_inactive_user(self, api_client):
        with patch(
            "core.email_service.RegistrationEmailService.send_verification_email",
            return_value=True,
        ) as mock_send:
            response = _post(
                api_client,
                REGISTER_URL,
                {"email": "verifyme@example.com", "password": STRONG_PASSWORD},
            )
        assert response.status_code == 201
        payload = response.json()
        assert payload["verification_required"] is True
        assert payload["email_sent"] is True
        assert "token" not in payload
        raw_token = mock_send.call_args.kwargs["verification_token"]
        user = User.objects.get(email="verifyme@example.com")
        assert user.is_active is False
        assert user.email_verified is False
        assert user.email_verification_token == hash_token(raw_token)
        assert user.email_verification_token != raw_token
        assert user.email_verification_token_expires is not None
        # Pending enrollments keep no usable password: the mailbox owner sets
        # the password during verification.
        assert user.has_usable_password() is False
        assert user.check_password(STRONG_PASSWORD) is False

    def test_register_missing_fields_400(self, api_client):
        assert (
            _post(api_client, REGISTER_URL, {"email": "x@example.com"}).status_code
            == 400
        )
        assert _post(api_client, REGISTER_URL, {"password": "pw"}).status_code == 400

    def test_register_duplicate_email_returns_generic_success(self, api_client):
        first = _post(
            api_client,
            REGISTER_URL,
            {"email": "dup@example.com", "password": STRONG_PASSWORD},
        )
        response = _post(
            api_client,
            REGISTER_URL,
            {"email": "dup@example.com", "password": STRONG_PASSWORD},
        )
        assert response.status_code == 201
        assert response.json()["message"] == first.json()["message"]
        assert "already exists" not in response.text.lower()
        assert "token" not in response.json()
        assert User.objects.filter(email="dup@example.com").count() == 1

    def test_register_rejects_short_password(self, api_client):
        min_length = settings.MIN_PASSWORD_LENGTH
        response = _post(
            api_client,
            REGISTER_URL,
            {
                "email": "short@example.com",
                "password": generate_short_password(),
            },
        )
        assert response.status_code == 400
        assert f"at least {min_length}" in response.json()["error"]
        assert not User.objects.filter(email="short@example.com").exists()

    def test_register_rejects_common_password(self, api_client):
        response = _post(
            api_client,
            REGISTER_URL,
            {"email": "common@example.com", "password": COMMON_PASSWORD},
        )
        assert response.status_code == 400
        assert "too common" in response.json()["error"]
        assert not User.objects.filter(email="common@example.com").exists()

    def test_register_rejects_numeric_password(self, api_client):
        response = _post(
            api_client,
            REGISTER_URL,
            {"email": "numeric@example.com", "password": generate_numeric_password()},
        )
        assert response.status_code == 400
        assert "entirely numeric" in response.json()["error"]
        assert not User.objects.filter(email="numeric@example.com").exists()

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_register_sends_verification_email_when_configured(self, api_client):
        with patch(
            "core.email_service.RegistrationEmailService.send_verification_email",
            return_value=True,
        ) as mock_send:
            response = _post(
                api_client,
                REGISTER_URL,
                {"email": "mailer@example.com", "password": STRONG_PASSWORD},
            )
        assert response.status_code == 201
        assert response.json()["email_sent"] is True
        mock_send.assert_called_once()

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_register_verification_email_failure_is_non_fatal(self, api_client):
        with patch(
            "core.email_service.RegistrationEmailService.send_verification_email",
            side_effect=Exception("SES down"),
        ):
            response = _post(
                api_client,
                REGISTER_URL,
                {"email": "mailerfail@example.com", "password": STRONG_PASSWORD},
            )
        assert response.status_code == 201
        assert response.json()["email_sent"] is False


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestLogin:
    def _register(self, api_client, email, password=STRONG_PASSWORD):
        return _post(api_client, REGISTER_URL, {"email": email, "password": password})

    def test_login_success_returns_token(self, api_client):
        self._register(api_client, "login@example.com")
        response = _post(
            api_client,
            LOGIN_URL,
            {"email": "login@example.com", "password": STRONG_PASSWORD},
        )
        assert response.status_code == 200
        assert response.json()["token"]
        assert response.json()["user"]["email"] == "login@example.com"

    def test_login_invalid_credentials_401(self, api_client):
        response = _post(
            api_client,
            LOGIN_URL,
            {"email": "nobody@example.com", "password": WRONG_PASSWORD},
        )
        assert response.status_code == 401

    def test_login_missing_fields_400(self, api_client):
        assert _post(api_client, LOGIN_URL, {}).status_code == 400

    @override_settings(AUTH_THROTTLE_RATES={"login": "2/5m"})
    def test_login_throttled_after_configured_attempts(self, api_client):
        for _ in range(2):
            response = _post(
                api_client,
                LOGIN_URL,
                {"email": "throttle@example.com", "password": WRONG_PASSWORD},
            )
            assert response.status_code == 401
        response = _post(
            api_client,
            LOGIN_URL,
            {"email": "throttle@example.com", "password": WRONG_PASSWORD},
        )
        assert response.status_code == 429
        assert "Retry-After" in response

    @override_settings(AUTH_THROTTLE_RATES={"login": "1/5m"})
    def test_login_throttle_normalizes_email(self, api_client):
        _post(
            api_client,
            LOGIN_URL,
            {"email": "target@example.com", "password": WRONG_PASSWORD},
        )
        response = _post(
            api_client,
            LOGIN_URL,
            {"email": "TARGET@example.com", "password": WRONG_PASSWORD},
        )
        assert response.status_code == 429

    @override_settings(AUTH_THROTTLE_RATES={"login": "1/5m"})
    def test_login_throttle_keyed_by_account_across_ips(self, api_client):
        with patch(FF_PATH, side_effect=lambda _name: False):
            api_client.post(
                LOGIN_URL,
                {"email": "target@example.com", "password": WRONG_PASSWORD},
                format="json",
                HTTP_X_FORWARDED_FOR="8.8.8.8",
            )
            response = api_client.post(
                LOGIN_URL,
                {"email": "target@example.com", "password": WRONG_PASSWORD},
                format="json",
                HTTP_X_FORWARDED_FOR="1.1.1.1",
            )
        assert response.status_code == 429

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_login_unverified_email_403(self, api_client):
        # The auth backend rejects inactive users (user_can_authenticate),
        # so authenticate() returns None and we can't reach the view's 403
        # branch through the normal flow. Stub authenticate to return the
        # inactive user, exactly as a backend that doesn't filter on
        # is_active would — the view then applies its own inactive-user logic.
        user = User.objects.create(
            username="unverified",
            email="unverified@example.com",
            password=STRONG_PASSWORD,
            is_active=False,
            email_verified=False,
            email_verification_token=hash_token("pending-token"),
        )
        with patch("api.views.django_auth.authenticate", return_value=user):
            response = _post(
                api_client,
                LOGIN_URL,
                {"email": "unverified@example.com", "password": STRONG_PASSWORD},
            )
        assert response.status_code == 403
        assert response.json()["verification_required"] is True

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_login_inactive_user_without_pending_verification_403(self, api_client):
        # Same stubbing rationale as test_login_unverified_email_403: the
        # backend filters inactive users out before the view can respond.
        user = User.objects.create(
            username="disabled",
            email="disabled@example.com",
            password=STRONG_PASSWORD,
            is_active=False,
            email_verified=False,
            email_verification_token=None,
        )

        with patch("api.views.django_auth.authenticate", return_value=user):
            response = _post(
                api_client,
                LOGIN_URL,
                {"email": "disabled@example.com", "password": STRONG_PASSWORD},
            )
        assert response.status_code == 403
        assert "disabled" in response.json()["error"]

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_login_active_but_unverified_403(self, api_client):
        # Uniform contract: when verification is required, email_verified is
        # the gate — an account flipped active out-of-band still cannot log in.
        email = "active-unverified@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            password=STRONG_PASSWORD,
            is_active=True,
        )
        user.email_verified = False
        user.email_verification_token = hash_token("pending-token")
        user.save()

        response = _post(
            api_client, LOGIN_URL, {"email": email, "password": STRONG_PASSWORD}
        )
        assert response.status_code == 403
        assert response.json()["verification_required"] is True


# ---------------------------------------------------------------------------
# Logout / me
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestLogoutAndMe:
    def test_logout_deletes_token(self, api_client, user):
        token = Token.objects.create(user=user)
        api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = _post(api_client, LOGOUT_URL, {})
        assert response.status_code == 200
        assert not Token.objects.filter(user=user).exists()

    def test_logout_unauthenticated_401(self, api_client):
        assert _post(api_client, LOGOUT_URL, {}).status_code == 401

    def test_me_returns_current_user(self, api_client, user):
        token = Token.objects.create(user=user)
        api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = _get(api_client, ME_URL)
        assert response.status_code == 200
        assert response.json()["user"]["id"] == user.id
        assert response.json()["user"]["auth_method"] == "django"

    def test_me_unauthenticated_401(self, api_client):
        assert _get(api_client, ME_URL).status_code == 401


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestVerifyEmail:
    def _create_pending(self, email, raw_token, expires=None):
        user = User.objects.create(
            username=email,
            email=email,
            is_active=False,
            email_verified=False,
            email_verification_token=hash_token(raw_token),
            email_verification_token_expires=(
                expires
                if expires is not None
                else timezone.now() + timezone.timedelta(hours=24)
            ),
        )
        user.set_unusable_password()
        user.save(update_fields=["password"])
        return user

    def test_verify_email_get_query_string_is_rejected(self, api_client):
        raw_token = "query-token"
        self._create_pending("verifyget@example.com", raw_token)
        response = _get_with_query(api_client, VERIFY_EMAIL_URL, f"token={raw_token}")
        assert response.status_code == 405
        user = User.objects.get(email="verifyget@example.com")
        assert user.is_active is False
        assert user.email_verified is False

    def test_verify_email_via_post_activates_user(self, api_client):
        raw_token = "post-token"
        self._create_pending("verifypost@example.com", raw_token)
        response = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert response.status_code == 200
        assert response.json()["token"]
        user = User.objects.get(email="verifypost@example.com")
        assert user.is_active is True
        assert user.email_verified is True
        assert user.email_verification_token is None
        assert user.email_verification_token_expires is None
        assert user.check_password(STRONG_PASSWORD) is True

    def test_verify_email_via_header_activates_user(self, api_client):
        raw_token = "header-token"
        self._create_pending("verifyheader@example.com", raw_token)
        response = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"password": STRONG_PASSWORD},
            HTTP_X_VERIFICATION_TOKEN=raw_token,
        )
        assert response.status_code == 200
        user = User.objects.get(email="verifyheader@example.com")
        assert user.email_verified is True

    def test_verify_email_missing_token_400(self, api_client):
        assert _post(api_client, VERIFY_EMAIL_URL, {}).status_code == 400

    def test_verify_email_invalid_token_400(self, api_client):
        response = _post(api_client, VERIFY_EMAIL_URL, {"token": "not-a-real-token"})
        assert response.status_code == 400

    def test_verify_email_expired_token_400(self, api_client):
        raw_token = "expired-token"
        self._create_pending(
            "expired@example.com",
            raw_token,
            expires=timezone.now() - timezone.timedelta(hours=1),
        )
        response = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert response.status_code == 400
        assert "expired" in response.json()["error"]

    def test_verify_email_missing_expiry_rejected(self, api_client):
        raw_token = "no-expiry-token"
        user = self._create_pending("noexpiry@example.com", raw_token)
        user.email_verification_token_expires = None
        user.save(update_fields=["email_verification_token_expires"])
        response = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert response.status_code == 400
        assert "expired" in response.json()["error"]
        user.refresh_from_db()
        assert user.email_verified is False

    def test_verify_email_token_is_single_use(self, api_client):
        raw_token = "single-use-token"
        self._create_pending("singleuse@example.com", raw_token)
        first = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert first.status_code == 200
        second = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert second.status_code == 400

    @override_settings(AUTH_THROTTLE_RATES={"verify_email": "2/5m"})
    def test_verify_email_is_throttled(self, api_client):
        for _ in range(2):
            response = _post(api_client, VERIFY_EMAIL_URL, {"token": "bad-token"})
            assert response.status_code == 400
        response = _post(api_client, VERIFY_EMAIL_URL, {"token": "bad-token"})
        assert response.status_code == 429

    def test_verify_email_already_verified_200(self, api_client):
        raw_token = "already-token"
        User.objects.create(
            username="already",
            email="already@example.com",
            password="x",
            is_active=True,
            email_verified=True,
            email_verification_token=hash_token(raw_token),
            email_verification_token_expires=timezone.now()
            + timezone.timedelta(hours=1),
        )
        response = _post(api_client, VERIFY_EMAIL_URL, {"token": raw_token})
        assert response.status_code == 200
        assert "already verified" in response.json()["message"]
        user = User.objects.get(email="already@example.com")
        assert user.email_verification_token is None


@pytest.mark.django_db
class TestVerifyEmailPasswordHandoff:
    """The mailbox owner sets the password; the signup password is discarded."""

    def _create_pending(self, email, raw_token):
        user = User.objects.create(
            username=email,
            email=email,
            is_active=False,
            email_verified=False,
            email_verification_token=hash_token(raw_token),
            email_verification_token_expires=timezone.now()
            + timezone.timedelta(hours=24),
        )
        user.set_unusable_password()
        user.save(update_fields=["password"])
        return user

    def test_verify_email_requires_password(self, api_client):
        raw_token = "needs-password"
        self._create_pending("needspw@example.com", raw_token)

        response = _post(api_client, VERIFY_EMAIL_URL, {"token": raw_token})
        assert response.status_code == 400
        assert response.json()["password_required"] is True

        user = User.objects.get(email="needspw@example.com")
        assert user.is_active is False
        assert user.email_verified is False
        assert user.email_verification_token == hash_token(raw_token)

        retry = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert retry.status_code == 200
        user.refresh_from_db()
        assert user.is_active is True
        assert user.check_password(STRONG_PASSWORD) is True

    def test_verify_email_rejects_weak_password_and_keeps_token(self, api_client):
        raw_token = "weak-password"
        self._create_pending("weakpw@example.com", raw_token)

        response = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": COMMON_PASSWORD},
        )
        assert response.status_code == 400

        user = User.objects.get(email="weakpw@example.com")
        assert user.is_active is False
        assert user.email_verified is False
        assert user.email_verification_token == hash_token(raw_token)

        retry = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": raw_token, "password": STRONG_PASSWORD},
        )
        assert retry.status_code == 200

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_signup_password_cannot_be_used_by_the_registrant(self, api_client):
        """Pre-hijacking regression: attacker picks the password, victim
        verifies, attacker must not retain a usable credential."""
        with patch(
            "core.email_service.RegistrationEmailService.send_verification_email",
            return_value=True,
        ) as mock_send:
            response = _post(
                api_client,
                REGISTER_URL,
                {"email": "victim@example.com", "password": WRONG_PASSWORD},
            )
        assert response.status_code == 201
        token = mock_send.call_args.kwargs["verification_token"]

        pending = User.objects.get(email="victim@example.com")
        assert pending.has_usable_password() is False
        assert pending.check_password(WRONG_PASSWORD) is False

        verify = _post(
            api_client,
            VERIFY_EMAIL_URL,
            {"token": token, "password": STRONG_PASSWORD},
        )
        assert verify.status_code == 200

        attacker_login = _post(
            api_client,
            LOGIN_URL,
            {"email": "victim@example.com", "password": WRONG_PASSWORD},
        )
        assert attacker_login.status_code == 401

        owner_login = _post(
            api_client,
            LOGIN_URL,
            {"email": "victim@example.com", "password": STRONG_PASSWORD},
        )
        assert owner_login.status_code == 200

    def test_check_verification_token_reports_pending_password(self, api_client):
        raw_token = "check-token"
        self._create_pending("checkme@example.com", raw_token)
        response = _post(api_client, VERIFY_EMAIL_CHECK_URL, {"token": raw_token})
        assert response.status_code == 200
        payload = response.json()
        assert payload["valid"] is True
        assert payload["password_required"] is True
        assert payload["email"] == "ch***@example.com"

    def test_check_verification_token_already_verified(self, api_client):
        raw_token = "check-verified-token"
        User.objects.create(
            username="checkverified",
            email="checkverified@example.com",
            password=STRONG_PASSWORD,
            is_active=True,
            email_verified=True,
            email_verification_token=hash_token(raw_token),
            email_verification_token_expires=timezone.now()
            + timezone.timedelta(hours=1),
        )
        response = _post(api_client, VERIFY_EMAIL_CHECK_URL, {"token": raw_token})
        assert response.status_code == 200
        assert response.json()["valid"] is True
        assert response.json()["password_required"] is False

    def test_check_verification_token_invalid_and_expired(self, api_client):
        invalid = _post(
            api_client, VERIFY_EMAIL_CHECK_URL, {"token": "not-a-real-token"}
        )
        assert invalid.json()["valid"] is False

        raw_token = "check-expired-token"
        user = self._create_pending("checkexpired@example.com", raw_token)
        user.email_verification_token_expires = timezone.now() - timezone.timedelta(
            hours=1
        )
        user.save(update_fields=["email_verification_token_expires"])
        expired = _post(api_client, VERIFY_EMAIL_CHECK_URL, {"token": raw_token})
        assert expired.json()["valid"] is False
        assert "expired" in expired.json()["error"]

    def test_check_verification_token_missing_400(self, api_client):
        assert _post(api_client, VERIFY_EMAIL_CHECK_URL, {}).status_code == 400


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestPasswordReset:
    def test_request_password_reset_sends_email(self, api_client, user):
        user.email_verified = True
        user.save()
        with patch(
            "core.email_service.PasswordResetEmailService.send_password_reset_email",
            return_value=True,
        ) as mock_send:
            response = _post(api_client, REQUEST_RESET_URL, {"email": user.email})
        assert response.status_code == 200
        assert mock_send.called
        raw_token = mock_send.call_args.kwargs["reset_token"]
        user.refresh_from_db()
        assert user.password_reset_token == hash_token(raw_token)
        assert user.password_reset_token != raw_token
        assert user.password_reset_token_expires is not None

    def test_request_password_reset_never_reveals_unknown_email(self, api_client):
        response = _post(api_client, REQUEST_RESET_URL, {"email": "ghost@example.com"})
        assert response.status_code == 200
        assert "reset link has been sent" in response.json()["message"]

    def test_request_password_reset_missing_email_400(self, api_client):
        assert _post(api_client, REQUEST_RESET_URL, {}).status_code == 400

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["*"])
    def test_request_password_reset_for_clerk_user_is_generic(self, api_client, user):
        user.clerk_id = "user_clerk_123"
        user.email_verified = True
        user.save()
        response = _post(api_client, REQUEST_RESET_URL, {"email": user.email})
        assert response.status_code == 200
        assert "note" not in response.json()

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["*"])
    def test_request_password_reset_responses_are_uniform(self, api_client, user):
        user.email_verified = True
        user.save()
        email_payload = {"email": user.email}
        ghost_payload = {"email": "ghost@example.com"}

        clerk = User.objects.create_user(
            username="clerkreset",
            email="clerkreset@example.com",
            password=STRONG_PASSWORD,
        )
        clerk.clerk_id = "user_clerk_456"
        clerk.save()

        with patch(
            "core.email_service.PasswordResetEmailService.send_password_reset_email",
            return_value=True,
        ):
            known = _post(api_client, REQUEST_RESET_URL, email_payload)
            unknown = _post(api_client, REQUEST_RESET_URL, ghost_payload)
            clerk_response = _post(
                api_client,
                REQUEST_RESET_URL,
                {"email": "clerkreset@example.com"},
            )

        assert (
            known.status_code
            == unknown.status_code
            == clerk_response.status_code
            == 200
        )
        assert known.json() == unknown.json() == clerk_response.json()

    @override_settings(AUTH_THROTTLE_RATES={"password_reset": "2/5m"})
    def test_request_password_reset_throttled(self, api_client):
        for _ in range(2):
            response = _post(
                api_client,
                REQUEST_RESET_URL,
                {"email": "spam@example.com"},
            )
            assert response.status_code == 200
        response = _post(
            api_client,
            REQUEST_RESET_URL,
            {"email": "spam@example.com"},
        )
        assert response.status_code == 429

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_request_password_reset_resends_verification_for_unverified(
        self, api_client
    ):
        from django.utils import timezone

        email = "pending-reset@example.com"
        user = User.objects.create_user(
            username=email,
            email=email,
            password=STRONG_PASSWORD,
            is_active=False,
        )
        user.email_verified = False
        old_raw = "old-verification-token"
        user.email_verification_token = hash_token(old_raw)
        user.email_verification_token_expires = timezone.now() + timezone.timedelta(
            hours=1
        )
        user.save()

        with patch(
            "core.email_service.RegistrationEmailService.send_verification_email",
            return_value=True,
        ) as mock_send:
            response = _post(api_client, REQUEST_RESET_URL, {"email": email})

        assert response.status_code == 200
        assert mock_send.called
        user.refresh_from_db()
        # No reset token is issued for an account that cannot log in yet, and
        # the verification token was rotated (stored hash changed).
        assert user.password_reset_token is None
        assert user.email_verification_token != hash_token(old_raw)
        assert user.email_verification_token == hash_token(
            mock_send.call_args.kwargs["verification_token"]
        )

    @override_settings(
        DJANGO_EMAIL_VERIFICATION_REQUIRED=True,
        AUTH_THROTTLE_RATES={"password_reset": "2/5m"},
    )
    def test_resend_verification_is_throttled(self, api_client):
        email = "resend-throttle@example.com"
        User.objects.create_user(
            username=email,
            email=email,
            password=STRONG_PASSWORD,
            is_active=False,
        )
        with patch(
            "core.email_service.RegistrationEmailService.send_verification_email",
            return_value=True,
        ):
            for _ in range(2):
                response = _post(api_client, REQUEST_RESET_URL, {"email": email})
                assert response.status_code == 200
            response = _post(api_client, REQUEST_RESET_URL, {"email": email})
        assert response.status_code == 429

    @override_settings(DEBUG=False)
    def test_request_password_reset_hides_delivery_status_outside_debug(
        self, api_client, user
    ):
        user.email_verified = True
        user.save()
        with patch(
            "core.email_service.PasswordResetEmailService.send_password_reset_email",
            return_value=True,
        ):
            response = _post(api_client, REQUEST_RESET_URL, {"email": user.email})
        assert response.status_code == 200
        assert "email_sent" not in response.json()

    def test_reset_password_success(self, api_client, user):
        raw_token = "reset-success-token"
        _store_reset_token(user, raw_token)

        response = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": raw_token, "new_password": STRONG_PASSWORD},
        )
        assert response.status_code == 200
        user.refresh_from_db()
        assert user.check_password(STRONG_PASSWORD)
        assert user.password_reset_token is None
        assert user.password_reset_token_expires is None

    def test_reset_password_missing_fields_400(self, api_client):
        assert _post(api_client, RESET_PASSWORD_URL, {"token": "t"}).status_code == 400

    def test_reset_password_too_short_400(self, api_client, user):
        raw_token = "short-password-token"
        _store_reset_token(user, raw_token)
        original_password = user.password
        min_length = settings.MIN_PASSWORD_LENGTH
        response = _post(
            api_client,
            RESET_PASSWORD_URL,
            {
                "token": raw_token,
                "new_password": generate_short_password(),
            },
        )
        assert response.status_code == 400
        assert f"at least {min_length}" in response.json()["error"]
        user.refresh_from_db()
        assert user.password == original_password

    def test_reset_password_rejects_common_and_numeric(self, api_client, user):
        raw_token = "weak-password-token"
        _store_reset_token(user, raw_token)

        common = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": raw_token, "new_password": COMMON_PASSWORD},
        )
        assert common.status_code == 400
        assert "too common" in common.json()["error"]

        numeric = _post(
            api_client,
            RESET_PASSWORD_URL,
            {
                "token": raw_token,
                "new_password": generate_numeric_password(),
            },
        )
        assert numeric.status_code == 400
        assert "entirely numeric" in numeric.json()["error"]

    def test_reset_password_invalid_token_400(self, api_client):
        response = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": "not-a-real-token", "new_password": STRONG_PASSWORD},
        )
        assert response.status_code == 400

    def test_reset_password_expired_token_400(self, api_client, user):
        raw_token = "expired-reset-token"
        _store_reset_token(
            user,
            raw_token,
            expires=timezone.now() - timezone.timedelta(hours=1),
        )
        response = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": raw_token, "new_password": STRONG_PASSWORD},
        )
        assert response.status_code == 400
        assert "expired" in response.json()["error"]

    def test_reset_password_missing_expiry_rejected(self, api_client, user):
        raw_token = "no-expiry-reset-token"
        _store_reset_token(user, raw_token)
        user.password_reset_token_expires = None
        user.save(update_fields=["password_reset_token_expires"])
        response = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": raw_token, "new_password": STRONG_PASSWORD},
        )
        assert response.status_code == 400
        assert "expired" in response.json()["error"]
        user.refresh_from_db()
        assert not user.check_password(STRONG_PASSWORD)

    def test_reset_password_token_is_single_use(self, api_client, user):
        raw_token = "single-use-reset-token"
        _store_reset_token(user, raw_token)
        first = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": raw_token, "new_password": STRONG_PASSWORD},
        )
        assert first.status_code == 200
        second = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": raw_token, "new_password": WRONG_PASSWORD},
        )
        assert second.status_code == 400

    def test_request_password_reset_rotates_token(self, api_client, user):
        user.email_verified = True
        user.save()
        with patch(
            "core.email_service.PasswordResetEmailService.send_password_reset_email",
            return_value=True,
        ) as mock_send:
            _post(api_client, REQUEST_RESET_URL, {"email": user.email})
            first_raw = mock_send.call_args.kwargs["reset_token"]
            _post(api_client, REQUEST_RESET_URL, {"email": user.email})
            second_raw = mock_send.call_args.kwargs["reset_token"]

        assert first_raw != second_raw
        user.refresh_from_db()
        assert user.password_reset_token == hash_token(second_raw)
        response = _post(
            api_client,
            RESET_PASSWORD_URL,
            {"token": first_raw, "new_password": STRONG_PASSWORD},
        )
        assert response.status_code == 400

    def test_verify_reset_token_valid_returns_masked_email(self, api_client, user):
        raw_token = "verify-reset-token"
        _store_reset_token(user, raw_token)
        response = _post(
            api_client,
            VERIFY_RESET_TOKEN_URL,
            {"token": raw_token},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["valid"] is True
        assert payload["email"].startswith(user.email[:2])
        assert "***" in payload["email"]

    def test_verify_reset_token_missing_token_400(self, api_client):
        assert _post(api_client, VERIFY_RESET_TOKEN_URL, {}).status_code == 400

    def test_verify_reset_token_invalid_token(self, api_client):
        response = _post(
            api_client, VERIFY_RESET_TOKEN_URL, {"token": "not-a-real-token"}
        )
        assert response.status_code == 200
        assert response.json()["valid"] is False

    def test_verify_reset_token_expired_token(self, api_client, user):
        raw_token = "expired-verify-reset-token"
        _store_reset_token(
            user,
            raw_token,
            expires=timezone.now() - timezone.timedelta(hours=1),
        )
        response = _post(
            api_client,
            VERIFY_RESET_TOKEN_URL,
            {"token": raw_token},
        )
        assert response.json()["valid"] is False

    def test_verify_reset_token_missing_expiry_invalid(self, api_client, user):
        raw_token = "no-expiry-verify-reset-token"
        _store_reset_token(user, raw_token)
        user.password_reset_token_expires = None
        user.save(update_fields=["password_reset_token_expires"])
        response = _post(
            api_client,
            VERIFY_RESET_TOKEN_URL,
            {"token": raw_token},
        )
        assert response.json()["valid"] is False


# ---------------------------------------------------------------------------
# Verification gating of protected endpoints
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestUnverifiedEnforcement:
    AI_SETTINGS_URL = "/api/ai/settings/"

    def _token_request(self, token):
        return APIRequestFactory().get(
            self.AI_SETTINGS_URL, HTTP_AUTHORIZATION=f"Token {token.key}"
        )

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_unverified_token_cannot_authenticate(self, user):
        user.email_verified = False
        user.save(update_fields=["email_verified"])
        token = Token.objects.create(user=user)
        with pytest.raises(AuthenticationFailed):
            CachedTokenAuthentication().authenticate(self._token_request(token))

    @override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
    def test_unverified_user_cannot_use_protected_ai_endpoint(self, api_client, user):
        user.email_verified = False
        user.save(update_fields=["email_verified"])
        token = Token.objects.create(user=user)
        api_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = _get(api_client, self.AI_SETTINGS_URL)
        assert response.status_code in (401, 403)

    def test_unverified_user_allowed_when_verification_off(self, user):
        user.email_verified = False
        user.save(update_fields=["email_verified"])
        token = Token.objects.create(user=user)
        result = CachedTokenAuthentication().authenticate(self._token_request(token))
        assert result is not None
