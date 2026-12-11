import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from core.models.request_profile_run import RequestProfileRun
from core.services.request_profiler import (
    default_host,
    expand_profile_targets,
    normalize_sql,
    parse_header,
    parse_profile_input,
    shorten,
)

pytestmark = pytest.mark.fast


def test_normalize_sql_replaces_literals_numbers_and_in_lists():
    sql = (
        "SELECT * FROM core_decision "
        "WHERE organization_id = 100054489 "
        "AND ada = 'ABC' AND id IN (1, 2, 3) LIMIT 20"
    )

    assert normalize_sql(sql) == (
        "SELECT * FROM core_decision "
        "WHERE organization_id = ? "
        "AND ada = ? AND id IN (?) LIMIT ?"
    )


def test_normalize_sql_handles_placeholders_and_whitespace():
    sql = "SELECT  *\n  FROM core_decision\n WHERE id = %s\n"

    assert normalize_sql(sql) == "SELECT * FROM core_decision WHERE id = ?"


def test_parse_header_converts_dashes_to_wsgi_keys():
    assert parse_header("X-Trace-Id: abc") == ("HTTP_X_TRACE_ID", "abc")
    assert parse_header("Content-Type: application/json") == (
        "CONTENT_TYPE",
        "application/json",
    )


def test_parse_header_rejects_missing_separator():
    with pytest.raises(ValueError):
        parse_header("X-Trace-Id")


def test_default_host_skips_wildcards_and_leading_dots(settings):
    settings.ALLOWED_HOSTS = ["*", ".crati.co", "crati.co"]

    assert default_host() == "crati.co"


def test_shorten_collapses_whitespace_and_truncates():
    assert shorten("SELECT  *\nFROM t") == "SELECT * FROM t"
    assert shorten("x" * 10, limit=5) == "xxxx…"


def test_expand_api_path_is_preserved():
    path = "/api/decisions/unified/?source=entity&view=date_range"

    assert expand_profile_targets(path) == [path]


def test_expand_org_page_into_frontend_requests():
    targets = expand_profile_targets(
        "/entity/organization/100054489"
        "?start_date=2025-11-01&end_date=2026-10-31"
        "&sort=recent&direct_assignments_only=true&search=foo&types=1,2"
    )

    assert len(targets) == 4
    assert all(target.startswith("/api/") for target in targets)

    date_range = parse_qs(urlparse(targets[0]).query)
    assert date_range["view"] == ["date_range"]
    assert date_range["entity_id"] == ["100054489"]

    decision_types = parse_qs(urlparse(targets[1]).query)
    assert decision_types["view"] == ["decision_types"]
    assert decision_types["start_date"] == ["2025-11-01"]
    assert decision_types["end_date"] == ["2026-10-31"]

    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["view"] == ["decisions"]
    assert decisions["sort_by"] == ["recent"]
    assert decisions["direct_assignments_only"] == ["true"]
    assert decisions["q"] == ["foo"]
    assert decisions["decision_types"] == ["1,2"]

    assert targets[3].startswith("/api/organizations/100054489/top-counterparts/?")
    counterparts = parse_qs(urlparse(targets[3]).query)
    assert counterparts["limit"] == ["5"]
    assert counterparts["offset"] == ["0"]


def test_expand_full_url_uses_path_and_query():
    targets = expand_profile_targets(
        "https://crati.co/entity/organization/123"
        "?start_date=2025-01-01&end_date=2025-12-31"
    )

    assert len(targets) == 4
    assert all(target.startswith("/api/") for target in targets)
    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["entity_id"] == ["123"]
    assert decisions["start_date"] == ["2025-01-01"]
    assert decisions["end_date"] == ["2025-12-31"]


def test_expand_org_page_without_dates_uses_a_default_window():
    targets = expand_profile_targets("/entity/organization/123")

    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["start_date"]
    assert decisions["end_date"]
    assert decisions["start_date"] < decisions["end_date"]


def test_expand_unit_page_into_frontend_requests_without_counterparts():
    targets = expand_profile_targets(
        "/entity/unit/555?start_date=2025-01-01&end_date=2025-12-31&sort=recent"
    )

    assert len(targets) == 3
    assert all(target.startswith("/api/") for target in targets)

    date_range = parse_qs(urlparse(targets[0]).query)
    assert date_range["source"] == ["entity"]
    assert date_range["entity_type"] == ["unit"]
    assert date_range["entity_id"] == ["555"]
    assert date_range["view"] == ["date_range"]

    decision_types = parse_qs(urlparse(targets[1]).query)
    assert decision_types["entity_type"] == ["unit"]
    assert decision_types["view"] == ["decision_types"]
    assert decision_types["start_date"] == ["2025-01-01"]

    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["entity_type"] == ["unit"]
    assert decisions["view"] == ["decisions"]
    assert decisions["sort_by"] == ["recent"]

    assert not any("/top-counterparts/" in target for target in targets)


