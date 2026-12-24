"""API-level tests for AI spend/consent/model controls."""

from decimal import Decimal
from unittest.mock import Mock, patch

import pytest
from django.test import override_settings

from core.models.ai_interaction_log import AIInteractionLog
from core.models.user_ai_settings import UserAISettings

pytestmark = pytest.mark.django_db


class TestModelPreferenceControls:
    def test_max_tokens_is_clamped(self, authenticated_client):
        resp = authenticated_client.put(
            "/api/ai/model-preference/",
            {"max_tokens": 999999},
            content_type="application/json",
        )
        assert resp.status_code == 200
        assert resp.json()["max_tokens"] == 16000

        resp = authenticated_client.put(
            "/api/ai/model-preference/",
            {"max_tokens": 0},
            content_type="application/json",
        )
        assert resp.status_code == 200
        assert resp.json()["max_tokens"] == 1

    def test_unlisted_model_rejected(self, authenticated_client):
        resp = authenticated_client.put(
            "/api/ai/model-preference/",
            {"preferred_model": "openai/gpt-4o"},
            content_type="application/json",
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "model_not_allowed"

    def test_allowlisted_model_accepted(self, authenticated_client):
        resp = authenticated_client.put(
            "/api/ai/model-preference/",
            {"preferred_model": "qwen/qwen3.7-flash"},
            content_type="application/json",
        )
        assert resp.status_code == 200
        assert resp.json()["preferred_model"] == "qwen/qwen3.7-flash"

    def test_settings_exposes_system_key_allowance(self, authenticated_client):
        resp = authenticated_client.get("/api/ai/settings/")
        assert resp.status_code == 200
        data = resp.json()
        assert data["system_key_budget_usd"] == "0.20"
        assert data["system_key_spent_usd"] == "0.00"
        assert data["system_key_remaining_usd"] == "0.20"
        assert data["system_key_exhausted"] is False


class TestDecisionEndpointPreflight:
    def test_unlisted_model_rejected(self, authenticated_client, decision):
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/summarize/",
            {"model": "openai/gpt-4o"},
            format="json",
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "model_not_allowed"

    def test_declined_consent_rejected_for_summary(
        self, authenticated_client, decision
    ):
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/summarize/",
            {},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "consent_required"

    def test_unverified_user_rejected_for_system_key(
        self, authenticated_client, user, decision
    ):
        user.ai_system_key_accepted = True
        user.email_verified = False
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/summarize/",
            {},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "email_verification_required"

    def test_declined_consent_rejected_for_one_liner(
        self, authenticated_client, decision
    ):
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/one-liner/",
            {},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "consent_required"

    def test_monthly_budget_exhausted_rejected(
        self, authenticated_client, user, decision
    ):
        user.ai_system_key_accepted = True
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        UserAISettings.objects.create(user=user, monthly_budget_usd=Decimal("10.00"))
        AIInteractionLog.objects.create(
            user=user,
            billed_to="SYSTEM",
            provider="OPENROUTER",
            model_name="qwen/qwen3.7-flash",
            cost_usd=Decimal("10.00"),
            status="SUCCESS",
        )

        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/summarize/",
            {},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "monthly_budget_exceeded"

    @override_settings(AI_KILL_SWITCH=True)
    def test_kill_switch_rejects_requests(self, authenticated_client, decision):
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/summarize/",
            {},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "kill_switch"


class TestNotificationOverrideControls:
    def _batch(self, user, notification_subscription):
        from conftest import NotificationBatchFactory

        preference = user.notification_preference
        preference.ai_summary_enabled = False
        preference.save(update_fields=["ai_summary_enabled"])
        return NotificationBatchFactory(
            user=user,
            subscription=notification_subscription,
            match_count=1,
        )

    @override_settings(AI_OVERRIDE_THROTTLE_RATE="2/h")
    def test_override_is_throttled(
        self, authenticated_client, user, notification_subscription
    ):
        batch = self._batch(user, notification_subscription)
        url = f"/api/notifications/batches/{batch.id}/summarize/?override=true"

        with patch(
            "notifications.tasks.ai_summary_tasks.summarize_notification_batch"
        ) as mock_task:
            mock_task.delay.return_value = Mock(id="task-id")
            first = authenticated_client.post(url)
            second = authenticated_client.post(url)
            third = authenticated_client.post(url)

        assert first.status_code == 200
        assert second.status_code == 200
        assert third.status_code == 429
        assert third["Retry-After"]

    def test_override_rejected_when_budget_exhausted(
        self, authenticated_client, user, notification_subscription
    ):
        batch = self._batch(user, notification_subscription)
        UserAISettings.objects.create(user=user, monthly_budget_usd=Decimal("1.00"))
        AIInteractionLog.objects.create(
            user=user,
            billed_to="SYSTEM",
            provider="OPENROUTER",
            model_name="qwen/qwen3.7-flash",
            cost_usd=Decimal("2.00"),
            status="SUCCESS",
        )

        with patch(
            "notifications.tasks.ai_summary_tasks.summarize_notification_batch"
        ) as mock_task:
            mock_task.delay.return_value = Mock(id="task-id")
            resp = authenticated_client.post(
                f"/api/notifications/batches/{batch.id}/summarize/?override=true"
            )

        assert resp.status_code == 403
        assert resp.json()["error"] == "ai_budget_exhausted"
        mock_task.delay.assert_not_called()
