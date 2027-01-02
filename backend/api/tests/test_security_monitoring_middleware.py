"""
Integration tests for the Security Monitoring middleware.

These tests verify the middleware chain end-to-end:
  1. SECURITY_MONITORING_ENABLED flag gates everything
  2. Banned IPs receive 403
  3. Clean IPs pass through normally
  4. Velocity threshold triggers auto-ban
  5. Strike threshold triggers auto-ban
  6. SECURITY_AUTO_BAN_ENABLED must be on for enforcement
  7. SECURITY_FORENSIC_LOGGING_ENABLED logs all requests

Strategy:
  - Use Django's test Client, which goes through the full middleware stack.
  - Mock the SecurityService at the singleton level so we control Redis
    state without needing an actual Redis instance.
  - Feature flags are patched at the source:
      core.services.feature_flag_service.feature_flags
    because the middleware imports them locally (inside __call__, _finalize,
    and _maybe_log_forensic).
  - Celery tasks are patched at their definition site:
      api.tasks.security.persist_endpoint_access_log.delay

These are NOT true end-to-end tests (no real Redis), but they exercise the
middleware → service → response path with real Django request/response cycles.
Tagged as @pytest.mark.integration because they instantiate the full app.
"""

import io
import time
from unittest.mock import MagicMock, patch

import pytest
from django.http import HttpResponse
from django.test import Client, RequestFactory
from loguru import logger


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FF_PATH = "core.services.feature_flag_service.feature_flags"
TASK_PATH = "api.tasks.security.persist_endpoint_access_log.delay"
# security.py imports security_service locally (inside the function), so the
# patch target is its definition module, not the middleware module.
SEC_SVC = "api.services.security_service.security_service"


def _flags_enabled(*flag_names):
    """Return a side_effect that enables multiple feature flags."""

    def _check(name):
        return name in flag_names

    return _check


def _all_flags_disabled():
    """Return a side_effect that disables all feature flags."""
    return lambda _name: False


# The search autocomplete endpoint is AllowAny — good for testing.
API_PATH = "/api/search/autocomplete/?q=test"


# ---------------------------------------------------------------------------
# 1. Feature Flag Gating
# ---------------------------------------------------------------------------


class TestFeatureFlagGating:
    """Tests that the middleware does nothing when flags are off."""

    def test_allows_normal_request_when_security_disabled(self):
        """When SECURITY_MONITORING_ENABLED is off, all requests pass through."""
        client = Client(REMOTE_ADDR="10.0.0.100")

        with patch(
            f"{FF_PATH}.is_enabled",
            side_effect=_all_flags_disabled(),
        ):
            response = client.get(API_PATH)

        # The search endpoint might not exist in test DB, but the middleware
        # should not block — any response other than 403 means security
        # didn't interfere.
        assert response.status_code != 403, (
            "Security middleware blocked a request when SECURITY_MONITORING_ENABLED is off"
        )

    def test_bypasses_non_api_paths(self):
        """Middleware should skip non-/api/ paths entirely."""
        client = Client(REMOTE_ADDR="10.0.0.100")

        with patch(
            f"{FF_PATH}.is_enabled",
            side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
        ):
            # Hit a path that does NOT start with /api/. There is no such
            # route in the URLconf, so Django returns 404 — but the middleware
            # must not block it (a block would be 403).
            response = client.get("/admin/login/")

        # Should not be blocked regardless of security state
        assert response.status_code != 403, (
            f"Non-API path was blocked: {response.status_code}"
        )


# ---------------------------------------------------------------------------
# 2. Ban Enforcement (Fast Path)
# ---------------------------------------------------------------------------


class TestBanEnforcement:
    """Tests that banned IPs are blocked with 403."""

    def test_banned_ip_receives_403(self):
        """A banned IP should get 403 before the view runs."""
        client = Client(REMOTE_ADDR="10.0.0.200")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=True,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=False,
            ),
            patch(TASK_PATH),
        ):
            response = client.get(API_PATH)

        assert response.status_code == 403, (
            f"Expected 403 for banned IP, got {response.status_code}"
        )

        body = response.json()
        assert "Access denied" in body.get("error", "")
        assert "blocked" in body.get("detail", "").lower()

    def test_clean_ip_passes_through(self):
        """An unbanned IP with no threats should get a normal response."""
        client = Client(REMOTE_ADDR="10.0.0.201")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ),
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value=None,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=False,
            ),
            patch(TASK_PATH),
        ):
            response = client.get(API_PATH)

        # Should not be 403
        assert response.status_code != 403, (
            f"Clean IP was blocked: {response.status_code}"
        )


