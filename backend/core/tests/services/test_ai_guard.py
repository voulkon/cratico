"""Tests for the central AI spend/consent guard."""

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import override_settings

from core.models.ai_interaction_log import AIInteractionLog
from core.models.feature_flags import FeatureFlag
from core.models.user_ai_settings import UserAISettings
from core.services.ai_guard import (
    AIBudgetExceededError,
    AICallGuardError,
    guard_ai_call,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _mock_encryption():
    with patch(
        "core.models.user_ai_settings.encrypt",
        side_effect=lambda plaintext: f"enc:{plaintext}",
    ), patch(
        "core.models.user_ai_settings.decrypt",
        side_effect=lambda ciphertext: ciphertext.replace("enc:", ""),
    ):
        yield


def _user(*, consent=True, enabled=True, verified=True):
    from conftest import UserFactory

    user = UserFactory()
    user.ai_enabled = enabled
    user.ai_system_key_accepted = consent
    user.email_verified = verified
    user.save(update_fields=["ai_enabled", "ai_system_key_accepted", "email_verified"])
    return user


def _log(user=None, **kwargs):
    defaults = {
        "user": user,
        "billed_to": "SYSTEM",
        "provider": "OPENROUTER",
        "model_name": "qwen/qwen3.7-flash",
        "cost_usd": Decimal("1.00"),
        "status": "SUCCESS",
    }
    defaults.update(kwargs)
    return AIInteractionLog.objects.create(**defaults)


class TestKillSwitch:
    @override_settings(AI_KILL_SWITCH=True)
    def test_kill_switch_blocks_user_calls(self):
        with pytest.raises(AICallGuardError, match="kill switch") as exc:
            guard_ai_call(_user(), model="qwen/qwen3.7-flash")
        assert exc.value.code == "kill_switch"

    @override_settings(AI_KILL_SWITCH=True)
    def test_kill_switch_blocks_system_jobs(self):
        with pytest.raises(AICallGuardError) as exc:
            guard_ai_call(None, model="qwen/qwen3.7-flash", system=True)
        assert exc.value.code == "kill_switch"


class TestUserConsentAndKeys:
    def test_ai_disabled_user_rejected(self):
        user = _user(enabled=False)
        with pytest.raises(AICallGuardError, match="disabled") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "ai_disabled"

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_unaccepted_consent_allows_system_key(self):
        user = _user(consent=False)
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.api_key == "system-key"
        assert access.billed_to == "SYSTEM"
        assert access.is_system_key is True

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_unverified_user_rejected_for_system_key(self):
        user = _user(verified=False)
        with pytest.raises(AICallGuardError, match="verification") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "email_verification_required"

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_unverified_user_can_use_own_key(self):
        user = _user(consent=False, verified=False)
        row = UserAISettings.objects.create(user=user)
        row.set_api_key("own-key")
        row.save()
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "USER"

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_superuser_can_use_system_key_without_verification(self):
        user = _user(verified=False)
        user.is_superuser = True
        user.is_staff = True
        user.save(update_fields=["is_superuser", "is_staff"])
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "SYSTEM"

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_accepted_consent_allows_system_key(self):
        user = _user(consent=True)
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.api_key == "system-key"
        assert access.billed_to == "SYSTEM"
        assert access.is_system_key is True

    def test_own_key_does_not_require_system_consent(self):
        user = _user(consent=False)
        row = UserAISettings.objects.create(user=user)
        row.set_api_key("own-key")
        row.save()
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.api_key == "own-key"
        assert access.billed_to == "USER"
        assert access.is_system_key is False

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_effective_api_key_allows_system_key_without_consent(self):
        user = _user(consent=False)
        row = UserAISettings.objects.create(user=user)
        assert row.effective_api_key == "system-key"

        user.ai_enabled = False
        user.save(update_fields=["ai_enabled"])
        row.refresh_from_db()
        assert row.effective_api_key == ""

    def test_unauthenticated_call_rejected(self):
        with pytest.raises(AICallGuardError, match="authenticated") as exc:
            guard_ai_call(None, model="qwen/qwen3.7-flash")
        assert exc.value.code == "unauthenticated"


class TestBudgets:
    def test_zero_monthly_budget_rejected(self):
        user = _user()
        UserAISettings.objects.create(user=user, monthly_budget_usd=Decimal("0.00"))
        with pytest.raises(AIBudgetExceededError) as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "monthly_budget_exceeded"

    def test_monthly_budget_reached_rejected(self):
        user = _user()
        UserAISettings.objects.create(user=user, monthly_budget_usd=Decimal("10.00"))
        _log(user, cost_usd=Decimal("10.00"))
        with pytest.raises(AIBudgetExceededError, match="Monthly AI budget") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "monthly_budget_exceeded"

    @override_settings(AI_USER_DAILY_BUDGET_USD=1.0)
    def test_daily_budget_reached_rejected(self):
        user = _user()
        _log(user, cost_usd=Decimal("1.00"))
        with pytest.raises(AIBudgetExceededError, match="Daily AI budget") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "daily_budget_exceeded"

    @override_settings(OPENROUTER_API_KEY="system-key", SYSTEM_AI_MONTHLY_CAP=2.0)
    def test_system_monthly_cap_reached_rejected(self):
        user = _user()
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("2.00"))
        with pytest.raises(AIBudgetExceededError, match="System AI monthly cap") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "system_cap_exceeded"

    @override_settings(OPENROUTER_API_KEY="system-key", SYSTEM_AI_MONTHLY_CAP=2.0)
    def test_system_cap_does_not_block_own_key(self):
        user = _user(consent=False)
        row = UserAISettings.objects.create(user=user)
        row.set_api_key("own-key")
        row.save()
        _log(None, billed_to="SYSTEM", cost_usd=Decimal("5.00"))
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "USER"


