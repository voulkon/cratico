from django.conf import settings
from rest_framework import status
from rest_framework.response import Response

from core.models.user_ai_model_preference import UserAIModelPreference
from core.services.ai_guard import AICallGuardError, guard_ai_call


def preflight_ai_request(user, model=None, *, max_tokens=None):
    resolved_model = (
        model
        or UserAIModelPreference.get_preferred_model(user)
        or getattr(settings, "AI_DEFAULT_MODEL", "")
    )
    try:
        guard_ai_call(user, model=resolved_model or None, max_tokens=max_tokens)
    except AICallGuardError as exc:
        http_status = (
            status.HTTP_400_BAD_REQUEST
            if exc.code == "model_not_allowed"
            else status.HTTP_403_FORBIDDEN
        )
        return Response({"error": exc.code, "detail": str(exc)}, status=http_status)
    return None
