"""
API tests for the per-decision one-liner:

- Decision detail payload: ``one_liners`` attempts array (newest first) and
  ``default_one_liner`` (latest COMPLETED across lineages).
- ``POST /api/ai/decisions/<ref>/one-liner/``: idempotent
  ``already_completed`` without force; dispatch on miss; ``force`` always
  dispatches.
"""

from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone

from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus
from core.models.one_liner_config import OneLinerConfig

pytestmark = pytest.mark.django_db

CONFIG_KWARGS = dict(
    prompt_kind="batch_one_liner",
    system_prompt="Be brief.",
    prompt_template="Summarize: {{ text }}",
    provider="OPENROUTER",
    model="test/model",
    temperature=0.3,
    max_tokens=3000,
)


def _add_attempt(decision, extraction, text=None, status=OneLinerStatus.COMPLETED,
                 attempt=1, config=None, error=None, completed=False, user=None):
    config = config or OneLinerConfig.get_or_create_for(**CONFIG_KWARGS)
    row = DecisionOneLiner.objects.create(
        decision=decision,
        extraction=extraction,
        config=config,
        attempt=attempt,
        status=status,
        one_liner=text,
        error_message=error,
        cost_usd=Decimal("0.0002") if text else None,
        completed_at=timezone.now() if completed else None,
        requested_by=user,
    )
    return row


class TestDecisionDetailOneLiners:
    def test_attempts_newest_first_and_default(self, authenticated_client, user, decision, decision_type):
        from conftest import DocumentExtractionFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        first = _add_attempt(decision, extraction, text="Πρώτη.", completed=True)
        _add_attempt(decision, extraction, text=None, status=OneLinerStatus.FAILED,
                     attempt=2, error="quota", config=first.config, user=user)

        resp = authenticated_client.get(f"/api/decisions/{decision.id}/")
        assert resp.status_code == 200

        one_liners = resp.data["one_liners"]
        assert [row["attempt"] for row in one_liners] == [2, 1]  # newest first
        assert one_liners[0]["status"] == "FAILED"
        assert one_liners[0]["error_message"] == "quota"
        assert one_liners[0]["model"] == "test/model"
        assert one_liners[0]["prompt_kind"] == "batch_one_liner"
        assert one_liners[1]["one_liner"] == "Πρώτη."
        assert one_liners[1]["cost_usd"] == "0.000200"

        # The FAILED newest attempt must not hide the COMPLETED default
        default = resp.data["default_one_liner"]
        assert default["id"] == first.id
        assert default["one_liner"] == "Πρώτη."

    def test_other_users_failed_attempt_is_hidden(
        self, authenticated_client, decision, decision_type
    ):
        from conftest import DocumentExtractionFactory, UserFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        first = _add_attempt(decision, extraction, text="Πρώτη.", completed=True)
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.FAILED,
            attempt=2,
            error="AI is disabled for this user",
            config=first.config,
            user=UserFactory(),
        )

        resp = authenticated_client.get(f"/api/decisions/{decision.id}/")
        assert resp.status_code == 200
        assert [row["attempt"] for row in resp.data["one_liners"]] == [1]
        assert resp.data["default_one_liner"]["id"] == first.id

    def test_anonymous_sees_only_completed_attempts(self, api_client, decision, decision_type):
        from conftest import DocumentExtractionFactory, UserFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        first = _add_attempt(decision, extraction, text="Πρώτη.", completed=True)
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.FAILED,
            attempt=2,
            error="AI is disabled for this user",
            config=first.config,
            user=UserFactory(),
        )

        resp = api_client.get(f"/api/decisions/{decision.id}/")
        assert resp.status_code == 200
        assert [row["attempt"] for row in resp.data["one_liners"]] == [1]

    def test_no_attempts_render_empty(self, authenticated_client, decision):
        resp = authenticated_client.get(f"/api/decisions/{decision.id}/")
        assert resp.status_code == 200
        assert resp.data["one_liners"] == []
        assert resp.data["default_one_liner"] is None


