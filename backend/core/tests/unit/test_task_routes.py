"""Queue routing invariants for the three-worker control/import/heavy topology."""

from diavgeia_project.celery import app

EXPECTED_ROUTES = {
    "core.tasks.tasks_decisions_import.store_decisions_from_redis": "import_chunks",
    "core.tasks.tasks_decisions_import.fetch_daily_decisions_to_redis": "import_chunks",
    "core.tasks.tasks_decisions_import.fetch_hourly_decisions_to_redis": "import_chunks",
    "core.tasks.tasks_decisions_import.fetch_daily_decisions_distributed": "import_chunks",
    "core.tasks.tasks_post_import.*": "import_chunks",
    "core.tasks.tasks_post_import.reap_stale_document_extractions": "celery",
    "core.tasks.tasks_post_import.invalidate_browse_cache": "celery",
    "core.tasks.tasks_documents.*": "pipeline",
    "core.tasks.tasks_decision_ai.*": "pipeline",
    "core.tasks.tasks_opensearch.*": "pipeline",
    "core.tasks.tasks_counterpart_recovery.*": "counterpart_recovery",
}


def _resolve_queue(task_name):
    route = app.amqp.router.route({}, task_name)
    queue = route.get("queue")
    return getattr(queue, "name", queue) or app.conf.task_default_queue


def test_task_routes_map_queue_groups():
    routes = app.conf.task_routes
    for task_name, queue in EXPECTED_ROUTES.items():
        assert routes[task_name]["queue"] == queue, task_name


def test_routed_tasks_are_registered():
    for task_name in EXPECTED_ROUTES:
        if task_name.endswith(".*"):
            prefix = task_name[:-1]
            assert any(name.startswith(prefix) for name in app.tasks)
        else:
            assert task_name in app.tasks, task_name


def test_router_resolution_keeps_control_tasks_available():
    assert _resolve_queue("core.tasks.tasks_post_import.recover_self_counterparts") == "import_chunks"
    assert _resolve_queue("core.tasks.tasks_post_import.reap_stale_document_extractions") == "celery"
    assert _resolve_queue("core.tasks.tasks_documents.run_decision_pipeline_task") == "pipeline"
    assert _resolve_queue("core.tasks.tasks_decision_ai.process_decision_ai") == "pipeline"
    assert _resolve_queue("core.tasks.tasks_opensearch.bulk_reindex_missing_documents") == "pipeline"
    assert _resolve_queue("core.tasks.tasks_counterpart_recovery.run_counterpart_recovery_job") == "counterpart_recovery"
    assert _resolve_queue("core.tasks.tasks_auto_import.recover_stalled_import_jobs_task") == "celery"
    assert (
        _resolve_queue("notifications.tasks.notification_tasks.send_notification_digests")
        == "celery"
    )