# ---------------------------------------------------------------------------
# 3. Auto-Ban on Threat Detection
# ---------------------------------------------------------------------------


class TestAutoBan:
    """Tests that thresholds trigger auto-ban when enforcement is on."""

    def test_auto_ban_triggers_when_threat_detected(self):
        """When evaluate_threats returns a reason and auto-ban is on,
        the response should be 403 and ban_ip should be called."""
        client = Client(REMOTE_ADDR="10.0.0.202")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled(
                    "SECURITY_MONITORING_ENABLED", "SECURITY_AUTO_BAN_ENABLED"
                ),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ),
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value="velocity",
            ),
            patch(
                "api.middleware.security_monitoring.security_service.ban_ip"
            ) as mock_ban,
            patch(
                "api.middleware.security_monitoring.security_service._redis",
                MagicMock(),
            ) as mock_redis,
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=True,
            ),
            patch(TASK_PATH),
        ):
            mock_redis.get.return_value = b"150"
            # Use a truly public endpoint (AllowAny) so the view returns 200
            # and the middleware can overwrite it with 403 on auto-ban.
            response = client.get("/api/system/config/auth/")

        assert response.status_code == 403
        body = response.json()
        assert "Access denied" in body.get("error", "")
        assert "suspicious" in body.get("detail", "").lower()

        mock_ban.assert_called_once()
        call_args, _ = mock_ban.call_args
        assert call_args[0] == "10.0.0.202"
        assert call_args[1] == "velocity"

    def test_threat_without_auto_ban_does_not_block(self):
        """When a threat is detected but SECURITY_AUTO_BAN_ENABLED is off,
        the request should NOT be blocked."""
        client = Client(REMOTE_ADDR="10.0.0.203")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ),
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value="scan",
            ),
            patch(
                "api.middleware.security_monitoring.security_service.ban_ip"
            ) as mock_ban,
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=True,
            ),
            patch(TASK_PATH),
        ):
            response = client.get(API_PATH)

        assert response.status_code != 403
        mock_ban.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Signal Recording
# ---------------------------------------------------------------------------


class TestSignalRecording:
    """Tests that record_signals is called for non-banned IPs."""

    def test_record_signals_called_for_clean_ip(self):
        """record_signals should be invoked with the correct args."""
        client = Client(REMOTE_ADDR="10.0.0.204")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ) as mock_record,
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value=None,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=False,
            ),
            patch(TASK_PATH),
        ):
            client.get(API_PATH)

        mock_record.assert_called_once()
        call_args = mock_record.call_args
        assert call_args[0][0] == "10.0.0.204"

    def test_record_signals_not_called_for_banned_ip(self):
        """Banned IPs skip signal recording to avoid amplifying."""
        client = Client(REMOTE_ADDR="10.0.0.205")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=True,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ) as mock_record,
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=False,
            ),
            patch(TASK_PATH),
        ):
            client.get(API_PATH)

        mock_record.assert_not_called()


# ---------------------------------------------------------------------------
# 5. Forensic Logging
# ---------------------------------------------------------------------------


