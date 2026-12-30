"""
AI Interactions API endpoints.

- GET  /api/ai/interactions/          — paginated list for current user
- GET  /api/ai/interactions/summary/  — aggregates (total cost, tokens, by-provider)
- GET  /api/ai/interactions/<id>/     — detail
- GET  /api/ai/interactions/system-report/?month=YYYY-MM — admin: re-invoicing CSV
"""

import csv
from datetime import date, datetime

from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from api.utils.request_bounds import parse_page, parse_page_size
from core.models.ai_interaction_log import AIInteractionLog
from core.models.decisions import Decision
from core.services.cost_ledger_service import CostLedgerService


def _parse_trigger_ref(trigger_ref: str | None) -> tuple[str | None, int | None]:
    if not trigger_ref or ":" not in trigger_ref:
        return None, None
    kind, raw_id = trigger_ref.split(":", 1)
    try:
        return kind, int(raw_id)
    except (TypeError, ValueError):
        return kind, None


def _resolve_trigger_targets(logs) -> dict:
    """Resolve trigger refs to user-facing targets (decision ADA / group)."""
    from notifications.models.notification_batch import NotificationBatch
    from notifications.serializers.notification_batch import (
        NotificationBatchListSerializer,
    )

    decision_ids = set()
    batch_ids = set()
    for log in logs:
        kind, ref_id = _parse_trigger_ref(log.trigger_ref)
        if ref_id is None:
            continue
        if kind == "decision":
            decision_ids.add(ref_id)
        elif kind == "batch":
            batch_ids.add(ref_id)

    targets = {}
    if decision_ids:
        for decision_id, ada in Decision.objects.filter(
            id__in=decision_ids
        ).values_list("id", "ada"):
            targets[f"decision:{decision_id}"] = {
                "type": "decision",
                "id": decision_id,
                "ada": ada,
                "label": ada,
            }

    if batch_ids:
        batches = NotificationBatch.objects.filter(id__in=batch_ids).select_related(
            "group",
            "subscription",
            "subscription__organization",
            "subscription__entity",
            "subscription__relationship_org",
            "subscription__relationship_entity",
        )
        for batch in batches:
            if batch.group_id:
                targets[f"batch:{batch.id}"] = {
                    "type": "group",
                    "id": batch.group_id,
                    "label": NotificationBatchListSerializer._get_target_name(
                        batch.subscription
                    ),
                }
            else:
                targets[f"batch:{batch.id}"] = {
                    "type": "batch",
                    "id": batch.id,
                    "label": f"Batch #{batch.id}",
                }

    return targets


def _serialize_log(log: AIInteractionLog, targets: dict | None = None) -> dict:
    return {
        "id": log.id,
        "user": log.user_id,
        "billed_to": log.billed_to,
        "trigger": log.trigger,
        "trigger_ref": log.trigger_ref,
        "trigger_target": (targets or {}).get(log.trigger_ref),
        "provider": log.provider,
        "model_name": log.model_name,
        "input_tokens": log.input_tokens,
        "output_tokens": log.output_tokens,
        "cost_usd": str(log.cost_usd),
        "latency_ms": log.latency_ms,
        "status": log.status,
        "error_message": log.error_message,
        "pipeline_run": log.pipeline_run_id,
        "pipeline_step_run": log.pipeline_step_run_id,
        "created_at": log.created_at,
    }


