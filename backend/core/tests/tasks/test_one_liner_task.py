"""
Unit tests for ``generate_decision_one_liner`` — the explicit per-decision
one-liner generation task (endpoint/backfill worker side).
"""

from unittest.mock import Mock, patch

import pytest
from django.utils import timezone

pytestmark = pytest.mark.django_db


class TestGenerateDecisionOneLiner:
    def _run_task(self, decision, user, force=False, pending_one_liner_id=None):
        """Run the task with extraction + engine mocked.

        Returns (result, captured) where ``captured`` holds the engine-run
        trigger and the context metadata the task seeded.
        """
        from core.models.pipeline import RunStatus
        from core.tests.services.conftest import PipelineRunFactory
        from core.tasks import tasks_decision_ai

        run = PipelineRunFactory(
            status=RunStatus.COMPLETED,
            completed_at=timezone.now(),
        )
        captured = {}

        def _fake_run(pipeline_def, context, trigger=None, trigger_ref=None):
            captured["trigger"] = trigger
            captured["trigger_ref"] = trigger_ref
            captured["metadata"] = context.metadata
            context.per_item_outputs[str(decision.pk)] = "Generated one-liner."
            return run

        with patch.object(
            tasks_decision_ai,
            "extract_decision_text",
            return_value={"status": "already_extracted", "extraction_id": 1},
        ) as mock_extract, patch(
            "core.services.pipeline_engine.PipelineEngine"
        ) as mock_engine_cls, patch(
            "notifications.tasks.ai_summary_tasks._get_or_create_default_pipeline"
        ) as mock_pipeline:
            mock_engine = Mock()
            mock_engine_cls.return_value = mock_engine
            mock_engine.run.side_effect = _fake_run

            result = tasks_decision_ai.generate_decision_one_liner(
                decision_id=decision.id,
                user_id=user.id,
                force=force,
                pending_one_liner_id=pending_one_liner_id,
            )

        mock_extract.assert_called_once_with(
            decision.id, trigger_recovery=True
        )
        mock_pipeline.assert_called_once()
        return result, captured

    def test_not_found(self):
        from core.tasks.tasks_decision_ai import generate_decision_one_liner

        result = generate_decision_one_liner(decision_id=999999, user_id=1)
        assert result == {"decision_id": 999999, "status": "not_found"}

    def test_generates_one_liner(self, user, decision):
        result, captured = self._run_task(decision, user)

        assert result["status"] == "completed"
        assert result["one_liner"] == "Generated one-liner."
        assert result["pipeline_run_id"]
        assert result["error"] is None
        assert captured["trigger"] == "decision_one_liner"
        assert captured["trigger_ref"] == f"decision:{decision.id}"
        assert captured["metadata"]["one_liner_force"] is False
        assert captured["metadata"]["skip_aggregate"] is True

    def test_force_metadata_seeded(self, user, decision):
        """``force=True`` bypasses cache hits inside AICallStep."""
        _, captured = self._run_task(decision, user, force=True)
        assert captured["metadata"]["one_liner_force"] is True

    def test_extraction_failure_short_circuits(self, user, decision):
        """When extraction cannot produce text, no pipeline run happens."""
        from core.tasks import tasks_decision_ai

        with patch.object(
            tasks_decision_ai,
            "extract_decision_text",
            return_value={"status": "failed", "error": "download failed"},
        ), patch(
            "core.services.pipeline_engine.PipelineEngine"
        ) as mock_engine_cls:
            result = tasks_decision_ai.generate_decision_one_liner(
                decision_id=decision.id, user_id=user.id
            )

        assert result["status"] == "extraction_failed"
        assert "download failed" in result["error"]
        mock_engine_cls.assert_not_called()

    def test_extraction_failure_marks_pending_row_failed(self, user, decision):
        from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus
        from core.models.one_liner_config import OneLinerConfig
        from core.tasks import tasks_decision_ai

        config = OneLinerConfig.get_or_create_for(
            prompt_kind="batch_one_liner",
            system_prompt="Be brief.",
            prompt_template="Summarize: {{ text }}",
            provider="OPENROUTER",
            model="test/model",
            temperature=0.3,
            max_tokens=3000,
        )
        pending = DecisionOneLiner.objects.create(
            decision=decision,
            config=config,
            attempt=1,
            status=OneLinerStatus.PENDING,
        )

        with patch.object(
            tasks_decision_ai,
            "extract_decision_text",
            return_value={"status": "failed", "error": "download failed"},
        ):
            result = tasks_decision_ai.generate_decision_one_liner(
                decision_id=decision.id,
                user_id=user.id,
                pending_one_liner_id=pending.id,
            )

        assert result["status"] == "extraction_failed"
        pending.refresh_from_db()
        assert pending.status == OneLinerStatus.FAILED
        assert "download failed" in pending.error_message

    def test_unclaimed_pending_row_removed_on_completed_run(self, user, decision):
        from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus
        from core.models.one_liner_config import OneLinerConfig

        config = OneLinerConfig.get_or_create_for(
            prompt_kind="batch_one_liner",
            system_prompt="Be brief.",
            prompt_template="Summarize: {{ text }}",
            provider="OPENROUTER",
            model="test/model",
            temperature=0.3,
            max_tokens=3000,
        )
        pending = DecisionOneLiner.objects.create(
            decision=decision,
            config=config,
            attempt=1,
            status=OneLinerStatus.PENDING,
        )

        result, _ = self._run_task(
            decision, user, pending_one_liner_id=pending.id
        )

        assert result["status"] == "completed"
        assert not DecisionOneLiner.objects.filter(pk=pending.pk).exists()

    def test_pipeline_failure_reports_failed(self, user, decision):
        from core.models.pipeline import RunStatus
        from core.tests.services.conftest import PipelineRunFactory
        from core.tasks import tasks_decision_ai

        failed_run = PipelineRunFactory(
            status=RunStatus.FAILED,
            error_message="AI call failed for item X: quota",
        )

        with patch.object(
            tasks_decision_ai,
            "extract_decision_text",
            return_value={"status": "already_extracted"},
        ), patch(
            "core.services.pipeline_engine.PipelineEngine"
        ) as mock_engine_cls, patch(
            "notifications.tasks.ai_summary_tasks._get_or_create_default_pipeline"
        ):
            mock_engine = Mock()
            mock_engine_cls.return_value = mock_engine
            mock_engine.run.return_value = failed_run

            result = tasks_decision_ai.generate_decision_one_liner(
                decision_id=decision.id, user_id=user.id
            )

        assert result["status"] == "failed"
        assert "quota" in result["error"]
        assert result["one_liner"] is None

    def test_pipeline_failure_marks_unclaimed_pending_failed(self, user, decision):
        from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus
        from core.models.one_liner_config import OneLinerConfig
        from core.models.pipeline import RunStatus
        from core.tests.services.conftest import PipelineRunFactory
        from core.tasks import tasks_decision_ai

        config = OneLinerConfig.get_or_create_for(
            prompt_kind="batch_one_liner",
            system_prompt="Be brief.",
            prompt_template="Summarize: {{ text }}",
            provider="OPENROUTER",
            model="test/model",
            temperature=0.3,
            max_tokens=3000,
        )
        pending = DecisionOneLiner.objects.create(
            decision=decision,
            config=config,
            attempt=1,
            status=OneLinerStatus.PENDING,
        )
        failed_run = PipelineRunFactory(
            status=RunStatus.FAILED,
            error_message="AI call failed for item X: quota",
        )

        with patch.object(
            tasks_decision_ai,
            "extract_decision_text",
            return_value={"status": "already_extracted"},
        ), patch(
            "core.services.pipeline_engine.PipelineEngine"
        ) as mock_engine_cls, patch(
            "notifications.tasks.ai_summary_tasks._get_or_create_default_pipeline"
        ):
            mock_engine = Mock()
            mock_engine_cls.return_value = mock_engine
            mock_engine.run.return_value = failed_run

            result = tasks_decision_ai.generate_decision_one_liner(
                decision_id=decision.id,
                user_id=user.id,
                pending_one_liner_id=pending.id,
            )

        assert result["status"] == "failed"
        pending.refresh_from_db()
        assert pending.status == OneLinerStatus.FAILED
        assert "quota" in pending.error_message

    def test_pipeline_failure_marks_claimed_running_failed(self, user, decision):
        from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus
        from core.models.one_liner_config import OneLinerConfig
        from core.models.pipeline import RunStatus
        from core.tests.services.conftest import PipelineRunFactory
        from core.tasks import tasks_decision_ai

        config = OneLinerConfig.get_or_create_for(
            prompt_kind="batch_one_liner",
            system_prompt="Be brief.",
            prompt_template="Summarize: {{ text }}",
            provider="OPENROUTER",
            model="test/model",
            temperature=0.3,
            max_tokens=3000,
        )
        running = DecisionOneLiner.objects.create(
            decision=decision,
            config=config,
            attempt=1,
            status=OneLinerStatus.RUNNING,
        )
        failed_run = PipelineRunFactory(
            status=RunStatus.FAILED,
            error_message="AI is disabled for this user",
        )

        with patch.object(
            tasks_decision_ai,
            "extract_decision_text",
            return_value={"status": "already_extracted"},
        ), patch(
            "core.services.pipeline_engine.PipelineEngine"
        ) as mock_engine_cls, patch(
            "notifications.tasks.ai_summary_tasks._get_or_create_default_pipeline"
        ):
            mock_engine = Mock()
            mock_engine_cls.return_value = mock_engine
            mock_engine.run.return_value = failed_run

            result = tasks_decision_ai.generate_decision_one_liner(
                decision_id=decision.id,
                user_id=user.id,
                pending_one_liner_id=running.id,
            )

        assert result["status"] == "failed"
        running.refresh_from_db()
        assert running.status == OneLinerStatus.FAILED
        assert "AI is disabled for this user" in running.error_message