def test_expand_signer_page_into_frontend_requests_without_counterparts():
    targets = expand_profile_targets(
        "/entity/signer/777?start_date=2025-02-01&end_date=2025-02-28"
    )

    assert len(targets) == 3
    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["source"] == ["entity"]
    assert decisions["entity_type"] == ["signer"]
    assert decisions["entity_id"] == ["777"]
    assert decisions["start_date"] == ["2025-02-01"]
    assert decisions["end_date"] == ["2025-02-28"]


def test_expand_afm_page_into_frontend_requests():
    targets = expand_profile_targets(
        "/entity/afm/090009802?start_date=2025-01-01&end_date=2025-12-31"
    )

    assert len(targets) == 5
    assert targets[0] == "/api/entity/afm/090009802/"
    assert targets[4] == "/api/companies/afm/090009802/"

    date_range = parse_qs(urlparse(targets[1]).query)
    assert date_range["source"] == ["afm"]
    assert date_range["afm"] == ["090009802"]
    assert date_range["view"] == ["date_range"]

    decision_types = parse_qs(urlparse(targets[2]).query)
    assert decision_types["view"] == ["decision_types"]
    assert decision_types["start_date"] == ["2025-01-01"]

    decisions = parse_qs(urlparse(targets[3]).query)
    assert decisions["source"] == ["afm"]
    assert decisions["afm"] == ["090009802"]
    assert decisions["view"] == ["decisions"]


def test_expand_relationship_page_into_frontend_requests():
    targets = expand_profile_targets(
        "/relationship/entity/090009802/org/99222005"
        "?start_date=2025-12-10&end_date=2026-12-10&sort=entity_amount_desc"
    )

    assert len(targets) == 3
    assert targets[0] == (
        "/api/relationship/entity/090009802/org/99222005/date-range/"
    )
    assert targets[1].startswith(
        "/api/relationship/entity/090009802/org/99222005/decision-types/?"
    )

    decision_types = parse_qs(urlparse(targets[1]).query)
    assert decision_types["start_date"] == ["2025-12-10"]
    assert decision_types["end_date"] == ["2026-12-10"]

    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["source"] == ["relationship"]
    assert decisions["afm"] == ["090009802"]
    assert decisions["org_uid"] == ["99222005"]
    assert decisions["view"] == ["decisions"]
    assert decisions["sort_by"] == ["entity_amount_desc"]


def test_expand_relationship_page_defaults_to_entity_amount_sort():
    targets = expand_profile_targets(
        "/relationship/entity/090009802/org/99222005"
    )

    decisions = parse_qs(urlparse(targets[2]).query)
    assert decisions["sort_by"] == ["entity_amount_desc"]
    assert decisions["start_date"]
    assert decisions["end_date"]


def test_expand_temporal_range_page():
    targets = expand_profile_targets(
        "/explore/temporal/2026-10-24/2026-11-24?sort=amount_desc"
    )

    assert len(targets) == 3
    decision_types = parse_qs(urlparse(targets[0]).query)
    assert decision_types["source"] == ["temporal"]
    assert decision_types["view"] == ["decision_types"]
    assert decision_types["start_date"] == ["2026-10-24"]
    assert decision_types["end_date"] == ["2026-11-24"]

    decisions = parse_qs(urlparse(targets[1]).query)
    assert decisions["source"] == ["temporal"]
    assert decisions["view"] == ["decisions"]
    assert decisions["sort_by"] == ["amount_desc"]

    assert targets[2].startswith("/api/direct-assignments/top-pairs/?")
    pairs = parse_qs(urlparse(targets[2]).query)
    assert pairs["start_date"] == ["2026-10-24"]
    assert pairs["limit"] == ["10"]


def test_expand_temporal_single_day_page():
    targets = expand_profile_targets("/explore/temporal/2026-11-24")

    decisions = parse_qs(urlparse(targets[1]).query)
    assert decisions["start_date"] == ["2026-11-24"]
    assert decisions["end_date"] == ["2026-11-24"]


