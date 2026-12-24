import secrets

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

pytestmark = [pytest.mark.django_db, pytest.mark.fast]

User = get_user_model()

SUPERUSER_ENV_VARS = (
    "DJANGO_SUPERUSER_USERNAME",
    "DJANGO_SUPERUSER_EMAIL",
    "DJANGO_SUPERUSER_PASSWORD",
    "DJANGO_SUPERUSER_AUTO_UPDATE",
)


@pytest.fixture(autouse=True)
def clear_superuser_env(monkeypatch):
    for var in SUPERUSER_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def test_create_superuser_fails_without_password():
    with pytest.raises(CommandError, match="password"):
        call_command("create_superuser")

    assert not User.objects.filter(is_superuser=True).exists()


def test_create_superuser_rejects_default_password_outside_debug(monkeypatch, settings):
    settings.DEBUG = False
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", "password")

    with pytest.raises(CommandError, match="default password"):
        call_command("create_superuser")

    assert not User.objects.filter(is_superuser=True).exists()


def test_create_superuser_creates_account_with_explicit_password(monkeypatch):
    password = secrets.token_urlsafe(24)
    monkeypatch.setenv("DJANGO_SUPERUSER_USERNAME", "ops-admin")
    monkeypatch.setenv("DJANGO_SUPERUSER_EMAIL", "ops-admin@example.org")
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", password)

    call_command("create_superuser")

    user = User.objects.get(is_superuser=True)
    assert user.username == "ops-admin"
    assert user.email == "ops-admin@example.org"
    assert user.check_password(password)