class TestForensicLogging:
    """Tests that forensic logging is dispatched correctly."""

    def test_forensic_task_called_for_flagged_ip(self):
        """When an IP is flagged for forensics, the Celery task should fire."""
        client = Client(REMOTE_ADDR="10.0.0.206")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ),
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value=None,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=True,
            ),
            patch(TASK_PATH) as mock_task,
        ):
            client.get(API_PATH)

        mock_task.assert_called_once()
        _, kwargs = mock_task.call_args
        assert kwargs["ip_address"] == "10.0.0.206"
        assert kwargs["is_flagged"] is True
        assert "endpoint" in kwargs
        assert "status_code" in kwargs

    def test_forensic_task_not_called_when_not_flagged_and_forensic_off(self):
        """Clean IP with no forensic flags should not trigger DB writes."""
        client = Client(REMOTE_ADDR="10.0.0.207")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ),
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value=None,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=False,
            ),
            patch(TASK_PATH) as mock_task,
        ):
            client.get(API_PATH)

        mock_task.assert_not_called()

    def test_forensic_logging_all_when_flag_enabled(self):
        """When SECURITY_FORENSIC_LOGGING_ENABLED is on, ALL requests are logged."""
        client = Client(REMOTE_ADDR="10.0.0.208")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled(
                    "SECURITY_MONITORING_ENABLED",
                    "SECURITY_FORENSIC_LOGGING_ENABLED",
                ),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ),
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value=None,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=False,
            ),
            patch(TASK_PATH) as mock_task,
        ):
            client.get(API_PATH)

        mock_task.assert_called_once()
        _, kwargs = mock_task.call_args
        # is_flagged=False — normal traffic, just logged globally
        assert kwargs["is_flagged"] is False


# ---------------------------------------------------------------------------
# 6. Already-Banned Flag Propagation
# ---------------------------------------------------------------------------


class TestAlreadyBannedFlag:
    """Tests the _security_already_banned request flag propagation."""

    def test_already_banned_flag_prevents_double_ban(self):
        """When security.py sets _security_already_banned, the response
        middleware should not call record_signals or ban_ip again."""
        client = Client(REMOTE_ADDR="10.0.0.210")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled(
                    "SECURITY_MONITORING_ENABLED", "SECURITY_AUTO_BAN_ENABLED"
                ),
            ),
            patch(
                "api.middleware.security_monitoring.security_service.is_banned",
                return_value=False,
            ),
            patch(
                "api.middleware.security_monitoring.security_service.record_signals"
            ) as mock_record,
            patch(
                "api.middleware.security_monitoring.security_service.evaluate_threats",
                return_value="strikes",
            ) as mock_eval,
            patch(
                "api.middleware.security_monitoring.security_service.ban_ip"
            ) as mock_ban,
            patch(
                "api.middleware.security_monitoring.security_service.is_flagged_for_forensics",
                return_value=True,
            ),
            patch(TASK_PATH),
        ):
            # Inject the _security_already_banned flag via a monkey-patched
            # __call__ so _finalize sees it.
            from api.middleware.security_monitoring import (
                SecurityMonitoringResponseMiddleware,
            )

            original_call = SecurityMonitoringResponseMiddleware.__call__

            def patched_call(self, request):
                request._security_already_banned = True
                return original_call(self, request)

            with patch.object(
                SecurityMonitoringResponseMiddleware, "__call__", patched_call
            ):
                response = client.get(API_PATH)

        mock_record.assert_not_called()
        mock_eval.assert_not_called()
        mock_ban.assert_not_called()
        assert response.status_code != 403


# ---------------------------------------------------------------------------
# 8. Path-probe strikes (dotfile/sensitive-file scanning via request path)
# ---------------------------------------------------------------------------


