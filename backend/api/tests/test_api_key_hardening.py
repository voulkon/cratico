"""
Tests for API key hardening (notes/security/14-api-key-hardening.md).

Covers:
  - API keys are stored as SHA-256 hashes plus a short display prefix.
  - Header authentication (X-API-Key / Authorization) uses the hashed lookup.
  - Inactive users and unverified emails are rejected.
  - Query-string API keys are ignored and never authenticate a request.
  - Rotation command reveals a new key once and invalidates the old one.
"""

import hashlib
import re

import pytest
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIClient, APIRequestFactory

from api.authentication import ApiKeyAuthentication
from users.models import CustomUser
from users.tokens import API_KEY_PREFIX_LENGTH, hash_api_key

pytestmark = [pytest.mark.django_db, pytest.mark.fast]

ME_URL = "/api/auth/me/"


def _auth(**headers):
    request = APIRequestFactory().get(ME_URL, **headers)
    return ApiKeyAuthentication().authenticate(request)


# ---------------------------------------------------------------------------
# Storage / hashing
# ---------------------------------------------------------------------------


def test_rotate_api_key_stores_hash_and_prefix_not_plaintext(user):
    raw_key = user.rotate_api_key()
    user.refresh_from_db()

    assert raw_key
    assert user.api_key_hash == hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    assert user.api_key_prefix == raw_key[:API_KEY_PREFIX_LENGTH]
    assert user.masked_api_key == f"{user.api_key_prefix}..."
    assert raw_key != user.api_key_hash
    assert "api_key" not in {f.name for f in CustomUser._meta.get_fields()}


def test_hashed_lookup_authenticates_user(user):
    raw_key = user.rotate_api_key()

    result = _auth(HTTP_X_API_KEY=raw_key)

    assert result is not None
    authenticated_user, auth_key = result
    assert authenticated_user.pk == user.pk
    assert auth_key == raw_key


def test_stored_hash_is_not_accepted_as_the_key(user):
    user.rotate_api_key()
    user.refresh_from_db()

    assert _auth(HTTP_X_API_KEY=user.api_key_hash) is None


def test_hash_lookup_is_single_query(user):
    raw_key = user.rotate_api_key()

    with CaptureQueriesContext(connection) as ctx:
        result = _auth(HTTP_X_API_KEY=raw_key)

    assert result[0].pk == user.pk
    user_queries = [q for q in ctx.captured_queries if "users_customuser" in q["sql"]]
    assert len(user_queries) == 1


# ---------------------------------------------------------------------------
# Header extraction / query rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"HTTP_X_API_KEY": "KEY"},
        {"HTTP_AUTHORIZATION": "Api-Key KEY"},
        {"HTTP_AUTHORIZATION": "api-key KEY"},
        {"HTTP_AUTHORIZATION": "Bearer KEY"},
    ],
)
def test_supported_headers_authenticate(user, headers):
    raw_key = user.rotate_api_key()
    resolved_headers = {k: v.replace("KEY", raw_key) for k, v in headers.items()}

    result = _auth(**resolved_headers)

    assert result is not None
    assert result[0].pk == user.pk


def test_query_param_api_key_is_ignored(user):
    raw_key = user.rotate_api_key()
    request = APIRequestFactory().get(ME_URL, {"api_key": raw_key})

    assert ApiKeyAuthentication().authenticate(request) is None


def test_query_param_key_cannot_access_protected_endpoint(user):
    raw_key = user.rotate_api_key()
    client = APIClient()

    response = client.get(f"{ME_URL}?api_key={raw_key}")

    assert response.status_code in (401, 403)


def test_header_key_authenticates_protected_endpoint(user):
    raw_key = user.rotate_api_key()
    client = APIClient()

    response = client.get(ME_URL, HTTP_X_API_KEY=raw_key)

    assert response.status_code == 200
    assert response.json()["user"]["id"] == user.id


# ---------------------------------------------------------------------------
# Policy checks
# ---------------------------------------------------------------------------


def test_inactive_user_is_rejected(user):
    raw_key = user.rotate_api_key()
    user.is_active = False
    user.save(update_fields=["is_active"])

    with pytest.raises(AuthenticationFailed):
        _auth(HTTP_X_API_KEY=raw_key)


@override_settings(DJANGO_EMAIL_VERIFICATION_REQUIRED=True)
def test_unverified_user_is_rejected_then_allowed_after_verification(user):
    raw_key = user.rotate_api_key()

    with pytest.raises(AuthenticationFailed):
        _auth(HTTP_X_API_KEY=raw_key)

    user.email_verified = True
    user.save(update_fields=["email_verified"])

    result = _auth(HTTP_X_API_KEY=raw_key)
    assert result[0].pk == user.pk


# ---------------------------------------------------------------------------
# Rotation command
# ---------------------------------------------------------------------------


def test_rotate_command_reveals_new_key_once_and_invalidates_old(user):
    old_key = user.rotate_api_key()
    from io import StringIO

    out = StringIO()
    call_command("rotate_api_key", user.username, stdout=out)

    output = out.getvalue()
    match = re.search(rf"{re.escape(user.username)}: (\S+)", output)
    assert match, output
    new_key = match.group(1)
    assert new_key != old_key

    assert _auth(HTTP_X_API_KEY=old_key) is None
    assert _auth(HTTP_X_API_KEY=new_key)[0].pk == user.pk

    user.refresh_from_db()
    assert user.api_key_hash == hash_api_key(new_key)


def test_rotate_command_all_only_rotates_existing_keys(user):
    keyed_raw = user.rotate_api_key()
    unkeyed = CustomUser.objects.create_user(
        username="unkeyed", password="testpass123", is_active=True
    )
    from io import StringIO

    out = StringIO()
    call_command("rotate_api_key", "--all", stdout=out)

    assert _auth(HTTP_X_API_KEY=keyed_raw) is None
    unkeyed.refresh_from_db()
    assert unkeyed.api_key_hash is None
