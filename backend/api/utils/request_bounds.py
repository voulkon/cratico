"""Bounds parsing helpers for list/pagination query parameters.

Every list endpoint must clamp ``limit``/``page_size`` and reject non-integer
values with HTTP 400 instead of raising an unhandled ``ValueError`` (500).
Raising :class:`InvalidQueryParam` lets DRF turn it into a 400 response with a
consistent ``{"error": ...}`` body.
"""

from rest_framework.exceptions import APIException

MAX_LIMIT = 200
MAX_PAGE_SIZE = 100
MAX_OFFSET = 100_000
MAX_PAGE = 100_000


class InvalidQueryParam(APIException):
    status_code = 400
    default_detail = {"error": "Invalid query parameter"}
    default_code = "invalid_query_param"


def _parse_int(request, param, default, minimum, maximum):
    raw = request.GET.get(param)
    if raw is None:
        return default
    raw = str(raw).strip()
    if raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise InvalidQueryParam({"error": f"'{param}' must be an integer"})
    if value < minimum:
        raise InvalidQueryParam({"error": f"'{param}' must be >= {minimum}"})
    if maximum is not None and value > maximum:
        value = maximum
    return value


def parse_limit(request, default=20, max=MAX_LIMIT, *, param="limit"):
    """Parse and clamp a result limit. Non-integers raise a 400."""
    return _parse_int(request, param, default, 0, max)


def parse_offset(request, default=0, max=MAX_OFFSET, *, param="offset"):
    """Parse and clamp a pagination offset. Non-integers raise a 400."""
    return _parse_int(request, param, default, 0, max)


def parse_page(request, default=1, max=MAX_PAGE, *, param="page"):
    """Parse and clamp a 1-based page number. Non-integers raise a 400."""
    return _parse_int(request, param, default, 1, max)


def parse_page_size(request, default=20, max=MAX_PAGE_SIZE, *, param="page_size"):
    """Parse and clamp a page size. Non-integers raise a 400."""
    return _parse_int(request, param, default, 1, max)
