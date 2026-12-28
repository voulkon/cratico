"""
Security hardening tests for task 11: CSRF for session auth and CORS cleanup.
"""

from unittest.mock import patch

import pytest
from django.conf import settings
from django.middleware.csrf import CSRF_SECRET_LENGTH
from django.test import Client, override_settings
from rest_framework.test import APIClient

LOGOUT_URL = "/api/auth/logout/"
VERSION_URL = "/api/version/"
ALLOWED_ORIGIN = "https://app.example.com"
EVIL_ORIGIN = "https://evil.example.com"
PUBLIC_CLIENT_IP = "8.8.8.8"
FF_PATH = "core.services.feature_flag_service.feature_flags.is_enabled"


def _csrf_token():
    return "a" * CSRF_SECRET_LENGTH


@pytest.fixture(autouse=True)
def _flags_off():
    with patch(FF_PATH, side_effect=lambda _name: False):
        yield


@pytest.mark.django_db
class TestSessionCsrfEnforcement:
    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["*"],
        DJANGO_EMAIL_VERIFICATION_REQUIRED=False,
        CORS_ALLOWED_ORIGINS=[ALLOWED_ORIGIN],
    )
    def test_session_mutation_without_csrf_token_rejected(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)

        response = client.post(LOGOUT_URL)

        assert response.status_code == 403
        assert "CSRF" in response.content.decode()

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["*"],
        DJANGO_EMAIL_VERIFICATION_REQUIRED=False,
        CORS_ALLOWED_ORIGINS=[ALLOWED_ORIGIN],
    )
    def test_session_mutation_with_csrf_token_allowed(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        token = _csrf_token()
        client.cookies[settings.CSRF_COOKIE_NAME] = token

        response = client.post(LOGOUT_URL, HTTP_X_CSRFTOKEN=token)

        assert response.status_code == 200

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["*"])
    def test_token_mutation_still_allowed_without_csrf(self, user):
        from rest_framework.authtoken.models import Token

        token = Token.objects.create(user=user)
        client = APIClient(enforce_csrf_checks=True)
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

        response = client.post(LOGOUT_URL)

        assert response.status_code == 200

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["*"],
        DJANGO_EMAIL_VERIFICATION_REQUIRED=False,
    )
    def test_login_ignores_stale_session_cookie(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)

        response = client.post(
            "/api/auth/login/",
            {"email": user.email, "password": "testpass123"},
            format="json",
        )

        assert response.status_code == 200

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["*"],
        DJANGO_EMAIL_VERIFICATION_REQUIRED=False,
    )
    def test_password_reset_ignores_stale_session_cookie(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)

        response = client.post(
            "/api/auth/request-password-reset/",
            {"email": user.email},
            format="json",
        )

        assert response.status_code == 200


class TestCorsHeaders:
    @override_settings(CORS_ALLOWED_ORIGINS=[ALLOWED_ORIGIN])
    def test_allowed_origin_gets_exact_origin(self):
        client = Client()
        response = client.get(
            VERSION_URL,
            HTTP_ORIGIN=ALLOWED_ORIGIN,
            HTTP_X_FORWARDED_FOR=PUBLIC_CLIENT_IP,
        )

        assert response["Access-Control-Allow-Origin"] == ALLOWED_ORIGIN
        assert response["Access-Control-Allow-Credentials"] == "true"

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["*"],
        CORS_ALLOWED_ORIGINS=[ALLOWED_ORIGIN],
        ANON_API_DAILY_LIMIT=1,
    )
    def test_rate_limited_429_gets_cors_headers(self):
        client = Client()
        request_kwargs = {
            "HTTP_ORIGIN": ALLOWED_ORIGIN,
            "HTTP_X_FORWARDED_FOR": PUBLIC_CLIENT_IP,
        }

        assert client.get(VERSION_URL, **request_kwargs).status_code == 200
        response = client.get(VERSION_URL, **request_kwargs)

        assert response.status_code == 429
        assert response["Access-Control-Allow-Origin"] == ALLOWED_ORIGIN
        assert response["Access-Control-Allow-Credentials"] == "true"

    @override_settings(
        DEBUG=False,
        ALLOWED_HOSTS=["*"],
        CORS_ALLOWED_ORIGINS=[ALLOWED_ORIGIN],
    )
    def test_rate_limited_response_has_no_hardcoded_localhost_origin(self):
        client = Client()
        response = client.get(
            VERSION_URL,
            HTTP_ORIGIN=EVIL_ORIGIN,
            HTTP_X_FORWARDED_FOR=PUBLIC_CLIENT_IP,
        )

        assert response.status_code == 200
        assert "X-RateLimit-Limit" in response
        assert "Access-Control-Allow-Origin" not in response

    def test_disallowed_origin_gets_no_cors_headers(self):
        client = Client()
        response = client.get(
            VERSION_URL,
            HTTP_ORIGIN=EVIL_ORIGIN,
            HTTP_X_FORWARDED_FOR=PUBLIC_CLIENT_IP,
        )

        assert "Access-Control-Allow-Origin" not in response


def test_no_wildcard_credentialed_cors():
    assert getattr(settings, "CORS_ALLOW_ALL_ORIGINS", False) is False
    assert settings.CORS_ALLOWED_ORIGINS
    assert getattr(settings, "CORS_ALLOW_CREDENTIALS", False) is True


def test_default_auth_classes_enforce_csrf_and_drop_basic_auth():
    classes = settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"]
    assert "api.authentication.EmailVerifiedSessionAuthentication" in classes
    assert "api.authentication.CsrfExemptSessionAuthentication" not in classes
    assert "api.authentication.EmailVerifiedBasicAuthentication" not in classes
