"""API-level tests for AI spend/consent/model controls."""

from decimal import Decimal
from unittest.mock import Mock, patch

import pytest
from django.core.cache import cache
from django.test import override_settings

from core.models.ai_interaction_log import AIInteractionLog
from core.models.feature_flags import FeatureFlag
from core.models.user_ai_settings import UserAISettings
from notifications.models import NotificationPreference

pytestmark = pytest.mark.django_db


def _accept_and_verify(user):
    user.ai_system_key_accepted = True
    user.email_verified = True
    user.save(update_fields=["ai_system_key_accepted", "email_verified"])


def _spend_system_key(user, amount="0.20"):
    return AIInteractionLog.objects.create(
        user=user,
        billed_to="SYSTEM",
        provider="OPENROUTER",
        model_name="qwen/qwen3.7-flash",
        cost_usd=Decimal(amount),
        status="SUCCESS",
    )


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
        assert data["system_key_configured"] is True

    def test_settings_reports_spend_and_exhaustion(
        self, authenticated_client, user
    ):
        _spend_system_key(user, "0.20")
        resp = authenticated_client.get("/api/ai/settings/")
        assert resp.status_code == 200
        data = resp.json()
        assert data["system_key_spent_usd"] == "0.20"
        assert data["system_key_remaining_usd"] == "0.00"
        assert data["system_key_exhausted"] is True

    def test_settings_resets_spend_each_month(self, authenticated_client, user):
        from datetime import timedelta

        from django.utils import timezone

        row = _spend_system_key(user, "0.20")
        last_month = timezone.localtime().replace(day=1) - timedelta(days=1)
        AIInteractionLog.objects.filter(pk=row.pk).update(created_at=last_month)
        resp = authenticated_client.get("/api/ai/settings/")
        assert resp.status_code == 200
        data = resp.json()
        assert data["system_key_spent_usd"] == "0.00"
        assert data["system_key_remaining_usd"] == "0.20"
        assert data["system_key_exhausted"] is False

    @override_settings(OPENROUTER_API_KEY="")
    def test_settings_reports_missing_system_key(self, authenticated_client):
        resp = authenticated_client.get("/api/ai/settings/")
        assert resp.status_code == 200
        assert resp.json()["system_key_configured"] is False

    def test_skip_ai_confirmation_round_trip(self, authenticated_client):
        resp = authenticated_client.get("/api/ai/model-preference/")
        assert resp.status_code == 200
        assert resp.json()["skip_ai_confirmation"] is False

        resp = authenticated_client.put(
            "/api/ai/model-preference/",
            {"preferred_model": "qwen/qwen3.7-flash", "skip_ai_confirmation": True},
            content_type="application/json",
        )
        assert resp.status_code == 200
        assert resp.json()["skip_ai_confirmation"] is True

        resp = authenticated_client.get("/api/ai/model-preference/")
        assert resp.json()["skip_ai_confirmation"] is True