class TestPathProbeStrikes:
    """
    Requests FOR well-known sensitive targets (/api/.env, /api/.git/config,
    wp-admin, ...) are never legitimate API paths here. Each hit must record
    a strike via the same pipeline as param attacks, so a burst of probes
    crosses SECURITY_STRIKE_THRESHOLD and auto-bans the IP.

    Regression context: /api/.env, /api/v1/.env, /api/v2/.env were observed
    live on preview-test and generated ZERO strikes — the param scanner never
    sees the request path, and 3 distinct endpoints is far below the scan
    threshold (80).
    """

    INSTANT_BAN_PATHS = [
        "/api/.env",
        "/api/v1/.env",
        "/api/v2/.env",
        "/api/.env.bak",
        "/api/.env/public/.env",
        "/api/.git/config",
        "/api/.aws/credentials",
        "/api/id_rsa",
        "/api/.htaccess",
        "/api/orders/../admin/config.json",
    ]

    STRIKE_PATHS = [
        "/api/wp-admin/setup.php",
        "/api/phpmyadmin/index.php",
        "/api/backup.sql",
        "/api/composer.json",
        "/api/console/api_server",
    ]

    def test_instant_ban_probes_ban_on_first_hit(self):
        for probe in self.INSTANT_BAN_PATHS:
            client = Client(REMOTE_ADDR="10.0.0.220")

            with (
                patch(
                    f"{FF_PATH}.is_enabled",
                    side_effect=_flags_enabled(
                        "SECURITY_MONITORING_ENABLED", "SECURITY_AUTO_BAN_ENABLED"
                    ),
                ),
                patch(f"{SEC_SVC}.record_strike", return_value=1),
                patch(f"{SEC_SVC}.ban_ip") as mock_ban,
            ):
                client.get(probe)

            mock_ban.assert_called_once()
            assert mock_ban.call_args.args[1] == "scan", (
                f"{probe} did not trigger an instant ban"
            )

    def test_strike_probes_do_not_ban_on_first_hit(self):
        for probe in self.STRIKE_PATHS:
            client = Client(REMOTE_ADDR="10.0.0.220")

            with (
                patch(
                    f"{FF_PATH}.is_enabled",
                    side_effect=_flags_enabled("SECURITY_MONITORING_ENABLED"),
                ),
                patch(
                    f"{SEC_SVC}.record_strike",
                    return_value=1,
                ) as mock_strike,
                patch(
                    f"{SEC_SVC}.ban_ip"
                ) as mock_ban,
            ):
                client.get(probe)

            mock_strike.assert_called_once()
            event_type = mock_strike.call_args.kwargs["event_type"]
            assert event_type.startswith("path_probe:"), (
                f"{probe} did not record a path_probe strike (got {event_type!r})"
            )
            mock_ban.assert_not_called()  # strike 1 < threshold 5

    def test_probe_burst_crosses_threshold_and_bans(self):
        """5+ probes from one IP -> ban_ip called with reason 'strikes'."""
        import itertools

        _strike_counter = itertools.count(start=1)  # 1, 2, 3, ...
        client = Client(REMOTE_ADDR="10.0.0.221")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled(
                    "SECURITY_MONITORING_ENABLED", "SECURITY_AUTO_BAN_ENABLED"
                ),
            ),
            patch(
                f"{SEC_SVC}.record_strike",
                # Realistic increment: 1, 2, 3, 4, 5 — the ban fires only when
                # the count reaches the threshold (5), i.e. on the last probe.
                # (itertools.count is stateful across calls, unlike a lambda
                # that rebuilds its list each time.)
                side_effect=lambda ip, event_type: next(_strike_counter),
            ) as mock_strike,
            patch(
                f"{SEC_SVC}.ban_ip"
            ) as mock_ban,
        ):
            for probe in ("/api/wp-login.php", "/api/phpmyadmin/index.php",
                          "/api/backup.sql", "/api/composer.json",
                          "/api/console/api_server"):
                client.get(probe)

        assert mock_strike.call_count == 5
        mock_ban.assert_called_once()
        call_args, call_kwargs = mock_ban.call_args
        assert call_args[0] == "10.0.0.221"
        assert call_args[1] == "strikes"
        assert call_kwargs.get("strike_count") == 5

    def test_legitimate_paths_never_match_probe_patterns(self):
        """Normal API paths (including ones with dots/numbers) must not trip
        the probe patterns.

        Pure pattern-level check (no live views): real views crash on
        AnonymousUser filtering for nonexistent objects, which is orthogonal
        to what we're asserting — that the probe REGEXES don't match.
        """
        from api.middleware.security import SecurityMonitoringMiddleware

        legitimate = [
            "/api/system/config/auth/",
            "/api/search/autocomplete/",
            "/api/decisions/31946583/",
            "/api/notifications/batches/280/summary/",
            "/api/browse/entities/",
            "/api/user-data/bookmarks/",
            "/api/auth/login/",
            "/api/system/rate-limit/status/1/",
            "/api/some.endpoint/",  # a dot mid-path, not a trailing extension
            "/api/blog",  # ends in "log" but is not a log file
            "/api/catalog",
        ]
        middleware = SecurityMonitoringMiddleware(lambda r: None)
        for path in legitimate:
            assert not any(
                p.search(path) for p, _ in middleware.compiled_path_patterns
            ), f"Legitimate path {path} matched a probe pattern"

    def test_probe_strike_gated_by_security_flag(self):
        """With SECURITY_MONITORING_ENABLED off, probes record no strikes."""
        client = Client(REMOTE_ADDR="10.0.0.223")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_all_flags_disabled(),
            ),
            patch(
                f"{SEC_SVC}.record_strike"
            ) as mock_strike,
        ):
            client.get("/api/.env")

        mock_strike.assert_not_called()


