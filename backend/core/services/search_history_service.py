"""
Search History Service

Redis-based service for tracking and retrieving personal search history.
Provides fast access to recent searches for both authenticated users and anonymous IPs.

Benefits over DB-only approach:
- Ultra-fast retrieval for autocomplete/suggestions
- Automatic expiration (90 days)
- Sorted list with timestamps
- Deduplication of searches
- Privacy-friendly (can be cleared on demand)

Architecture:
- Redis Sorted Set per user/IP: stores query + metadata as JSON
- Score = timestamp (for chronological ordering)
- Automatically expires after 90 days
- Complements SearchAnalytics model (which persists all searches)
"""

import json
import time
from typing import Any, Dict, List, Optional

from django_redis import get_redis_connection
from loguru import logger

from api.redis_keys import (
    SEARCH_HISTORY_EXPIRE,
    get_anon_search_history_key,
    get_ip_search_history_key,
    get_user_search_history_key,
)
from api.utils.search_history import (
    MAX_ENTRIES,
    MAX_ENTRY_BYTES,
    MAX_QUERY_LENGTH,
    MAX_RESULT_ID_LENGTH,
    MAX_RESULT_NAME_LENGTH,
    MAX_RESULT_TYPE_LENGTH,
    MAX_RESULT_URL_LENGTH,
    is_valid_result_url,
)
from core.services.feature_flag_service import feature_flags


