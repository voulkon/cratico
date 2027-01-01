"""
Central registry of Redis keys used throughout the application.
"""

import hashlib

# Key namespaces
STATS_NS = "stats"
RATELIMIT_NS = "ratelimit"
IMPORT_CHUNKS_NS = "import"  # Import decision chunks namespace
IMPORT_JOB_QUEUE_NS = "import_job_queue"  # Import job queue namespace

# Stats keys
TOTAL_REQUESTS = f"{STATS_NS}:total_requests"
UNIQUE_IPS = f"{STATS_NS}:unique_ips"
HOURLY_STATS = f"{STATS_NS}:hourly"
DAILY_STATS = f"{STATS_NS}:daily"
ENDPOINT_PREFIX = f"{STATS_NS}:endpoint:"
METHOD_PREFIX = f"{STATS_NS}:method:"
USER_AGENTS = f"{STATS_NS}:user_agents"

# IP tracking keys (for user journey analysis)
IP_ENDPOINTS_PREFIX = f"{STATS_NS}:ip:"  # stats:ip:<ip>:endpoints
ENDPOINT_IPS_PREFIX = f"{STATS_NS}:endpoint_ips:"  # stats:endpoint_ips:<endpoint>

# Rate limit keys
USER_RATELIMIT_PREFIX = f"{RATELIMIT_NS}:user:"
IP_RATELIMIT_PREFIX = f"{RATELIMIT_NS}:ip:"

# Import decision chunks keys
IMPORT_CHUNK_PREFIX = f"{IMPORT_CHUNKS_NS}:chunk:"  # import:chunk:<job_id>_chunk_<n>
IMPORT_JOB_METADATA_PREFIX = f"{IMPORT_CHUNKS_NS}:job:"  # import:job:<job_id>
IMPORT_PROGRESS_PREFIX = (
    f"{IMPORT_CHUNKS_NS}:progress:"  # import:progress:<job_id>:<milestone>
)
# Per-chunk accounting hash: field=chunk_index, value=completed|failed.
# Makes chunk completion idempotent (a redelivered task is a no-op) and lets
# the watchdog distinguish "already accounted for" from "payload lost".
IMPORT_CHUNK_STATE_PREFIX = (
    f"{IMPORT_CHUNKS_NS}:chunk_state:"  # import:chunk_state:<job_id>
)
# Per-chunk dispatch hash: field=chunk_index, value=dispatched_at_epoch.
# Separate from terminal state so an in-flight chunk is not redelivered
# until its lease expires, while never-dispatched/past-lease chunks are.
IMPORT_CHUNK_DISPATCH_PREFIX = (
    f"{IMPORT_CHUNKS_NS}:chunk_dispatch:"  # import:chunk_dispatch:<job_id>
)

#  Import job queue keys
IMPORT_JOB_QUEUE_PENDING = f"{IMPORT_JOB_QUEUE_NS}:pending"
IMPORT_JOB_QUEUE_ACTIVE = f"{IMPORT_JOB_QUEUE_NS}:active"
IMPORT_JOB_QUEUE_LOCK = f"{IMPORT_JOB_QUEUE_NS}:lock"
IMPORT_JOB_QUEUE_SETTINGS = (
    f"{IMPORT_JOB_QUEUE_NS}:settings"  # persisted runtime overrides
)

# Default expiration times (in seconds)
STATS_EXPIRE = 60 * 60 * 24 * 30  # 30 days

# Bounds for Redis analytics structures (prevent unauthenticated growth)
STATS_MAX_UNIQUE_IPS = 10_000
STATS_MAX_IPS_PER_ENDPOINT = 5_000
STATS_MAX_ENDPOINTS_PER_IP = 200
STATS_MAX_USER_AGENTS = 200
STATS_USER_AGENT_MAX_LENGTH = 256
STATS_HOURLY_RETENTION_HOURS = 24 * 30  # 30 days of hourly buckets
STATS_DAILY_RETENTION_DAYS = 30
STATS_QUERY_LOGS_MAX_ENTRIES = 1_000
STATS_QUERY_LOG_MAX_PARAMS = 50
STATS_QUERY_LOG_MAX_VALUE_LENGTH = 256
RATELIMIT_EXPIRE = 60 * 60 * 24  # 24 hours
IMPORT_CHUNKS_EXPIRE = (
    60 * 60 * 24 * 3
)  # 72 hours (3 days) - allows for queued jobs and slow processing

