"""Batch import behaviour of ``store_decisions_from_redis``.

Pins the database-performance fixes documented in
``docs/operations/database-performance-investigation.md``:

* one ``DecisionImporter.import_many`` call per chunk;
* default dispatch uses no in-task sleep;
* missing entities are fetched once per chunk, including negative results;
* per-decision coverage signals are suppressed and ``DateCoverage`` is
  recomputed once after the batch.
"""

from datetime import datetime, timezone as dt_timezone
from unittest.mock import MagicMock, patch

import pytest
from conftest import OrganizationFactory, SignerFactory, UnitFactory
from core.importers.decisions import DecisionImporter
from core.models.decisions import Decision
from core.models.import_jobs import DateCoverage, ImportJob, ImportJobStatus
from core.models.types import ActType
from core.services.date_coverage_service import (
    collect_coverage_keys_for_decisions,
    recompute_date_coverage,
)
from core.signals import suppress_coverage_signals
from core.tasks.tasks_decisions_import import store_decisions_from_redis
from core.tests.utils import create_decision_dto
from django.db import connection
from django.test.utils import CaptureQueriesContext

pytestmark = pytest.mark.django_db

ISSUE_DATE = datetime(2026, 5, 1, 10, 0, tzinfo=dt_timezone.utc)


@pytest.fixture
def batch_context():
    org = OrganizationFactory()
    signers = [SignerFactory(organization=org) for _ in range(2)]
    units = [UnitFactory(organization=org) for _ in range(2)]
    ActType.objects.get_or_create(
        uid="dtype_batch", defaults={"label": "Batch Test Type"}
    )

    def make_dto(ada, signer_ids=None, unit_ids=None):
        resolved_signers = (
            [s.uid for s in signers]
            if signer_ids is None
            else [getattr(s, "uid", s) for s in signer_ids]
        )
        resolved_units = (
            [u.uid for u in units]
            if unit_ids is None
            else [getattr(u, "uid", u) for u in unit_ids]
        )
        return create_decision_dto(
            ada=ada,
            org_id=org.uid,
            signer_ids=resolved_signers,
            unit_ids=resolved_units,
            extra_attributes={
                "issueDate": ISSUE_DATE,
                "decisionTypeId": "dtype_batch",
            },
            num_attachments=0,
            extra_fields_config=None,
        )

    return org, signers, units, make_dto


def _run_store(dtos):
    job = ImportJob.objects.create(
        start_date=ISSUE_DATE.date(),
        end_date=ISSUE_DATE.date(),
        status=ImportJobStatus.FETCHING,
    )
    chunk = {
        "decisions": [dto.model_dump(mode="json") for dto in dtos],
        "metadata": {},
    }
    cache = MagicMock()
    cache.get_chunk.return_value = chunk
    cache.get_chunk_state.return_value = None
    cache.mark_chunk_state.return_value = True
    cache.redis_client = MagicMock()

    with (
        patch(
            "core.tasks.tasks_decisions_import.RedisDecisionCache", return_value=cache
        ),
        patch(
            "core.tasks.tasks_documents.run_decision_pipeline_task.delay"
        ) as mock_delay,
    ):
        result = store_decisions_from_redis.apply(
            kwargs={"chunk_id": "chunk-1", "job_id": job.id}
        ).get()

    return result, mock_delay, job


def test_chunk_imports_all_decisions_in_one_import_many_call(batch_context):
    _, _, _, make_dto = batch_context
    dtos = [make_dto("BATCH-1"), make_dto("BATCH-2")]

    original = DecisionImporter.import_many
    calls = []

    def spy(self, dto_batch, **kwargs):
        dtos_list = list(dto_batch)
        calls.append(dtos_list)
        return original(self, dtos_list, **kwargs)

    with (
        patch.object(DecisionImporter, "import_many", spy),
        patch("core.tasks.tasks_decisions_import.time.sleep") as mock_sleep,
    ):
        result, mock_delay, _ = _run_store(dtos)

    assert result["status"] == "success"
    assert len(calls) == 1
    assert [dto.ada for dto in calls[0]] == ["BATCH-1", "BATCH-2"]
    assert Decision.objects.filter(ada__in=["BATCH-1", "BATCH-2"]).count() == 2
    assert mock_delay.call_count == 2
    mock_sleep.assert_not_called()


