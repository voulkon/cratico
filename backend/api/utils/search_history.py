"""Identity, cookie, and payload validation helpers for search history."""

import re
import secrets
from functools import wraps
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing

from api.redis_keys import SEARCH_HISTORY_EXPIRE

ANON_COOKIE_NAME = "search_history_anon"
_ANON_COOKIE_SALT = "search-history.anonymous.v1"
_ANON_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")

MAX_QUERY_LENGTH = 200
MAX_RESULT_TYPE_LENGTH = 32
MAX_RESULT_ID_LENGTH = 128
MAX_RESULT_NAME_LENGTH = 300
MAX_RESULT_URL_LENGTH = 512
MAX_ENTRY_BYTES = 4096
MAX_ENTRIES = 100

_RESULT_TYPE_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_DEFAULT_ALLOWED_URL_HOSTS = frozenset({"diavgeia.gov.gr", "www.diavgeia.gov.gr"})


def _allowed_url_hosts() -> set[str]:
    hosts = set(_DEFAULT_ALLOWED_URL_HOSTS)
    for origin in getattr(settings, "CORS_ALLOWED_ORIGINS", []) or []:
        try:
            host = (urlsplit(str(origin)).hostname or "").lower()
        except ValueError:
            continue
        if host:
            hosts.add(host)
    for raw_host in getattr(settings, "ALLOWED_HOSTS", []) or []:
        host = str(raw_host).strip().lower()
        if host and "*" not in host:
            hosts.add(host)
    return hosts


def is_valid_result_url(value) -> bool:
    """Allow app-relative paths or http(s) URLs on configured/known hosts."""
    if not isinstance(value, str):
        return False
    if not value:
        return True
    if value.strip() != value:
        return False
    if len(value) > MAX_RESULT_URL_LENGTH:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in value):
        return False
    if "\\" in value:
        return False

    if value.startswith("/"):
        if value.startswith("//"):
            return False
        parts = urlsplit(value)
        return not parts.scheme and not parts.netloc

    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https"):
        return False
    if not parts.netloc or parts.username is not None or parts.password is not None:
        return False
    host = (parts.hostname or "").lower()
    return host in _allowed_url_hosts()


def _get_signed_anonymous_id(raw_cookie) -> str | None:
    if not isinstance(raw_cookie, str) or not raw_cookie:
        return None
    try:
        sid = signing.loads(
            raw_cookie,
            salt=_ANON_COOKIE_SALT,
            max_age=SEARCH_HISTORY_EXPIRE,
        )
    except (signing.BadSignature, signing.SignatureExpired):
        return None
    if isinstance(sid, str) and _ANON_ID_RE.fullmatch(sid):
        return sid
    return None


def get_anonymous_history_id(request, *, create: bool = True) -> str | None:
    cached = getattr(request, "_search_history_anon_id", None)
    if cached:
        return cached

    cookies = getattr(request, "COOKIES", {}) or {}
    existing = _get_signed_anonymous_id(cookies.get(ANON_COOKIE_NAME))
    if existing:
        request._search_history_anon_id = existing
        return existing

    if not create:
        return None

    sid = secrets.token_urlsafe(24)
    request._search_history_anon_id = sid
    request._new_search_history_cookie = signing.dumps(
        sid, salt=_ANON_COOKIE_SALT, compress=True
    )
    return sid


def get_history_owner(request, *, create_anonymous: bool = True):
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return user.id, None
    return None, get_anonymous_history_id(request, create=create_anonymous)


def set_anonymous_history_cookie(response, request):
    signed_value = getattr(request, "_new_search_history_cookie", None)
    if not signed_value:
        return response
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return response
    response.set_cookie(
        ANON_COOKIE_NAME,
        signed_value,
        max_age=SEARCH_HISTORY_EXPIRE,
        httponly=True,
        samesite="Lax",
        secure=bool(getattr(settings, "SESSION_COOKIE_SECURE", False)),
        path="/",
    )
    request._new_search_history_cookie = None
    return response


def with_search_history_identity(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        response = view_func(request, *args, **kwargs)
        return set_anonymous_history_cookie(response, request)

    return _wrapped


def _optional_string(data, key, *, max_length):
    value = data.get(key)
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, f"{key} must be a string"
    value = value.strip()
    if not value:
        return None, None
    if len(value) > max_length:
        return None, f"{key} exceeds {max_length} characters"
    return value, None


def validate_track_selection_payload(data):
    """Return (cleaned_payload, error_message) for track-selection requests."""
    if not hasattr(data, "get"):
        return None, "Invalid payload"

    query = data.get("query")
    if not isinstance(query, str) or not query.strip():
        return None, "Query is required"
    query = query.strip()
    if len(query) > MAX_QUERY_LENGTH:
        return None, f"query exceeds {MAX_QUERY_LENGTH} characters"

    result_type, error = _optional_string(
        data,
        "result_type",
        max_length=MAX_RESULT_TYPE_LENGTH,
    )
    if error:
        return None, error
    if result_type is not None and not _RESULT_TYPE_RE.fullmatch(result_type):
        return None, "Invalid result_type"

    result_id, error = _optional_string(
        data, "result_id", max_length=MAX_RESULT_ID_LENGTH
    )
    if error:
        return None, error

    result_name, error = _optional_string(
        data, "result_name", max_length=MAX_RESULT_NAME_LENGTH
    )
    if error:
        return None, error

    result_url, error = _optional_string(
        data, "result_url", max_length=MAX_RESULT_URL_LENGTH
    )
    if error:
        return None, error
    if result_url is not None and not is_valid_result_url(result_url):
        return None, "Invalid result_url"

    return {
        "query": query,
        "result_type": result_type,
        "result_id": result_id,
        "result_name": result_name,
        "result_url": result_url,
    }, None
