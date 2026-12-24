"""Central guard for every AI provider call.

All user-triggered and background AI calls must pass through ``guard_ai_call``
before a provider is constructed.  The guard enforces the kill switch, model
allowlist, token ceiling, user opt-in/consent, per-user monthly/daily budgets,
and the global system-key monthly cap.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone
from loguru import logger

from core.services.cost_ledger_service import BudgetExceededError

MAX_TOKENS_CEILING = 16000

DEFAULT_ALLOWED_MODELS = frozenset(
    {
        "deepseek/deepseek-v4-flash",
        "qwen/qwen3.7-flash",
        "~deepseek/deepseek-flash-latest",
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
    }
)

_KILL_SWITCH_TRUTHY = {"true", "1", "t", "yes", "on"}


def _feature_flag_value(key: str, default=None):
    try:
        from core.services.feature_flag_service import feature_flags

        return feature_flags.get_value(key, default=default)
    except Exception:
        return default


def _system_api_key() -> str:
    return str(getattr(settings, "OPENROUTER_API_KEY", "") or "").strip()


def _is_admin(user) -> bool:
    return bool(
        user
        and (
            getattr(user, "is_staff", False)
            or getattr(user, "is_superuser", False)
        )
    )


class AICallGuardError(Exception):
    """Raised when an AI call is rejected by the spend/consent guard."""

    code = "ai_call_blocked"

    def __init__(self, message: str, *, code: str | None = None):
        if code:
            self.code = code
        super().__init__(message)


class AIBudgetExceededError(AICallGuardError, BudgetExceededError):
    """Raised when a user or system AI budget cap has been reached."""

    code = "budget_exceeded"


@dataclass(frozen=True)
class AIAccess:
    api_key: str
    billed_to: str
    model: str | None
    max_tokens: int | None
    user: object | None
    is_system_key: bool


def ai_kill_switch_engaged() -> bool:
    if bool(getattr(settings, "AI_KILL_SWITCH", False)):
        return True
    env_value = os.getenv("AI_KILL_SWITCH")
    if env_value and env_value.strip().lower() in _KILL_SWITCH_TRUTHY:
        return True
    try:
        from core.services.feature_flag_service import feature_flags

        if feature_flags.is_enabled("AI_KILL_SWITCH"):
            return True
    except Exception:
        pass
    return False


def ai_allow_all_models() -> bool:
    if bool(getattr(settings, "AI_ALLOW_ALL", False)):
        return True
    env_value = os.getenv("AI_ALLOW_ALL")
    if env_value and env_value.strip().lower() in _KILL_SWITCH_TRUTHY:
        return True
    return bool(_feature_flag_value("AI_ALLOW_ALL", default=False))


def allowed_models() -> set[str]:
    flag_models = _feature_flag_value("AI_ALLOWED_MODELS", default=[])
    if flag_models:
        if isinstance(flag_models, str):
            flag_models = flag_models.split(",")
        models = {str(m).strip() for m in flag_models if str(m).strip()}
        if models:
            return models

    for setting_name in ("AI_ALLOWED_MODELS", "AI_MODEL_ALLOWLIST"):
        configured = getattr(settings, setting_name, None)
        if not configured:
            continue
        if isinstance(configured, str):
            models = {m.strip() for m in configured.split(",") if m.strip()}
        else:
            models = {str(m).strip() for m in configured if str(m).strip()}
        if models:
            return models

    configured_defaults = getattr(settings, "AI_DEFAULT_ALLOWED_MODELS", None)
    if configured_defaults:
        if isinstance(configured_defaults, str):
            models = {m.strip() for m in configured_defaults.split(",") if m.strip()}
        else:
            models = {str(m).strip() for m in configured_defaults if str(m).strip()}
    else:
        models = set(DEFAULT_ALLOWED_MODELS)
    default_model = getattr(settings, "AI_DEFAULT_MODEL", "")
    if default_model:
        models.add(default_model)
    return models


def validate_ai_model(model_name: str | None) -> str | None:
    if model_name is None:
        return None
    model = str(model_name).strip()
    if not model:
        raise AICallGuardError("AI model is required", code="model_not_allowed")
    if not ai_allow_all_models() and model not in allowed_models():
        logger.warning(f"Rejected non-allowlisted AI model: {model}")
        raise AICallGuardError(
            f"AI model '{model}' is not in the allowlist",
            code="model_not_allowed",
        )
    return model


def clamp_max_tokens(value, *, ceiling: int | None = None) -> int | None:
    if value is None:
        return None
    if ceiling is None:
        configured = int(getattr(settings, "AI_MAX_TOKENS", MAX_TOKENS_CEILING))
        ceiling = _feature_flag_value("AI_MAX_TOKENS", default=configured)
        try:
            ceiling = int(ceiling)
        except (TypeError, ValueError):
            ceiling = configured
    ceiling = max(1, ceiling)
    try:
        tokens = int(value)
    except (TypeError, ValueError):
        tokens = 1
    return max(1, min(tokens, ceiling))


def _month_start(now=None):
    local = now or timezone.localtime()
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _day_start(now=None):
    local = now or timezone.localtime()
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def _sum_interactions(**filters) -> Decimal:
    from core.models.ai_interaction_log import AIInteractionLog

    total = AIInteractionLog.objects.filter(status="SUCCESS", **filters).aggregate(
        total=Sum("cost_usd")
    )["total"] or Decimal("0")
    return Decimal(str(total))


def user_month_spend(user) -> Decimal:
    now = timezone.localtime()
    current_key = now.year * 100 + now.month
    field_spent = Decimal(str(getattr(user, "ai_spent_this_month_usd", 0) or 0))
    field_month = getattr(user, "ai_spent_month", None)
    if field_month is not None and field_month != current_key:
        field_spent = Decimal("0")

    if getattr(user, "pk", None):
        try:
            fresh = (
                type(user)
                .objects.only("ai_spent_this_month_usd", "ai_spent_month")
                .get(pk=user.pk)
            )
            fresh_spent = Decimal(str(fresh.ai_spent_this_month_usd or 0))
            if fresh.ai_spent_month is not None and fresh.ai_spent_month != current_key:
                fresh_spent = Decimal("0")
            if fresh_spent > field_spent:
                field_spent = fresh_spent
        except Exception:
            pass

    log_spent = _sum_interactions(user=user, created_at__gte=_month_start(now))
    return max(field_spent, log_spent)


def user_day_spend(user) -> Decimal:
    return _sum_interactions(user=user, created_at__gte=_day_start())


def system_month_spend() -> Decimal:
    return _sum_interactions(billed_to="SYSTEM", created_at__gte=_month_start())


def user_system_key_spend(user) -> Decimal:
    if user is None:
        return Decimal("0")
    return _sum_interactions(user=user, billed_to="SYSTEM")


def _daily_user_cap() -> float:
    configured = 0.0
    for name in (
        "AI_USER_DAILY_BUDGET_USD",
        "AI_DAILY_BUDGET_USD",
        "AI_DAILY_COST_CAP_USD",
    ):
        if hasattr(settings, name):
            raw = getattr(settings, name)
            if raw not in (None, ""):
                try:
                    configured = float(raw)
                    break
                except (TypeError, ValueError):
                    continue
    configured_cents = int(round(configured * 100))
    cents = _feature_flag_value("AI_USER_DAILY_BUDGET_CENTS", default=configured_cents)
    try:
        return float(cents) / 100.0
    except (TypeError, ValueError):
        return configured


def system_key_user_allowance_usd() -> float:
    configured = float(getattr(settings, "SYSTEM_KEY_USER_BUDGET_USD", 0.20) or 0)
    configured_cents = int(round(configured * 100))
    cents = _feature_flag_value(
        "AI_SYSTEM_KEY_USER_BUDGET_CENTS", default=configured_cents
    )
    try:
        return float(cents) / 100.0
    except (TypeError, ValueError):
        return configured


def system_key_allowance_status(user) -> dict:
    allowance = system_key_user_allowance_usd()
    spent = user_system_key_spend(user)
    allowance_decimal = Decimal(str(allowance))
    remaining = max(allowance_decimal - spent, Decimal("0"))
    return {
        "system_key_budget_usd": f"{allowance_decimal:.2f}",
        "system_key_spent_usd": f"{spent:.2f}",
        "system_key_remaining_usd": f"{remaining:.2f}",
        "system_key_exhausted": (allowance <= 0 or spent >= allowance_decimal),
        "system_key_configured": bool(_system_api_key()),
    }


def system_monthly_cap_usd() -> float:
    configured = float(getattr(settings, "SYSTEM_AI_MONTHLY_CAP", 0) or 0)
    configured_cents = int(round(configured * 100))
    cents = _feature_flag_value("AI_SYSTEM_MONTHLY_CAP_CENTS", default=configured_cents)
    try:
        return float(cents) / 100.0
    except (TypeError, ValueError):
        return configured


def check_system_cap() -> None:
    cap = system_monthly_cap_usd()
    if cap <= 0:
        return
    spent = system_month_spend()
    if spent >= Decimal(str(cap)):
        logger.warning(f"System AI monthly cap reached: ${spent:.4f} >= ${cap:.2f}")
        raise AIBudgetExceededError(
            f"System AI monthly cap reached: ${spent:.2f} >= ${cap:.2f}",
            code="system_cap_exceeded",
        )


_check_system_cap = check_system_cap


def guard_ai_call(
    user,
    *,
    provider: str = "OPENROUTER",
    model: str | None = None,
    max_tokens=None,
    system: bool = False,
    trigger: str | None = None,
) -> AIAccess:
    """Validate an AI call and resolve the key/billing attribution it may use."""
    if ai_kill_switch_engaged():
        logger.warning(f"AI call blocked by kill switch (trigger={trigger})")
        raise AICallGuardError(
            "AI calls are disabled by the kill switch",
            code="kill_switch",
        )

    validated_model = validate_ai_model(model)
    clamped_tokens = clamp_max_tokens(max_tokens)

    if user is None:
        if not system:
            raise AICallGuardError(
                "AI calls require an authenticated user",
                code="unauthenticated",
            )
        api_key = _system_api_key()
        if not api_key:
            raise AICallGuardError(
                "No system AI API key is configured",
                code="system_key_missing",
            )
        _check_system_cap()
        return AIAccess(
            api_key=api_key,
            billed_to="SYSTEM",
            model=validated_model,
            max_tokens=clamped_tokens,
            user=None,
            is_system_key=True,
        )

    if not getattr(user, "ai_enabled", True):
        logger.warning(f"AI call blocked: ai_enabled is off for user {user.pk}")
        raise AICallGuardError(
            "AI is disabled for this user",
            code="ai_disabled",
        )

    from core.models.user_ai_settings import UserAISettings

    ai_settings = None
    if getattr(user, "pk", None):
        try:
            ai_settings = UserAISettings.get_default_for_user(user)
        except Exception:
            ai_settings = None

    own_key = None
    if ai_settings is not None and ai_settings.is_active:
        own_key = ai_settings.get_api_key()

    is_admin = _is_admin(user)

    if own_key:
        api_key = own_key
        billed_to = "USER"
        is_system_key = False
    else:
        if not is_admin:
            if not getattr(user, "ai_system_key_accepted", False):
                logger.warning(
                    f"AI call blocked: user {user.pk} has not accepted system key usage"
                )
                raise AICallGuardError(
                    "User has not consented to using the system AI key",
                    code="consent_required",
                )
            if not getattr(user, "email_verified", False):
                logger.warning(
                    f"AI call blocked: user {user.pk} is not email-verified for system key"
                )
                raise AICallGuardError(
                    "Email verification is required to use the system AI key",
                    code="email_verification_required",
                )
        api_key = _system_api_key()
        if not api_key:
            raise AICallGuardError(
                "No system AI API key is configured",
                code="system_key_missing",
            )
        billed_to = "SYSTEM"
        is_system_key = True

    if (
        not is_admin
        and ai_settings is not None
        and ai_settings.monthly_budget_usd is not None
    ):
        budget = Decimal(str(ai_settings.monthly_budget_usd))
        spent = user_month_spend(user)
        if budget <= 0 or spent >= budget:
            raise AIBudgetExceededError(
                f"Monthly AI budget exceeded: ${spent:.2f} >= ${budget:.2f}",
                code="monthly_budget_exceeded",
            )

    if is_system_key:
        _check_system_cap()

    if not is_admin:
        daily_cap = _daily_user_cap()
        if daily_cap > 0:
            daily_spent = user_day_spend(user)
            if daily_spent >= Decimal(str(daily_cap)):
                raise AIBudgetExceededError(
                    f"Daily AI budget exceeded: ${daily_spent:.2f} >= ${daily_cap:.2f}",
                    code="daily_budget_exceeded",
                )

        if is_system_key:
            allowance = system_key_user_allowance_usd()
            system_spent = user_system_key_spend(user)
            if allowance <= 0 or system_spent >= Decimal(str(allowance)):
                raise AIBudgetExceededError(
                    "System AI key allowance exhausted: "
                    f"${system_spent:.2f} >= ${allowance:.2f}",
                    code="system_key_allowance_exhausted",
                )

    return AIAccess(
        api_key=api_key,
        billed_to=billed_to,
        model=validated_model,
        max_tokens=clamped_tokens,
        user=user,
        is_system_key=is_system_key,
    )
