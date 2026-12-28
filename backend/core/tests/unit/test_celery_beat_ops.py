"""Beat entry for the OPS_STATUS snapshot task."""

from celery.schedules import crontab
from diavgeia_project.celery import app

OPS_TASK = "core.tasks.tasks_ops_status.ops_status_snapshot_task"


def test_ops_status_snapshot_beat_entry_and_registration():
    entry = app.conf.beat_schedule["ops-status-snapshot"]
    assert entry["task"] == OPS_TASK
    assert isinstance(entry["schedule"], crontab)
    assert OPS_TASK in app.tasks
