from datetime import date

from api.utils.task_ownership import register_task_owner
from core.tasks import process_documents_task
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

MAX_BULK_ADA_ITEMS = 100
MAX_ADA_LENGTH = 64
DEFAULT_BULK_LIMIT = 50
MAX_BULK_LIMIT = 200


class ProcessDocumentsView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        # Check subscription permissions, including expiry
        if not user.has_active_subscription or not user.subscription.can_queue_bulk_tasks:
            return Response(
                {"error": "Your subscription doesn't allow bulk processing"},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Get parameters from request
        ada_list = request.data.get("ada_list", [])
        if ada_list is None:
            ada_list = []
        if not isinstance(ada_list, list):
            return Response(
                {"error": "ada_list must be a list"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(ada_list) > MAX_BULK_ADA_ITEMS:
            return Response(
                {
                    "error": (
                        f"ada_list may contain at most {MAX_BULK_ADA_ITEMS} items"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        cleaned_ada_list = []
        for ada in ada_list:
            if not isinstance(ada, str):
                return Response(
                    {"error": "Each ada_list item must be a string"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            ada = ada.strip()
            if not ada or len(ada) > MAX_ADA_LENGTH:
                return Response(
                    {
                        "error": (
                            "Each ada_list item must be a non-empty string of at "
                            f"most {MAX_ADA_LENGTH} characters"
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            cleaned_ada_list.append(ada)

        from_date = request.data.get("from_date")
        if from_date in (None, ""):
            from_date = None
        else:
            if not isinstance(from_date, str):
                return Response(
                    {"error": "from_date must be a date string"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            from_date = from_date.strip()
            if from_date != "yesterday":
                try:
                    date.fromisoformat(from_date)
                except ValueError:
                    return Response(
                        {"error": "from_date must be an ISO date (YYYY-MM-DD)"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        raw_limit = request.data.get("limit", DEFAULT_BULK_LIMIT)
        if raw_limit in (None, ""):
            limit = DEFAULT_BULK_LIMIT
        else:
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError):
                return Response(
                    {"error": "limit must be an integer"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            limit = max(1, min(limit, MAX_BULK_LIMIT))

        # Queue the task
        task = process_documents_task.delay(
            ada_list=cleaned_ada_list,
            from_date=from_date,
            limit=limit,
            user_id=user.id,
        )
        register_task_owner(task.id, user)

        return Response({"task_id": task.id, "status": "Processing queued"})
