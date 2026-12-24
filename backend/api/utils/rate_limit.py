"""Shared primitives for fixed-window cache rate limits."""

import hashlib

from django.core.cache import cache

_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_rate(rate: str, *, label: str) -> tuple[int, int]:
    count_str, _, period = str(rate).partition("/")
    count = int(count_str)
    amount = int(period[:-1] or "1")
    window = amount * _DURATION_UNITS[period[-1]]
    if count <= 0 or window <= 0:
        raise ValueError(f"Invalid {label} throttle rate: {rate!r}")
    return count, window


def hash_identifier(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def record_hit(key: str, window: int) -> int:
    if cache.add(key, 1, timeout=window):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window)
        return 1


def remaining_ttl(key: str, fallback: int) -> int:
    try:
        ttl = cache.ttl(key)
        if ttl and ttl > 0:
            return int(ttl)
    except Exception:
        pass
    return fallback
