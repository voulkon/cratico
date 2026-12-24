import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.fast]

BACKEND_DIR = Path(__file__).resolve().parents[3]


def _import_settings(**env_overrides):
    env = os.environ.copy()
    env.pop("DJANGO_SECRET_KEY", None)
    env["DJANGO_SETTINGS_MODULE"] = "diavgeia_project.settings"
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-c", "import diavgeia_project.settings"],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def test_production_refuses_missing_secret_key():
    result = _import_settings(DEBUG="false")

    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY must be set when DEBUG is false" in result.stderr


def test_production_refuses_committed_fallback_secret_key():
    from diavgeia_project.settings.base import default_unsafe_secret_key

    result = _import_settings(
        DEBUG="false",
        DJANGO_SECRET_KEY=default_unsafe_secret_key,
    )

    assert result.returncode != 0
    assert "committed development fallback" in result.stderr


def test_production_accepts_explicit_secret_key():
    result = _import_settings(DEBUG="false", DJANGO_SECRET_KEY="prod-test-secret-key")

    assert result.returncode == 0, result.stderr


def test_debug_keeps_local_fallback_secret_key():
    result = _import_settings(DEBUG="true")

    assert result.returncode == 0, result.stderr


def test_enable_ssl_enables_secure_cookies_redirect_and_hsts():
    script = (
        "import diavgeia_project.settings as s; "
        "assert s.SECURE_PROXY_SSL_HEADER == ('HTTP_X_FORWARDED_PROTO', 'https'); "
        "assert s.SECURE_SSL_REDIRECT is True; "
        "assert s.SESSION_COOKIE_SECURE is True; "
        "assert s.CSRF_COOKIE_SECURE is True; "
        "assert s.SECURE_HSTS_SECONDS > 0"
    )
    env = os.environ.copy()
    env.pop("DJANGO_SECRET_KEY", None)
    env["DJANGO_SETTINGS_MODULE"] = "diavgeia_project.settings"
    env["DEBUG"] = "false"
    env["DJANGO_SECRET_KEY"] = "prod-test-secret-key"
    env["ENABLE_SSL"] = "true"

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
