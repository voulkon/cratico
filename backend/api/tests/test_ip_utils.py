"""
Unit tests for api/utils/ip.py — the canonical client-IP resolver.

Trust model:
    Forwarding headers are ignored unless REMOTE_ADDR is a trusted proxy
    (TRUSTED_PROXY_CIDRS or a Cloudflare edge range). X-Forwarded-For is
    walked right-to-left, skipping trusted hops; malformed entries are ignored.
    CF-Connecting-IP / True-Client-IP are only trusted when Cloudflare is in
    the peer chain.

All tests use plain dict-based mock requests — no Django test client needed.
"""

from unittest.mock import MagicMock

import pytest
from django.test import override_settings

from api.utils.ip import _is_infrastructure_ip, get_client_ip


def _make_request(**meta):
    """Create a minimal mock request with the given META keys."""
    req = MagicMock()
    req.META = meta
    return req


PUBLIC = "8.8.8.8"
ALT = "1.1.1.1"
GATEWAY = "172.20.0.5"  # private compose/nginx hop (trusted by default)
CF_PEER_V4 = "173.245.48.1"  # inside 173.245.48.0/20
CF_PEER_V6 = "2606:4700::1"  # inside 2606:4700::/32
PUBLIC_V6 = "2a00:1450:4001:830::200e"


class TestIsInfrastructureIP:
    @pytest.mark.parametrize(
        "ip",
        [
            "10.0.0.1",
            "10.255.255.255",
            "172.16.0.1",
            "172.31.255.255",
            "192.168.0.1",
            "192.168.255.255",
        ],
    )
    def test_private_ipv4(self, ip):
        assert _is_infrastructure_ip(ip) is True

    def test_loopback_ipv4(self):
        assert _is_infrastructure_ip("127.0.0.1") is True

    def test_loopback_ipv6(self):
        assert _is_infrastructure_ip("::1") is True

    def test_link_local_ipv4(self):
        assert _is_infrastructure_ip("169.254.1.1") is True

    def test_link_local_ipv6(self):
        assert _is_infrastructure_ip("fe80::1") is True

    def test_public_ipv4(self):
        assert _is_infrastructure_ip("8.8.8.8") is False
        assert _is_infrastructure_ip("9.9.9.9") is False

    def test_public_ipv6(self):
        assert _is_infrastructure_ip(PUBLIC_V6) is False

    def test_empty_string_is_not_a_client(self):
        assert _is_infrastructure_ip("") is True

    def test_invalid_string_is_not_a_client(self):
        assert _is_infrastructure_ip("not-an-ip") is True

    def test_none_is_not_a_client(self):
        assert _is_infrastructure_ip(None) is True

    def test_mapped_ipv6_normalized(self):
        assert _is_infrastructure_ip("::ffff:127.0.0.1") is True


class TestUntrustedPeerIgnoresHeaders:
    """Public peers cannot choose their client IP via forwarding headers."""

    def test_public_peer_ignores_all_spoofed_headers(self):
        req = _make_request(
            REMOTE_ADDR=PUBLIC,
            HTTP_CF_CONNECTING_IP=ALT,
            HTTP_TRUE_CLIENT_IP="9.9.9.9",
            HTTP_X_FORWARDED_FOR="127.0.0.1",
            HTTP_X_REAL_IP="127.0.0.1",
        )
        assert get_client_ip(req) == PUBLIC

    def test_public_peer_ignores_multiple_xff_hops(self):
        req = _make_request(
            REMOTE_ADDR=ALT,
            HTTP_X_FORWARDED_FOR=f"{PUBLIC}, 10.0.0.1",
        )
        assert get_client_ip(req) == ALT

    def test_public_ipv6_peer(self):
        req = _make_request(
            REMOTE_ADDR=PUBLIC_V6,
            HTTP_X_FORWARDED_FOR=PUBLIC,
            HTTP_X_REAL_IP="127.0.0.1",
        )
        assert get_client_ip(req) == PUBLIC_V6


