"""Tests for the admin SOC dashboard, traffic classes, and changelist filtering."""

from unittest.mock import patch

import pytest
from django.test import Client
from django.urls import reverse

from api.models import EndpointAccessLog, FlaggedIP

pytestmark = pytest.mark.django_db

FF = "core.services.feature_flag_service.feature_flags"
SEC = "admin_custom.views.security.security_service"

GOOGLEBOT_UA = (
    "Mozilla/5.0 (compatible; Googlebot/2.1; " "+http://www.google.com/bot.html)"
)
USER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


def _log(
    ip,
    *,
    endpoint="/api/decisions/",
    status=200,
    user_agent=USER_UA,
    user=None,
    is_flagged=False,
    flag_reason="",
    when=None,
):
    entry = EndpointAccessLog.objects.create(
        ip_address=ip,
        endpoint=endpoint,
        method="GET",
        status_code=status,
        user_agent=user_agent,
        user=user,
        is_flagged=is_flagged,
        flag_reason=flag_reason,
    )
    if when is not None:
        EndpointAccessLog.objects.filter(pk=entry.pk).update(timestamp=when)
    return entry


def _dashboard_url():
    return reverse("admin:security_operations")


def _summary_url():
    return reverse("admin:endpointaccesslog_ip_summary")


@pytest.fixture
def staff_client(db):
    from conftest import UserFactory

    user = UserFactory(is_staff=True, is_superuser=False)
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def superuser_client(db):
    from conftest import UserFactory

    user = UserFactory(is_staff=True, is_superuser=True)
    client = Client()
    client.force_login(user)
    return client


class TestDashboardPermissions:
    def test_staff_can_view(self, staff_client):
        with patch(f"{FF}.is_enabled", return_value=False), patch(
            f"{SEC}.get_banned_ips", return_value=[]
        ), patch(f"{SEC}.get_top_velocity_ips", return_value=[]), patch(
            f"{SEC}.get_top_strike_ips", return_value=[]
        ):
            resp = staff_client.get(_dashboard_url())

        assert resp.status_code == 200
        assert b"Security Operations" in resp.content
        assert b"Only superusers can ban" in resp.content

    @pytest.mark.parametrize("action", ["ban", "unban", "extend_forensics"])
    def test_staff_cannot_post_actions(self, staff_client, action):
        resp = staff_client.post(
            _dashboard_url(), {"action": action, "ip": "203.0.113.5"}
        )
        assert resp.status_code == 403

    def test_superuser_can_ban(self, superuser_client):
        with patch(f"{SEC}.ban_ip") as mock_ban:
            resp = superuser_client.post(
                _dashboard_url(),
                {
                    "action": "ban",
                    "ip": "203.0.113.5",
                    "reason": "manual",
                    "duration_hours": "24",
                },
            )
        assert resp.status_code == 302
        mock_ban.assert_called_once_with("203.0.113.5", "manual", duration_hours=24)

    def test_superuser_can_unban(self, superuser_client):
        with patch(f"{SEC}.unban_ip") as mock_unban:
            resp = superuser_client.post(
                _dashboard_url(), {"action": "unban", "ip": "203.0.113.5"}
            )
        assert resp.status_code == 302
        mock_unban.assert_called_once_with("203.0.113.5")

    def test_superuser_can_extend_forensics(self, superuser_client):
        with patch(f"{SEC}._flag_for_forensics") as mock_flag:
            resp = superuser_client.post(
                _dashboard_url(),
                {"action": "extend_forensics", "ip": "203.0.113.5"},
            )
        assert resp.status_code == 302
        mock_flag.assert_called_once_with("203.0.113.5")

    def test_invalid_ip_is_rejected(self, superuser_client):
        with patch(f"{SEC}.ban_ip") as mock_ban:
            resp = superuser_client.post(
                _dashboard_url(), {"action": "ban", "ip": "not-an-ip"}
            )
        assert resp.status_code == 302
        mock_ban.assert_not_called()


class TestDashboardRender:
    def _flags(self):
        return patch(f"{FF}.is_enabled", return_value=True)

    def test_empty_render(self, superuser_client):
        with self._flags(), patch(
            f"{FF}.get_value", side_effect=lambda _k, default=None: default
        ), patch(f"{SEC}.get_banned_ips", return_value=[]), patch(
            f"{SEC}.get_top_velocity_ips", return_value=[]
        ), patch(
            f"{SEC}.get_top_strike_ips", return_value=[]
        ):
            resp = superuser_client.get(_dashboard_url())

        assert resp.status_code == 200
        assert resp.context["banned_rows"] == []
        assert resp.context["traffic_categories"]
        assert all(
            category["ip_count"] == 0 for category in resp.context["traffic_categories"]
        )

    def test_populated_render_and_traffic_buckets(self, superuser_client):
        FlaggedIP.objects.create(
            ip_address="198.51.100.10",
            reason="strikes",
            is_active=True,
            strike_count=4,
        )
        _log("198.51.100.10", is_flagged=True, flag_reason="strikes")
        _log("198.51.100.20", user_agent=GOOGLEBOT_UA)
        _log("198.51.100.30")
        _log("198.51.100.30", status=500)

        with self._flags(), patch(
            f"{FF}.get_value", side_effect=lambda _k, default=None: default
        ), patch(
            f"{SEC}.get_banned_ips", return_value=[("198.51.100.10", "permanent")]
        ), patch(
            f"{SEC}.get_top_velocity_ips",
            return_value=[("198.51.100.30", 10)],
        ), patch(
            f"{SEC}.get_top_strike_ips",
            return_value=[("198.51.100.10", 4)],
        ):
            resp = superuser_client.get(_dashboard_url())

        assert resp.status_code == 200
        assert [row["ip"] for row in resp.context["banned_rows"]] == ["198.51.100.10"]
        assert resp.context["banned_rows"][0]["reason"] == "strikes"
        assert resp.context["counts_24h"]["server_errors"] == 1

        buckets = {
            category["key"]: category for category in resp.context["traffic_categories"]
        }
        assert set(buckets) == {"malicious", "bot", "user"}
        assert buckets["malicious"]["ip_count"] == 1
        assert buckets["bot"]["ip_count"] == 1
        assert buckets["user"]["ip_count"] == 1
        assert buckets["user"]["request_count"] == 2
        assert buckets["bot"]["top"][0]["ip_address"] == "198.51.100.20"