def test_expand_month_page():
    targets = expand_profile_targets("/explore/month/2026/2")

    decisions = parse_qs(urlparse(targets[1]).query)
    assert decisions["start_date"] == ["2026-02-01"]
    assert decisions["end_date"] == ["2026-02-28"]


def test_expand_week_page_matches_frontend_js_sunday_start():
    targets = expand_profile_targets("/explore/week/2026/1")

    decisions = parse_qs(urlparse(targets[1]).query)
    assert decisions["start_date"] == ["2025-12-28"]
    assert decisions["end_date"] == ["2026-01-03"]


def test_expand_rejects_unsupported_page_routes():
    with pytest.raises(ValueError):
        expand_profile_targets("/explore/unknown/2025-01-01")


def test_parse_har_keeps_get_api_requests_and_drops_assets_and_posts():
    har = json.dumps(
        {
            "log": {
                "entries": [
                    {
                        "request": {
                            "method": "GET",
                            "url": "https://crati.co/api/decisions/unified/"
                            "?source=entity&view=date_range",
                        }
                    },
                    {
                        "request": {
                            "method": "GET",
                            "url": "https://crati.co/api/organizations/1/"
                            "top-counterparts/?start_date=2025-01-01"
                            "&end_date=2025-12-31",
                        }
                    },
                    {
                        "request": {
                            "method": "POST",
                            "url": "https://crati.co/api/foo/",
                        }
                    },
                    {
                        "request": {
                            "method": "GET",
                            "url": "https://crati.co/static/app.js",
                        }
                    },
                ]
            }
        }
    )

    paths = parse_profile_input(har)

    assert len(paths) == 2
    assert paths[0].startswith("/api/decisions/unified/?")
    assert paths[1].startswith("/api/organizations/1/top-counterparts/?")


def test_parse_curl_keeps_get_api_requests():
    raw = (
        "curl 'https://crati.co/api/decisions/unified/"
        "?source=entity&view=date_range' \\\n"
        "  -H 'accept: application/json' \\\n"
        "  --compressed\n"
        "curl 'https://crati.co/api/organizations/1/top-counterparts/"
        "?start_date=2025-01-01&end_date=2025-12-31' \\\n"
        "  -H 'accept: application/json'"
    )

    paths = parse_profile_input(raw)

    assert len(paths) == 2
    assert paths[0].startswith("/api/decisions/unified/?")
    assert paths[1].startswith("/api/organizations/1/top-counterparts/?")


def test_parse_curl_skips_non_get_requests():
    raw = "curl -X POST 'https://crati.co/api/foo/' -H 'content-type: application/json'"

    assert parse_profile_input(raw) == []


def test_parse_curl_mixed_methods_keeps_only_gets():
    raw = (
        "curl 'https://crati.co/api/one/?x=1'\n"
        "curl -X POST 'https://crati.co/api/two/'\n"
        "curl 'https://crati.co/api/three/?y=2'"
    )

    paths = parse_profile_input(raw)

    assert paths == ["/api/one/?x=1", "/api/three/?y=2"]


def test_parse_profile_input_dedupes_and_expands_page_urls():
    raw = (
        "/explore/temporal/2026-10-24/2026-11-24?sort=amount_desc\n"
        "/explore/temporal/2026-10-24/2026-11-24?sort=amount_desc"
    )

    assert len(parse_profile_input(raw)) == 3


def test_parse_invalid_har_raises():
    with pytest.raises(ValueError):
        parse_profile_input('{"not": "a har"}')


def test_parse_sql_log_line_explains_it_is_not_a_har():
    line = (
        '{"message": "(0.002) SELECT 1", "sql": "SELECT 1", '
        '"logger": "django.db.backends"}'
    )

    with pytest.raises(ValueError, match="SQL log"):
        parse_profile_input(line)


@pytest.mark.django_db
def test_admin_profiler_queues_task_and_redirects(client, django_user_model, settings):
    settings.ALLOWED_HOSTS = ["localhost", "testserver"]
    user = django_user_model.objects.create_superuser(
        username="profiler-admin", email="profiler@example.com", password="x"
    )
    client.force_login(user)

    with patch("admin_custom.views.profiler.celery_app.send_task") as send_task:
        send_task.return_value = SimpleNamespace(id="job-123")
        response = client.post(
            "/api/admin/profiler/",
            {"urls": "/api/version/", "repeat": "1", "authenticated": "on"},
            HTTP_HOST="localhost",
        )

    assert response.status_code == 302
    run_id = response["Location"].split("job=", 1)[1]
    run = RequestProfileRun.objects.get(pk=run_id)
    assert run.status == RequestProfileRun.Status.PENDING
    assert run.targets == ["/api/version/"]
    profiler_calls = [
        call
        for call in send_task.call_args_list
        if call.args and call.args[0] == "admin.profile_request"
    ]
    assert len(profiler_calls) == 1
    assert profiler_calls[0].kwargs["args"][0] == run_id
    assert profiler_calls[0].kwargs["args"][1] == ["/api/version/"]


