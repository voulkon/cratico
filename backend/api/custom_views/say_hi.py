from api.constants import DEFAULT_SAY_HI_THROTTLE_RATE
from api.utils.action_rate_limit import check_action_rate_limit
from api.utils.task_ownership import register_task_owner
from core.tasks import say_hi as say_hi_task
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

MAX_SAY_HI_MESSAGE_LENGTH = 200


class SayHiView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        throttled = check_action_rate_limit(
            request,
            user=request.user,
            scope="say_hi",
            setting_name="SAY_HI_THROTTLE_RATE",
            default_rate=DEFAULT_SAY_HI_THROTTLE_RATE,
            message="Too many worker test requests. Please try again later.",
        )
        if throttled is not None:
            return throttled

        message = request.data.get("message", "Hi from the worker!")
        if not isinstance(message, str):
            return Response(
                {"error": "message must be a string"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        message = message.strip() or "Hi from the worker!"
        if len(message) > MAX_SAY_HI_MESSAGE_LENGTH:
            return Response(
                {
                    "error": (
                        f"message must be at most {MAX_SAY_HI_MESSAGE_LENGTH} "
                        "characters"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        task = say_hi_task.delay(message=message)
        register_task_owner(task.id, request.user)
        return Response({"task_id": task.id, "status": "Worker will say hi"})