class TestVisitorsTrafficClasses:
    def test_visitors_page_groups_three_classes(self, superuser_client):
        FlaggedIP.objects.create(
            ip_address="198.51.100.10", reason="strikes", is_active=True
        )
        _log("198.51.100.10", is_flagged=True, flag_reason="strikes")
        _log("198.51.100.20", user_agent=GOOGLEBOT_UA)
        _log("198.51.100.30")

        resp = superuser_client.get(_summary_url())
        assert resp.status_code == 200
        by_ip = {row["ip_address"]: row for row in resp.context["visitors"]}
        assert by_ip["198.51.100.10"]["traffic_category"] == "malicious"
        assert by_ip["198.51.100.20"]["traffic_category"] == "bot"
        assert by_ip["198.51.100.30"]["traffic_category"] == "user"

    @pytest.mark.parametrize(
        "category,expected_ip",
        [
            ("malicious", "198.51.100.10"),
            ("bot", "198.51.100.20"),
            ("user", "198.51.100.30"),
        ],
    )
    def test_category_filter(self, superuser_client, category, expected_ip):
        FlaggedIP.objects.create(
            ip_address="198.51.100.10", reason="strikes", is_active=True
        )
        _log("198.51.100.10", is_flagged=True, flag_reason="strikes")
        _log("198.51.100.20", user_agent=GOOGLEBOT_UA)
        _log("198.51.100.30")

        resp = superuser_client.get(_summary_url(), {"category": category})

        assert resp.status_code == 200
        ips = [row["ip_address"] for row in resp.context["visitors"]]
        assert ips == [expected_ip]

    def test_unknown_category_is_ignored(self, superuser_client):
        _log("198.51.100.30")

        resp = superuser_client.get(_summary_url(), {"category": "drop table"})

        assert resp.status_code == 200
        assert resp.context["category"] == ""
        assert len(resp.context["visitors"]) == 1

    def test_low_volume_probe_scanner_is_not_a_valid_user(
        self, superuser_client
    ):
        """12 probes to 12 missing API endpoints is a scanner, not a valid user."""
        ip = "172.71.194.92"
        for endpoint in (
            "/api/env",
            "/api/graphql",
            "/api/settings",
            "/api/appsettings.json",
            "/api/public-config",
            "/api/openapi.json",
            "/api/swagger.json",
            "/api/config",
            "/api/settings/notifications",
            "/api/ai/settings",
            "/api/clerk/sign-out",
        ):
            _log(ip, endpoint=endpoint, status=404)
        _log(ip, endpoint="/api/ai/settings/", status=401)

        resp = superuser_client.get(_summary_url())

        assert resp.status_code == 200
        row = resp.context["visitors"][0]
        assert row["ip_address"] == ip
        assert row["classification"] == "scanner"
        assert row["traffic_category"] == "bot"

    def test_normal_user_with_few_404s_stays_valid(self, superuser_client):
        ip = "198.51.100.31"
        for i in range(9):
            _log(ip, endpoint=f"/api/decisions/{i}/", status=200)
        for i in range(3):
            _log(ip, endpoint=f"/api/missing/{i}/", status=404)

        resp = superuser_client.get(_summary_url())

        assert resp.status_code == 200
        row = resp.context["visitors"][0]
        assert row["classification"] == "normal"
        assert row["traffic_category"] == "user"


class TestChangelistSidebarRedesign:
    def test_ip_address_sidebar_filter_is_replaced_by_traffic_class(
        self, superuser_client
    ):
        resp = superuser_client.get(reverse("admin:api_endpointaccesslog_changelist"))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'data-filter-title="ip address"' not in html
        assert 'data-filter-title="traffic class"' in html

    def test_traffic_class_filter_bots(self, superuser_client):
        _log("198.51.100.20", user_agent=GOOGLEBOT_UA)
        _log("198.51.100.30", user_agent=USER_UA)

        resp = superuser_client.get(
            reverse("admin:api_endpointaccesslog_changelist"),
            {"traffic_class": "bot"},
        )
        assert resp.status_code == 200
        ips = {obj.ip_address for obj in resp.context["cl"].queryset}
        assert ips == {"198.51.100.20"}
