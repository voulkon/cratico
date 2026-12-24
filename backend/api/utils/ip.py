"""
Centralized client IP resolution.

This is the single source of truth for extracting the real client IP from
a request. All middleware, views, and utilities should import `get_client_ip`
from here — not from `api.utils.common` or `diavgeia_project.security_tracing`
(those legacy copies are kept only for backward compatibility and delegate
to this module).

Trust model:
    Forwarding headers are only believed when the immediate TCP peer
    (``REMOTE_ADDR``) is a trusted proxy: a CIDR in ``TRUSTED_PROXY_CIDRS``
    or a Cloudflare edge address. For any other peer, including all public
    clients, forwarding headers are ignored and ``REMOTE_ADDR`` is returned.

Resolution (when the peer is trusted):
    1. ``X-Forwarded-For`` is parsed right-to-left. Malformed entries are
       dropped. Trusted proxy hops (TRUSTED_PROXY_CIDRS + Cloudflare ranges)
       are skipped; the first untrusted address encountered is the client.
       This ignores any fake entries a client prepended at the left.
    2. ``CF-Connecting-IP`` / ``True-Client-IP`` are consulted only if the
       trusted chain included a Cloudflare edge address.
    3. ``X-Real-IP`` is a last-resort proxy-set value (nginx ``$remote_addr``).
    4. The leftmost trusted hop, or finally ``REMOTE_ADDR``, is returned.

All returned addresses are canonical strings produced by
``ipaddress.ip_address()`` so equivalent IPv6 spellings cannot fork quota keys.
"""

import ipaddress
import os
from functools import lru_cache
from typing import Optional

from api.constants import DEFAULT_TRUSTED_PROXY_CIDRS

# https://www.cloudflare.com/ips/ — Cloudflare edge ranges. Keep in sync with
# nginx/snippets/real-ip.conf.
CLOUDFLARE_CIDRS = (
    # IPv4
    "173.245.48.0/20",
    "103.21.244.0/22",
    "103.22.200.0/22",
    "103.31.4.0/22",
    "141.101.64.0/18",
    "108.162.192.0/18",
    "190.93.240.0/20",
    "188.114.96.0/20",
    "197.234.240.0/22",
    "198.41.128.0/17",
    "162.158.0.0/15",
    "104.16.0.0/13",
    "104.24.0.0/14",
    "172.64.0.0/13",
    "131.0.72.0/22",
    # IPv6
    "2400:cb00::/32",
    "2606:4700::/32",
    "2803:f800::/32",
    "2405:b500::/32",
    "2405:8100::/32",
    "2a06:98c0::/29",
    "2c0f:f248::/32",
)


@lru_cache(maxsize=32)
def _parse_networks(
    cidrs: tuple[str, ...],
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks = []
    for cidr in cidrs:
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            continue
    return tuple(networks)


_CLOUDFLARE_NETWORKS = _parse_networks(CLOUDFLARE_CIDRS)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _parse_ip(value: Optional[str]) -> Optional[IPAddress]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def _configured_trusted_networks():
    try:
        from django.conf import settings

        cidrs = getattr(settings, "TRUSTED_PROXY_CIDRS", None)
    except Exception:
        cidrs = None
    if not cidrs:
        cidrs = os.getenv("TRUSTED_PROXY_CIDRS") or DEFAULT_TRUSTED_PROXY_CIDRS
    if isinstance(cidrs, str):
        cidrs = [c.strip() for c in cidrs.split(",") if c.strip()]
    return _parse_networks(tuple(cidrs))


def _is_cloudflare(ip: IPAddress) -> bool:
    return any(ip in network for network in _CLOUDFLARE_NETWORKS)


def _is_trusted_proxy(ip: IPAddress) -> bool:
    if _is_cloudflare(ip):
        return True
    return any(ip in network for network in _configured_trusted_networks())


def is_infrastructure_ip(ip_str: str) -> bool:
    """Return True if the IP cannot be a verified public client."""
    ip = _parse_ip(ip_str)
    if ip is None:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


# Backward-compatible alias — earlier callers/tests used the private name.
_is_infrastructure_ip = is_infrastructure_ip


def get_client_ip(request) -> Optional[str]:
    """
    Extract the real client IP address from a Django request.

    See module docstring for the trust model and resolution order.
    """
    meta = request.META

    peer = _parse_ip(meta.get("REMOTE_ADDR"))
    if peer is None:
        return None

    if not _is_trusted_proxy(peer):
        return str(peer)

    # Cloudflare's canonical headers win when Cloudflare is the direct peer.
    if _is_cloudflare(peer):
        for header in ("HTTP_CF_CONNECTING_IP", "HTTP_TRUE_CLIENT_IP"):
            candidate = _parse_ip(meta.get(header))
            if candidate is not None and not _is_trusted_proxy(candidate):
                return str(candidate)

    xff_chain: list[IPAddress] = []
    raw_xff = meta.get("HTTP_X_FORWARDED_FOR")
    if isinstance(raw_xff, str):
        for part in raw_xff.split(","):
            candidate = _parse_ip(part)
            if candidate is not None:
                xff_chain.append(candidate)

    current = peer
    saw_cloudflare = _is_cloudflare(peer)
    for candidate in reversed(xff_chain):
        if not _is_trusted_proxy(candidate):
            return str(candidate)
        current = candidate
        if _is_cloudflare(candidate):
            saw_cloudflare = True

    if saw_cloudflare:
        for header in ("HTTP_CF_CONNECTING_IP", "HTTP_TRUE_CLIENT_IP"):
            candidate = _parse_ip(meta.get(header))
            if candidate is not None and not _is_trusted_proxy(candidate):
                return str(candidate)

    x_real_ip = _parse_ip(meta.get("HTTP_X_REAL_IP"))
    if x_real_ip is not None:
        return str(x_real_ip)

    return str(current)
