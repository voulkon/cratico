"""Invariant: every acks_late task has a hard wall-time limit below the broker
consumer_timeout, so RabbitMQ never closes the channel with 406."""

import re
from pathlib import Path

import pytest
from diavgeia_project.settings import CONSUMER_TIMEOUT_SECONDS

REPO_ROOT = Path(__file__).resolve().parents[4]
RABBITMQ_CONF = REPO_ROOT / "docker/rabbitmq-config/rabbitmq.conf"


def _acks_late(task) -> bool:
    return bool(
        getattr(task, "acks_late", False) or getattr(task, "task_acks_late", False)
    )


def _hard_limit(task):
    return getattr(task, "task_time_limit", None) or getattr(task, "time_limit", None)


def _soft_limit(task):
    return getattr(task, "task_soft_time_limit", None) or getattr(
        task, "soft_time_limit", None
    )


def _parse_consumer_timeout_seconds() -> int:
    text = RABBITMQ_CONF.read_text(encoding="utf-8")
    match = re.search(r"^\s*consumer_timeout\s*=\s*(\d+)", text, re.MULTILINE)
    assert match, "consumer_timeout missing from rabbitmq.conf"
    return int(match.group(1)) // 1000


@pytest.mark.skipif(
    not RABBITMQ_CONF.exists(),
    reason="repo root config not mounted in test container",
)
def test_rabbitmq_conf_matches_settings_constant():
    assert _parse_consumer_timeout_seconds() == CONSUMER_TIMEOUT_SECONDS


def test_acks_late_tasks_have_bounded_wall_time():
    from diavgeia_project.celery import app

    offending = []
    for name, task in app.tasks.items():
        if not _acks_late(task):
            continue
        hard = _hard_limit(task)
        soft = _soft_limit(task)
        if hard is None or hard >= CONSUMER_TIMEOUT_SECONDS:
            offending.append((name, "hard", hard))
        if soft is not None and hard is not None and soft >= hard:
            offending.append((name, "soft>=hard", soft, hard))
    assert offending == [], (
        f"acks_late tasks must set task_time_limit < {CONSUMER_TIMEOUT_SECONDS}s: "
        f"{offending}"
    )


def test_counterpart_job_task_limit_below_consumer_timeout():
    from core.tasks.tasks_counterpart_recovery import run_counterpart_recovery_job

    hard = _hard_limit(run_counterpart_recovery_job)
    soft = _soft_limit(run_counterpart_recovery_job)
    assert hard is not None and hard < CONSUMER_TIMEOUT_SECONDS
    assert hard != 2100
    assert soft is not None and soft < hard
