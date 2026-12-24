"""Ownership binding for background task ids exposed over the API.

Task ids returned to a user are registered here so TaskStatusView can reject
ids owned by someone else (or never issued through an API view).
"""

import re

from django.conf import settings
from django.core.cache import cache

DEFAULT_TASK_OWNER_TTL = 86400
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_OWNER_KEY = "task:owner:{}"


def _ttl() -> int:
    try:
        value = int(getattr(settings, "CELERY_RESULT_EXPIRES", DEFAULT_TASK_OWNER_TTL))
    except (TypeError, ValueError):
        return DEFAULT_TASK_OWNER_TTL
    return value if value > 0 else DEFAULT_TASK_OWNER_TTL


def is_valid_task_id(task_id) -> bool:
    return isinstance(task_id, str) and bool(_TASK_ID_RE.match(task_id))


def register_task_owner(task_id, user) -> None:
    if user is None or not getattr(user, "pk", None) or not is_valid_task_id(task_id):
        return
    cache.set(_OWNER_KEY.format(task_id), str(user.pk), timeout=_ttl())


def task_belongs_to_user(task_id, user) -> bool:
    if (
        user is None
        or not getattr(user, "pk", None)
        or not is_valid_task_id(task_id)
    ):
        return False
    owner = cache.get(_OWNER_KEY.format(task_id))
    return owner is not None and str(owner) == str(user.pk)
