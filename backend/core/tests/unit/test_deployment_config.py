"""Deployment config regression tests (RabbitMQ node name and split workers).

The repo-root compose files are not mounted inside the backend test container,
so file-based assertions skip there.  Run on a full checkout to verify.
"""

import re
from pathlib import Path

import pytest
import yaml
from diavgeia_project.settings import CONSUMER_TIMEOUT_SECONDS

REPO_ROOT = Path(__file__).resolve().parents[4]
COMPOSE_FILES = [
    "docker-compose.prod.yml",
    "docker-compose.prod-no-db.yml",
    "docker/docker-compose.yml",
    "docker/docker-compose-no-db.yml",
]
PROD_COMPOSE_FILES = [
    "docker-compose.prod.yml",
    "docker-compose.prod-no-db.yml",
]
RABBITMQ_CONF = REPO_ROOT / "docker/rabbitmq-config/rabbitmq.conf"

requires_repo = pytest.mark.skipif(
    not (REPO_ROOT / "docker-compose.prod.yml").exists(),
    reason="repo root config not mounted in test container",
)


def _env_value(environment, key):
    if isinstance(environment, dict):
        return environment.get(key)
    for entry in environment or []:
        if isinstance(entry, str) and entry.startswith(f"{key}="):
            return entry.split("=", 1)[1]
    return None


@requires_repo
@pytest.mark.parametrize("compose_name", COMPOSE_FILES)
def test_rabbitmq_pins_hostname_and_nodename(compose_name):
    data = yaml.safe_load((REPO_ROOT / compose_name).read_text(encoding="utf-8"))
    rabbit = data["services"]["rabbitmq"]
    assert rabbit["hostname"] == "rabbitmq"
    assert _env_value(rabbit["environment"], "RABBITMQ_NODENAME") == "rabbit@rabbitmq"


@requires_repo
def test_rabbitmq_conf_consumer_timeout_matches_documented_value():
    text = RABBITMQ_CONF.read_text(encoding="utf-8")
    match = re.search(r"^\s*consumer_timeout\s*=\s*(\d+)", text, re.MULTILINE)
    assert match
    assert int(match.group(1)) == CONSUMER_TIMEOUT_SECONDS * 1000


@requires_repo
@pytest.mark.parametrize("compose_name", PROD_COMPOSE_FILES)
def test_split_workers_define_queues_limits_and_concurrency(compose_name):
    data = yaml.safe_load((REPO_ROOT / compose_name).read_text(encoding="utf-8"))
    services = data["services"]
    expected = {
        "worker-control": ("celery",),
        "worker-import": ("import_chunks",),
        "worker-heavy": ("pipeline",),
        "worker-recovery": ("counterpart_recovery",),
    }
    all_queues = set()
    for service_name, required_queues in expected.items():
        service = services[service_name]
        queues = _env_value(service["environment"], "CELERY_QUEUES")
        assert queues, service_name
        queue_set = {part.strip() for part in queues.split(",")}
        all_queues.update(queue_set)
        assert set(required_queues) <= queue_set, service_name
        assert not {"pipeline", "counterpart_recovery"} <= queue_set, (
            f"{service_name} shares the flood-prone pipeline queue with "
            "counterpart_recovery"
        )
        assert service.get("mem_limit"), service_name
        assert service.get("cpus"), service_name
        assert _env_value(service["environment"], "CELERY_CONCURRENCY"), service_name
        assert _env_value(
            service["environment"], "CELERY_WORKER_MAX_MEMORY_PER_CHILD"
        ), service_name
        healthcheck_test = " ".join(service["healthcheck"]["test"])
        assert "pgrep" in healthcheck_test, service_name
        assert "inspect ping" not in healthcheck_test, service_name

    assert {"celery", "import_chunks", "pipeline", "counterpart_recovery"} <= all_queues


@requires_repo
@pytest.mark.parametrize("compose_name", PROD_COMPOSE_FILES)
def test_counterpart_recovery_env_reaches_workers_and_backend(compose_name):
    data = yaml.safe_load((REPO_ROOT / compose_name).read_text(encoding="utf-8"))
    services = data["services"]
    for service_name in ("backend", "worker-heavy", "worker-recovery"):
        environment = services[service_name]["environment"]
        for key in (
            "COUNTERPART_RECOVERY_MIN_AMOUNT",
            "COUNTERPART_RECOVERY_TASK_RATE_LIMIT",
            "COUNTERPART_RECOVERY_OCR_CONCURRENCY",
            "COUNTERPART_RECOVERY_OCR_COOLDOWN_SECONDS",
        ):
            assert _env_value(environment, key), (service_name, key)


@requires_repo
def test_cadvisor_is_tuned_for_shared_host():
    data = yaml.safe_load(
        (REPO_ROOT / "docker-compose.prod-no-db.yml").read_text(encoding="utf-8")
    )
    cadvisor = data["services"]["cadvisor"]
    command = set(cadvisor.get("command", []))
    assert "--docker_only=true" in command
    assert "--store_container_labels=false" in command
    assert "--enable_metrics=cpu,cpuLoad,memory,oom_event" in command
    assert "--housekeeping_interval=30s" in command
    assert "--max_procs=1" in command
    assert cadvisor.get("cpus")
    assert cadvisor.get("mem_limit")


@requires_repo
def test_prometheus_cadvisor_job_is_tuned_and_aliases_container_name():
    data = yaml.safe_load(
        (REPO_ROOT / "docker/prometheus-config/prometheus.yml").read_text(
            encoding="utf-8"
        )
    )
    cadvisor_job = next(
        job for job in data["scrape_configs"] if job["job_name"] == "cadvisor"
    )
    assert cadvisor_job["scrape_interval"] == "30s"
    assert cadvisor_job["scrape_timeout"] == "20s"
    relabel = cadvisor_job["metric_relabel_configs"]
    assert any(
        item.get("source_labels") == ["name"]
        and item.get("target_label") == "container_name"
        for item in relabel
    )
    environment_labels = {
        item.get("replacement")
        for item in relabel
        if item.get("target_label") == "environment"
    }
    assert {"production", "development"} <= environment_labels