# AFM Fetch Locking (distributed lock for company data fetching)
AFM_FETCH_LOCK_PREFIX = "afm_fetch_lock:"
AFM_FETCH_LOCK_TIMEOUT = 60 * 45  # 45 minutes lock timeout

# AFM Fetch Queue (priority-based queue for company data fetching)
AFM_FETCH_QUEUE_NS = "afm_fetch_queue"
AFM_FETCH_QUEUE_PENDING = (
    f"{AFM_FETCH_QUEUE_NS}:pending"  # Sorted set (score = priority)
)
AFM_FETCH_QUEUE_ACTIVE = f"{AFM_FETCH_QUEUE_NS}:active"  # Set of AFMs being processed
AFM_FETCH_QUEUE_FETCHED = (
    f"{AFM_FETCH_QUEUE_NS}:fetched"  # Set of successfully fetched AFMs
)
AFM_FETCH_QUEUE_FAILED = f"{AFM_FETCH_QUEUE_NS}:failed"  # Set of failed AFMs
AFM_FETCH_QUEUE_IGNORED = f"{AFM_FETCH_QUEUE_NS}:ignored"  # Set of AFMs below threshold
AFM_FETCH_QUEUE_LOCK = f"{AFM_FETCH_QUEUE_NS}:lock"  # Global queue processing lock
AFM_FETCH_QUEUE_STATS = f"{AFM_FETCH_QUEUE_NS}:stats"  # Hash of queue statistics

# Decision AI Processing Queue (user-triggered document extraction + AI summarization)
DECISION_AI_QUEUE_NS = "decision_ai_queue"
DECISION_AI_QUEUE_PENDING = f"{DECISION_AI_QUEUE_NS}:pending"  # Set of decision IDs
DECISION_AI_QUEUE_ACTIVE = f"{DECISION_AI_QUEUE_NS}:active"  # Set being processed
DECISION_AI_QUEUE_COMPLETED = f"{DECISION_AI_QUEUE_NS}:completed"  # Set of completed
DECISION_AI_QUEUE_FAILED = f"{DECISION_AI_QUEUE_NS}:failed"  # Set of failed
DECISION_AI_QUEUE_LOCK = f"{DECISION_AI_QUEUE_NS}:lock"  # Global processing lock
DECISION_AI_QUEUE_STATS = f"{DECISION_AI_QUEUE_NS}:stats"  # Hash of statistics
DECISION_AI_QUEUE_MAX_CONCURRENT = 2  # Max concurrent AI processing jobs

# Redis key for per-decision metadata (user_id, provider, etc.)
META_KEY_PREFIX = "decision_ai_queue:meta"

# Search History (personal search tracking)
SEARCH_HISTORY_NS = "search_history"
SEARCH_HISTORY_USER_PREFIX = (
    f"{SEARCH_HISTORY_NS}:user:"  # search_history:user:<user_id>
)
SEARCH_HISTORY_ANON_PREFIX = (
    f"{SEARCH_HISTORY_NS}:anon:"  # search_history:anon:<sha256(anon_id)>
)
SEARCH_HISTORY_IP_PREFIX = f"{SEARCH_HISTORY_NS}:ip:"  # legacy, read-only cleanup
SEARCH_HISTORY_EXPIRE = 60 * 60 * 24 * 90  # 90 days (recent searches)