class TestCloudflareTrust:
    def test_cf_connecting_ip_from_cf_peer(self):
        req = _make_request(
            REMOTE_ADDR=CF_PEER_V4,
            HTTP_CF_CONNECTING_IP=PUBLIC,
            HTTP_X_FORWARDED_FOR=f"10.0.0.1, {ALT}",
            HTTP_X_REAL_IP="172.16.0.1",
        )
        assert get_client_ip(req) == PUBLIC

    def test_cf_connecting_ip_from_cf_peer_ipv6(self):
        req = _make_request(
            REMOTE_ADDR=CF_PEER_V6,
            HTTP_CF_CONNECTING_IP=PUBLIC,
        )
        assert get_client_ip(req) == PUBLIC

    def test_cf_connecting_ip_ignored_from_non_cf_peer(self):
        req = _make_request(
            REMOTE_ADDR="127.0.0.1",
            HTTP_CF_CONNECTING_IP=PUBLIC,
            HTTP_X_FORWARDED_FOR=ALT,
        )
        assert get_client_ip(req) == ALT

    def test_cf_connecting_ip_ignored_from_non_cf_peer_without_xff(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_CF_CONNECTING_IP=PUBLIC,
        )
        assert get_client_ip(req) == GATEWAY

    def test_cf_connecting_ip_whitespace_and_normalization(self):
        req = _make_request(
            REMOTE_ADDR=CF_PEER_V4,
            HTTP_CF_CONNECTING_IP="  2a00:1450:4001:0830:0000:0000:0000:200e  ",
        )
        assert get_client_ip(req) == PUBLIC_V6

    def test_cf_connecting_ip_malformed_falls_through(self):
        req = _make_request(
            REMOTE_ADDR=CF_PEER_V4,
            HTTP_CF_CONNECTING_IP="not-an-ip",
            HTTP_TRUE_CLIENT_IP=ALT,
        )
        assert get_client_ip(req) == ALT

    def test_true_client_ip_from_cf_peer(self):
        req = _make_request(
            REMOTE_ADDR=CF_PEER_V4,
            HTTP_TRUE_CLIENT_IP="9.9.9.9",
        )
        assert get_client_ip(req) == "9.9.9.9"

    def test_true_client_ip_ignored_from_non_cf_peer(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_TRUE_CLIENT_IP="9.9.9.9",
        )
        assert get_client_ip(req) == GATEWAY

    def test_cf_header_used_when_trusted_xff_is_cloudflare_edge(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_X_FORWARDED_FOR=CF_PEER_V4,
            HTTP_CF_CONNECTING_IP=PUBLIC,
        )
        assert get_client_ip(req) == PUBLIC

    def test_xff_walk_stops_at_client_left_of_cloudflare_edge(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_X_FORWARDED_FOR=f"{ALT}, {PUBLIC}, {CF_PEER_V4}",
            HTTP_CF_CONNECTING_IP="9.9.9.9",
        )
        assert get_client_ip(req) == PUBLIC

    def test_cf_connecting_ip_private_value_skipped(self):
        req = _make_request(
            REMOTE_ADDR=CF_PEER_V4,
            HTTP_CF_CONNECTING_IP="10.0.0.5",
            HTTP_X_REAL_IP=ALT,
        )
        assert get_client_ip(req) == ALT