class TestSystemKeyAllowance:
    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_default_allowance_is_20_cents(self):
        user = _user()
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.20"))
        with pytest.raises(AIBudgetExceededError, match="allowance") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "system_key_allowance_exhausted"

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_below_allowance_allowed(self):
        user = _user()
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.19"))
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "SYSTEM"

    def test_own_key_bypasses_system_allowance(self):
        user = _user(consent=False)
        row = UserAISettings.objects.create(user=user)
        row.set_api_key("own-key")
        row.save()
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("1.00"))
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "USER"

    @override_settings(OPENROUTER_API_KEY="system-key", SYSTEM_KEY_USER_BUDGET_USD=1.0)
    def test_allowance_setting_override(self):
        user = _user()
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.50"))
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "SYSTEM"

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_allowance_feature_flag_override(self):
        from django.core.cache import cache

        cache_key = "feature_flag:AI_SYSTEM_KEY_USER_BUDGET_CENTS"
        cache.delete(cache_key)
        try:
            FeatureFlag.objects.create(
                key="AI_SYSTEM_KEY_USER_BUDGET_CENTS",
                name="System Key Per-User Allowance (cents)",
                description="test",
                category="ai",
                value_type="integer",
                string_value="0",
                enabled=True,
                is_active=True,
            )
            user = _user()
            with pytest.raises(AIBudgetExceededError, match="allowance") as exc:
                guard_ai_call(user, model="qwen/qwen3.7-flash")
            assert exc.value.code == "system_key_allowance_exhausted"
        finally:
            cache.delete(cache_key)

    def test_allowance_accumulates_and_honours_live_flag_changes(self):
        from django.core.cache import cache

        cache_key = "feature_flag:AI_SYSTEM_KEY_USER_BUDGET_CENTS"
        cache.delete(cache_key)
        flag = FeatureFlag.objects.create(
            key="AI_SYSTEM_KEY_USER_BUDGET_CENTS",
            name="System Key Per-User Allowance (cents)",
            description="test",
            category="ai",
            value_type="integer",
            string_value="5",
            enabled=True,
            is_active=True,
        )
        try:
            user = _user()
            _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.04"))
            assert guard_ai_call(user, model="qwen/qwen3.7-flash").billed_to == "SYSTEM"

            _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.01"))
            with pytest.raises(AIBudgetExceededError) as exc:
                guard_ai_call(user, model="qwen/qwen3.7-flash")
            assert exc.value.code == "system_key_allowance_exhausted"

            flag.string_value = "10"
            flag.save(update_fields=["string_value"])
            assert guard_ai_call(user, model="qwen/qwen3.7-flash").billed_to == "SYSTEM"

            _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.05"))
            with pytest.raises(AIBudgetExceededError) as exc:
                guard_ai_call(user, model="qwen/qwen3.7-flash")
            assert exc.value.code == "system_key_allowance_exhausted"

            flag.string_value = "2"
            flag.save(update_fields=["string_value"])
            with pytest.raises(AIBudgetExceededError) as exc:
                guard_ai_call(user, model="qwen/qwen3.7-flash")
            assert exc.value.code == "system_key_allowance_exhausted"
        finally:
            cache.delete(cache_key)

    @override_settings(OPENROUTER_API_KEY="")
    def test_allowance_status_reports_missing_system_key(self):
        from core.services.ai_guard import system_key_allowance_status

        status = system_key_allowance_status(_user())
        assert status["system_key_configured"] is False

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_allowance_status_reports_spend(self):
        from core.services.ai_guard import system_key_allowance_status

        user = _user()
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.07"))
        status = system_key_allowance_status(user)
        assert status["system_key_configured"] is True
        assert status["system_key_spent_usd"] == "0.07"
        assert status["system_key_remaining_usd"] == "0.13"
        assert status["system_key_exhausted"] is False

    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_allowance_resets_each_month(self):
        from datetime import timedelta

        from django.utils import timezone

        from core.services.ai_guard import system_key_allowance_status

        user = _user()
        previous = _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.20"))
        last_month = timezone.localtime().replace(day=1) - timedelta(days=1)
        AIInteractionLog.objects.filter(pk=previous.pk).update(created_at=last_month)

        assert guard_ai_call(user, model="qwen/qwen3.7-flash").billed_to == "SYSTEM"
        status = system_key_allowance_status(user)
        assert status["system_key_spent_usd"] == "0.00"
        assert status["system_key_remaining_usd"] == "0.20"
        assert status["system_key_exhausted"] is False

        _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.20"))
        with pytest.raises(AIBudgetExceededError) as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "system_key_allowance_exhausted"