class TestRequestOneLinerEndpoint:
    def _post(self, client, decision, body=None):
        return client.post(f"/api/ai/decisions/{decision.id}/one-liner/", body or {}, format="json")

    def test_already_completed_without_force(self, authenticated_client, decision, decision_type):
        from conftest import DocumentExtractionFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        _add_attempt(decision, extraction, text="Έτοιμο.", completed=True)

        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = self._post(authenticated_client, decision)

        assert resp.status_code == 200
        assert resp.data["status"] == "already_completed"
        assert resp.data["one_liner"] == "Έτοιμο."
        assert resp.data["attempt"] == 1
        mock_delay.assert_not_called()

    def test_dispatches_on_miss(self, authenticated_client, user, decision):
        user.ai_system_key_accepted = True
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = self._post(authenticated_client, decision)

        assert resp.status_code == 202
        assert resp.data["status"] == "dispatched"
        assert resp.data["force"] is False
        assert resp.data["one_liner_id"] is None
        mock_delay.assert_called_once_with(
            decision_id=decision.id,
            user_id=user.id,
            force=False,
            pending_one_liner_id=None,
            model=None,
        )

    def test_dispatches_precreates_pending_attempt(
        self, authenticated_client, user, decision
    ):
        from conftest import DocumentExtractionFactory

        user.ai_system_key_accepted = True
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        extraction = DocumentExtractionFactory(
            decision=decision, raw_text="x" * 200
        )

        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = self._post(authenticated_client, decision)

        assert resp.status_code == 202
        row = DecisionOneLiner.objects.get(decision=decision)
        assert row.status == OneLinerStatus.PENDING
        assert row.extraction_id == extraction.id
        assert row.attempt == 1
        assert row.requested_by_id == user.id
        assert resp.data["one_liner_id"] == row.id
        mock_delay.assert_called_once_with(
            decision_id=decision.id,
            user_id=user.id,
            force=False,
            pending_one_liner_id=row.id,
            model=None,
        )

    def test_force_always_dispatches(self, authenticated_client, user, decision, decision_type):
        from conftest import DocumentExtractionFactory

        user.ai_system_key_accepted = True
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        _add_attempt(decision, extraction, text="Έτοιμο.", completed=True)

        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = self._post(authenticated_client, decision, {"force": True})

        assert resp.status_code == 202
        assert resp.data["force"] is True
        mock_delay.assert_called_once()

    def test_force_precreates_pending_attempt_alongside_completed(
        self, authenticated_client, user, decision, decision_type
    ):
        from conftest import DocumentExtractionFactory

        user.ai_system_key_accepted = True
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        extraction = DocumentExtractionFactory(
            decision=decision, raw_text="x" * 200
        )
        _add_attempt(decision, extraction, text="Έτοιμο.", completed=True)

        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = self._post(authenticated_client, decision, {"force": True})

        assert resp.status_code == 202
        pending = DecisionOneLiner.objects.get(
            decision=decision, status=OneLinerStatus.PENDING
        )
        assert resp.data["one_liner_id"] == pending.id
        mock_delay.assert_called_once_with(
            decision_id=decision.id,
            user_id=user.id,
            force=True,
            pending_one_liner_id=pending.id,
            model=None,
        )

    def test_force_with_model_passes_override(
        self, authenticated_client, user, decision
    ):
        from conftest import DocumentExtractionFactory

        user.ai_system_key_accepted = True
        user.email_verified = True
        user.save(update_fields=["ai_system_key_accepted", "email_verified"])
        DocumentExtractionFactory(decision=decision, raw_text="x" * 200)

        with patch(
            "core.tasks.tasks_decision_ai.generate_decision_one_liner.delay"
        ) as mock_delay:
            resp = self._post(
                authenticated_client,
                decision,
                {"force": True, "model": "qwen/qwen3.7-flash"},
            )

        assert resp.status_code == 202
        pending = DecisionOneLiner.objects.get(
            decision=decision, status=OneLinerStatus.PENDING
        )
        assert pending.config.model == "qwen/qwen3.7-flash"
        mock_delay.assert_called_once_with(
            decision_id=decision.id,
            user_id=user.id,
            force=True,
            pending_one_liner_id=pending.id,
            model="qwen/qwen3.7-flash",
        )

    def test_unknown_decision_404(self, authenticated_client):
        resp = authenticated_client.post("/api/ai/decisions/999999/one-liner/", {}, format="json")
        assert resp.status_code == 404

    def test_requires_authentication(self, api_client, decision):
        resp = api_client.post(f"/api/ai/decisions/{decision.id}/one-liner/", {}, format="json")
        assert resp.status_code in (401, 403)