class TestSecurityEventLogging:
    """Stable warning lines for Loki alerts, without secrets."""

    @pytest.fixture
    def loguru_capture(self):
        stream = io.StringIO()
        handler_id = logger.add(stream, format="{message}")
        yield stream
        logger.remove(handler_id)

    def test_auth_denied_logs_warning_once_and_omits_query(self, loguru_capture):
        client = Client(REMOTE_ADDR="10.0.0.240")

        with patch(
            f"{FF_PATH}.is_enabled",
            side_effect=_all_flags_disabled(),
        ):
            first = client.get("/api/auth/me/?token=supersecret")
            second = client.get("/api/auth/me/?token=supersecret")

        assert first.status_code == 401
        assert second.status_code == 401
        output = loguru_capture.getvalue()
        assert output.count("Security event: auth_denied status=401") == 1
        assert "ip=10.0.0.240" in output
        assert "path=/api/auth/me/" in output
        assert "supersecret" not in output

    def test_server_error_logs_warning(self, loguru_capture):
        from api.middleware.security_monitoring import (
            SecurityMonitoringResponseMiddleware,
        )

        middleware = SecurityMonitoringResponseMiddleware(lambda r: None)
        request = RequestFactory().get("/api/search/autocomplete/?q=test")
        request._dont_enforce_csrf_checks = True

        middleware._finalize(
            HttpResponse(status=500),
            request,
            "10.0.0.241",
            time.monotonic(),
            security_enabled=False,
        )

        output = loguru_capture.getvalue()
        assert "Security event: server_error status=500" in output
        assert "ip=10.0.0.241" in output
        assert "path=/api/search/autocomplete/" in output

    def test_server_error_logs_warning_via_response_middleware(self, loguru_capture):
        from api.middleware.security_monitoring import (
            SecurityMonitoringResponseMiddleware,
        )

        middleware = SecurityMonitoringResponseMiddleware(
            lambda r: HttpResponse(status=503)
        )
        request = RequestFactory().get("/api/search/autocomplete/")

        with patch(
            f"{FF_PATH}.is_enabled",
            side_effect=_all_flags_disabled(),
        ):
            middleware(request)

        assert "Security event: server_error status=503" in loguru_capture.getvalue()

    def test_strike_log_format_is_stable(self, loguru_capture):
        """Guard the substrings the Grafana alert rules match."""
        from api.services.security_service import security_service

        fake_redis = MagicMock()
        fake_redis.get.return_value = b"1"
        with patch.object(security_service, "_redis", fake_redis):
            security_service.record_strike("10.0.0.242", event_type="path_probe:0")

        assert (
            "Security strike recorded for 10.0.0.242: path_probe:0 (count=1)"
            in loguru_capture.getvalue()
        )


class TestBannedRequestsNotPersisted:
    def test_banned_ip_request_is_not_persisted(self):
        client = Client(REMOTE_ADDR="10.0.0.230")

        with (
            patch(
                f"{FF_PATH}.is_enabled",
                side_effect=_flags_enabled(
                    "SECURITY_MONITORING_ENABLED", "SECURITY_FORENSIC_LOGGING_ENABLED"
                ),
            ),
            patch(f"{SEC_SVC}.is_banned", return_value=True),
            patch(TASK_PATH) as mock_task,
        ):
            response = client.get(API_PATH)

        assert response.status_code == 403
        mock_task.assert_not_called()
