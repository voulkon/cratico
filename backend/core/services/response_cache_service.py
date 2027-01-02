"""
Response Cache Service

Centralized service for caching expensive API view responses in Redis.
Follows the same pattern as FeatureFlagService and PrerequisiteCheckService.

Key design decisions:
- Smart TTL: historical data (end_date in the past) gets 24h cache,
  current data gets 5min cache — past data won't change.
- Centralized key generation via api.redis_keys (no ad-hoc key building).
- Deterministic keys: sorted params ensure cache hits regardless of param order.
- Namespace isolation: all keys prefixed with "api_cache:da:" to avoid collisions.

Usage in views:
    from core.services.response_cache_service import response_cache

    # Check cache
    cache_key = response_cache.build_key("top_pairs", start=..., end=..., limit=6)
    cached = response_cache.get(cache_key)
    if cached is not None:
        return Response(cached)

    # ... expensive query ...

    # Store in cache
    response_cache.set(cache_key, response_data, end_date=end_date)
    return Response(response_data)
"""

import os
from datetime import date
from typing import Any, Optional

from api.redis_keys import (
    API_CACHE_EXPIRE_CURRENT,
    API_CACHE_EXPIRE_HISTORICAL,
    API_CACHE_EXPIRE_STATS,
    WARMUP_STATUS_TTL,
    get_api_cache_key,
    get_warmup_status_key,
)
from core.services.cache_stats import record_cache_access
from django.core.cache import cache
from django.utils import timezone
from loguru import logger