class TestXForwardedFor:
    def test_single_public_ip(self):
        req = _make_request(HTTP_X_FORWARDED_FOR="151.101.1.140", REMOTE_ADDR=GATEWAY)
        assert get_client_ip(req) == "151.101.1.140"

    def test_right_to_left_takes_first_untrusted(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR=f"10.0.0.1, {PUBLIC}, 192.168.1.1",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC

    def test_spoofed_leftmost_entry_is_ignored(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR=f"{ALT}, {PUBLIC}",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC

    def test_malformed_entries_ignored(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR=f"not-an-ip, {PUBLIC}, garbage",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC

    def test_malformed_only_falls_through(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR="not-an-ip, , ???",
            HTTP_X_REAL_IP=ALT,
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == ALT

    def test_all_trusted_falls_through_to_x_real_ip(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR="10.0.0.1, 192.168.1.1",
            HTTP_X_REAL_IP=PUBLIC,
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC

    def test_with_whitespace(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR=f"  {PUBLIC}  ,  10.0.0.1  ",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC

    def test_empty_string(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR="",
            HTTP_X_REAL_IP=PUBLIC,
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC

    def test_ipv6(self):
        req = _make_request(HTTP_X_FORWARDED_FOR=PUBLIC_V6, REMOTE_ADDR=GATEWAY)
        assert get_client_ip(req) == PUBLIC_V6

    def test_ipv6_loopback_skipped(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR=f"::1, {PUBLIC_V6}",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC_V6

    def test_ipv6_normalized(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR="2a00:1450:4001:0830:0000:0000:0000:200e",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC_V6

    def test_ipv4_mapped_ipv6_normalized(self):
        req = _make_request(
            HTTP_X_FORWARDED_FOR="::ffff:8.8.8.8",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == PUBLIC


class TestXRealIP:
    def test_valid_public(self):
        req = _make_request(HTTP_X_REAL_IP=PUBLIC, REMOTE_ADDR=GATEWAY)
        assert get_client_ip(req) == PUBLIC

    def test_valid_private_normalized(self):
        req = _make_request(HTTP_X_REAL_IP="172.16.0.1", REMOTE_ADDR=GATEWAY)
        assert get_client_ip(req) == "172.16.0.1"

    def test_malformed_ignored(self):
        req = _make_request(
            HTTP_X_REAL_IP="not-an-ip",
            REMOTE_ADDR=GATEWAY,
        )
        assert get_client_ip(req) == GATEWAY

    def test_empty_falls_through(self):
        req = _make_request(
            HTTP_X_REAL_IP="",
            REMOTE_ADDR=PUBLIC,
        )
        assert get_client_ip(req) == PUBLIC


class TestRemoteAddrAndConfig:
    def test_public_peer_only(self):
        req = _make_request(REMOTE_ADDR=PUBLIC)
        assert get_client_ip(req) == PUBLIC

    def test_private_peer_only_stays_infrastructure(self):
        req = _make_request(REMOTE_ADDR=GATEWAY)
        assert get_client_ip(req) == GATEWAY

    def test_all_headers_empty(self):
        req = _make_request(
            HTTP_CF_CONNECTING_IP="",
            HTTP_TRUE_CLIENT_IP="",
            HTTP_X_FORWARDED_FOR="",
            HTTP_X_REAL_IP="",
            REMOTE_ADDR=PUBLIC,
        )
        assert get_client_ip(req) == PUBLIC

    def test_no_meta_returns_none(self):
        assert get_client_ip(_make_request()) is None

    def test_invalid_remote_addr_returns_none(self):
        req = _make_request(
            REMOTE_ADDR="not-an-ip",
            HTTP_X_FORWARDED_FOR=PUBLIC,
        )
        assert get_client_ip(req) is None

    @override_settings(TRUSTED_PROXY_CIDRS=["10.1.0.0/16"])
    def test_peer_outside_configured_trusted_cidrs_is_not_trusted(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_X_FORWARDED_FOR=PUBLIC,
            HTTP_X_REAL_IP=ALT,
        )
        assert get_client_ip(req) == GATEWAY

    @override_settings(TRUSTED_PROXY_CIDRS=["172.20.0.0/16"])
    def test_peer_inside_configured_trusted_cidrs_is_trusted(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_X_FORWARDED_FOR=PUBLIC,
        )
        assert get_client_ip(req) == PUBLIC

    @override_settings(TRUSTED_PROXY_CIDRS=["not-a-cidr", "172.20.0.0/16"])
    def test_invalid_configured_cidr_ignored(self):
        req = _make_request(
            REMOTE_ADDR=GATEWAY,
            HTTP_X_FORWARDED_FOR=PUBLIC,
        )
        assert get_client_ip(req) == PUBLIC