def _parse_date_bound(raw: str):
    """Parse an ISO datetime or a plain YYYY-MM-DD date."""
    dt = parse_datetime(raw)
    if dt is not None:
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_current_timezone())
        return dt
    return parse_date(raw)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def interactions_list(request):
    """Paginated list of AI interactions for the current user."""
    qs = AIInteractionLog.objects.filter(user=request.user)

    # Filters
    provider = request.GET.get("provider")
    if provider:
        qs = qs.filter(provider__iexact=provider)
    model_name = request.GET.get("model")
    if model_name:
        qs = qs.filter(model_name__icontains=model_name)
    trigger = request.GET.get("trigger")
    if trigger:
        qs = qs.filter(trigger__iexact=trigger)
    date_from = request.GET.get("date_from")
    if date_from:
        bound = _parse_date_bound(date_from)
        if isinstance(bound, datetime):
            qs = qs.filter(created_at__gte=bound)
        elif bound is not None:
            qs = qs.filter(created_at__date__gte=bound)
    date_to = request.GET.get("date_to")
    if date_to:
        bound = _parse_date_bound(date_to)
        if isinstance(bound, datetime):
            qs = qs.filter(created_at__lte=bound)
        elif bound is not None:
            qs = qs.filter(created_at__date__lte=bound)

    page_size = parse_page_size(request, 50, max=100)
    page = parse_page(request, 1)
    offset = (page - 1) * page_size
    total = qs.count()
    items = list(qs[offset : offset + page_size])
    targets = _resolve_trigger_targets(items)

    return Response(
        {
            "count": total,
            "page": page,
            "page_size": page_size,
            "results": [_serialize_log(l, targets) for l in items],
        }
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def interactions_summary(request):
    """Aggregates: total cost, tokens, count, by-provider breakdown."""
    month_str = request.GET.get("month")  # YYYY-MM
    month = None
    if month_str:
        try:
            parts = month_str.split("-")
            month = date(int(parts[0]), int(parts[1]), 1)
        except (ValueError, IndexError):
            return Response(
                {"error": "Invalid month format. Use YYYY-MM."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    date_from = request.GET.get("date_from")
    date_from_bound = _parse_date_bound(date_from) if date_from else None
    date_to = request.GET.get("date_to")
    date_to_bound = _parse_date_bound(date_to) if date_to else None

    spend = CostLedgerService.get_user_spend(
        request.user,
        month=month,
        date_from=date_from_bound,
        date_to=date_to_bound,
        provider=request.GET.get("provider") or None,
        trigger=request.GET.get("trigger") or None,
    )
    # Convert Decimal to str for JSON
    spend["total_cost_usd"] = str(spend["total_cost_usd"])
    for prov in spend["by_provider"].values():
        prov["cost"] = str(prov["cost"])
    return Response(spend)


def _serialize_log_detailed(log: AIInteractionLog) -> dict:
    """Serialize a log with input/output from the linked pipeline step run."""
    data = _serialize_log(log, _resolve_trigger_targets([log]))

    # Pull prompt/response from the linked PipelineStepRun, if any
    step_run = log.pipeline_step_run
    if step_run is not None:
        data["input_preview"] = step_run.input_preview
        data["output_text"] = step_run.output_text
    else:
        data["input_preview"] = None
        data["output_text"] = None

    return data


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def interactions_detail(request, pk: int):
    """Detail of a single interaction (must belong to the user)."""
    try:
        log = AIInteractionLog.objects.select_related("pipeline_step_run").get(
            pk=pk, user=request.user
        )
    except AIInteractionLog.DoesNotExist:
        return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
    return Response(_serialize_log_detailed(log))


@api_view(["GET"])
@permission_classes([IsAdminUser])
def interactions_system_report(request):
    """Admin: CSV report of all SYSTEM-billed rows for re-invoicing."""
    month_str = request.GET.get("month")
    month = None
    if month_str:
        try:
            parts = month_str.split("-")
            month = date(int(parts[0]), int(parts[1]), 1)
        except (ValueError, IndexError):
            return Response(
                {"error": "Invalid month format. Use YYYY-MM."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    qs = AIInteractionLog.objects.filter(billed_to="SYSTEM").select_related("user")
    if month:
        qs = qs.filter(created_at__year=month.year, created_at__month=month.month)
    else:
        now = timezone.now()
        qs = qs.filter(created_at__year=now.year, created_at__month=now.month)

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="ai_system_spend.csv"'
    writer = csv.writer(response)
    writer.writerow(
        [
            "user_id",
            "email",
            "provider",
            "model",
            "tokens_in",
            "tokens_out",
            "cost_usd",
            "trigger",
            "date",
        ]
    )
    for log in qs:
        writer.writerow(
            [
                log.user_id,
                log.user.email if log.user else "",
                log.provider,
                log.model_name,
                log.input_tokens,
                log.output_tokens,
                log.cost_usd,
                log.trigger,
                log.created_at.isoformat(),
            ]
        )
    return response
