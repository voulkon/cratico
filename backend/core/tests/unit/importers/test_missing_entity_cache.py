"""Persistent negative cache for missing Diavgeia entities."""

from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import MagicMock, patch

import pytest
from conftest import OrganizationFactory, SignerFactory, UnitFactory
from core.importers.decisions import DecisionImporter
from core.models.decisions import Decision
from core.models.missing_entities import MissingEntity
from core.models.organizations import Signer
from core.models.types import ActType
from core.tests.utils import create_decision_dto
from diavgeia_api.exceptions import DiavgeiaAPIError
from diavgeia_api.models.organizations import (
    Signer as SignerDTO,
)
from django.utils import timezone

pytestmark = pytest.mark.django_db

ISSUE_DATE = datetime(2026, 5, 1, 10, 0, tzinfo=dt_timezone.utc)


@pytest.fixture
def import_context():
    org = OrganizationFactory()
    signers = [SignerFactory(organization=org) for _ in range(2)]
    units = [UnitFactory(organization=org) for _ in range(2)]
    ActType.objects.get_or_create(
        uid="dtype_cache", defaults={"label": "Cache Test Type"}
    )

    def make_dto(ada, signer_ids=None):
        return create_decision_dto(
            ada=ada,
            org_id=org.uid,
            signer_ids=(
                [s.uid for s in signers]
                if signer_ids is None
                else [getattr(s, "uid", s) for s in signer_ids]
            ),
            unit_ids=[u.uid for u in units],
            extra_attributes={
                "issueDate": ISSUE_DATE,
                "decisionTypeId": "dtype_cache",
            },
            num_attachments=0,
            extra_fields_config=None,
        )

    return org, make_dto


def test_missing_entity_is_cached_across_import_batches(import_context):
    _, make_dto = import_context
    dto1 = make_dto("PERSIST-1", signer_ids=["MISSING-SIGNER"])
    dto2 = make_dto("PERSIST-2", signer_ids=["MISSING-SIGNER"])

    with patch("core.importers.decisions.DiavgeiaFetcher") as fetcher_cls:
        mock_fetcher = MagicMock()
        fetcher_cls.return_value = mock_fetcher
        mock_fetcher.fetch_a_signer.return_value = None

        DecisionImporter().import_many([dto1])
        assert mock_fetcher.fetch_a_signer.call_count == 1

        row = MissingEntity.objects.get(entity_type="signer", uid="MISSING-SIGNER")
        assert row.expires_at > timezone.now()

        # A second importer simulates another chunk / another day.
        DecisionImporter().import_many([dto2])
        assert mock_fetcher.fetch_a_signer.call_count == 1

    assert Decision.objects.filter(ada__in=["PERSIST-1", "PERSIST-2"]).count() == 2


def test_expired_missing_entity_is_refetched_and_refreshed(import_context):
    _, make_dto = import_context
    dto = make_dto("PERSIST-EXPIRED", signer_ids=["MISSING-SIGNER"])
    MissingEntity.objects.create(
        entity_type="signer",
        uid="MISSING-SIGNER",
        expires_at=timezone.now() - timedelta(hours=1),
    )

    with patch("core.importers.decisions.DiavgeiaFetcher") as fetcher_cls:
        mock_fetcher = MagicMock()
        fetcher_cls.return_value = mock_fetcher
        mock_fetcher.fetch_a_signer.return_value = None

        DecisionImporter().import_many([dto])

    assert mock_fetcher.fetch_a_signer.call_count == 1
    row = MissingEntity.objects.get(entity_type="signer", uid="MISSING-SIGNER")
    assert row.expires_at > timezone.now()
    assert row.last_checked_at > timezone.now() - timedelta(minutes=1)


def test_transient_api_error_is_not_persisted(import_context):
    _, make_dto = import_context
    dto = make_dto("PERSIST-TRANSIENT", signer_ids=["MISSING-SIGNER"])

    with patch("core.importers.decisions.DiavgeiaFetcher") as fetcher_cls:
        mock_fetcher = MagicMock()
        fetcher_cls.return_value = mock_fetcher
        mock_fetcher.fetch_a_signer.side_effect = DiavgeiaAPIError(500, "server error")

        DecisionImporter().import_many([dto])

    assert mock_fetcher.fetch_a_signer.call_count == 1
    assert not MissingEntity.objects.filter(
        entity_type="signer", uid="MISSING-SIGNER"
    ).exists()


def test_successful_fetch_removes_missing_entity_row(import_context):
    org, make_dto = import_context
    dto = make_dto("PERSIST-FOUND", signer_ids=["SIGNER-FOUND"])
    MissingEntity.objects.create(
        entity_type="signer",
        uid="SIGNER-FOUND",
        expires_at=timezone.now() - timedelta(hours=1),
    )
    signer_dto = SignerDTO(
        uid="SIGNER-FOUND",
        firstName="Found",
        lastName="Signer",
        active=True,
        organizationId=org.uid,
        hasOrganizationSignRights=True,
        units=[],
    )

    with patch("core.importers.decisions.DiavgeiaFetcher") as fetcher_cls:
        mock_fetcher = MagicMock()
        fetcher_cls.return_value = mock_fetcher
        mock_fetcher.fetch_a_signer.return_value = signer_dto

        DecisionImporter().import_many([dto])

    assert mock_fetcher.fetch_a_signer.call_count == 1
    assert Signer.objects.filter(uid="SIGNER-FOUND").exists()
    assert not MissingEntity.objects.filter(
        entity_type="signer", uid="SIGNER-FOUND"
    ).exists()
    decision = Decision.objects.get(ada="PERSIST-FOUND")
    assert "SIGNER-FOUND" in list(decision.signers.values_list("uid", flat=True))