class TestDecisionEndpointPreflight:
    def test_unlisted_model_rejected(self, authenticated_client, decision):
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/summarize/",
            {"model": "openai/gpt-4o"},
            format="json",
        )
        assert resp.status_code == 400
        assert resp.json()["error"] == "model_not_allowed"

    def test_unaccepted_consent_allows_summary(
        self, authenticated_client, user, decision
    ):
        user.ai_system_key_accepted = False
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        with patch(
            "core.services.decision_processing_queue.DecisionProcessingQueue.enqueue",
            return_value={"status": "enqueued"},
        ) as mock_enqueue, patch(
            "core.tasks.tasks_decision_ai.consume_decision_queue.delay"
        ):
            resp = authenticated_client.post(
                f"/api/ai/decisions/{decision.id}/summarize/",
                {},
                format="json",
            )
        assert resp.status_code == 202
        mock_enqueue.assert_called_once()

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

    def test_unaccepted_consent_allows_one_liner(
        self, authenticated_client, user, decision
    ):
        user.ai_system_key_accepted = False
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            mock_delay.return_value = Mock(id="task-id")
            resp = authenticated_client.post(
                f"/api/ai/decisions/{decision.id}/one-liner/",
                {},
                format="json",
            )
        assert resp.status_code == 202
        mock_delay.assert_called_once()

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

    def test_unauthenticated_user_cannot_request_one_liner(self, api_client, decision):
        resp = api_client.post(
            f"/api/ai/decisions/{decision.id}/one-liner/",
            {},
            format="json",
        )
        assert resp.status_code == 401

    def test_unverified_user_rejected_for_one_liner(
        self, authenticated_client, user, decision
    ):
        user.ai_system_key_accepted = True
        user.email_verified = False
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        resp = authenticated_client.post(
            f"/api/ai/decisions/{decision.id}/one-liner/",
            {},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "email_verification_required"

    @override_settings(OPENROUTER_API_KEY="")
    def test_missing_system_key_rejected_for_one_liner(
        self, authenticated_client, user, decision
    ):
        _accept_and_verify(user)
        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = authenticated_client.post(
                f"/api/ai/decisions/{decision.id}/one-liner/",
                {},
                format="json",
            )
        assert resp.status_code == 403
        assert resp.json()["error"] == "system_key_missing"
        mock_delay.assert_not_called()

    def test_one_liner_blocked_when_allowance_exhausted(
        self, authenticated_client, user, decision
    ):
        _accept_and_verify(user)
        _spend_system_key(user, "0.20")
        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = authenticated_client.post(
                f"/api/ai/decisions/{decision.id}/one-liner/",
                {},
                format="json",
            )
        assert resp.status_code == 403
        assert resp.json()["error"] == "system_key_allowance_exhausted"
        mock_delay.assert_not_called()

    def test_one_liner_allowed_below_allowance(
        self, authenticated_client, user, decision
    ):
        _accept_and_verify(user)
        _spend_system_key(user, "0.19")
        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            mock_delay.return_value = Mock(id="task-id")
            resp = authenticated_client.post(
                f"/api/ai/decisions/{decision.id}/one-liner/",
                {},
                format="json",
            )
        assert resp.status_code == 202
        mock_delay.assert_called_once()

    def test_allowance_flag_raise_and_lower_change_access(
        self, authenticated_client, user, decision
    ):
        cache_key = "feature_flag:AI_SYSTEM_KEY_USER_BUDGET_CENTS"
        cache.delete(cache_key)
        flag = FeatureFlag.objects.create(
            key="AI_SYSTEM_KEY_USER_BUDGET_CENTS",
            name="System Key Per-User Allowance (cents)",
            description="test",
            category="ai",
            value_type="integer",
            string_value="2",
            enabled=True,
            is_active=True,
        )
        _accept_and_verify(user)
        _spend_system_key(user, "0.03")
        url = f"/api/ai/decisions/{decision.id}/one-liner/"
        try:
            with patch(
                "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
            ) as mock_delay:
                mock_delay.return_value = Mock(id="task-id")
                blocked = authenticated_client.post(url, {}, format="json")
                assert blocked.status_code == 403
                assert blocked.json()["error"] == "system_key_allowance_exhausted"

                flag.string_value = "5"
                flag.save(update_fields=["string_value"])
                allowed = authenticated_client.post(url, {}, format="json")
                assert allowed.status_code == 202

                flag.string_value = "1"
                flag.save(update_fields=["string_value"])
                blocked_again = authenticated_client.post(url, {}, format="json")
                assert blocked_again.status_code == 403
                assert blocked_again.json()["error"] == "system_key_allowance_exhausted"
        finally:
            cache.delete(cache_key)

    def test_admin_bypasses_preflight_limits(
        self, admin_client, admin_user, decision
    ):
        admin_user.ai_system_key_accepted = False
        admin_user.email_verified = False
        admin_user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        UserAISettings.objects.create(
            user=admin_user, monthly_budget_usd=Decimal("0.00")
        )
        _spend_system_key(admin_user, "0.20")
        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            mock_delay.return_value = Mock(id="task-id")
            resp = admin_client.post(
                f"/api/ai/decisions/{decision.id}/one-liner/",
                {},
                format="json",
            )
        assert resp.status_code == 202
        mock_delay.assert_called_once()


class TestNotificationAiTogglePreflight:
    def _subscription_url(self, subscription):
        return f"/api/notifications/subscriptions/{subscription.id}/"

    def test_unauthenticated_user_cannot_toggle_subscription_ai(
        self, api_client, notification_subscription
    ):
        resp = api_client.patch(
            self._subscription_url(notification_subscription),
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 401

    def test_enabling_subscription_ai_requires_verification(
        self, authenticated_client, user, notification_subscription
    ):
        user.ai_system_key_accepted = True
        user.email_verified = False
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        resp = authenticated_client.patch(
            self._subscription_url(notification_subscription),
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "email_verification_required"
        notification_subscription.refresh_from_db()
        assert notification_subscription.ai_summary_enabled is False

    @override_settings(OPENROUTER_API_KEY="")
    def test_enabling_subscription_ai_requires_system_key(
        self, authenticated_client, user, notification_subscription
    ):
        _accept_and_verify(user)
        resp = authenticated_client.patch(
            self._subscription_url(notification_subscription),
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "system_key_missing"

    def test_enabling_subscription_ai_blocked_when_allowance_exhausted(
        self, authenticated_client, user, notification_subscription
    ):
        _accept_and_verify(user)
        _spend_system_key(user, "0.20")
        resp = authenticated_client.patch(
            self._subscription_url(notification_subscription),
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "system_key_allowance_exhausted"
        notification_subscription.refresh_from_db()
        assert notification_subscription.ai_summary_enabled is False

    def test_enabling_subscription_ai_allowed_with_allowance(
        self, authenticated_client, user, notification_subscription
    ):
        _accept_and_verify(user)
        _spend_system_key(user, "0.19")
        resp = authenticated_client.patch(
            self._subscription_url(notification_subscription),
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 200
        notification_subscription.refresh_from_db()
        assert notification_subscription.ai_summary_enabled is True

    def test_disabling_subscription_ai_allowed_when_exhausted(
        self, authenticated_client, user, notification_subscription
    ):
        _accept_and_verify(user)
        notification_subscription.ai_summary_enabled = True
        notification_subscription.save(update_fields=["ai_summary_enabled"])
        _spend_system_key(user, "0.20")
        resp = authenticated_client.patch(
            self._subscription_url(notification_subscription),
            {"ai_summary_enabled": False},
            format="json",
        )
        assert resp.status_code == 200
        notification_subscription.refresh_from_db()
        assert notification_subscription.ai_summary_enabled is False

    def test_admin_can_enable_subscription_ai_without_limits(
        self, admin_client, admin_user, organization
    ):
        from conftest import NotificationSubscriptionFactory

        subscription = NotificationSubscriptionFactory(
            user=admin_user, organization=organization
        )
        resp = admin_client.patch(
            self._subscription_url(subscription),
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 200
        subscription.refresh_from_db()
        assert subscription.ai_summary_enabled is True

    def test_creating_subscription_with_ai_requires_verification(
        self, authenticated_client, user, organization
    ):
        user.ai_system_key_accepted = True
        user.email_verified = False
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        resp = authenticated_client.post(
            "/api/notifications/subscriptions/",
            {"organization_uid": organization.uid, "ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "email_verification_required"

    def test_enabling_preference_ai_requires_verification(
        self, authenticated_client, user
    ):
        user.ai_system_key_accepted = True
        user.email_verified = False
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        preference = NotificationPreference.get_for_user(user)
        resp = authenticated_client.patch(
            f"/api/notifications/preferences/{preference.id}/",
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "email_verification_required"
        preference.refresh_from_db()
        assert preference.ai_summary_enabled is False

    def test_enabling_preference_ai_allowed_with_allowance(
        self, authenticated_client, user
    ):
        _accept_and_verify(user)
        preference = NotificationPreference.get_for_user(user)
        resp = authenticated_client.patch(
            f"/api/notifications/preferences/{preference.id}/",
            {"ai_summary_enabled": True},
            format="json",
        )
        assert resp.status_code == 200
        preference.refresh_from_db()
        assert preference.ai_summary_enabled is True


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