PREREQUISITE_CHECK_CACHE_PREFIX = "prerequisite:postgres_fts"
PREREQUISITE_CHECK_CACHE_MIGRATION = f"{PREREQUISITE_CHECK_CACHE_PREFIX}:migration"
# Scope-specific keys: ":entity" and ":document" are appended at runtime.
# (Keys without a scope suffix are legacy and no longer written.)
PREREQUISITE_CHECK_CACHE_BACKFILL_STATUS_PREFIX = (
    f"{PREREQUISITE_CHECK_CACHE_PREFIX}:backfill_status"
)
PREREQUISITE_CHECK_CACHE_FULL_CHECK_PREFIX = (
    f"{PREREQUISITE_CHECK_CACHE_PREFIX}:full_check"
)

# API Response Cache (cached view responses for expensive queries)
API_CACHE_NS = "api_cache"
API_CACHE_DA_PREFIX = f"{API_CACHE_NS}:da:"  # api_cache:da:<view>:<params>
API_CACHE_EXPIRE_HISTORICAL = 60 * 60 * 24  # 24 hours (past data won't change)
API_CACHE_EXPIRE_CURRENT = 60 * 5  # 5 minutes (current data may update)
API_CACHE_EXPIRE_STATS = 60 * 10  # 10 minutes (stats change slowly)

# Query params that change the unified endpoint's aggregate projections
# (date_range, decision_types).  Shared by the @cached_view on
# decisions_unified_api and warm_unified_window so a pre-warmed key always
# matches the key the view looks up.
UNIFIED_AGGREGATE_CACHE_PARAMS = (
    "source",
    "view",
    "start_date",
    "end_date",
    "entity_type",
    "entity_id",
    "direct_assignments_only",
    "q",
    "decision_types",
    "organization_ids",
    "min_amount",
    "max_amount",
    "status",
)

# Warmup status tracking (defer_on_miss)
WARMUP_STATUS_PREFIX = "warmup:"
WARMUP_STATUS_TTL = 120  # 2 min — if warmup takes longer, something is wrong

# Operational-day data anchor (public /api/system/data-anchor/)
DATA_ANCHOR_CACHE_NS = "api:data_anchor"
DATA_ANCHOR_LATEST_PUBLISH_DATE_KEY = (
    f"{DATA_ANCHOR_CACHE_NS}:latest_publish_date"
)
DATA_ANCHOR_LATEST_PUBLISH_DATE_TTL = 60  # seconds

# Quiet-window maintenance sentinels (once-per-day/per-night guards)
MAINTENANCE_SENTINEL_PREFIX = "maintenance:"
MAINTENANCE_ROLLOVER_PREFIX = (
    f"{MAINTENANCE_SENTINEL_PREFIX}rollover:"  # maintenance:rollover:<anchor_date>
)
MAINTENANCE_NIGHTLY_PREFIX = (
    f"{MAINTENANCE_SENTINEL_PREFIX}nightly:"  # maintenance:nightly:<night_date>
)

FEATURE_FLAG_PREFIX = "feature_flag"

# DRF token authentication cache (token hash -> resolved (user, token) pair)
TOKEN_AUTH_NS = "auth"
TOKEN_AUTH_TOKEN_PREFIX = f"{TOKEN_AUTH_NS}:token:"  # auth:token:<sha256>
TOKEN_AUTH_CACHE_TTL = 60  # seconds; short so is_active/deletions stay bounded

# Legal documents API (cached defaults/responses)
LEGAL_DOCS_CACHE_NS = "legal_docs"
LEGAL_DOCS_CACHE_TTL = 60 * 5


def get_legal_docs_cache_key(language: str, doc_type: str = "") -> str:
    """Redis key for a cached legal-documents response."""
    return f"{LEGAL_DOCS_CACHE_NS}:{language}:{doc_type or 'list'}"


# Browse API (alphabetical entity browsing)
BROWSE_NS = "browse"
BROWSE_AVAILABLE_LETTERS_PREFIX = (
    f"{BROWSE_NS}:available_letters:"  # browse:available_letters:<entity_type>
)
BROWSE_CACHE_TIMEOUT = 300  # 5 minutes