def test_prefetch_loads_existing_relations_once(batch_context):
    _, _, _, make_dto = batch_context
    dtos = [make_dto("PREFETCH-1"), make_dto("PREFETCH-2")]

    with patch("core.importers.decisions.DiavgeiaFetcher") as fetcher_cls:
        with suppress_coverage_signals():
            with CaptureQueriesContext(connection) as ctx:
                created = DecisionImporter().import_many(dtos)

    assert created == 2
    fetcher_cls.assert_not_called()

    sqls = [query["sql"].lower() for query in ctx.captured_queries]

    def prefetch_queries(table, through_table=None):
        return [
            sql
            for sql in sqls
            if f'from "{table}"' in sql
            and (through_table is None or through_table not in sql)
        ]

    assert len(prefetch_queries("core_organization")) == 1
    assert len(prefetch_queries("core_signer", "core_decision_signers")) == 1
    assert len(prefetch_queries("core_unit", "core_decision_units")) == 1
    assert len(prefetch_queries("core_acttype")) == 1


def test_deferred_coverage_recomputed_after_batch(batch_context):
    _, signers, _, make_dto = batch_context
    dtos = [
        make_dto("COVER-1"),
        make_dto("COVER-2", signer_ids=[signers[0]]),
    ]

    result, _, _ = _run_store(dtos)

    assert result["status"] == "success"
    org_row = DateCoverage.objects.get(
        date=ISSUE_DATE.date(), organization__uid=dtos[0].organizationId
    )
    assert org_row.decision_count == 2

    shared_signer = DateCoverage.objects.get(
        date=ISSUE_DATE.date(), signer_id=signers[0].uid
    )
    assert shared_signer.decision_count == 2

    only_one = DateCoverage.objects.get(
        date=ISSUE_DATE.date(), signer_id=signers[1].uid
    )
    assert only_one.decision_count == 1


def test_coverage_recompute_uses_bulk_counts_not_per_decision_signals(batch_context):
    _, _, _, make_dto = batch_context
    dtos = [make_dto("COUNT-1"), make_dto("COUNT-2")]

    with CaptureQueriesContext(connection) as ctx:
        result, _, _ = _run_store(dtos)

    assert result["status"] == "success"
    count_queries = [
        query["sql"]
        for query in ctx.captured_queries
        if "count(" in query["sql"].lower()
    ]
    assert len(count_queries) == 2


def test_suppress_coverage_signals_skips_date_coverage_updates(batch_context):
    _, _, _, make_dto = batch_context
    dto = make_dto("SUPPRESS-1")

    with suppress_coverage_signals():
        DecisionImporter().import_many([dto])

    assert DateCoverage.objects.count() == 0

    decisions = Decision.objects.filter(ada="SUPPRESS-1")
    recompute_date_coverage(collect_coverage_keys_for_decisions(decisions))

    assert DateCoverage.objects.filter(date=ISSUE_DATE.date()).exists()


def test_missing_signer_fetched_once_across_chunk(batch_context):
    _, _, _, make_dto = batch_context
    dtos = [
        make_dto("MISSING-1", signer_ids=["MISSING-SIGNER"]),
        make_dto("MISSING-2", signer_ids=["MISSING-SIGNER"]),
    ]

    with patch("core.importers.decisions.DiavgeiaFetcher") as mock_fetcher_cls:
        mock_fetcher = MagicMock()
        mock_fetcher_cls.return_value = mock_fetcher
        mock_fetcher.fetch_a_signer.return_value = None

        result, _, _ = _run_store(dtos)

    assert result["status"] == "success"
    assert Decision.objects.filter(ada__in=["MISSING-1", "MISSING-2"]).count() == 2
    mock_fetcher.fetch_a_signer.assert_called_once_with("MISSING-SIGNER")
