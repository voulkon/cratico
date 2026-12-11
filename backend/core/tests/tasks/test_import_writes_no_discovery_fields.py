"""The import path must not write the retired discovery columns (Task 15).

Steps 1–3 removed the post-insert tagging and the readers; step 4 removed the
columns themselves. This test guards against reintroducing either the columns
or the writer.
"""

import importlib.util
import re

import pytest
from conftest import OrganizationFactory, SignerFactory, UnitFactory
from core.importers.decisions import DecisionImporter
from core.models.decisions import Decision
from core.tests.utils import create_decision_dto
from django.db import connection
from django.test.utils import CaptureQueriesContext

pytestmark = pytest.mark.django_db

WRITES_DISCOVERY_FIELDS = re.compile(
    r"(update\s+\"?core_decision\"?|set\s+\"?)(.*)(discovery_sources|first_discovery_source)",
    re.IGNORECASE,
)


@pytest.fixture
def import_dto():
    org = OrganizationFactory()
    signers = [SignerFactory(organization=org)]
    units = [UnitFactory(organization=org)]
    return create_decision_dto(
        ada="NO-DISCOVERY-1",
        org_id=org.uid,
        signer_ids=[s.uid for s in signers],
        unit_ids=[u.uid for u in units],
        extra_fields_config={"has_amount": True, "num_kae": 1},
    )


def test_import_does_not_write_discovery_fields(import_dto):
    with CaptureQueriesContext(connection) as ctx:
        assert DecisionImporter().import_many([import_dto]) == 1

    assert Decision.objects.filter(ada=import_dto.ada).exists()

    decision_inserts = [
        query["sql"]
        for query in ctx.captured_queries
        if query["sql"].lstrip().lower().startswith('insert into "core_decision"')
    ]
    decision_updates = [
        query["sql"]
        for query in ctx.captured_queries
        if query["sql"].lstrip().lower().startswith('update "core_decision"')
    ]
    assert len(decision_inserts) == 1
    assert decision_updates == []

    for query in ctx.captured_queries:
        assert not WRITES_DISCOVERY_FIELDS.search(query["sql"])


def test_discovery_helpers_are_removed():
    assert importlib.util.find_spec("core.utils.discovery_tracking") is None


def test_discovery_columns_are_gone():
    field_names = {field.name for field in Decision._meta.get_fields()}
    assert "discovery_sources" not in field_names
    assert "first_discovery_source" not in field_names