# ── Security / Threat Detection ──────────────────────────────────────
SECURITY_NS = "security"
# Per-IP velocity counters (sliding 60s window via TTL)
SECURITY_VELOCITY_PREFIX = f"{SECURITY_NS}:velocity:"  # security:velocity:<ip>
SECURITY_VELOCITY_WINDOW = 60  # seconds — rolling window for velocity check
# Per-IP security-event strike counter (rolling 1h window)
SECURITY_STRIKES_PREFIX = f"{SECURITY_NS}:strikes:"  # security:strikes:<ip>
SECURITY_STRIKES_WINDOW = 60 * 60  # 1 hour
# Per-IP 4xx/5xx error counters (rolling 5min window)
SECURITY_ERRORS_PREFIX = f"{SECURITY_NS}:errors:"  # security:errors:<ip>
SECURITY_ERRORS_WINDOW = 60 * 5  # 5 minutes
# Banned IPs (Redis set with TTL per member via ZADD with score=ban_expiry_ts)
SECURITY_BANNED_SET = f"{SECURITY_NS}:banned"  # sorted set: score = expiry timestamp
# Flagged IPs under forensic observation (sorted set: score = expiry timestamp)
SECURITY_FLAGGED_SET = f"{SECURITY_NS}:flagged"  # ZSET, score = expiry ts
SECURITY_FLAGGED_WINDOW = 60 * 60  # 1 hour forensic capture window
# Per-IP distinct-endpoint counter (rolling 5min window) for scan detection
SECURITY_SCAN_PREFIX = f"{SECURITY_NS}:scan:"  # security:scan:<ip> (set of endpoints)
SECURITY_SCAN_WINDOW = 60 * 5  # 5 minutes

# Number of decisions with an amount problem (corrected OR flagged as a
# non-monetary value).  v2: broadened from "corrected only" to include
# AFM/KAE-flagged rows, so the pool also covers decisions whose real amount
# could not be recovered.
ADMIN_FEEDBACK_POOL_AMOUNT_ISSUE_DECISIONS_KEY = (
    "admin:feedback_pool:amount_issue_decisions:v2"
)


def get_velocity_key(ip: str) -> str:
    """Redis key for per-IP request velocity (rolling window)."""
    return f"{SECURITY_VELOCITY_PREFIX}{ip}"


def get_strikes_key(ip: str) -> str:
    """Redis key for per-IP security-event strike counter."""
    return f"{SECURITY_STRIKES_PREFIX}{ip}"


def get_errors_key(ip: str) -> str:
    """Redis key for per-IP 4xx/5xx error counter."""
    return f"{SECURITY_ERRORS_PREFIX}{ip}"


def get_scan_key(ip: str) -> str:
    """Redis key for per-IP distinct-endpoint set (scan detection)."""
    return f"{SECURITY_SCAN_PREFIX}{ip}"


def get_endpoint_key(endpoint):
    """Get the Redis key for endpoint stats"""
    return f"{ENDPOINT_PREFIX}{endpoint}"


def get_method_key(method):
    """Get the Redis key for HTTP method stats"""
    return f"{METHOD_PREFIX}{method}"


def get_user_ratelimit_key(user_id):
    """Get the Redis key for user rate limiting"""
    return f"{USER_RATELIMIT_PREFIX}{user_id}"


def get_ip_ratelimit_key(ip):
    """Get the Redis key for IP rate limiting"""
    return f"{IP_RATELIMIT_PREFIX}{ip}"


def get_ip_endpoints_key(ip: str) -> str:
    """Generate Redis key for tracking endpoints visited by an IP"""
    return f"{IP_ENDPOINTS_PREFIX}{ip}:endpoints"


def get_endpoint_ips_key(endpoint: str) -> str:
    """Generate Redis key for tracking IPs that visited an endpoint"""
    return f"{ENDPOINT_IPS_PREFIX}{endpoint}"


# 🆕 Import chunk key helpers
def get_import_chunk_key(chunk_id: str) -> str:
    """Generate Redis key for storing decision chunk data"""
    return f"{IMPORT_CHUNK_PREFIX}{chunk_id}"


def get_import_job_metadata_key(job_id: int) -> str:
    """Generate Redis key for storing import job metadata"""
    return f"{IMPORT_JOB_METADATA_PREFIX}{job_id}"


