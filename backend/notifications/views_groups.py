"""Read-only API for presentation/email batch groups.

Groups own no AI summary fields.  The summary endpoint is a thin composition
over the batches' snapshots plus the shared one-liner cache; it never calls a
provider.
"""

from django.db.models import Count, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import viewsets
from rest_framework.decorators import action
from api.utils.request_bounds import parse_page_size
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.services.decision_projections import (
    build_decision_card_context,
    build_shareable_one_liners_by_decision,
)
from notifications.models import NotificationBatchDecision, NotificationBatchGroup
from notifications.serializers import (
    NotificationBatchDecisionSerializer,
    NotificationBatchGroupDetailSerializer,
    NotificationBatchGroupListSerializer,
)
from notifications.utils import optimize_batch_decision_queryset


class NotificationBatchGroupPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class NotificationBatchGroupViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = NotificationBatchGroupPagination

    def get_queryset(self):
        if not self.request.user or not self.request.user.is_authenticated:
            return NotificationBatchGroup.objects.none()

        queryset = (
            NotificationBatchGroup.objects.filter(user=self.request.user)
            .select_related(
                "subscription",
                "subscription__organization",
                "subscription__entity",
                "subscription__relationship_org",
                "subscription__relationship_entity",
            )
            .order_by("-period_end")
        )
        if getattr(self, "action", None) in ("retrieve", "summary"):
            queryset = queryset.prefetch_related("batches", "batches__subscription")

        local_date = parse_date(self.request.query_params.get("local_date", ""))
        if local_date is not None:
            queryset = queryset.filter(local_date=local_date)

        period_end = parse_datetime(self.request.query_params.get("period_end", ""))
        if period_end is not None:
            if timezone.is_naive(period_end):
                period_end = timezone.make_aware(
                    period_end, timezone.get_current_timezone()
                )
            queryset = queryset.filter(period_end=period_end)

        is_read = self.request.query_params.get("is_read")
        if is_read is not None:
            queryset = queryset.filter(is_read=is_read.lower() == "true")

        is_dismissed = self.request.query_params.get("is_dismissed")
        if is_dismissed is not None:
            queryset = queryset.filter(is_dismissed=is_dismissed.lower() == "true")
        return queryset

    @action(detail=False, methods=["get"], url_path="periods")
    def periods(self, request):
        """Distinct digest periods that have groups for the current user.

        The in-app notification page uses this to move to the previous/next
        period that actually has notifications instead of walking empty days.
        """
        rows = (
            NotificationBatchGroup.objects.filter(user=request.user)
            .values("period_start", "period_end", "local_date")
            .annotate(
                group_count=Count("id"),
                total_match_count=Sum("total_match_count"),
            )
            .order_by("-period_end")
        )
        return Response(list(rows))

    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count(self, request):
        """Count unread, non-dismissed groups for the current user."""
        count = NotificationBatchGroup.objects.filter(
            user=request.user, is_read=False, is_dismissed=False
        ).count()
        return Response({"unread_count": count})

    @action(detail=False, methods=["post"], url_path="mark-all-read")
    def mark_all_read(self, request):
        """Mark every unread, non-dismissed group as read."""
        count = NotificationBatchGroup.objects.filter(
            user=request.user, is_read=False, is_dismissed=False
        ).update(is_read=True, updated_at=timezone.now())
        return Response({"marked_read": count})

    @action(detail=False, methods=["post"], url_path="dismiss-all")
    def dismiss_all(self, request):
        """Dismiss every non-dismissed group for the current user."""
        count = NotificationBatchGroup.objects.filter(
            user=request.user, is_dismissed=False
        ).update(is_dismissed=True, updated_at=timezone.now())
        return Response({"dismissed": count})

    def get_serializer_class(self):
        if getattr(self, "action", None) == "list":
            return NotificationBatchGroupListSerializer
        return NotificationBatchGroupDetailSerializer

    @action(detail=True, methods=["get"], url_path="decisions")
    def decisions(self, request, pk=None):
        """Paginated decisions across every batch in the group."""
        from api.utils.sorting import apply_decision_sorting

        group = self.get_object()
        queryset = optimize_batch_decision_queryset(
            NotificationBatchDecision.objects.filter(batch__group=group)
        )

        is_viewed = request.query_params.get("is_viewed")
        if is_viewed is not None:
            queryset = queryset.filter(is_viewed=is_viewed.lower() == "true")

        queryset = apply_decision_sorting(
            queryset,
            request.query_params.get("sort", "recent"),
            amount_field="decision__amount",
            date_field="decision__issue_date",
        )

        paginator = PageNumberPagination()
        paginator.page_size = parse_page_size(request, 20, max=100)
        page = paginator.paginate_queryset(queryset, request)
        page_ids = [nbd.decision_id for nbd in page] if page is not None else []
        context = build_decision_card_context(page_ids)
        context["one_liners_by_decision"] = build_shareable_one_liners_by_decision(
            page_ids
        )

        if page is not None:
            serializer = NotificationBatchDecisionSerializer(
                page, many=True, context=context
            )
            return paginator.get_paginated_response(serializer.data)

        return Response(
            NotificationBatchDecisionSerializer(
                queryset, many=True, context=context
            ).data
        )

    @action(detail=True, methods=["get"], url_path="summary")
    def summary(self, request, pk=None):
        """Read-only composition of batch snapshots + shared one-liners."""
        group = self.get_object()
        batches = list(group.batches.all())

        statuses = [batch.ai_summary_status for batch in batches]
        if "RUNNING" in statuses:
            status = "RUNNING"
        elif "COMPLETED" in statuses:
            status = "COMPLETED"
        elif "PARTIAL" in statuses:
            status = "PARTIAL"
        elif "PENDING" in statuses:
            status = "PENDING"
        elif "FAILED" in statuses:
            status = "FAILED"
        else:
            status = "SKIPPED"

        summary = next(
            (batch.ai_summary for batch in batches if batch.ai_summary), None
        )
        skip_reason = next(
            (
                batch.ai_summary_skip_reason
                for batch in batches
                if batch.ai_summary_skip_reason
            ),
            None,
        )
        error = next(
            (batch.ai_summary_error for batch in batches if batch.ai_summary_error),
            None,
        )
        completed_at = max(
            (
                batch.ai_summary_completed_at
                for batch in batches
                if batch.ai_summary_completed_at
            ),
            default=None,
        )

        decision_rows = list(
            NotificationBatchDecision.objects.filter(batch__group=group).values(
                "decision_id", "decision__ada", "decision__subject"
            )
        )
        shared = build_shareable_one_liners_by_decision(
            {row["decision_id"] for row in decision_rows}
        )

        items_by_decision = {}
        for batch in sorted(batches, key=lambda b: b.created_at):
            for item in batch.ai_summary_items or []:
                if item.get("decision_id"):
                    items_by_decision.setdefault(item["decision_id"], item)
        for row in decision_rows:
            if row["decision_id"] in items_by_decision:
                continue
            entry = shared.get(row["decision_id"])
            if entry:
                items_by_decision[row["decision_id"]] = {
                    "decision_id": row["decision_id"],
                    "ada": row["decision__ada"],
                    "subject": row["decision__subject"],
                    "one_liner": entry["one_liner"],
                }

        return Response(
            {
                "status": status,
                "skip_reason": skip_reason,
                "summary": summary,
                "error": error,
                "items": list(items_by_decision.values()),
                "shared_items_available": len(shared),
                "completed_at": completed_at,
            }
        )

    @action(detail=True, methods=["post"], url_path="mark-read")
    def mark_read(self, request, pk=None):
        group = self.get_object()
        group.mark_as_read()
        return Response({"status": "marked as read", "group_id": group.id})

    @action(detail=True, methods=["post"], url_path="dismiss")
    def dismiss(self, request, pk=None):
        group = self.get_object()
        group.dismiss()
        return Response({"status": "dismissed", "group_id": group.id})
