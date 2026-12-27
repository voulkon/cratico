"""Grafana alerting and dashboard provisioning contracts."""

import json
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
GRAFANA_DIR = REPO_ROOT / "docker/grafana-provisioning"
ALERT_FILE = GRAFANA_DIR / "alerting/celery-health.yaml"
DASHBOARD_DIR = GRAFANA_DIR / "dashboards"
DATASOURCE_DIR = GRAFANA_DIR / "datasources"

pytestmark = pytest.mark.skipif(
    not ALERT_FILE.exists(),
    reason="repo root grafana provisioning not mounted in test container",
)

REQUIRED_QUEUES = ("celery", "counterpart_recovery", "import_chunks", "pipeline")
REQUIRED_PROMQL_METRICS = (
    "rabbitmq_queue_messages_ready",
    "rabbitmq_queue_messages_unacked",
    "rabbitmq_queue_consumers",
    "container_cpu_usage_seconds_total",
    "container_memory_working_set_bytes",
)


def _rules():
    data = yaml.safe_load(ALERT_FILE.read_text(encoding="utf-8"))
    return data["groups"][0]["rules"]


def _iter_exprs(rule):
    for item in rule.get("data", []):
        model = item.get("model", {})
        expr = model.get("expr")
        if expr:
            yield expr


def test_unacked_alert_is_not_max_over_time_count():
    rules = {rule["title"]: rule for rule in _rules()}
    exprs = " ".join(_iter_exprs(rules["CeleryUnackedNearConsumerTimeout"]))
    assert "max_over_time" not in exprs
    assert "min_over_time" in exprs


def test_alerts_reference_all_split_queues():
    rules = _rules()
    consumer_expr = " ".join(
        _iter_exprs(
            next(r for r in rules if r["title"] == "CeleryQueueNoConsumers")
        )
    )
    for queue in REQUIRED_QUEUES:
        assert queue in consumer_expr


def test_every_alert_has_annotations_and_severity():
    for rule in _rules():
        assert rule.get("annotations", {}).get("summary")
        assert rule.get("annotations", {}).get("description")
        assert rule.get("labels", {}).get("severity")


def test_task_duration_and_recovery_alerts_present():
    titles = {rule["title"] for rule in _rules()}
    assert "CeleryTaskLongRunning" in titles
    assert "ImportChunkRecoveryRedispatched" in titles
    assert "WorkerMemoryHigh" in titles


def _datasource_uids():
    uids = set()
    for pattern in ("*.yaml", "*.yml"):
        for path in DATASOURCE_DIR.glob(pattern):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for source in data.get("datasources", []) or []:
                if source.get("uid"):
                    uids.add(source["uid"])
    return uids


def _panel_datasource_uid(panel):
    datasource = panel.get("datasource")
    if isinstance(datasource, dict):
        return datasource.get("uid")
    return datasource


def test_ops_control_tower_dashboard_contract():
    dashboard = json.loads(
        (DASHBOARD_DIR / "cratico-ops-control-tower.json").read_text(encoding="utf-8")
    )
    assert dashboard["uid"] == "cratico-ops-control-tower"
    assert dashboard["title"] == "Cratico Ops Control Tower"

    variable_names = {var["name"] for var in dashboard["templating"]["list"]}
    assert {"environment", "worker_name"} <= variable_names

    datasource_uids = _datasource_uids()
    collected_exprs = []
    for panel in dashboard["panels"]:
        assert _panel_datasource_uid(panel) in datasource_uids, panel.get("title")
        for target in panel.get("targets", []):
            expr = target.get("expr", "")
            if expr:
                collected_exprs.append(expr)
    combined = "\n".join(collected_exprs)
    for metric in REQUIRED_PROMQL_METRICS:
        assert metric in combined, metric
    assert '|= "OPS_STATUS"' in combined
    assert 'environment=~"$environment"' in combined
    assert 'environment=~"$environment"}[5m])' in combined
    assert 'container_memory_working_set_bytes{name=~"$worker_name", environment=~"$environment"}' in combined
    assert 'store_decisions_from_redis finished in' in combined
    assert 'run_decision_pipeline_task finished in' in combined
    for panel in dashboard["panels"]:
        for target in panel.get("targets", []):
            expr = target.get("expr", "")
            if expr.startswith("{"):
                # Loki rejects a selector whose only matcher can match empty.
                assert "service=" in expr, panel.get("title")


def test_all_dashboards_parse():
    for path in DASHBOARD_DIR.glob("*.json"):
        dashboard = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(dashboard, dict), path.name