def get_import_progress_key(job_id: int, milestone: int) -> str:
    """Generate Redis key for the last logged progress milestone of an import job.

    Used as an atomic ``SET NX`` guard so parallel chunk workers log each
    10% progress milestone exactly once.
    """
    return f"{IMPORT_PROGRESS_PREFIX}{job_id}:{milestone}"


def get_import_chunk_state_key(job_id: int) -> str:
    """Generate Redis key for the per-chunk accounting hash of an import job."""
    return f"{IMPORT_CHUNK_STATE_PREFIX}{job_id}"


def get_import_chunk_dispatch_key(job_id: int) -> str:
    """Generate Redis key for the per-chunk dispatch-tracking hash of a job."""
    return f"{IMPORT_CHUNK_DISPATCH_PREFIX}{job_id}"


def get_import_chunk_scan_pattern(job_id: int) -> str:
    """Glob pattern matching every chunk payload key belonging to a job.

    Always derive the pattern from :func:`get_import_chunk_key`; hand-written
    patterns are how the old diagnostics drifted onto the wrong namespace.
    """
    return f"{get_import_chunk_key(f'{job_id}_chunk_')}*"


# [SCAN] Search history key helpers
def get_user_search_history_key(user_id: int) -> str:
    """Generate Redis key for storing user's search history"""
    return f"{SEARCH_HISTORY_USER_PREFIX}{user_id}"


def get_anon_search_history_key(anon_id: str) -> str:
    """Generate Redis key for a signed anonymous search-history session."""
    digest = hashlib.sha256(anon_id.encode("utf-8")).hexdigest()
    return f"{SEARCH_HISTORY_ANON_PREFIX}{digest}"


def get_ip_search_history_key(ip_address: str) -> str:
    """Legacy key helper retained for cleanup of old IP-scoped buckets."""
    return f"{SEARCH_HISTORY_IP_PREFIX}{ip_address}"


# [DB]️ API Response Cache key helpers
def get_api_cache_key(view_name: str, **params) -> str:
    """
    Generate a deterministic Redis key for a cached API response.

    Args:
        view_name: Short identifier for the view (e.g., "da:top_pairs")
        **params: Query parameters that affect the response (sorted for determinism)

    Returns:
        Redis key string, e.g., "api_cache:da:top_pairs:end=2025-12-31:limit=6:start=2025-01-01"
    """
    # API_CACHE_DA_PREFIX already ends with ":", so start with it directly
    # (joining would produce a double colon: "api_cache:da::top_pairs:...").
    parts = [API_CACHE_DA_PREFIX + view_name]
    for key, value in sorted(params.items()):
        parts.append(f"{key}={value}")
    return ":".join(parts)


def get_token_auth_cache_key(token: str | bytes) -> str:
    """
    Generate the cache key for a raw DRF token.

    The raw token never becomes part of a Redis key (or a log line): only its
    SHA-256 digest does, so leaked key listings cannot be replayed as tokens.
    """
    raw = token.encode("utf-8") if isinstance(token, str) else token
    return f"{TOKEN_AUTH_TOKEN_PREFIX}{hashlib.sha256(raw).hexdigest()}"


def get_maintenance_rollover_key(anchor_date: str) -> str:
    """Redis key guarding the once-per-operational-day rollover pre-warm."""
    return f"{MAINTENANCE_ROLLOVER_PREFIX}{anchor_date}"


def get_maintenance_nightly_key(night_date: str) -> str:
    """Redis key guarding the once-per-night quiet-window cleanup."""
    return f"{MAINTENANCE_NIGHTLY_PREFIX}{night_date}"


def get_warmup_status_key(cache_key: str) -> str:
    """
    Convert a standard API cache key to its warmup-status tracking key.

    Args:
        cache_key: A key from get_api_cache_key(), e.g.
                   "api_cache:da:explore_orgs:end_date=2025-12-31:..."

    Returns:
        Warmup status key, e.g. "warmup:api_cache:da:explore_orgs:end_date=2025-12-31:..."
    """
    return f"{WARMUP_STATUS_PREFIX}{cache_key}"
