"""Tests for the lazy organization chart API."""

import pytest
from core.models.organizations import Position, SignerUnit
from django.urls import reverse

from conftest import OrganizationFactory, SignerFactory, UnitFactory


@pytest.fixture
def chart_data(db):
    org = OrganizationFactory(uid="ORG-CHART-1", label="Test Organization")
    top_unit = UnitFactory(
        uid="UNIT-TOP-1", label="Top Unit", organization=org
    )
    child_unit = UnitFactory(
        uid="UNIT-CHILD-1",
        label="Child Unit",
        organization=org,
        parent=top_unit,
    )
    empty_unit = UnitFactory(
        uid="UNIT-EMPTY-1", label="Empty Unit", organization=org
    )
    position = Position.objects.create(uid="POS-1", label="Director")
    unit_signer = SignerFactory(
        uid="SIGNER-UNIT-1",
        first_name="Maria",
        last_name="Alpha",
        organization=org,
    )
    SignerUnit.objects.create(
        signer=unit_signer, unit=top_unit, position=position
    )
    direct_signer = SignerFactory(
        uid="SIGNER-DIRECT-1",
        first_name="Nikos",
        last_name="Beta",
        organization=org,
    )
    return {
        "org": org,
        "top_unit": top_unit,
        "child_unit": child_unit,
        "empty_unit": empty_unit,
        "position": position,
        "unit_signer": unit_signer,
        "direct_signer": direct_signer,
    }


def _get_chart(api_client, **params):
    return api_client.get(reverse("org-chart-api"), params)


def test_root_returns_only_direct_children(api_client, chart_data):
    response = _get_chart(api_client, org_uid=chart_data["org"].uid)

    assert response.status_code == 200
    payload = response.json()
    assert payload["node"] == {
        "id": "ORG-CHART-1",
        "type": "organization",
        "name": "Test Organization",
        "title": "Organization",
        "has_children": True,
    }

    children_by_id = {child["id"]: child for child in payload["children"]}
    assert set(children_by_id) == {
        "UNIT-TOP-1",
        "UNIT-EMPTY-1",
        "SIGNER-DIRECT-1",
    }
    assert children_by_id["UNIT-TOP-1"]["has_children"] is True
    assert children_by_id["UNIT-EMPTY-1"]["has_children"] is False
    assert children_by_id["SIGNER-DIRECT-1"]["type"] == "signer"
    assert children_by_id["SIGNER-DIRECT-1"]["has_children"] is False
    assert "children" not in children_by_id["UNIT-TOP-1"]


def test_unit_children_include_signers_and_subunits(api_client, chart_data):
    response = _get_chart(
        api_client,
        org_uid=chart_data["org"].uid,
        parent_type="unit",
        parent_id=chart_data["top_unit"].uid,
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["node"]["id"] == "UNIT-TOP-1"
    assert payload["node"]["type"] == "unit"

    children_by_id = {child["id"]: child for child in payload["children"]}
    assert set(children_by_id) == {"SIGNER-UNIT-1", "UNIT-CHILD-1"}

    signer_node = children_by_id["SIGNER-UNIT-1"]
    assert signer_node["type"] == "signer"
    assert signer_node["name"] == "Maria Alpha"
    assert signer_node["title"] == "Director"
    assert signer_node["position_id"] == "POS-1"
    assert signer_node["has_children"] is False

    child_unit_node = children_by_id["UNIT-CHILD-1"]
    assert child_unit_node["type"] == "unit"
    assert child_unit_node["has_children"] is False


def test_empty_unit_returns_no_children(api_client, chart_data):
    response = _get_chart(
        api_client,
        org_uid=chart_data["org"].uid,
        parent_type="unit",
        parent_id=chart_data["empty_unit"].uid,
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["node"]["has_children"] is False
    assert payload["children"] == []


def test_missing_org_uid_returns_400(api_client):
    response = _get_chart(api_client)

    assert response.status_code == 400
    assert "org_uid" in response.json()["error"]


def test_unknown_organization_returns_404(api_client, db):
    response = _get_chart(api_client, org_uid="DOES-NOT-EXIST")

    assert response.status_code == 404


def test_invalid_parent_type_returns_400(api_client, chart_data):
    response = _get_chart(
        api_client,
        org_uid=chart_data["org"].uid,
        parent_type="signer",
        parent_id="SIGNER-UNIT-1",
    )

    assert response.status_code == 400
    assert "parent_type" in response.json()["error"]


def test_unit_parent_requires_parent_id(api_client, chart_data):
    response = _get_chart(
        api_client,
        org_uid=chart_data["org"].uid,
        parent_type="unit",
    )

    assert response.status_code == 400
    assert "parent_id" in response.json()["error"]


def test_unit_from_another_organization_returns_404(api_client, chart_data):
    other_unit = UnitFactory(uid="UNIT-OTHER-1", label="Other Unit")

    response = _get_chart(
        api_client,
        org_uid=chart_data["org"].uid,
        parent_type="unit",
        parent_id=other_unit.uid,
    )

    assert response.status_code == 404
