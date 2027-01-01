"""Tests for the public sitemap at /sitemap.xml."""

from xml.etree import ElementTree

import pytest
from django.conf import settings

from core.models import AFMEntity, Organization
from core.models.entities import EntityType

pytestmark = [pytest.mark.django_db, pytest.mark.fast]

SITEMAP_URL = "/sitemap.xml"
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
BASE_URL = settings.FRONTEND_PROD_BASE.rstrip("/")


def _locations(response):
    root = ElementTree.fromstring(response.content)
    return [loc.text for loc in root.findall("sm:url/sm:loc", SITEMAP_NS)]


def test_sitemap_returns_xml(api_client):
    response = api_client.get(SITEMAP_URL)

    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/xml")
    assert response.content.startswith(b"<?xml")


def test_sitemap_lists_static_pages(api_client):
    response = api_client.get(SITEMAP_URL)
    locations = set(_locations(response))

    expected = {
        f"{BASE_URL}/",
        f"{BASE_URL}/about",
        f"{BASE_URL}/legal/tos",
        f"{BASE_URL}/legal/privacy",
        f"{BASE_URL}/legal/cookies",
    }
    assert expected.issubset(locations)


def test_sitemap_includes_active_organizations_only(api_client):
    Organization.objects.create(
        uid="active-org",
        latin_name="Active",
        label="Active Org",
        status="active",
        category="ministry",
    )
    Organization.objects.create(
        uid="inactive-org",
        latin_name="Inactive",
        label="Inactive Org",
        status="inactive",
        category="ministry",
    )
    Organization.objects.create(
        uid="pending-org",
        latin_name="Pending",
        label="Pending Org",
        status="pending",
        category="ministry",
    )

    locations = set(_locations(api_client.get(SITEMAP_URL)))

    assert f"{BASE_URL}/entity/organization/active-org" in locations
    assert f"{BASE_URL}/entity/organization/inactive-org" not in locations
    assert f"{BASE_URL}/entity/organization/pending-org" not in locations


def test_sitemap_includes_companies_only(api_client):
    AFMEntity.objects.create(afm="100000001", entity_type=EntityType.COMPANY)
    AFMEntity.objects.create(afm="100000002", entity_type=EntityType.PERSON)
    AFMEntity.objects.create(afm="100000003", entity_type=EntityType.UNKNOWN)
    AFMEntity.objects.create(afm="100000004", entity_type=EntityType.ORGANIZATION)

    locations = set(_locations(api_client.get(SITEMAP_URL)))

    assert f"{BASE_URL}/entity/afm/100000001" in locations
    assert f"{BASE_URL}/entity/afm/100000002" not in locations
    assert f"{BASE_URL}/entity/afm/100000003" not in locations
    assert f"{BASE_URL}/entity/afm/100000004" not in locations


def test_sitemap_excludes_person_and_search_urls(api_client):
    AFMEntity.objects.create(afm="200000001", entity_type=EntityType.PERSON)
    locations = _locations(api_client.get(SITEMAP_URL))

    assert locations
    for loc in locations:
        assert "/person/" not in loc
        assert "/search" not in loc
        assert "/entity/afm/200000001" not in loc


def test_sitemap_uses_canonical_https_host(api_client):
    response = api_client.get(SITEMAP_URL, HTTP_HOST="evil.example")

    locations = _locations(response)
    assert locations
    for loc in locations:
        assert loc.startswith("https://")
        assert "evil.example" not in loc


def test_sitemap_has_no_duplicate_locations(api_client):
    Organization.objects.create(
        uid="dup-org",
        latin_name="Dup",
        label="Dup Org",
        status="active",
        category="ministry",
    )
    locations = _locations(api_client.get(SITEMAP_URL))

    assert len(locations) == len(set(locations))
