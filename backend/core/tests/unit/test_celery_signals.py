"""Celery task start/finish duration logging signals."""

from types import SimpleNamespace

from loguru import logger

import diavgeia_project.celery as celery_module
from diavgeia_project.celery import log_task_postrun, log_task_prerun


def _capture_records():
    records = []
    handler_id = logger.add(
        lambda message: records.append(message.record), level="DEBUG"
    )
    return records, handler_id


def test_celery_task_signals_log_start_and_finish(monkeypatch):
    monkeypatch.setenv("CELERY_LONG_TASK_WARNING_SECONDS", "0")
    task = SimpleNamespace(name="core.tests.sample_task")
    task_id = "signal-test-task-1"
    records, handler_id = _capture_records()
    try:
        log_task_prerun(task_id=task_id, task=task)
        log_task_postrun(task_id=task_id, task=task, state="SUCCESS")
    finally:
        logger.remove(handler_id)

    messages = [record["message"] for record in records]
    assert any("[task] core.tests.sample_task started" in m for m in messages)
    assert any(
        "[task] core.tests.sample_task finished in" in m and "status=SUCCESS" in m
        for m in messages
    )
    long_records = [
        record
        for record in records
        if "CeleryTaskLongRunning" in record["message"]
    ]
    assert long_records
    assert long_records[0]["extra"]["task_name"] == "core.tests.sample_task"
    assert long_records[0]["extra"]["duration_s"] >= 0


def test_signal_handlers_do_not_raise_on_failure_state_or_bad_input():
    records, handler_id = _capture_records()
    try:
        log_task_prerun(task_id="signal-test-task-2", task=None, sender=None)
        log_task_postrun(
            task_id="signal-test-task-2",
            task=None,
            sender=None,
            state="FAILURE",
        )
        # Unknown task_id and missing fields must not raise.
        log_task_postrun(task_id="unknown", task=None, state=None)
    finally:
        logger.remove(handler_id)

    assert any("status=FAILURE" in record["message"] for record in records)
    assert "signal-test-task-2" not in celery_module._task_start_times
