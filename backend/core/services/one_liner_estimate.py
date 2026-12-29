"""Approximate cost estimate for generating one-liner attempts."""

from decimal import Decimal

from core.services.pipeline_engine import PipelineContext
from core.services.pipeline_steps.ai_call import AICallStep
from core.services.pipeline_steps.extract import MAX_CHARS_DEFAULT
from core.utils.ai_cost_estimator import AICostEstimator

ONE_LINER_OUTPUT_TOKEN_ESTIMATE = 64
MAX_BULK_ONE_LINER_DECISIONS = 500


def _prepare_estimate(user, model=None):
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
    resolve_context = PipelineContext(decisions=[], user=user)
    if model:
        resolve_context.metadata["model_override"] = model
    resolved_model = helper._resolve_model(resolve_context, config.get("model", ""))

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
    estimator = AICostEstimator()
    system_prompt = config.get("system_prompt", "")
    rates = _pricing_rates(estimator, provider, resolved_model)
    return {
        "user": user,
        "provider": provider,
        "model": resolved_model,
        "model_override": model,
        "helper": helper,
        "ai_step": ai_step,
        "prompt_template": config.get("prompt_template", "Summarize: {{ text }}"),
        "system_prompt": system_prompt,
        "max_chars": max_chars,
        "estimator": estimator,
        "rates": rates,
        "system_tokens": estimator.count_tokens(system_prompt, resolved_model),
    }


def _estimate_decision(decision, prep):
    extraction = getattr(decision, "text_extraction", None)
    raw_text = getattr(extraction, "raw_text", "") if extraction else ""
    if raw_text:
        text = raw_text
        input_basis = "extraction"
    else:
        text = f"[EXTRACTION_UNAVAILABLE] {decision.subject or ''}"
        input_basis = "subject"
    max_chars = prep["max_chars"]
    if max_chars and len(text) > max_chars:
        text = text[:max_chars]

    context = PipelineContext(decisions=[decision], user=prep["user"])
    if prep["model_override"]:
        context.metadata["model_override"] = prep["model_override"]
    rendered_prompt = prep["helper"]._render_prompt(
        prep["prompt_template"], text, context, prep["ai_step"]
    )

    estimator = prep["estimator"]
    model = prep["model"]
    input_tokens = estimator.count_tokens(rendered_prompt, model)
    system_tokens = prep["system_tokens"]
    output_tokens = ONE_LINER_OUTPUT_TOKEN_ESTIMATE
    rates = prep["rates"]
    input_cost = system_cost = output_cost = total_cost = None
    if rates is not None:
        input_rate, output_rate = rates
        input_cost = _money(Decimal(input_tokens) * input_rate)
        system_cost = _money(Decimal(system_tokens) * input_rate)
        output_cost = _money(Decimal(output_tokens) * output_rate)
        total_cost = input_cost + system_cost + output_cost

    return {
        "decision_id": decision.id,
        "provider": prep["provider"],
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


def estimate_one_liner_cost(decision, user, model=None):
    return _estimate_decision(decision, _prepare_estimate(user, model=model))


def estimate_one_liner_costs(decisions, user, model=None):
    decisions = list(decisions)
    prep = _prepare_estimate(user, model=model)
    items = [_estimate_decision(decision, prep) for decision in decisions]
    return summarize_estimates(items, model=prep["model"], provider=prep["provider"])


def summarize_estimates(items, model=None, provider=None):
    items = list(items)
    pricing_available = bool(items) and all(
        item["pricing_available"] for item in items
    )
    totals = {
        key: sum(item[key] for item in items)
        for key in ("input_tokens", "system_tokens", "output_tokens")
    }
    cost_keys = (
        "input_cost_usd",
        "system_cost_usd",
        "output_cost_usd",
        "estimated_cost_usd",
    )
    costs = {}
    for key in cost_keys:
        values = [item[key] for item in items]
        if pricing_available and all(value is not None for value in values):
            total = sum((Decimal(value) for value in values), Decimal("0"))
            costs[key] = _format_cost(_money(total))
        else:
            costs[key] = None
    return {
        "decision_count": len(items),
        "provider": provider or (items[0]["provider"] if items else None),
        "model": model or (items[0]["model"] if items else None),
        **totals,
        **costs,
        "pricing_available": pricing_available,
        "subject_basis_count": sum(
            1 for item in items if item["input_basis"] == "subject"
        ),
        "items": items,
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
