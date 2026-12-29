"""Approximate cost estimate for generating the next one-liner attempt."""

from decimal import Decimal

from core.services.pipeline_engine import PipelineContext
from core.services.pipeline_steps.ai_call import AICallStep
from core.services.pipeline_steps.extract import MAX_CHARS_DEFAULT
from core.utils.ai_cost_estimator import AICostEstimator

ONE_LINER_OUTPUT_TOKEN_ESTIMATE = 64


def estimate_one_liner_cost(decision, user, model=None):
    from notifications.tasks.ai_summary_tasks import _get_or_create_default_pipeline

    pipeline_def = _get_or_create_default_pipeline()
    ai_step = (
        pipeline_def.steps.filter(step_type="AI_CALL", is_active=True)
        .order_by("order")
        .first()
    )
    config = getattr(ai_step, "config", None) or {}
    provider = config.get("provider", "OPENROUTER")
    helper = AICallStep()
    context = PipelineContext(decisions=[decision], user=user)
    if model:
        context.metadata["model_override"] = model
    model = helper._resolve_model(context, config.get("model", ""))

    extract_step = (
        pipeline_def.steps.filter(step_type="EXTRACT", is_active=True)
        .order_by("order")
        .first()
    )
    max_chars = (
        (getattr(extract_step, "config", None) or {}).get(
            "max_chars", MAX_CHARS_DEFAULT
        )
    )
    extraction = getattr(decision, "text_extraction", None)
    raw_text = getattr(extraction, "raw_text", "") if extraction else ""
    if raw_text:
        text = raw_text
        input_basis = "extraction"
    else:
        text = f"[EXTRACTION_UNAVAILABLE] {decision.subject or ''}"
        input_basis = "subject"
    if max_chars and len(text) > max_chars:
        text = text[:max_chars]

    prompt_template = config.get("prompt_template", "Summarize: {{ text }}")
    system_prompt = config.get("system_prompt", "")
    rendered_prompt = helper._render_prompt(prompt_template, text, context, ai_step)

    estimator = AICostEstimator()
    input_tokens = estimator.count_tokens(rendered_prompt, model)
    system_tokens = estimator.count_tokens(system_prompt, model)
    output_tokens = ONE_LINER_OUTPUT_TOKEN_ESTIMATE
    rates = _pricing_rates(estimator, provider, model)
    input_cost = system_cost = output_cost = total_cost = None
    if rates is not None:
        input_rate, output_rate = rates
        input_cost = _money(Decimal(input_tokens) * input_rate)
        system_cost = _money(Decimal(system_tokens) * input_rate)
        output_cost = _money(Decimal(output_tokens) * output_rate)
        total_cost = input_cost + system_cost + output_cost

    return {
        "decision_id": decision.id,
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "system_tokens": system_tokens,
        "output_tokens": output_tokens,
        "input_cost_usd": _format_cost(input_cost),
        "system_cost_usd": _format_cost(system_cost),
        "output_cost_usd": _format_cost(output_cost),
        "estimated_cost_usd": _format_cost(total_cost),
        "pricing_available": rates is not None,
        "input_basis": input_basis,
    }


def _money(value):
    return Decimal(value).quantize(Decimal("0.000001"))


def _format_cost(value):
    return str(value) if value is not None else None


def _pricing_rates(estimator, provider, model):
    pricing = estimator.get_pricing(provider, model)
    if pricing:
        return (
            pricing.get_input_price_per_token(),
            pricing.get_output_price_per_token(),
        )
    if provider != "OPENROUTER":
        return None
    entry = _openrouter_catalogue_entry(model)
    if not entry:
        return None
    pricing_data = entry.get("pricing") or {}
    try:
        prompt_price = Decimal(str(pricing_data.get("prompt", "0")))
        completion_price = Decimal(str(pricing_data.get("completion", "0")))
    except Exception:
        return None
    if prompt_price < 0 or completion_price < 0:
        return None
    return prompt_price, completion_price


def _openrouter_catalogue_entry(model):
    from django.core.cache import cache

    models = cache.get("openrouter_models_v1")
    if not models:
        try:
            from core.ai_services.providers.openrouter import OpenRouterProvider

            models = OpenRouterProvider.list_models()
            if models:
                cache.set("openrouter_models_v1", models, 3600)
        except Exception:
            models = None
    return next((m for m in models or [] if m.get("id") == model), None)