class TestGenerateDecisionsOneLiners:
    def test_continues_after_one_decision_fails(self, user, decision):
        from core.models.decision_one_liner import DecisionOneLiner, OneLinerStatus
        from core.models.one_liner_config import OneLinerConfig
        from core.tasks import tasks_decision_ai
        from conftest import DecisionFactory

        other = DecisionFactory(ada="ADA_BULK_TASK")
        config = OneLinerConfig.get_or_create_for(
            prompt_kind="batch_one_liner",
            system_prompt="Be brief.",
            prompt_template="Summarize: {{ text }}",
            provider="OPENROUTER",
            model="test/model",
            temperature=0.3,
            max_tokens=3000,
        )
        failed_pending = DecisionOneLiner.objects.create(
            decision=decision,
            config=config,
            attempt=1,
            status=OneLinerStatus.PENDING,
        )

        calls = []

        def _fake_single(**kwargs):
            calls.append(kwargs["decision_id"])
            if kwargs["decision_id"] == decision.id:
                raise RuntimeError("provider down")
            return {
                "decision_id": kwargs["decision_id"],
                "status": "completed",
                "one_liner": "OK.",
            }

        with patch.object(
            tasks_decision_ai,
            "_run_generate_decision_one_liner",
            side_effect=_fake_single,
        ):
            result = tasks_decision_ai.generate_decisions_one_liners(
                items=[
                    {
                        "decision_id": decision.id,
                        "pending_one_liner_id": failed_pending.id,
                    },
                    {"decision_id": other.id, "pending_one_liner_id": None},
                ],
                user_id=user.id,
                force=True,
                model="qwen/qwen3.7-flash",
            )

        assert calls == [decision.id, other.id]
        assert result["total"] == 2
        assert result["results"][0]["status"] == "failed"
        assert "provider down" in result["results"][0]["error"]
        assert result["results"][1]["status"] == "completed"
        failed_pending.refresh_from_db()
        assert failed_pending.status == OneLinerStatus.FAILED
        assert "provider down" in failed_pending.error_message