class TestOneLinerEstimateEndpoint:
    def _price(self, model):
        from datetime import date

        from core.models.ai_pricing import AIModelPricing

        return AIModelPricing.objects.create(
            provider="OPENROUTER",
            model_name=model,
            input_price=Decimal("1.00"),
            output_price=Decimal("2.00"),
            pricing_unit="PER_MILLION",
            effective_date=date(2026, 1, 1),
        )

    def test_estimates_from_extraction_text(
        self, authenticated_client, decision
    ):
        from django.conf import settings
        from django.core.cache import cache
        from conftest import DocumentExtractionFactory

        cache.clear()
        DocumentExtractionFactory(decision=decision, raw_text="word " * 200)
        pricing = self._price(settings.AI_DEFAULT_MODEL)

        resp = authenticated_client.get(
            f"/api/ai/decisions/{decision.id}/one-liner/estimate/"
        )
        assert resp.status_code == 200
        data = resp.data
        assert data["decision_id"] == decision.id
        assert data["model"] == settings.AI_DEFAULT_MODEL
        assert data["input_basis"] == "extraction"
        assert data["input_tokens"] > 0
        assert data["system_tokens"] > 0
        assert data["output_tokens"] == 64
        assert data["pricing_available"] is True
        input_rate = pricing.get_input_price_per_token()
        output_rate = pricing.get_output_price_per_token()
        input_cost = (Decimal(data["input_tokens"]) * input_rate).quantize(
            Decimal("0.000001")
        )
        system_cost = (Decimal(data["system_tokens"]) * input_rate).quantize(
            Decimal("0.000001")
        )
        output_cost = (Decimal(data["output_tokens"]) * output_rate).quantize(
            Decimal("0.000001")
        )
        assert Decimal(data["input_cost_usd"]) == input_cost
        assert Decimal(data["system_cost_usd"]) == system_cost
        assert Decimal(data["output_cost_usd"]) == output_cost
        assert Decimal(data["estimated_cost_usd"]) == (
            input_cost + system_cost + output_cost
        )

    def test_uses_preferred_model(self, authenticated_client, user, decision):
        from django.core.cache import cache
        from conftest import DocumentExtractionFactory
        from core.models.user_ai_model_preference import UserAIModelPreference

        cache.clear()
        DocumentExtractionFactory(decision=decision, raw_text="word " * 200)
        UserAIModelPreference.objects.update_or_create(
            user=user, defaults={"preferred_model": "qwen/qwen3.7-flash"}
        )
        self._price("qwen/qwen3.7-flash")

        resp = authenticated_client.get(
            f"/api/ai/decisions/{decision.id}/one-liner/estimate/"
        )
        assert resp.status_code == 200
        assert resp.data["model"] == "qwen/qwen3.7-flash"
        assert resp.data["pricing_available"] is True

    def test_model_query_param_overrides_preference(
        self, authenticated_client, user, decision
    ):
        from django.core.cache import cache
        from conftest import DocumentExtractionFactory
        from core.models.user_ai_model_preference import UserAIModelPreference

        cache.clear()
        DocumentExtractionFactory(decision=decision, raw_text="word " * 200)
        UserAIModelPreference.objects.update_or_create(
            user=user, defaults={"preferred_model": "deepseek/deepseek-v4-flash"}
        )
        self._price("qwen/qwen3.7-flash")

        resp = authenticated_client.get(
            f"/api/ai/decisions/{decision.id}/one-liner/estimate/?model=qwen/qwen3.7-flash"
        )
        assert resp.status_code == 200
        assert resp.data["model"] == "qwen/qwen3.7-flash"
        assert resp.data["pricing_available"] is True

    def test_rejects_unlisted_model(self, authenticated_client, decision):
        resp = authenticated_client.get(
            f"/api/ai/decisions/{decision.id}/one-liner/estimate/?model=openai/gpt-4o"
        )
        assert resp.status_code == 400
        assert resp.data["error"] == "model_not_allowed"

    def test_subject_basis_without_extraction(
        self, authenticated_client, decision
    ):
        from django.core.cache import cache
        from django.conf import settings

        cache.clear()
        self._price(settings.AI_DEFAULT_MODEL)

        resp = authenticated_client.get(
            f"/api/ai/decisions/{decision.id}/one-liner/estimate/"
        )
        assert resp.status_code == 200
        assert resp.data["input_basis"] == "subject"
        assert resp.data["input_tokens"] > 0

    def test_falls_back_to_openrouter_catalogue_pricing(
        self, authenticated_client, decision
    ):
        from django.conf import settings
        from django.core.cache import cache
        from conftest import DocumentExtractionFactory

        cache.clear()
        DocumentExtractionFactory(decision=decision, raw_text="word " * 200)
        cache.set(
            "openrouter_models_v1",
            [
                {
                    "id": settings.AI_DEFAULT_MODEL,
                    "name": "Default",
                    "pricing": {"prompt": "0.000001", "completion": "0.000002"},
                }
            ],
            60,
        )

        resp = authenticated_client.get(
            f"/api/ai/decisions/{decision.id}/one-liner/estimate/"
        )
        assert resp.status_code == 200
        assert resp.data["pricing_available"] is True
        expected_input = (
            Decimal(resp.data["input_tokens"]) * Decimal("0.000001")
        ).quantize(Decimal("0.000001"))
        expected_system = (
            Decimal(resp.data["system_tokens"]) * Decimal("0.000001")
        ).quantize(Decimal("0.000001"))
        expected_output = (
            Decimal(resp.data["output_tokens"]) * Decimal("0.000002")
        ).quantize(Decimal("0.000001"))
        assert Decimal(resp.data["input_cost_usd"]) == expected_input
        assert Decimal(resp.data["system_cost_usd"]) == expected_system
        assert Decimal(resp.data["output_cost_usd"]) == expected_output
        assert Decimal(resp.data["estimated_cost_usd"]) == (
            expected_input + expected_system + expected_output
        )

    def test_empty_cached_catalogue_is_refetched(
        self, authenticated_client, decision
    ):
        from django.conf import settings
        from django.core.cache import cache
        from conftest import DocumentExtractionFactory

        cache.clear()
        DocumentExtractionFactory(decision=decision, raw_text="word " * 100)
        cache.set("openrouter_models_v1", [], 120)
        models = [
            {
                "id": settings.AI_DEFAULT_MODEL,
                "name": "Default",
                "pricing": {"prompt": "0.000001", "completion": "0.000002"},
            }
        ]
        try:
            with patch(
                "core.ai_services.providers.openrouter.OpenRouterProvider.list_models",
                return_value=models,
            ):
                resp = authenticated_client.get(
                    f"/api/ai/decisions/{decision.id}/one-liner/estimate/"
                )
            assert resp.status_code == 200
            assert resp.data["pricing_available"] is True
        finally:
            cache.delete("openrouter_models_v1")

    def test_reports_missing_pricing(
        self, authenticated_client, decision
    ):
        from django.core.cache import cache
        from conftest import DocumentExtractionFactory

        cache.clear()
        DocumentExtractionFactory(decision=decision, raw_text="word " * 50)

        with patch(
            "core.ai_services.providers.openrouter.OpenRouterProvider.list_models",
            return_value=[],
        ):
            resp = authenticated_client.get(
                f"/api/ai/decisions/{decision.id}/one-liner/estimate/"
            )
        assert resp.status_code == 200
        assert resp.data["pricing_available"] is False
        assert resp.data["estimated_cost_usd"] is None

    def test_requires_authentication(self, api_client, decision):
        resp = api_client.get(f"/api/ai/decisions/{decision.id}/one-liner/estimate/")
        assert resp.status_code in (401, 403)