class ResponseCacheService:
    """
    Centralized service for caching API view responses.

    Provides:
    - Deterministic key generation (via redis_keys.py)
    - Smart TTL based on whether data is historical or current
    - get/set with automatic TTL selection
    - Cache invalidation by namespace
    """

    # Expose constants for direct access if needed
    EXPIRE_HISTORICAL = API_CACHE_EXPIRE_HISTORICAL  # 24h
    EXPIRE_CURRENT = API_CACHE_EXPIRE_CURRENT  # 5min
    EXPIRE_STATS = API_CACHE_EXPIRE_STATS  # 10min

    # Stale-while-revalidate backup: analytics invalidations copy the old
    # values here so requests keep getting 200s while warmup recomputes the
    # primaries; ``set()`` clears the backup as soon as a fresh value lands.
    # The backup must outlive the slowest post-import tail (the nightly daily
    # tail re-warms 4 windows × 7 views).  2 h default, env-overridable.
    STALE_PREFIX = "api_cache_stale:"
    STALE_BACKUP_TTL = int(
        os.environ.get("API_CACHE_STALE_BACKUP_TTL", str(60 * 60 * 2))
    )

    @classmethod
    def _stale_key(cls, cache_key: str) -> str:
        if cache_key.startswith("api_cache:"):
            return cls.STALE_PREFIX + cache_key[len("api_cache:") :]
        return cls.STALE_PREFIX + cache_key

    @staticmethod
    def build_key(view_name: str, **params) -> str:
        """
        Build a deterministic cache key for a view response.

        Args:
            view_name: Short view identifier (e.g., "top_pairs", "org_top_recipients")
            **params: Query parameters that affect the response

        Returns:
            Redis key string
        """
        return get_api_cache_key(view_name, **params)

    @staticmethod
    def get(cache_key: str) -> Optional[Any]:
        """
        Retrieve a cached response.

        Args:
            cache_key: Key from build_key()

        Returns:
            Cached data dict, or None on cache miss
        """
        try:
            value = cache.get(cache_key)
        except Exception:
            # A cache backend failure should not take down the request: log the
            # exception and fall through as a miss so the view computes the data
            # synchronously.
            logger.exception(
                f"[ResponseCache GET] Cache lookup failed | key={cache_key}"
            )
            record_cache_access(cache_key, hit=False)
            return None

        record_cache_access(cache_key, hit=value is not None)
        return value

    @staticmethod
    def get_stale(cache_key: str) -> Optional[Any]:
        """Return the stale backup value for an invalidated key, if any."""
        try:
            return cache.get(ResponseCacheService._stale_key(cache_key))
        except Exception:
            logger.exception(
                f"[ResponseCache GET STALE] Cache lookup failed | key={cache_key}"
            )
            return None

    @staticmethod
    def set(
        cache_key: str,
        data: Any,
        end_date: Optional[Any] = None,
        timeout: Optional[int] = None,
    ) -> None:
        """
        Store a response in cache with smart TTL.

        If end_date is provided, automatically selects TTL:
        - Historical data (end_date < today): 24 hours
        - Current data (end_date >= today): 5 minutes

        If timeout is provided explicitly, it overrides the smart TTL.

        Args:
            cache_key: Key from build_key()
            data: Response data to cache
            end_date: End date of the query range (for smart TTL)
            timeout: Override TTL in seconds
        """
        if timeout is not None:
            effective_timeout = timeout
            timeout_source = "explicit"
        elif end_date is not None:
            effective_timeout = ResponseCacheService._compute_timeout(end_date)
            timeout_source = "computed from end_date"
        else:
            # Default to current TTL if no info provided
            effective_timeout = API_CACHE_EXPIRE_CURRENT
            timeout_source = "default (current)"

        cache.set(cache_key, data, effective_timeout)
        # A fresh primary value supersedes any stale-while-revalidate backup.
        try:
            cache.delete(ResponseCacheService._stale_key(cache_key))
        except Exception:
            logger.warning(
                f"[ResponseCache SET] failed to clear stale backup | key={cache_key}"
            )

        # Individual SETs are debug-level detail: callers that write many keys
        # (e.g. paginated warmup) emit a single centralized summary instead.
        logger.debug(
            f"[ResponseCache SET] key={cache_key} | "
            f"TTL={effective_timeout}s ({effective_timeout//60}m) | "
            f"source={timeout_source} | "
            f"end_date={end_date}"
        )

    @staticmethod
    def _compute_timeout(end_date) -> int:
        """
        Determine cache timeout based on whether the date range is historical.

        Historical data (end_date in the past) won't change → 24h cache.
        Data including today may still be updated → 5min cache.

        Args:
            end_date: datetime or date object representing the query's end date

        Returns:
            Timeout in seconds
        """
        today = timezone.localdate()
        end_date_only = end_date.date() if hasattr(end_date, "date") else end_date

        if end_date_only < today:
            timeout = API_CACHE_EXPIRE_HISTORICAL
            reason = "historical (end_date < today)"
        else:
            timeout = API_CACHE_EXPIRE_CURRENT
            reason = "current (end_date >= today)"

        logger.debug(
            f"[TTL Computation] end_date={end_date_only} vs today={today} → "
            f"{timeout}s ({timeout//60}m) because {reason}"
        )

        return timeout

    @staticmethod
    def _delete_keys(pattern: str, key_fragment: str, label: str) -> int:
        """
        Delete all cache keys matching a glob pattern.

        Uses delete_pattern when available (django-redis); falls back to
        iterating the internal dict for backends like LocMemCache.

        Args:
            pattern: Redis glob pattern (e.g. "*api_cache:da:browse*").
            key_fragment: Substring used for the LocMem fallback match.
            label: Human-readable label for logging.

        Returns:
            Number of keys deleted
        """
        from django.core.cache import cache

        try:
            count = cache.delete_pattern(pattern)
            if count > 0:
                logger.info(f"ResponseCache: invalidated {count} keys for {label}")
            return count
        except (AttributeError, NotImplementedError):
            # Backend doesn't support delete_pattern (e.g. LocMemCache).
            # Fall back to iterating the internal cache dict.
            cache_dict = getattr(cache, "_cache", None)
            if cache_dict is None:
                return 0
            keys_to_delete = [
                k for k in list(cache_dict.keys()) if key_fragment in str(k)
            ]
            for k in keys_to_delete:
                del cache_dict[k]
            if keys_to_delete:
                logger.info(
                    f"ResponseCache: invalidated {len(keys_to_delete)} keys "
                    f"for {label} (LocMem fallback)"
                )
            return len(keys_to_delete)
        except Exception as e:
            logger.warning(f"ResponseCache: invalidation failed for {label}: {e}")
            return 0

    @staticmethod
    def _iter_matching_keys(pattern: str, key_fragment: str):
        from django.core.cache import cache

        try:
            iterator = cache.iter_keys(pattern)
        except (AttributeError, NotImplementedError):
            cache_dict = getattr(cache, "_cache", None)
            if cache_dict is None:
                return
            for key in list(cache_dict.keys()):
                if key_fragment in str(key):
                    yield key
            return
        except Exception:
            logger.exception(f"ResponseCache: failed to scan keys {pattern}")
            return
        for key in iterator:
            yield key

    @classmethod
    def _backup_keys(cls, pattern: str, key_fragment: str, label: str) -> int:
        """Copy matching cache keys to the short-TTL stale namespace."""
        backed_up = 0
        for key in cls._iter_matching_keys(pattern, key_fragment):
            key_str = str(key)
            if key_str.startswith("warmup:") or key_str.startswith(cls.STALE_PREFIX):
                continue
            try:
                value = cache.get(key)
                if value is None:
                    continue
                cache.set(
                    cls._stale_key(key_str),
                    value,
                    cls.STALE_BACKUP_TTL,
                )
                backed_up += 1
            except Exception:
                logger.warning(f"ResponseCache: failed to back up stale key {key_str}")
        if backed_up:
            logger.info(
                f"ResponseCache: kept {backed_up} stale backup key(s) for {label}"
            )
        return backed_up

    @staticmethod
    def invalidate_prefix(view_name: str, *, keep_stale: bool = False) -> int:
        """
        Invalidate all cached responses for a specific view.

        With ``keep_stale=True`` the current values are copied to a short-TTL
        stale namespace first so requests can be served stale while warmup
        recomputes the primaries (avoids the invalidate→warm empty gap).

        Args:
            view_name: The view identifier used in build_key()
            keep_stale: keep a short-lived stale backup of the invalidated keys

        Returns:
            Number of keys deleted
        """
        pattern = f"*api_cache:da:{view_name}*"
        key_fragment = f":{view_name}:"
        if keep_stale:
            ResponseCacheService._backup_keys(
                pattern, key_fragment, f"view={view_name}"
            )
        return ResponseCacheService._delete_keys(
            pattern, key_fragment, f"view={view_name}"
        )

    @staticmethod
    def invalidate_browse_available_letters() -> int:
        """
        Invalidate the browse "available_letters" cache.

        These keys (browse:available_letters:<entity_type>) are populated by
        BrowseService._get_available_letters under a different namespace than
        the API response cache, so they are not covered by invalidate_prefix.
        """
        return ResponseCacheService._delete_keys(
            "browse:available_letters:*",
            "browse:available_letters:",
            "browse available_letters",
        )

    @staticmethod
    def invalidate_all() -> int:
        """
        Invalidate all API response caches.

        Returns:
            Number of keys deleted
        """
        from django.core.cache import cache

        try:
            count = cache.delete_pattern("*api_cache*")
            logger.info(f"ResponseCache: invalidated all ({count} keys)")
            return count
        except Exception as e:
            logger.warning(f"ResponseCache: full invalidation failed: {e}")
            return 0

    # ── Warmup status tracking (defer_on_miss) ─────────────────────────

    @staticmethod
    def get_warmup_status(cache_key: str) -> Optional[str]:
        """
        Check the warmup status for a cache key.

        Returns:
            "in_progress", "ready", or None (no warmup has been initiated)
        """
        status_key = get_warmup_status_key(cache_key)
        return cache.get(status_key)

    @staticmethod
    def set_warmup_status(
        cache_key: str, status: str, timeout: Optional[int] = None
    ) -> None:
        """
        Set the warmup status for a cache key.

        Args:
            cache_key: The standard API cache key
            status: "in_progress" or "ready"
            timeout: TTL in seconds (default: WARMUP_STATUS_TTL = 120s)
        """
        effective_timeout = timeout if timeout is not None else WARMUP_STATUS_TTL
        status_key = get_warmup_status_key(cache_key)
        cache.set(status_key, status, effective_timeout)
        logger.debug(
            f"[ResponseCache WARMUP] status={status} key={status_key} "
            f"ttl={effective_timeout}s"
        )

    @staticmethod
    def clear_warmup_status(cache_key: str) -> None:
        """
        Remove the warmup status key (typically after a successful warmup,
        the status becomes redundant once the data cache exists).
        """
        status_key = get_warmup_status_key(cache_key)
        cache.delete(status_key)
        logger.debug(f"[ResponseCache WARMUP] cleared status key={status_key}")


# Singleton instance for import convenience
response_cache = ResponseCacheService()
