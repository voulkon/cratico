
import os


# ---------------------------------------------------------------------------
# AI Summarization Pipeline settings
# ---------------------------------------------------------------------------

# Fernet key for encrypting user API keys at rest.
# Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
AI_SECRETS_KEY = os.getenv("AI_SECRETS_KEY", "")

# System-level fallback OpenRouter key (operator pays, re-invoiceable).
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_API_BASE = os.getenv("OPENROUTER_API_BASE", "https://openrouter.ai/api/v1")

# System-wide default model for pipeline steps that don't specify one.
# Overridden by user preferences when set.
AI_DEFAULT_MODEL = os.getenv("AI_DEFAULT_MODEL", "deepseek/deepseek-v4-flash")

# Optional global cap on system-billed AI spend (USD/month).
# 0 disables the cap; a positive value rejects system-key calls once reached.
SYSTEM_AI_MONTHLY_CAP = float(os.getenv("SYSTEM_AI_MONTHLY_CAP", "0") or "0")

# Global AI kill switch: when enabled no provider call is allowed.
AI_KILL_SWITCH = os.getenv("AI_KILL_SWITCH", "False").lower() in (
    "true",
    "1",
    "t",
    "yes",
    "on",
)

# When enabled, any non-empty model ID is accepted (allowlist bypass).
# Still subject to kill switch, budgets, consent, and token clamps.
AI_ALLOW_ALL = os.getenv("AI_ALLOW_ALL", "False").lower() in (
    "true",
    "1",
    "t",
    "yes",
    "on",
)

# Explicit operator opt-in allowlist for AI models (comma-separated IDs).
# Empty = AI_ALLOWED_MODELS below.
AI_ALLOWED_MODELS = [
    model.strip()
    for model in os.getenv("AI_ALLOWED_MODELS", "").split(",")
    if model.strip()
]

# Cheap default models allowed when no explicit allowlist is configured.
# Admin can override the runtime allowlist via the AI_ALLOWED_MODELS flag.
AI_DEFAULT_ALLOWED_MODELS = [
    "deepseek/deepseek-v4-flash",
    "qwen/qwen3.7-flash",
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

# Per-user daily AI spend cap (USD). 0 disables the daily cap.
AI_USER_DAILY_BUDGET_USD = float(
    os.getenv("AI_USER_DAILY_BUDGET_USD", "5.00") or "0"
)

# Per-user lifetime allowance for calls billed to the system OpenRouter key
# (USD). Once exhausted the user must bring their own key. Configurable in
# dollars or cents; default is 20 cents.
_system_key_budget_cents = os.getenv("SYSTEM_KEY_USER_BUDGET_CENTS", "").strip()
if _system_key_budget_cents:
    SYSTEM_KEY_USER_BUDGET_USD = float(_system_key_budget_cents) / 100
else:
    SYSTEM_KEY_USER_BUDGET_USD = float(
        os.getenv("SYSTEM_KEY_USER_BUDGET_USD", "0.20") or "0"
    )

# Hard ceiling for any single call's output-token budget.
AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "16000"))

# Notification summary override throttle: requests/window per user.
AI_OVERRIDE_THROTTLE_RATE = os.getenv("AI_OVERRIDE_THROTTLE_RATE", "5/h")
