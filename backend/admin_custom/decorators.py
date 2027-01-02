"""Superuser guards for custom admin views and admin actions."""

from functools import wraps

from django.core.exceptions import PermissionDenied


def require_superuser(request):
    """Raise PermissionDenied unless the request user is a superuser."""
    if not getattr(request.user, "is_superuser", False):
        raise PermissionDenied("Only superusers can perform this action.")


def superuser_required(view_func):
    """Allow only superusers to reach the wrapped view."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        require_superuser(request)
        return view_func(request, *args, **kwargs)

    return wrapper
