"""Admin UX: AI_ALLOWED_MODELS is selectable from the OpenRouter catalogue."""

from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.forms.models import model_to_dict
from django.test import override_settings
from django.urls import reverse

from admin_custom.admin_classes.feature_flags import (
    AIModelSelectorWidget,
    FeatureFlagForm,
)
from core.models.feature_flags import FeatureFlag

pytestmark = pytest.mark.django_db

_SAMPLE_MODELS = [
    {
        "id": "anthropic/claude-sonnet-4.5",
        "name": "Claude Sonnet 4.5",
        "context_length": 200000,
        "pricing": {"prompt": "0.000003", "completion": "0.000015"},
    },
    {
        "id": "anthropic/claude-opus-4.1",
        "name": "Claude Opus 4.1",
        "context_length": 200000,
        "pricing": {"prompt": "0.000015", "completion": "0.000075"},
    },
    {
        "id": "openai/gpt-4o",
        "name": "GPT-4o",
        "context_length": 128000,
        "pricing": {"prompt": "0.0000025", "completion": "0.00001"},
    },
]


@pytest.fixture(autouse=True)
def _clear_ai_cache():
    cache.delete("openrouter_models_v1")
    cache.delete("feature_flag:AI_ALLOWED_MODELS")
    yield
    cache.delete("openrouter_models_v1")
    cache.delete("feature_flag:AI_ALLOWED_MODELS")


def _ai_flag(**overrides):
    data = {
        "key": "AI_ALLOWED_MODELS",
        "name": "AI Model Allowlist",
        "category": "ai",
        "value_type": "list",
        "enabled": True,
        "list_value": [],
        "description": "test",
    }
    data.update(overrides)
    return FeatureFlag.objects.create(**data)


@override_settings(OPENROUTER_API_KEY="test-key")
def test_form_lists_openrouter_catalogue_and_defaults():
    flag = _ai_flag()
    with patch(
        "core.ai_services.providers.openrouter.OpenRouterProvider.list_models",
        return_value=_SAMPLE_MODELS,
    ):
        form = FeatureFlagForm(instance=flag)

    field = form.fields["selected_ai_models"]
    choices = dict(field.choices)
    assert "anthropic/claude-sonnet-4.5" in choices
    assert "anthropic/claude-opus-4.1" in choices
    assert "openai/gpt-4o" in choices
    assert "~anthropic/claude-haiku-latest" in choices
    assert "~deepseek/deepseek-v4-flash-latest" in choices
    assert "~anthropic/claude-haiku-latest" in field.initial
    assert "~deepseek/deepseek-v4-flash-latest" in field.initial
    assert "qwen/qwen4-35b-a3b" in field.initial

    assert isinstance(field.widget, AIModelSelectorWidget)
    html = str(form["selected_ai_models"])
    assert "data-ai-model-selector" in html
    assert 'data-sort-key="priceIn"' in html
    assert 'data-sort-key="priceOut"' in html
    assert 'data-sort-key="context"' in html
    assert "ai-model-search" in html
    assert "anthropic/claude-sonnet-4.5" in html
    assert "Claude Sonnet 4.5" in html
    assert "200k" in html
    assert "$3.000" in html
    assert "$15.00" in html


@override_settings(OPENROUTER_API_KEY="test-key")
def test_clean_merges_selected_and_additional_models():
    flag = _ai_flag(list_value=["~anthropic/claude-haiku-latest"])
    data = model_to_dict(flag)
    data.update(
        {
            "list_value": "[]",
            "selected_ai_models": [
                "~anthropic/claude-haiku-latest",
                "anthropic/claude-sonnet-4.5",
            ],
            "additional_ai_models": (
                "anthropic/claude-opus-4.1\n\nanthropic/claude-sonnet-4.5"
            ),
        }
    )
    with patch(
        "core.ai_services.providers.openrouter.OpenRouterProvider.list_models",
        return_value=_SAMPLE_MODELS,
    ):
        form = FeatureFlagForm(data=data, instance=flag)

    assert form.is_valid(), form.errors
    assert form.cleaned_data["list_value"] == [
        "~anthropic/claude-haiku-latest",
        "anthropic/claude-sonnet-4.5",
        "anthropic/claude-opus-4.1",
    ]


@override_settings(OPENROUTER_API_KEY="test-key")
def test_admin_change_page_renders_model_selector(client, admin_user):
    flag = _ai_flag()
    client.force_login(admin_user)

    with patch(
        "core.ai_services.providers.openrouter.OpenRouterProvider.list_models",
        return_value=_SAMPLE_MODELS,
    ):
        response = client.get(reverse("admin:core_featureflag_change", args=[flag.pk]))

    assert response.status_code == 200
    form = response.context["adminform"].form
    field = form.fields["selected_ai_models"]
    assert isinstance(field.widget, AIModelSelectorWidget)
    assert "anthropic/claude-sonnet-4.5" in dict(field.choices)
    html = response.content.decode()
    assert "data-ai-model-selector" in html
    assert 'data-sort-key="priceOut"' in html
    assert "anthropic/claude-sonnet-4.5" in html


def test_ai_allow_all_flag_is_registered():
    from core.services.feature_flag_service import feature_flags

    metadata = feature_flags.KNOWN_FLAGS["AI_ALLOW_ALL"]
    assert metadata["category"] == "ai"
    assert metadata["default"] is False


def test_other_list_flags_hide_ai_selector():
    flag = FeatureFlag.objects.create(
        key="SOME_OTHER_LIST",
        name="Other",
        category="system",
        value_type="list",
        list_value=["a"],
    )
    form = FeatureFlagForm(instance=flag)

    assert "HiddenInput" in form.fields["selected_ai_models"].widget.__class__.__name__
    assert (
        "HiddenInput" in form.fields["additional_ai_models"].widget.__class__.__name__
    )
