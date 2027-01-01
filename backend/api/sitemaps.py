"""Sitemaps for the public, indexable pages of the frontend."""

from urllib.parse import urlparse

from django.conf import settings
from django.contrib.sitemaps import Sitemap

from core.models import AFMEntity, Organization
from core.models.entities import EntityType
from core.models.organizations import OrganizationStatus

_SITEMAP_BASE = urlparse(settings.FRONTEND_PROD_BASE)


class CanonicalSitemap(Sitemap):
    """Build every ``<loc>`` from FRONTEND_PROD_BASE, not the request Host."""

    protocol = _SITEMAP_BASE.scheme or "https"

    def get_domain(self, site=None):
        return _SITEMAP_BASE.netloc


class StaticSitemap(CanonicalSitemap):
    priority = 0.5
    changefreq = "weekly"

    def items(self):
        return ["/", "/about", "/legal/tos", "/legal/privacy", "/legal/cookies"]

    def location(self, item):
        return item


class OrganizationSitemap(CanonicalSitemap):
    priority = 0.6
    changefreq = "weekly"

    def items(self):
        return (
            Organization.objects.filter(status=OrganizationStatus.ACTIVE)
            .only("uid")
            .order_by("uid")
        )

    def location(self, obj):
        return f"/entity/organization/{obj.uid}"


class CompanySitemap(CanonicalSitemap):
    priority = 0.5
    changefreq = "weekly"

    def items(self):
        return (
            AFMEntity.objects.filter(entity_type=EntityType.COMPANY)
            .only("afm")
            .order_by("afm")
        )

    def location(self, obj):
        return f"/entity/afm/{obj.afm}"
