"""Admin UX: USE_AMOUNT_SUMMARIES is a set of known phase checkboxes."""

import pytest
from django.forms.models import model_to_dict
from django.urls import reverse

from admin_custom.admin_classes.feature_flags import FeatureFlagForm
from core.models.feature_flags import FeatureFlag
from core.services.feature_flag_service import (
    AMOUNT_SUMMARY_FLAG_KEY,
    AMOUNT_SUMMARY_PHASES,
)

pytestmark = pytest.mark.django_db


def _flag(**overrides):
    data = {
        "key": AMOUNT_SUMMARY_FLAG_KEY,
        "name": "Use Amount Summary Tables",
        "category": "system",
        "value_type": "list",
        "enabled": True,
        "list_value": ["date_range"],
        "description": "test",
    }
    data.update(overrides)
    return FeatureFlag.objects.create(**data)


def test_form_exposes_every_phase_as_a_checkbox():
    flag = _flag()
    form = FeatureFlagForm(instance=flag)

    field = form.fields["selected_amount_summary_phases"]
    assert [choice[0] for choice in field.choices] == list(AMOUNT_SUMMARY_PHASES)
    assert field.initial == ["date_range"]
    assert "CheckboxSelectMultiple" in field.widget.__class__.__name__
    assert "date_range" in form["selected_amount_summary_phases"].as_widget()


def test_form_expands_all_to_every_phase():
    flag = _flag(list_value=["all"])
    form = FeatureFlagForm(instance=flag)

    assert form.fields["selected_amount_summary_phases"].initial == list(
        AMOUNT_SUMMARY_PHASES
    )


def test_clean_writes_selected_phases_back_to_list_value():
    flag = _flag()
    data = model_to_dict(flag)
    data.update(
        {
            "list_value": "[]",
            "selected_amount_summary_phases": ["date_range", "remaining"],
        }
    )

    form = FeatureFlagForm(data=data, instance=flag)
    assert form.is_valid(), form.errors
    assert form.cleaned_data["list_value"] == ["date_range", "remaining"]


def test_other_list_flags_keep_the_raw_json_widget():
    flag = FeatureFlag.objects.create(
        key="SOME_OTHER_LIST",
        name="Other",
        category="system",
        value_type="list",
        list_value=["a"],
    )
    form = FeatureFlagForm(instance=flag)

    assert "HiddenInput" in form.fields["selected_amount_summary_phases"].widget.__class__.__name__


def test_admin_change_page_renders_phase_checkboxes(client, admin_user):
    flag = _flag()
    client.force_login(admin_user)

    response = client.get(
        reverse("admin:core_featureflag_change", args=[flag.pk])
    )

    assert response.status_code == 200
    form = response.context["adminform"].form
    field = form.fields["selected_amount_summary_phases"]
    assert [choice[0] for choice in field.choices] == list(AMOUNT_SUMMARY_PHASES)
    assert "CheckboxSelectMultiple" in field.widget.__class__.__name__