@pytest.mark.django_db
def test_admin_profiler_status_requires_superuser(client, django_user_model, settings):
    settings.ALLOWED_HOSTS = ["localhost", "testserver"]
    user = django_user_model.objects.create_user(
        username="profiler-staff", password="x", is_staff=True
    )
    client.force_login(user)

    response = client.get(
        "/api/admin/profiler/status/not-a-job/", HTTP_HOST="localhost"
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_profiler_task_persists_success(monkeypatch):
    from core.tasks import tasks_request_profiler

    run = RequestProfileRun.objects.create(
        id=uuid.uuid4(),
        task_id=str(uuid.uuid4()),
        targets=["/api/version/"],
        options={"repeat": 1},
    )
    result = {"requests": [{"path": "/api/version/", "wall_ms": 1.0}]}
    monkeypatch.setattr(
        tasks_request_profiler,
        "profile_requests",
        lambda paths, progress=None, **options: result,
    )

    tasks_request_profiler.profile_request_task(
        str(run.id), ["/api/version/"], {"repeat": 1}
    )

    run.refresh_from_db()
    assert run.status == RequestProfileRun.Status.SUCCESS
    assert run.result == result
    assert run.started_at
    assert run.finished_at


@pytest.mark.django_db
def test_profiler_task_persists_failure(monkeypatch):
    from core.tasks import tasks_request_profiler

    run = RequestProfileRun.objects.create(
        id=uuid.uuid4(),
        task_id=str(uuid.uuid4()),
        targets=["/api/version/"],
        options={"repeat": 1},
    )

    def explode(paths, progress=None, **options):
        raise RuntimeError("boom")

    monkeypatch.setattr(tasks_request_profiler, "profile_requests", explode)

    with pytest.raises(RuntimeError):
        tasks_request_profiler.profile_request_task(
            str(run.id), ["/api/version/"], {"repeat": 1}
        )

    run.refresh_from_db()
    assert run.status == RequestProfileRun.Status.FAILURE
    assert "boom" in run.error
    assert run.finished_at


@pytest.mark.django_db
def test_admin_profiler_revoke_marks_run_revoked(client, django_user_model, settings):
    settings.ALLOWED_HOSTS = ["localhost", "testserver"]
    user = django_user_model.objects.create_superuser(
        username="profiler-revoker", email="revoker@example.com", password="x"
    )
    client.force_login(user)
    run = RequestProfileRun.objects.create(
        id=uuid.uuid4(),
        task_id=str(uuid.uuid4()),
        targets=["/api/version/"],
        options={},
    )

    with patch("admin_custom.views.profiler.celery_app.control.revoke") as revoke:
        response = client.post(
            "/api/admin/profiler/",
            {"action": "revoke", "run_id": str(run.id)},
            HTTP_HOST="localhost",
        )

    assert response.status_code == 302
    revoke.assert_called_once()
    run.refresh_from_db()
    assert run.status == RequestProfileRun.Status.REVOKED
    assert run.finished_at


def test_compare_rows_reports_negative_delta_as_improvement():
    from admin_custom.views.profiler import _compare_rows

    baseline = RequestProfileRun(
        result={
            "requests": [
                {
                    "path": "/api/version/",
                    "iteration": 1,
                    "wall_ms": 100.0,
                    "db_ms": 50.0,
                    "query_count": 5,
                    "status": 200,
                }
            ]
        }
    )
    current = RequestProfileRun(
        result={
            "requests": [
                {
                    "path": "/api/version/",
                    "iteration": 1,
                    "wall_ms": 60.0,
                    "db_ms": 20.0,
                    "query_count": 3,
                    "status": 200,
                }
            ]
        }
    )

    rows, totals = _compare_rows(current, baseline)

    assert rows[0]["wall_delta_display"] == "-40.0"
    assert rows[0]["wall_class"] == "better"
    assert rows[0]["query_delta_display"] == "-2"
    assert totals["wall_delta_display"] == "-40.0"
    assert totals["db_delta_display"] == "-30.0"


def test_describe_targets_labels_each_page():
    from admin_custom.views.profiler import _describe_targets

    assert _describe_targets(expand_profile_targets("/entity/organization/42")) == (
        "Organization 42"
    )
    assert _describe_targets(expand_profile_targets("/entity/unit/55")) == "Unit 55"
    assert _describe_targets(expand_profile_targets("/entity/signer/77")) == "Signer 77"
    assert _describe_targets(expand_profile_targets("/entity/afm/090009802")) == (
        "AFM 090009802"
    )
    assert _describe_targets(
        expand_profile_targets("/relationship/entity/090009802/org/99222005")
    ) == "Relationship 090009802 ↔ 99222005"
    assert _describe_targets(
        expand_profile_targets("/explore/temporal/2026-01-01/2026-01-31")
    ) == "Temporal 2026-01-01 → 2026-01-31"
    assert _describe_targets(["/api/version/"]) == "/api/version/"
    assert _describe_targets(
        ["/api/organizations/42/top-counterparts/?start_date=2026-01-01"]
    ) == "Top counterparts 42"
    assert _describe_targets(
        ["/api/direct-assignments/top-pairs/?start_date=2026-01-01&end_date=2026-01-31"]
    ) == "Top pairs 2026-01-01 → 2026-01-31"
    assert _describe_targets([]) == "—"


@pytest.mark.django_db
def test_history_paginates_runs():
    from admin_custom.views.profiler import _history

    for _ in range(25):
        RequestProfileRun.objects.create(
            id=uuid.uuid4(),
            task_id=str(uuid.uuid4()),
            targets=["/api/version/"],
            options={},
        )

    page_one, runs_one = _history(page=1, per_page=20)
    page_two, runs_two = _history(page=2, per_page=20)
    fallback, _runs = _history(page="not-a-page", per_page=20)

    assert page_one.paginator.count == 25
    assert len(runs_one) == 20
    assert page_two.number == 2
    assert len(runs_two) == 5
    assert fallback.number == 1


@pytest.mark.django_db
def test_admin_profiler_repeat_clones_run_and_queues(
    client, django_user_model, settings
):
    settings.ALLOWED_HOSTS = ["localhost", "testserver"]
    user = django_user_model.objects.create_superuser(
        username="profiler-repeat", email="repeat@example.com", password="x"
    )
    client.force_login(user)
    source = RequestProfileRun.objects.create(
        id=uuid.uuid4(),
        task_id=str(uuid.uuid4()),
        user=user,
        label="org baseline",
        targets=[
            "/api/decisions/unified/?source=entity&entity_type=organization"
            "&entity_id=42&view=date_range"
        ],
        options={"repeat": 2, "user": None},
        status=RequestProfileRun.Status.SUCCESS,
    )

    with patch("admin_custom.views.profiler.celery_app.send_task") as send_task:
        response = client.post(
            "/api/admin/profiler/",
            {"action": "repeat", "run_id": str(source.id)},
            HTTP_HOST="localhost",
        )

    assert response.status_code == 302
    new_id = response["Location"].split("job=", 1)[1]
    new_run = RequestProfileRun.objects.get(pk=new_id)
    assert new_run.id != source.id
    assert new_run.targets == source.targets
    assert new_run.options == source.options
    assert new_run.label == "org baseline (repeat)"
    assert new_run.status == RequestProfileRun.Status.PENDING
    profiler_calls = [
        call
        for call in send_task.call_args_list
        if call.args and call.args[0] == "admin.profile_request"
    ]
    assert len(profiler_calls) == 1
    assert profiler_calls[0].kwargs["args"][1] == source.targets


@pytest.mark.django_db
def test_admin_profiler_history_shows_target_and_repeat(
    client, django_user_model, settings
):
    settings.ALLOWED_HOSTS = ["localhost", "testserver"]
    user = django_user_model.objects.create_superuser(
        username="profiler-history", email="history@example.com", password="x"
    )
    client.force_login(user)
    RequestProfileRun.objects.create(
        id=uuid.uuid4(),
        task_id=str(uuid.uuid4()),
        user=user,
        targets=expand_profile_targets(
            "/relationship/entity/090009802/org/99222005"
        ),
        options={"repeat": 1},
        status=RequestProfileRun.Status.SUCCESS,
    )

    response = client.get("/api/admin/profiler/", HTTP_HOST="localhost")

    assert response.status_code == 200
    content = response.content.decode()
    assert "Relationship 090009802 ↔ 99222005" in content
    assert 'name="action" value="repeat"' in content
