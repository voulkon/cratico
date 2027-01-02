"""Tests for the public /api/system/data-anchor/ endpoint."""

from datetime import date
from unittest.mock import patch

import pytest

DATA_ANCHOR_URL = "/api/system/data-anchor/"
VIEW = "api.views.system.data_anchor"


@pytest.mark.django_db
class TestDataAnchorEndpoint:
    def test_reports_anchor_and_day_start(self, api_client):
        with (
            patch(f"{VIEW}.operational_date", return_value=date(2026, 12, 31)),
            patch(f"{VIEW}.get_day_start_hour", return_value=6),
            patch(
                f"{VIEW}._latest_publish_date", return_value=date(2026, 12, 31)
            ),
        ):
            response = api_client.get(DATA_ANCHOR_URL)

        assert response.status_code == 200
        payload = response.json()
        assert payload["anchor_date"] == "2026-12-31"
        assert payload["day_start_hour"] == 6
        assert payload["latest_publish_date"] == "2026-12-31"
        assert payload["anchor_has_data"] is True
        assert payload["generated_at"]

    def test_anchor_without_data_is_reported_explicitly(self, api_client):
        with (
            patch(f"{VIEW}.operational_date", return_value=date(2027, 1, 1)),
            patch(f"{VIEW}.get_day_start_hour", return_value=6),
            patch(
                f"{VIEW}._latest_publish_date", return_value=date(2026, 12, 31)
            ),
        ):
            response = api_client.get(DATA_ANCHOR_URL)

        payload = response.json()
        assert payload["anchor_date"] == "2027-01-01"
        assert payload["latest_publish_date"] == "2026-12-31"
        assert payload["anchor_has_data"] is False

    def test_missing_latest_publish_date_is_null(self, api_client):
        with (
            patch(f"{VIEW}.operational_date", return_value=date(2027, 1, 1)),
            patch(f"{VIEW}.get_day_start_hour", return_value=6),
            patch(f"{VIEW}._latest_publish_date", return_value=None),
        ):
            response = api_client.get(DATA_ANCHOR_URL)

        payload = response.json()
        assert payload["latest_publish_date"] is None
        assert payload["anchor_has_data"] is False

    def test_latest_publish_date_cache_roundtrip(self):
        """The cached value is an ISO string and must decode back to a date."""
        with patch(f"{VIEW}.cache") as mock_cache:
            mock_cache.get.return_value = "2026-12-31"
            from api.views.system.data_anchor import _latest_publish_date

            assert _latest_publish_date() == date(2026, 12, 31)

            mock_cache.get.return_value = ""
            assert _latest_publish_date() is None
