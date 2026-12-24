import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.fast]

BACKEND_DIR = Path(__file__).resolve().parents[3]


def _run_settings_script(script, **env_overrides):
    env = os.environ.copy()
    env.pop("DJANGO_SECRET_KEY", None)
    env["DJANGO_SETTINGS_MODULE"] = "diavgeia_project.settings"
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def test_production_settings_enforce_csrf_cors_and_cookie_samesite():
    script = (
        "import diavgeia_project.settings as s; "
        "assert s.SESSION_COOKIE_SAMESITE == 'Lax'; "
        "assert s.CSRF_COOKIE_SAMESITE == 'Lax'; "
        "assert getattr(s, 'CORS_ALLOW_ALL_ORIGINS', False) is False; "
        "assert s.CORS_ALLOWED_ORIGINS == ['https://app.example.com']; "
        "assert s.CORS_ALLOW_CREDENTIALS is True; "
        "classes = s.REST_FRAMEWORK['DEFAULT_AUTHENTICATION_CLASSES']; "
        "assert 'api.authentication.EmailVerifiedSessionAuthentication' in classes; "
        "assert 'api.authentication.CsrfExemptSessionAuthentication' not in classes; "
        "assert 'api.authentication.EmailVerifiedBasicAuthentication' not in classes"
    )

    result = _run_settings_script(
        script,
        DEBUG="false",
        ENABLE_SSL="true",
        DJANGO_SECRET_KEY="prod-test-secret-key",
        FRONTEND_DOMAINS="https://app.example.com",
    )

    assert result.returncode == 0, result.stderr


def test_debug_settings_do_not_allow_all_cors_origins():
    script = (
        "import diavgeia_project.settings as s; "
        "assert getattr(s, 'CORS_ALLOW_ALL_ORIGINS', False) is False; "
        "assert s.CORS_ALLOWED_ORIGINS"
    )

    result = _run_settings_script(script, DEBUG="true")

    assert result.returncode == 0, result.stderr