class SearchHistoryService:
    """
    Manages personal search history using Redis Sorted Sets.

    Data structure:
    - Key: search_history:user:<user_id> or search_history:ip:<ip>
    - Type: Sorted Set (ZADD, ZRANGE, ZREVRANGE)
    - Member: JSON string with query and metadata
    - Score: Unix timestamp

    Example usage:
        service = SearchHistoryService()

        # Track a search
        service.track_search(
            query="Δημοτικό Συμβούλιο",
            user_id=123,
            results_count=45,
            search_types=['organization', 'signer']
        )

        # Get recent searches
        history = service.get_user_history(user_id=123, limit=10)

        # Get unique queries for autocomplete
        recent_queries = service.get_recent_queries(user_id=123, limit=5)
    """

    def __init__(self):
        """Initialize Redis connection using Django's connection pool"""
        # Use default cache connection (DB 1)
        self.redis_client = get_redis_connection("default")
        logger.debug("SearchHistoryService initialized with Redis connection pool")

    def track_search(
        self,
        query: str,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        results_count: Optional[int] = None,
        search_types: Optional[List[str]] = None,
        entity_type: Optional[str] = None,
        filters_applied: Optional[Dict[str, Any]] = None,
        is_selection: bool = False,
        selected_item_id: Optional[str] = None,
        selected_item_name: Optional[str] = None,
        selected_item_url: Optional[str] = None,
        anon_id: Optional[str] = None,
    ) -> bool:
        """
        Track a search in Redis history.

        Args:
            query: The search query string
            user_id: User ID (authenticated scope)
            ip_address: Deprecated; ignored (no IP-scoped buckets are written)
            results_count: Number of results returned
            search_types: Types of entities searched (e.g., ['organization', 'signer'])
            entity_type: Primary entity type searched
            filters_applied: Any filters applied to the search
            is_selection: Whether this is a user selection/click (vs just typing)
            selected_item_id: ID of the selected item (for selections)
            selected_item_name: Name/title of the selected item (for selections)
            selected_item_url: URL path of the selected item (for selections)
            anon_id: Signed anonymous session id (anonymous scope)

        Returns:
            True if successfully tracked, False otherwise
        """
        # Check recording mode from feature flag
        recording_mode = feature_flags.get_value(
            "SEARCH_HISTORY_RECORDING_MODE", default="filtered"
        )

        # Handle 'none' mode - don't record anything
        if recording_mode == "none":
            logger.debug("Search history recording disabled (mode=none)")
            return False

        # Handle 'selections_only' mode - only record when user clicks/selects
        if recording_mode == "selections_only" and not is_selection:
            logger.debug(
                "Skipping search recording - selections_only mode requires is_selection=True"
            )
            return False

        if not isinstance(query, str) or not query.strip():
            return False
        query = query.strip()
        if len(query) > MAX_QUERY_LENGTH:
            return False

        if is_selection:
            if selected_item_id is not None and (
                not isinstance(selected_item_id, str)
                or len(selected_item_id) > MAX_RESULT_ID_LENGTH
            ):
                return False
            if selected_item_name is not None and (
                not isinstance(selected_item_name, str)
                or len(selected_item_name) > MAX_RESULT_NAME_LENGTH
            ):
                return False
            if selected_item_url is not None and (
                not isinstance(selected_item_url, str)
                or len(selected_item_url) > MAX_RESULT_URL_LENGTH
                or not is_valid_result_url(selected_item_url)
            ):
                return False
            if entity_type is not None and (
                not isinstance(entity_type, str)
                or len(entity_type) > MAX_RESULT_TYPE_LENGTH
            ):
                return False

        normalized_query = query.lower()
        timestamp = time.time()

        # Build metadata
        metadata = {
            "query": query.strip(),  # Keep original casing
            "normalized_query": normalized_query,
            "timestamp": timestamp,
            "is_selection": is_selection,  # Flag to distinguish clicks from typing
        }

        if results_count is not None:
            metadata["results_count"] = results_count
        if search_types:
            metadata["search_types"] = search_types
        if entity_type:
            metadata["entity_type"] = entity_type
        if filters_applied:
            metadata["filters_applied"] = filters_applied

        # Add selection-specific metadata
        if is_selection:
            if selected_item_id:
                metadata["selected_item_id"] = selected_item_id
            if selected_item_name:
                metadata["selected_item_name"] = selected_item_name
            if selected_item_url:
                metadata["selected_item_url"] = selected_item_url

        # Get recording mode to pass to _add_to_history
        recording_mode = feature_flags.get_value(
            "SEARCH_HISTORY_RECORDING_MODE", default="filtered"
        )

        if user_id:
            key = get_user_search_history_key(user_id)
        elif anon_id:
            key = get_anon_search_history_key(anon_id)
        else:
            return False

        return self._add_to_history(
            key=key,
            query=normalized_query,
            metadata=metadata,
            timestamp=timestamp,
            recording_mode=recording_mode,
        )

    def _add_to_history(
        self,
        key: str,
        query: str,
        metadata: Dict[str, Any],
        timestamp: float,
        recording_mode: str = "filtered",
    ) -> bool:
        """
        Add a search to a Redis sorted set with configurable filtering.

        Filtering rules (based on recording_mode):
        - 'filtered' (default): Don't track queries < 2 characters, skip duplicates within 5 seconds
        - 'all': Record everything, no filtering
        """
        try:
            # Apply filters based on recording_mode
            if recording_mode == "filtered":
                # Filter 1: Ignore very short queries (typing noise)
                if len(query.strip()) < 2:
                    logger.debug(f"Skipping short query '{query}' (< 2 chars)")
                    return False

                # Filter 2: Check for recent duplicate (same query in last 5 seconds)
                # Get the most recent entry for this normalized query
                recent_entries = self.redis_client.zrevrangebyscore(
                    key, "+inf", timestamp - 5, start=0, num=10  # Last 5 seconds
                )

                for entry_bytes in recent_entries:
                    try:
                        entry_data = json.loads(entry_bytes.decode("utf-8"))
                        if entry_data.get("normalized_query") == query:
                            # Same query was searched within last 5 seconds - skip
                            logger.debug(
                                f"Skipping duplicate query '{query}' "
                                f"(searched {timestamp - entry_data.get('timestamp', 0):.1f}s ago)"
                            )
                            return False
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        continue
            # For 'all' mode: no filtering, record everything

            # Serialize metadata
            member = json.dumps(metadata)
            if len(member.encode("utf-8")) > MAX_ENTRY_BYTES:
                logger.warning("Skipping oversized search history entry")
                return False

            # Add to sorted set (score = timestamp)
            self.redis_client.zadd(key, {member: timestamp})

            # Set expiration on the key
            self.redis_client.expire(key, SEARCH_HISTORY_EXPIRE)

            # Trim to keep only the most recent entries (bounded bytes per key)
            self.redis_client.zremrangebyrank(key, 0, -(MAX_ENTRIES + 1))

            logger.debug(f"[OK] Tracked search '{query}' in {key}")
            return True

        except Exception as e:
            logger.error(f"Failed to track search in {key}: {e}")
            return False

    def get_user_history(
        self, user_id: int, limit: int = 20, offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Get a user's search history (most recent first).

        Args:
            user_id: User ID
            limit: Maximum number of results
            offset: Offset for pagination

        Returns:
            List of search metadata dicts, sorted by timestamp (newest first)
        """
        key = get_user_search_history_key(user_id)
        return self._get_history(key, limit, offset)

    def get_anon_history(
        self, anon_id: str, limit: int = 20, offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Get a signed anonymous session's search history."""
        key = get_anon_search_history_key(anon_id)
        return self._get_history(key, limit, offset)

    def _get_history(self, key: str, limit: int, offset: int) -> List[Dict[str, Any]]:
        """
        Retrieve history from a Redis sorted set.

        Returns most recent searches first (reverse chronological order).
        """
        try:
            # ZREVRANGE: get members in reverse order (highest score first)
            # withscores=True returns (member, score) tuples
            start = offset
            end = offset + limit - 1

            members = self.redis_client.zrevrange(key, start, end, withscores=True)

            history = []
            for member_bytes, score in members:
                try:
                    metadata = json.loads(member_bytes.decode("utf-8"))
                    # Score is the timestamp
                    if "timestamp" not in metadata:
                        metadata["timestamp"] = score
                    history.append(metadata)
                except (json.JSONDecodeError, UnicodeDecodeError) as e:
                    logger.warning(f"Failed to decode history entry: {e}")
                    continue

            return history

        except Exception as e:
            logger.error(f"Failed to retrieve history from {key}: {e}")
            return []

    def get_recent_queries(
        self,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        limit: int = 10,
        unique: bool = True,
        anon_id: Optional[str] = None,
    ) -> List[str]:
        """Get recent query strings for a single caller scope."""
        if user_id:
            history = self.get_user_history(user_id, limit=limit * 2)
        elif anon_id:
            history = self.get_anon_history(anon_id, limit=limit * 2)
        else:
            history = []

        # Extract queries
        queries = [item.get("query", "") for item in history if item.get("query")]

        # Deduplicate while preserving order
        if unique:
            seen = set()
            unique_queries = []
            for q in queries:
                normalized = q.lower()
                if normalized not in seen:
                    seen.add(normalized)
                    unique_queries.append(q)
            queries = unique_queries

        return queries[:limit]

    def get_recently_visited(
        self,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        limit: int = 10,
        unique: bool = True,
        anon_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Get recently visited items for a single caller scope."""
        history = []

        # Fetch more items than needed to ensure we have enough after filtering
        fetch_limit = limit * 5

        if user_id:
            history = self.get_user_history(user_id, limit=fetch_limit)
        elif anon_id:
            history = self.get_anon_history(anon_id, limit=fetch_limit)

        history.sort(key=lambda x: x.get("timestamp", 0), reverse=True)

        # Filter to only selections (clicks)
        visited = [
            item
            for item in history
            if item.get("is_selection", False) and item.get("selected_item_id")
        ]

        # Deduplicate while preserving order (most recent occurrence wins)
        if unique:
            seen = set()
            unique_visited = []
            for item in visited:
                # Use entity_type + selected_item_id as unique key
                item_key = (
                    f"{item.get('entity_type', '')}:{item.get('selected_item_id', '')}"
                )
                if item_key not in seen:
                    seen.add(item_key)
                    unique_visited.append(item)
            visited = unique_visited

        # Enrich items with entity details if missing
        enriched_visited = self._enrich_visited_items(visited)

        return enriched_visited[:limit]

    def _enrich_visited_items(
        self, visited: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Enrich visited items with entity details (name, URL) if missing.

        This handles cases where:
        - Data was tracked before name/URL fields were added
        - The frontend didn't send name/URL when tracking
        - Name/URL were empty strings

        For each item, if selected_item_name or selected_item_url is missing,
        we look up the entity from the database and populate these fields.

        Args:
            visited: List of visited item dicts

        Returns:
            List of enriched visited item dicts
        """
        from core.models import Organization, Signer, Unit

        enriched = []

        for item in visited:
            if "selected_item_url" in item and not is_valid_result_url(
                item.get("selected_item_url")
            ):
                item.pop("selected_item_url", None)
            if "selected_item_name" in item and (
                not isinstance(item.get("selected_item_name"), str)
                or len(item.get("selected_item_name")) > MAX_RESULT_NAME_LENGTH
            ):
                item.pop("selected_item_name", None)

            # Check if enrichment is needed
            has_name = bool(item.get("selected_item_name"))
            has_url = bool(item.get("selected_item_url"))

            if has_name and has_url:
                # Already has all needed fields
                enriched.append(item)
                continue

            # Need to enrich - look up entity
            entity_type = item.get("entity_type")
            entity_id = item.get("selected_item_id")

            if not entity_type or not entity_id:
                # Can't enrich without these
                enriched.append(item)
                continue

            try:
                # Look up entity based on type
                entity_name = None
                entity_url = None

                if entity_type == "organization":
                    try:
                        org = Organization.objects.get(uid=entity_id)
                        entity_name = org.label
                        entity_url = f"/entity/organization/{entity_id}"
                    except Organization.DoesNotExist:
                        logger.warning(
                            f"Organization {entity_id} not found for enrichment"
                        )

                elif entity_type == "unit":
                    try:
                        unit = Unit.objects.get(uid=entity_id)
                        entity_name = unit.label
                        entity_url = f"/entity/unit/{entity_id}"
                    except Unit.DoesNotExist:
                        logger.warning(f"Unit {entity_id} not found for enrichment")

                elif entity_type == "signer":
                    try:
                        signer = Signer.objects.get(uid=entity_id)
                        entity_name = f"{signer.first_name} {signer.last_name}"
                        entity_url = f"/entity/signer/{entity_id}"
                    except Signer.DoesNotExist:
                        logger.warning(f"Signer {entity_id} not found for enrichment")

                # Add enriched fields if found
                if entity_name and not has_name:
                    item["selected_item_name"] = entity_name
                if entity_url and not has_url:
                    item["selected_item_url"] = entity_url

                enriched.append(item)

            except Exception as e:
                logger.error(f"Error enriching item {entity_type}:{entity_id}: {e}")
                # Keep item even if enrichment fails
                enriched.append(item)

        return enriched

    def _delete_timestamp_from_key(self, key: str, item_timestamp: float) -> bool:
        deleted = False
        members = self.redis_client.zrangebyscore(key, item_timestamp, item_timestamp)
        for member_bytes in members:
            try:
                member = member_bytes.decode("utf-8")
                self.redis_client.zrem(key, member)
                deleted = True
            except (UnicodeDecodeError, Exception) as e:
                logger.warning(f"Failed to delete item from {key}: {e}")
                continue
        return deleted

    def delete_single_item(
        self,
        item_timestamp: float,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        anon_id: Optional[str] = None,
    ) -> bool:
        """Delete a single item from every scope owned by the caller."""
        try:
            keys = []
            if user_id:
                keys.append(get_user_search_history_key(user_id))
            if anon_id:
                keys.append(get_anon_search_history_key(anon_id))
            if ip_address:
                keys.append(get_ip_search_history_key(ip_address))

            deleted = False
            for key in keys:
                deleted = (
                    self._delete_timestamp_from_key(key, item_timestamp) or deleted
                )
            return deleted

        except Exception as e:
            logger.error(f"Failed to delete single history item: {e}")
            return False

    def clear_user_history(self, user_id: int) -> bool:
        """Clear all search history for a user (privacy feature)."""
        return self.clear_history_for_caller(user_id=user_id)

    def clear_anon_history(self, anon_id: str) -> bool:
        """Clear all search history for a signed anonymous session."""
        return self.clear_history_for_caller(anon_id=anon_id)

    def clear_ip_history(self, ip_address: str) -> bool:
        """Delete a legacy IP-scoped bucket."""
        return self.clear_history_for_caller(ip_address=ip_address)

    def clear_history_for_caller(
        self,
        user_id: Optional[int] = None,
        anon_id: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> bool:
        """Clear every search-history scope associated with the caller."""
        keys = []
        if user_id:
            keys.append(get_user_search_history_key(user_id))
        if anon_id:
            keys.append(get_anon_search_history_key(anon_id))
        if ip_address:
            keys.append(get_ip_search_history_key(ip_address))
        if not keys:
            return True
        try:
            self.redis_client.delete(*keys)
            logger.info("Cleared search history for caller scope")
            return True
        except Exception as e:
            logger.error(f"Failed to clear history for caller: {e}")
            return False

    def get_history_stats(
        self,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        anon_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Get statistics for a single caller scope."""
        if user_id:
            history = self.get_user_history(user_id, limit=100)
        elif anon_id:
            history = self.get_anon_history(anon_id, limit=100)
        else:
            history = []

        if not history:
            return {
                "total_searches": 0,
                "unique_queries": 0,
                "date_range": None,
                "top_search_types": [],
            }

        # Calculate stats
        from collections import Counter

        unique_queries = set(item.get("normalized_query", "") for item in history)
        timestamps = [
            item.get("timestamp", 0) for item in history if item.get("timestamp")
        ]

        search_types_counter = Counter()
        for item in history:
            types = item.get("search_types", [])
            if isinstance(types, list):
                search_types_counter.update(types)

        return {
            "total_searches": len(history),
            "unique_queries": len(unique_queries),
            "date_range": {
                "earliest": min(timestamps) if timestamps else None,
                "latest": max(timestamps) if timestamps else None,
            },
            "top_search_types": search_types_counter.most_common(5),
        }