class TestSystemKeyMissing:
    @override_settings(OPENROUTER_API_KEY="")
    def test_user_with_system_key_fallback_rejected(self):
        with pytest.raises(AICallGuardError, match="No system AI API key") as exc:
            guard_ai_call(_user(), model="qwen/qwen3.7-flash")
        assert exc.value.code == "system_key_missing"

    @override_settings(OPENROUTER_API_KEY="")
    def test_system_job_rejected(self):
        with pytest.raises(AICallGuardError, match="No system AI API key") as exc:
            guard_ai_call(None, model="qwen/qwen3.7-flash", system=True)
        assert exc.value.code == "system_key_missing"

    @override_settings(OPENROUTER_API_KEY="")
    def test_own_key_still_allowed_without_system_key(self):
        user = _user(consent=False)
        row = UserAISettings.objects.create(user=user)
        row.set_api_key("own-key")
        row.save()
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "USER"
        assert access.api_key == "own-key"

    @override_settings(OPENROUTER_API_KEY="")
    def test_admin_still_rejected_without_any_key(self):
        user = _user(consent=False, verified=False)
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
        with pytest.raises(AICallGuardError, match="No system AI API key") as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "system_key_missing"


class TestAdminBypass:
    @override_settings(AI_USER_DAILY_BUDGET_USD=0.01)
    def test_admin_bypasses_verification_budgets_and_allowance(self):
        user = _user(consent=False, verified=False)
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
        UserAISettings.objects.create(user=user, monthly_budget_usd=Decimal("0.00"))
        _log(user, billed_to="SYSTEM", cost_usd=Decimal("0.20"))
        access = guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert access.billed_to == "SYSTEM"
        assert access.is_system_key is True

    @override_settings(AI_KILL_SWITCH=True)
    def test_admin_still_blocked_by_kill_switch(self):
        user = _user(consent=False, verified=False)
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
        with pytest.raises(AICallGuardError) as exc:
            guard_ai_call(user, model="qwen/qwen3.7-flash")
        assert exc.value.code == "kill_switch"

    def test_admin_still_bound_by_model_allowlist(self):
        user = _user(consent=False, verified=False)
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
        with pytest.raises(AICallGuardError) as exc:
            guard_ai_call(user, model="openai/gpt-4o")
        assert exc.value.code == "model_not_allowed"


