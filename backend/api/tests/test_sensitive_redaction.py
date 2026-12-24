"""Tests for redaction of credentials from request analytics and forensic logs."""

import json

import pytest
from django.test import Client
from rest_framework.test import APIRequestFactory

from api.utils.redaction import REDACTED, redact_mapping

pytestmark = [pytest.mark.django_db, pytest.mark.fast]

# Reserved documentation address; keeps test fixtures off public IPs.
TEST_IP = "203.0.113.10"


def test_redact_mapping_masks_sensitive_keys_case_insensitively():
    data = {
        "GET": {
            "api_key": ["secret-key"],
            "Token": ["secret-token"],
            "PASSWORD": ["secret-password"],
            "q": ["approved"],
        },
        "POST": {"nested": {"refresh_token": "secret-refresh"}},
    }

    redacted = redact_mapping(data)

    assert redacted["GET"]["api_key"] == REDACTED
    assert redacted["GET"]["Token"] == REDACTED
    assert redacted["GET"]["PASSWORD"] == REDACTED
    assert redacted["GET"]["q"] == ["approved"]
    assert redacted["POST"]["nested"]["refresh_token"] == REDACTED
    assert "secret-" not in json.dumps(redacted)


def test_persist_endpoint_access_log_redacts_query_params(db):
    from api.models import EndpointAccessLog
    from api.tasks.security import persist_endpoint_access_log

    persist_endpoint_access_log(
        ip_address=TEST_IP,
        endpoint="/api/search/",
        method="POST",
        query_params={
            "GET": {"api_key": ["secret-key"], "q": ["test"]},
            "POST": {"password": ["secret-password"]},
        },
        user_agent=None,
        status_code=200,
        response_time_ms=10,
        user_id=None,
        is_flagged=False,
        flag_reason="",
    )

    log = EndpointAccessLog.objects.get(ip_address=TEST_IP)
    assert log.query_params == {
        "GET": {"api_key": REDACTED, "q": ["test"]},
        "POST": {"password": REDACTED},
    }
    assert "secret-" not in json.dumps(log.query_params)


def test_rate_limit_analytics_redacts_sensitive_params():
    from django.http import HttpResponse

    from api.middleware.rate_limit import RateLimitMiddleware

    class FakeRedis:
        def __init__(self):
            self.zadd_calls = []

        def sadd(self, *args, **kwargs):
            pass

        def zincrby(self, *args, **kwargs):
            pass

        def expire(self, *args, **kwargs):
            pass

        def zremrangebyrank(self, *args, **kwargs):
            pass

        def zadd(self, key, mapping):
            self.zadd_calls.append((key, mapping))

    middleware = RateLimitMiddleware(lambda request: HttpResponse())
    middleware.redis = FakeRedis()

    request = APIRequestFactory().post(
        "/api/search/?q=hello&api_key=secret-key&token=secret-token",
        data={"password": "secret-password", "q": "hello"},
        REMOTE_ADDR=TEST_IP,
    )
    middleware.record_api_request(request)

    assert middleware.redis.zadd_calls
    key, mapping = middleware.redis.zadd_calls[0]
    assert key == "stats:query_logs:/api/search/"
    payload = next(iter(mapping))
    query_data = json.loads(payload)
    assert query_data["get_params"]["api_key"] == REDACTED
    assert query_data["get_params"]["token"] == REDACTED
    assert query_data["get_params"]["q"] == ["hello"]
    assert query_data["post_params"]["password"] == REDACTED
    assert query_data["post_params"]["q"] == ["hello"]
    assert "secret-" not in payload


def test_forensic_middleware_redacts_sensitive_params_before_task():
    from unittest.mock import patch

    FF_PATH = "core.services.feature_flag_service.feature_flags.is_enabled"
    TASK_PATH = "api.tasks.security.persist_endpoint_access_log.delay"
    SEC_SVC = "api.services.security_service.security_service"

    def flags(name):
        return name in {
            "SECURITY_MONITORING_ENABLED",
            "SECURITY_FORENSIC_LOGGING_ENABLED",
        }

    client = Client(REMOTE_ADDR=TEST_IP)
    with (
        patch(FF_PATH, side_effect=flags),
        patch(f"{SEC_SVC}.record_signals"),
        patch(f"{SEC_SVC}.evaluate_threats", return_value=""),
        patch(TASK_PATH) as mock_task,
    ):
        client.get("/api/search/autocomplete/?api_key=secret-key&q=test")

    mock_task.assert_called_once()
    query_params = mock_task.call_args.kwargs["query_params"]
    assert query_params["GET"]["api_key"] == REDACTED
    assert query_params["GET"]["q"] == ["test"]
    assert "secret-key" not in json.dumps(mock_task.call_args.kwargs)
