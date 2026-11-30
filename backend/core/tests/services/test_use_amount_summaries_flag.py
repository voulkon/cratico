"""Tests for the ``USE_AMOUNT_SUMMARIES`` flag and scoped accessor."""

from io import StringIO

import pytest
from django.core.cache import cache
from django.core.management import call_command

from core.models.feature_flags import FeatureFlag, FeatureFlagAuditLog
from core.services.feature_flag_service import (
    AMOUNT_SUMMARY_FLAG_KEY,
    AMOUNT_SUMMARY_PHASES,
    feature_flags,
    use_amount_summaries,
)

pytestmark = [pytest.mark.django_db, pytest.mark.fast]


def flag_cache_key() -> str:
    return f"feature_flag:{AMOUNT_SUMMARY_FLAG_KEY}"


@pytest.fixture(autouse=True)
def clear_flag_cache():
    cache.delete(flag_cache_key())
    cache.delete("feature_flags:all")
    yield
    cache.delete(flag_cache_key())
    cache.delete("feature_flags:all")


def _create_flag(scopes):
    return FeatureFlag.objects.create(
        key=AMOUNT_SUMMARY_FLAG_KEY,
        name="Use Amount Summary Tables",
        description="",
        value_type="list",
        list_value=list(scopes),
        category="system",
    )


def test_flag_defaults_off():
    call_command("initialize_feature_flags", stdout=StringIO())

    flag = FeatureFlag.objects.get(key=AMOUNT_SUMMARY_FLAG_KEY)
    assert flag.value_type == "list"
    assert flag.list_value == []
    assert use_amount_summaries("date_range") is False
    assert use_amount_summaries("remaining") is False


def test_accessor_reflects_flag_state():
    flag = _create_flag(["all"])
    assert all(use_amount_summaries(phase) for phase in AMOUNT_SUMMARY_PHASES)

    flag.list_value = []
    flag.save(update_fields=["list_value"])
    assert not any(use_amount_summaries(phase) for phase in AMOUNT_SUMMARY_PHASES)

    flag.list_value = ["date_range"]
    flag.save(update_fields=["list_value"])
    assert use_amount_summaries("date_range") is True
    assert use_amount_summaries("decision_list") is False


def test_scopes_enable_independently():
    flag = _create_flag([])
    for phase in AMOUNT_SUMMARY_PHASES:
        flag.list_value = [phase]
        flag.save(update_fields=["list_value"])

        assert use_amount_summaries(phase) is True
        for other in AMOUNT_SUMMARY_PHASES:
            if other != phase:
                assert use_amount_summaries(other) is False


def test_flag_read_is_cached(django_assert_num_queries):
    flag = _create_flag(["date_range"])

    assert use_amount_summaries("date_range") is True
    with django_assert_num_queries(0):
        for _ in range(5):
            assert use_amount_summaries("date_range") is True

    # Saving invalidates the cache through FeatureFlag.save().
    flag.list_value = ["decision_list"]
    flag.save(update_fields=["list_value"])
    assert use_amount_summaries("date_range") is False
    assert use_amount_summaries("decision_list") is True


def test_audit_log_written_on_toggle():
    flag = _create_flag([])

    flag.list_value = ["date_range"]
    flag.save(update_fields=["list_value"])

    enabled = FeatureFlagAuditLog.objects.get(feature_flag=flag, change_type="enabled")
    assert enabled.old_value is False
    assert enabled.new_value is True
    assert "date_range" in enabled.notes

    flag.list_value = []
    flag.save(update_fields=["list_value"])

    disabled = FeatureFlagAuditLog.objects.get(
        feature_flag=flag, change_type="disabled"
    )
    assert disabled.old_value is True
    assert disabled.new_value is False
    assert "[]" in disabled.notes


def test_accessor_rejects_unknown_phase():
    with pytest.raises(ValueError):
        use_amount_summaries("not-a-phase")


def test_flag_is_registered_in_known_flags():
    assert AMOUNT_SUMMARY_FLAG_KEY in feature_flags.KNOWN_FLAGS
    assert feature_flags.KNOWN_FLAGS[AMOUNT_SUMMARY_FLAG_KEY]["default"] == []
