from celery.result import AsyncResult
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.utils.task_ownership import task_belongs_to_user


class TaskStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, task_id):
        if not task_belongs_to_user(task_id, request.user):
            return Response(
                {"error": "Task not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        result = AsyncResult(task_id)

        return Response(
            {
                "task_id": task_id,
                "status": result.status,
                "ready": result.ready(),
            }
        )
