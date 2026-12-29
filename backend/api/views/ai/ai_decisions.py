"""
Decision AI API endpoints — user-triggered extraction and AI analysis.

- POST /api/ai/decisions/<ref>/extract/       — request text extraction
- POST /api/ai/decisions/<ref>/summarize/     — request AI summary
- POST /api/ai/decisions/<ref>/one-liner/     — request (or regenerate) the
  per-decision one-liner
- GET  /api/ai/decisions/<ref>/analysis/     — get analysis status + result

``<ref>`` is either the integer PK or the ΑΔΑ (ADA).
"""

from loguru import logger
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.permissions import PublicReadOnly
from api.utils.ai_preflight import preflight_ai_request
from api.utils.decision_refs import resolve_decision
from api.utils.task_ownership import register_task_owner
from core.models.decision_ai_analysis import AnalysisStatus, DecisionAIAnalysis
from core.models.decision_one_liner import DecisionOneLiner
from core.models.decisions import Decision
from core.models.document_analysis import DocumentExtraction, ProcessingStatus


def _preflight_ai_request(request, model):
    return preflight_ai_request(request.user, model)


def _create_pending_one_liner(decision, user, model=None):
    """Pre-create the PENDING attempt row for an explicit one-liner request.

    The worker claims this row (PENDING → RUNNING) in ``AICallStep`` so the
    status endpoint can expose in-flight state immediately.  Returns ``None``
    when the generation circumstances cannot be known yet (e.g. extraction is
    still missing — the worker will extract and mint its own attempt row).
    """
    from core.tasks.tasks_decision_ai import _needs_text_extraction
    from notifications.tasks.ai_summary_tasks import _get_or_create_default_pipeline

    if _needs_text_extraction(decision):
        return None

    pipeline_def = _get_or_create_default_pipeline()
    return DecisionOneLiner.ensure_pending(decision, user, pipeline_def, model=model)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_extraction(request, decision_ref: str):
    """
    Request text extraction for a decision.

    ``decision_ref`` is either the integer PK or the ΑΔΑ (ADA).
    Idempotent: returns immediately if text is already extracted.
    Dispatches a Celery task if extraction is needed.
    """
    try:
        decision = resolve_decision(decision_ref)
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    # Check if already extracted
    extraction = DocumentExtraction.objects.filter(
        decision=decision,
        extraction_status=ProcessingStatus.COMPLETED,
    ).first()

    if extraction and extraction.raw_text:
        return Response({
            "decision_id": decision.id,
            "status": "already_extracted",
            "character_count": extraction.character_count,
            "page_count": extraction.page_count,
            "extraction_provider": extraction.extraction_provider,
        })

    if not decision.document_url_or_fallback:
        return Response(
            {"error": "Decision has no document URL (and no ADA to construct one)"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Enqueue via the queue service for concurrency control
    from core.services.decision_processing_queue import DecisionProcessingQueue

    queue = DecisionProcessingQueue()
    result = queue.enqueue(decision.id, user_id=request.user.id)

    # Kick the consumer to pick up this (and any other pending) work
    from core.tasks.tasks_decision_ai import consume_decision_queue
    consume_decision_queue.delay()

    http_status = status.HTTP_202_ACCEPTED if result["status"] == "enqueued" else status.HTTP_200_OK
    return Response(result, status=http_status)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_summary(request, decision_ref: str):
    """
    Request AI summarization for a decision.

    ``decision_ref`` is either the integer PK or the ΑΔΑ (ADA).
    Idempotent: returns cached result if already completed for the same model.
    Pass ``{"force": true}`` in the body to regenerate (re-run the pipeline).
    Pass ``{"model": "openai/gpt-4o"}`` to use a specific model.

    Enqueues via the queue service for concurrency control.
    """
    try:
        decision = resolve_decision(decision_ref)
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    force = bool(request.data.get("force", False))
    model = request.data.get("model") or None

    # Check if already completed for this model
    existing_qs = DecisionAIAnalysis.objects.filter(
        decision=decision,
        status=AnalysisStatus.COMPLETED,
    )
    if model:
        existing_qs = existing_qs.filter(model_used=model)
    existing = existing_qs.order_by("-created_at").first()

    if existing and existing.summary and not force:
        return Response({
            "decision_id": decision.id,
            "status": "already_completed",
            "summary": existing.summary,
            "cost_usd": str(existing.cost_usd or 0),
            "model_used": existing.model_used,
            "completed_at": existing.completed_at,
        })

    # Check if currently running for this model
    running_qs = DecisionAIAnalysis.objects.filter(
        decision=decision,
        status=AnalysisStatus.RUNNING,
    )
    if model:
        running_qs = running_qs.filter(model_used=model)
    running = running_qs.first()

    if running:
        return Response({
            "decision_id": decision.id,
            "status": "already_running",
        }, status=status.HTTP_202_ACCEPTED)

    blocked = _preflight_ai_request(request, model)
    if blocked is not None:
        return blocked

    # Enqueue via the queue service.
    # Always use force=True to bypass the Redis queue's per-decision completed
    # check — the DB-level check above already confirmed we need a new analysis
    # (either no analysis exists for this model, or the caller passed force=True).
    # task_force carries the original request-level force flag to the task.
    from core.services.decision_processing_queue import DecisionProcessingQueue

    queue = DecisionProcessingQueue()
    result = queue.enqueue(decision.id, user_id=request.user.id, force=True, model=model, task_force=force)

    # Kick the consumer
    from core.tasks.tasks_decision_ai import consume_decision_queue
    consume_decision_queue.delay()

    http_status = status.HTTP_202_ACCEPTED if result["status"] == "enqueued" else status.HTTP_200_OK
    return Response(result, status=http_status)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_one_liner(request, decision_ref: str):
    """
    Request the per-decision one-liner (shared cache).

    ``decision_ref`` is either the integer PK or the ΑΔΑ (ADA).
    Idempotent: without ``force``, a completed one-liner is returned
    immediately (``already_completed`` shape, mirroring ``request_summary``).
    Pass ``{"force": true}`` to always mint a new attempt
    (``attempt = max + 1``) under the *current* circumstances.

    Dispatches ``generate_decision_one_liner`` (which ensures the extraction
    exists first, mirroring ``process_decision_ai``); billing goes to the
    requesting user.
    """
    try:
        decision = resolve_decision(
            decision_ref,
            Decision.objects.select_related("text_extraction"),
        )
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    force = bool(request.data.get("force", False))
    model = request.data.get("model") or None

    if not force:
        default = DecisionOneLiner.default_for_decision(decision.id)
        if default is not None:
            return Response({
                "decision_id": decision.id,
                "status": "already_completed",
                "one_liner": default.one_liner,
                "attempt": default.attempt,
                "model": default.config.model,
                "prompt_kind": default.config.prompt_kind,
                "cost_usd": str(default.cost_usd or 0),
                "completed_at": default.completed_at,
            })

    blocked = _preflight_ai_request(request, model)
    if blocked is not None:
        return blocked

    pending = None
    try:
        pending = _create_pending_one_liner(decision, request.user, model=model)
    except Exception:
        logger.exception(
            f"Could not pre-create PENDING one-liner for decision {decision.id}"
        )

    from core.tasks.tasks_decision_ai import generate_decision_one_liner

    generate_decision_one_liner.delay(
        decision_id=decision.id,
        user_id=request.user.id,
        force=force,
        pending_one_liner_id=pending.id if pending else None,
        model=model,
    )

    return Response(
        {
            "decision_id": decision.id,
            "status": "dispatched",
            "force": force,
            "one_liner_id": pending.id if pending else None,
        },
        status=status.HTTP_202_ACCEPTED,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def request_amount_verification(request, decision_ref: str):
    """
    Verify / correct a decision's amounts against its document text.

    ``decision_ref`` is either the integer PK or the ΑΔΑ (ADA).

    Single point of work: dispatches the shared
    ``amount_correction.correct_single`` Celery task (which fetches the
    extraction if missing, detects, and corrects).  Returns 202 immediately;
    the frontend re-fetches the decision to surface the result.

    Pass ``{"dry_run": true}`` to only check without persisting a correction.
    """
    try:
        decision = resolve_decision(decision_ref)
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    dry_run = bool(request.data.get("dry_run", False))

    from core.tasks.tasks_amount_correction import correct_single_decision

    task = correct_single_decision.delay(
        decision_id=decision.id,
        dry_run=dry_run,
        read_if_missing=True,
    )
    register_task_owner(task.id, request.user)

    return Response(
        {
            "decision_id": decision.id,
            "status": "dispatched",
            "dry_run": dry_run,
            "task_id": task.id,
        },
        status=status.HTTP_202_ACCEPTED,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def estimate_one_liner(request, decision_ref: str):
    """Approximate USD cost of generating the next one-liner attempt."""
    try:
        decision = resolve_decision(
            decision_ref,
            Decision.objects.select_related("text_extraction"),
        )
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    model = request.query_params.get("model") or None
    if model:
        from core.services.ai_guard import AICallGuardError, validate_ai_model

        try:
            model = validate_ai_model(model)
        except AICallGuardError as exc:
            return Response(
                {"error": exc.code, "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

    from core.services.one_liner_estimate import estimate_one_liner_cost

    return Response(estimate_one_liner_cost(decision, request.user, model=model))


@api_view(["GET"])
@permission_classes([PublicReadOnly])
def get_decision_status(request, decision_ref: str):
    """Lightweight polling endpoint for one-liner generation state.

    Returns only attempt ids/statuses plus the default completed id — no
    extraction/config joins or one-liner text — so the frontend can poll while
    a request is in flight and then fetch the full decision once on completion.
    """
    try:
        decision = resolve_decision(decision_ref)
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    from core.models.decision_one_liner import OneLinerStatus

    rows = list(
        DecisionOneLiner.visible_to(request.user)
        .filter(decision_id=decision.id)
        .order_by("-created_at", "-id")
        .values("id", "attempt", "status")
    )
    default_id = (
        DecisionOneLiner.objects.filter(
            decision_id=decision.id,
            status=OneLinerStatus.COMPLETED,
            one_liner__isnull=False,
        )
        .exclude(one_liner__exact="")
        .order_by("-completed_at", "-attempt", "-id")
        .values_list("id", flat=True)
        .first()
    )

    return Response(
        {
            "decision_id": decision.id,
            "one_liners": rows,
            "default_one_liner_id": default_id,
            "one_liner_in_flight": any(
                row["status"] in (OneLinerStatus.PENDING, OneLinerStatus.RUNNING)
                for row in rows
            ),
        }
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_analysis(request, decision_ref: str):
    """
    Get the AI analysis status and result for a decision.

    ``decision_ref`` is either the integer PK or the ΑΔΑ (ADA).
    Returns the full analysis record including extraction status.
    """
    try:
        decision = resolve_decision(decision_ref)
    except Decision.DoesNotExist:
        return Response({"error": "Decision not found"}, status=status.HTTP_404_NOT_FOUND)

    # Extraction info
    extraction = DocumentExtraction.objects.filter(decision=decision).first()
    extraction_data = None
    if extraction:
        extraction_data = {
            "status": extraction.extraction_status,
            "character_count": extraction.character_count,
            "page_count": extraction.page_count,
            "provider": extraction.extraction_provider,
            "extracted_at": extraction.extraction_date,
        }

    # AI analyses — all, newest first
    analyses = (
        DecisionAIAnalysis.objects
        .filter(decision=decision)
        .order_by("-created_at")
    )
    analyses_data = []
    for ai in analyses:
        analyses_data.append({
            "id": ai.id,
            "status": ai.status,
            "summary": ai.summary,
            "cost_usd": str(ai.cost_usd) if ai.cost_usd else None,
            "input_tokens": ai.input_tokens,
            "output_tokens": ai.output_tokens,
            "model_used": ai.model_used,
            "error_message": ai.error_message,
            "completed_at": ai.completed_at,
            "pipeline_run_id": ai.pipeline_run_id,
        })

    return Response({
        "decision_id": decision.id,
        "extraction": extraction_data,
        "analyses": analyses_data,
    })