class TestSystemJobs:
    @override_settings(OPENROUTER_API_KEY="system-key")
    def test_system_job_allowed_without_user(self):
        access = guard_ai_call(None, model="qwen/qwen3.7-flash", system=True)
        assert access.api_key == "system-key"
        assert access.billed_to == "SYSTEM"
        assert access.user is None

    @override_settings(OPENROUTER_API_KEY="system-key", SYSTEM_AI_MONTHLY_CAP=1.0)
    def test_system_job_subject_to_cap(self):
        _log(None, billed_to="SYSTEM", cost_usd=Decimal("1.00"))
        with pytest.raises(AIBudgetExceededError, match="System AI monthly cap"):
            guard_ai_call(None, model="qwen/qwen3.7-flash", system=True)


class TestModelsAndTokens:
    def test_default_allowlist_includes_cheap_models(self):
        user = _user()
        default_models = [
            "~deepseek/deepseek-flash-latest",
            "~deepseek/deepseek-v4-flash-latest",
            "qwen/qwen4-35b-a3b",
            "deepseek/deepseek-v4.1-flash-1214",
            "openai/gpt-oss-120b",
            "z-ai/glm-5.3-flash",
            "amazon/nova-lite-v1",
            "z-ai/glm-4.7-flash",
            "meta/muse-ember-1.1",
            "openai/gpt-4.1-nano",
            "google/gemini-2.5-flash-lite",
            "~anthropic/claude-haiku-latest",
            "openai/gpt-6-luna",
        ]
        for model_name in default_models:
            access = guard_ai_call(user, model=model_name)
            assert access.model == model_name

    def test_unlisted_model_rejected(self):
        user = _user()
        with pytest.raises(AICallGuardError, match="allowlist") as exc:
            guard_ai_call(user, model="openai/gpt-4o")
        assert exc.value.code == "model_not_allowed"

    @override_settings(AI_ALLOWED_MODELS=["openai/gpt-4o"])
    def test_operator_can_opt_in_expensive_model(self):
        user = _user()
        access = guard_ai_call(user, model="openai/gpt-4o")
        assert access.model == "openai/gpt-4o"

    @override_settings(AI_ALLOW_ALL=True)
    def test_allow_all_bypasses_allowlist(self):
        user = _user()
        access = guard_ai_call(user, model="openai/gpt-4o")
        assert access.model == "openai/gpt-4o"

    def test_allow_all_feature_flag_override(self):
        from django.core.cache import cache

        cache_key = "feature_flag:AI_ALLOW_ALL"
        cache.delete(cache_key)
        try:
            FeatureFlag.objects.create(
                key="AI_ALLOW_ALL",
                name="Allow All AI Models",
                description="test",
                category="ai",
                value_type="boolean",
                enabled=True,
                is_active=True,
            )
            user = _user()
            access = guard_ai_call(user, model="openai/gpt-4o")
            assert access.model == "openai/gpt-4o"
        finally:
            cache.delete(cache_key)

    def test_max_tokens_clamped(self):
        user = _user()
        access = guard_ai_call(user, model="qwen/qwen3.7-flash", max_tokens=999999)
        assert access.max_tokens == 16000
        access = guard_ai_call(user, model="qwen/qwen3.7-flash", max_tokens=-5)
        assert access.max_tokens == 1

    @override_settings(AI_MAX_TOKENS=500)
    def test_max_tokens_ceiling_setting(self):
        user = _user()
        access = guard_ai_call(user, model="qwen/qwen3.7-flash", max_tokens=999999)
        assert access.max_tokens == 500