class TestDecisionStatusEndpoint:
    def test_reports_attempts_in_flight_and_default(
        self, authenticated_client, user, decision, decision_type
    ):
        from conftest import DocumentExtractionFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        done = _add_attempt(decision, extraction, text="Έτοιμο.", completed=True)
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.PENDING,
            attempt=2,
            config=done.config,
            user=user,
        )

        resp = authenticated_client.get(f"/api/ai/decisions/{decision.id}/status/")
        assert resp.status_code == 200
        assert resp.data["one_liner_in_flight"] is True
        assert resp.data["default_one_liner_id"] == done.id
        statuses = {row["status"] for row in resp.data["one_liners"]}
        assert statuses == {"COMPLETED", "PENDING"}
        assert all("one_liner" not in row for row in resp.data["one_liners"])

    def test_reports_running_and_failed_attempts(
        self, authenticated_client, user, decision, decision_type
    ):
        from conftest import DocumentExtractionFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        done = _add_attempt(
            decision, extraction, text="Έτοιμο.", completed=True, attempt=1
        )
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.FAILED,
            attempt=2,
            config=done.config,
            error="quota",
            user=user,
        )
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.RUNNING,
            attempt=3,
            config=done.config,
            user=user,
        )

        resp = authenticated_client.get(f"/api/ai/decisions/{decision.id}/status/")
        assert resp.status_code == 200
        assert resp.data["one_liner_in_flight"] is True
        assert resp.data["default_one_liner_id"] == done.id
        assert [row["attempt"] for row in resp.data["one_liners"]] == [3, 2, 1]
        assert [row["status"] for row in resp.data["one_liners"]] == [
            "RUNNING",
            "FAILED",
            "COMPLETED",
        ]

    def test_hides_other_users_non_completed_attempts(
        self, authenticated_client, user, decision, decision_type
    ):
        from conftest import DocumentExtractionFactory, UserFactory

        extraction = DocumentExtractionFactory(decision=decision, raw_text="T.")
        done = _add_attempt(
            decision, extraction, text="Έτοιμο.", completed=True, attempt=1
        )
        other = UserFactory()
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.FAILED,
            attempt=2,
            config=done.config,
            error="AI is disabled for this user",
            user=other,
        )
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.RUNNING,
            attempt=3,
            config=done.config,
            user=other,
        )
        _add_attempt(
            decision,
            extraction,
            text=None,
            status=OneLinerStatus.PENDING,
            attempt=4,
            config=done.config,
            user=user,
        )

        resp = authenticated_client.get(f"/api/ai/decisions/{decision.id}/status/")
        assert resp.status_code == 200
        assert resp.data["one_liner_in_flight"] is True
        assert [row["attempt"] for row in resp.data["one_liners"]] == [4, 1]
        assert [row["status"] for row in resp.data["one_liners"]] == [
            "PENDING",
            "COMPLETED",
        ]

    def test_idle_when_nothing_in_flight(self, api_client, decision):
        resp = api_client.get(f"/api/ai/decisions/{decision.id}/status/")
        assert resp.status_code == 200
        assert resp.data["one_liner_in_flight"] is False
        assert resp.data["one_liners"] == []
        assert resp.data["default_one_liner_id"] is None

    def test_unknown_decision_404(self, api_client):
        resp = api_client.get("/api/ai/decisions/999999/status/")
        assert resp.status_code == 404
