from datetime import timedelta

from celery import chord, shared_task
from django.conf import settings
from django.db.models import F, Max, Min, Q
from django.utils import timezone
from loguru import logger
from notifications.constants import (
    CHECK_FREQUENCY_DAILY,
    CHECK_FREQUENCY_WEEKLY,
    MAX_TASK_LOOKBACK_DAYS,
    MIN_CHECK_LOOKBACK_DAYS,
)
from notifications.models import (
    AISummarySkipReason,
    EmailMode,
    Notification,
    NotificationBatch,
    NotificationBatchDecision,
    NotificationBatchGroup,
    NotificationPreference,
    NotificationSubscription,
)
from notifications.utils import determine_match_reason, find_matching_decisions


@shared_task
def check_single_subscription(
    subscription_id, lookback_days=None, use_batch=True, send_email=False
):
    """
    Check a single subscription for matching decisions.
    Used for on-demand checks triggered by users via the "check now" button.

    Args:
        subscription_id: ID of the subscription to check
        lookback_days: Optional override - how many days back to check.
                      If None (default), checks from last_checked to now for continuity.
                      If specified, checks from (now - lookback_days) to now.
        use_batch: If True, create NotificationBatch; if False, create individual Notifications (default: True)
        send_email: If True, send email notification when matches are found (default: False)

    Returns:
        dict with subscription_id and either batch_id/decisions_added or notifications_created
    """
    try:
        subscription = NotificationSubscription.objects.select_related(
            "organization", "entity", "relationship_org", "relationship_entity"
        ).get(id=subscription_id)

        check_window_end = timezone.now()

        # Determine check window start based on whether lookback_days is specified
        if lookback_days is not None:
            # Override mode: user explicitly wants to check a specific period.
            # Bound the value so a bad caller cannot overflow timedelta or scan
            # an unbounded window.
            try:
                lookback_days = int(lookback_days)
            except (TypeError, ValueError):
                lookback_days = 1
            lookback_days = max(
                MIN_CHECK_LOOKBACK_DAYS,
                min(MAX_TASK_LOOKBACK_DAYS, lookback_days),
            )
            check_window_start = check_window_end - timedelta(days=lookback_days)
            logger.info(
                f"Checking subscription {subscription_id} (manual check with override, "
                f"lookback: {lookback_days} days)"
            )
        else:
            # Default mode: check from last_checked for continuity
            if subscription.last_checked:
                check_window_start = subscription.last_checked
                logger.info(
                    f"Checking subscription {subscription_id} (manual check, "
                    f"from last_checked: {check_window_start})"
                )
            else:
                # Never checked before - use subscription creation date or default to 30 days
                check_window_start = subscription.created_at
                logger.info(
                    f"Checking subscription {subscription_id} (first check, "
                    f"from created_at: {check_window_start})"
                )

        logger.info(f"Check window: {check_window_start} to {check_window_end}")

        # Find matching decisions
        matching_decisions = find_matching_decisions(subscription, check_window_start)

        if use_batch:
            # Create batch for matches (prevents notification spam)
            batch_result = create_batch_for_matches(
                subscription, matching_decisions, check_window_start, check_window_end
            )

            # Dispatch AI summary explicitly when new decisions were added.
            # Batch creation no longer owns summary dispatch (the scheduled
            # path chains summaries into the email chord instead); this
            # preserves summaries for the manual "check now" path.  The
            # immediate email below stays as-is — it does not wait for the
            # summary.
            if batch_result.get("decisions_added", 0) > 0 and getattr(
                subscription, "ai_summary_enabled", False
            ):
                try:
                    from notifications.tasks.ai_summary_tasks import (
                        summarize_notification_batch,
                    )

                    summarize_notification_batch.delay(
                        batch_id=batch_result["batch_id"]
                    )
                    logger.info(
                        f"Triggered AI summarization for batch "
                        f"{batch_result['batch_id']} (subscription {subscription_id})"
                    )
                except Exception as ai_err:
                    logger.warning(
                        f"Failed to trigger AI summarization for batch "
                        f"{batch_result.get('batch_id')}: {ai_err}"
                    )

            # Send email notification if requested and batch has decisions
            # Also send if all decisions are duplicates but the existing batch hasn't been emailed
            email_sent = False
            should_email = (
                send_email
                and batch_result.get("batch_id")
                and (
                    batch_result.get("decisions_added", 0) > 0
                    or not batch_result.get("batch_already_emailed", True)
                )
            )
            if should_email:
                # Never send email to users whose email hasn't been verified.
                # SES rejects unverified identities; this also prevents
                # sending to test/placeholder addresses (e.g. admin@example.com).
                if not getattr(subscription.user, "email_verified", False):
                    logger.warning(
                        f"User {subscription.user_id} ({subscription.user.email}) "
                        f"email not verified — skipping notification email for "
                        f"batch {batch_result['batch_id']} (subscription {subscription_id})"
                    )
                    should_email = False

            if should_email:
                logger.info(
                    f"Triggering email for batch {batch_result['batch_id']} "
                    f"(subscription {subscription_id}, decisions_added={batch_result.get('decisions_added', 0)}, "
                    f"all_duplicates={batch_result.get('all_duplicates', False)})"
                )
                try:
                    from core.email_service import NotificationEmailService

                    # Get the batch to prepare email data
                    batch = NotificationBatch.objects.get(id=batch_result["batch_id"])

                    # Prepare batch data for email
                    decisions_list = list(
                        matching_decisions[:10]
                    )  # Limit to first 10 for email
                    batch_data = {
                        "id": batch.id,
                        "subscription_name": subscription.alias
                        or f"Subscription #{subscription.id}",
                        "organization_name": (
                            subscription.organization.label
                            if subscription.organization
                            else None
                        ),
                        "entity_name": (
                            subscription.entity.name if subscription.entity else None
                        ),
                        "decision_count": batch.match_count
                        if batch.match_count
                        else batch_result.get("decisions_added", 0),
                        "check_window_start": check_window_start,
                        "check_window_end": check_window_end,
                        "decisions": [
                            {
                                "id": d.ada,
                                "subject": d.subject,
                                "organization": (
                                    d.organization.label if d.organization else "Unknown"
                                ),
                                "date": d.submission_timestamp,
                            }
                            for d in decisions_list
                        ],
                    }

                    # Send email
                    from core.services.frontend_url import frontend_base_url

                    frontend_url = frontend_base_url()
                    # TODO: Remove this log
                    logger.debug("Using frontend URL for email links: {}", frontend_url)
                    batch_data["app_url"] = frontend_url

                    # Get user's preferred language (default to 'en')
                    user_language = getattr(
                        subscription.user, "preferred_language", "en"
                    )

                    email_sent = (
                        NotificationEmailService.send_notification_batch_summary(
                            user_email=subscription.user.email,
                            username=subscription.user.username
                            or subscription.user.email,
                            batch_data=batch_data,
                            language=user_language,
                        )
                    )

                    if email_sent:
                        # Mark batch as emailed
                        batch.email_sent = True
                        batch.email_sent_at = timezone.now()
                        batch.save(update_fields=["email_sent", "email_sent_at"])
                        logger.info(
                            f"Email sent for batch {batch.id} to {subscription.user.email}"
                        )
                    else:
                        logger.warning(f"Failed to send email for batch {batch.id}")

                except Exception as e:
                    logger.error(
                        f"Error sending email for batch {batch_result.get('batch_id')}: {e}",
                        exc_info=True,
                    )
            elif batch_result.get("batch_id") and batch_result.get("decisions_added", 0) > 0:
                logger.info(
                    f"Skipping email for batch {batch_result['batch_id']}: "
                    f"send_email={send_email}"
                )
            elif batch_result.get("all_duplicates") and batch_result.get("batch_id"):
                logger.info(
                    f"Skipping email for batch {batch_result['batch_id']}: "
                    f"all decisions are duplicates and batch was already emailed"
                )

            # Update last_checked
            subscription.last_checked = timezone.now()
            subscription.save(update_fields=["last_checked"])

            logger.info(
                f"Subscription {subscription_id}: Created batch {batch_result.get('batch_id')} "
                f"with {batch_result.get('decisions_added', 0)} decisions"
            )

            return {
                "subscription_id": subscription_id,
                "batch_id": batch_result.get("batch_id"),
                "decisions_added": batch_result.get("decisions_added", 0),
                "batch_created": batch_result.get("batch_created", False),
                "email_sent": email_sent,
                "lookback_days": lookback_days,
                "check_window_start": check_window_start.isoformat(),
                "check_window_end": check_window_end.isoformat(),
                # For backwards compatibility with tests expecting 'notifications_created'
                "notifications_created": batch_result.get("decisions_added", 0),
            }
        else:
            # Create individual notifications
            notifications_created = create_notifications_for_matches(
                subscription, matching_decisions
            )

            # Update last_checked
            subscription.last_checked = timezone.now()
            subscription.save(update_fields=["last_checked"])

            logger.info(
                f"Subscription {subscription_id}: Created {notifications_created} notifications"
            )

            return {
                "subscription_id": subscription_id,
                "notifications_created": notifications_created,
                "lookback_days": lookback_days,
                "check_window_start": check_window_start.isoformat(),
                "check_window_end": check_window_end.isoformat(),
            }

    except NotificationSubscription.DoesNotExist:
        logger.error(f"Subscription {subscription_id} not found")
        return {"error": "Subscription not found", "subscription_id": subscription_id}
    except Exception as e:
        logger.error(
            f"Error checking subscription {subscription_id}: {e}", exc_info=True
        )
        return {"error": str(e), "subscription_id": subscription_id}


@shared_task
def check_subscriptions_for_new_decisions():
    """
    Main scheduled task - checks all active subscriptions with automatic check frequency
    for new matching decisions since last check.

    Runs daily. Only checks subscriptions with check_frequency='daily' or 'weekly'
    (weekly subscriptions are checked if last_checked was more than 7 days ago).
    """
    logger.info("Starting scheduled subscription check for new decisions")

    now = timezone.now()

    # Get active subscriptions that should be checked
    active_subscriptions = NotificationSubscription.objects.filter(
        is_active=True,
        check_frequency__in=[CHECK_FREQUENCY_DAILY, CHECK_FREQUENCY_WEEKLY],
    ).select_related(
        "organization", "entity", "relationship_org", "relationship_entity"
    )

    logger.info(
        f"Found {active_subscriptions.count()} active subscriptions with automatic checking enabled"
    )

    notifications_created = 0
    checked_count = 0

    for subscription in active_subscriptions:
        try:
            # Determine if we should check this subscription
            should_check = False

            if subscription.check_frequency == CHECK_FREQUENCY_DAILY:
                should_check = True
                # For daily checks, look back 1 day (or since last_checked if more recent)
                default_check_since = now - timedelta(days=1)
            elif subscription.check_frequency == CHECK_FREQUENCY_WEEKLY:
                # Check weekly subscriptions only if last_checked was more than 7 days ago
                if subscription.last_checked is None:
                    should_check = True
                    default_check_since = now - timedelta(days=7)
                elif (now - subscription.last_checked).days >= 7:
                    should_check = True
                    default_check_since = now - timedelta(days=7)

            if not should_check:
                continue

            # Determine actual check window
            check_window_start = subscription.last_checked or default_check_since
            check_window_end = now

            # Find matching decisions
            matching_decisions = find_matching_decisions(
                subscription, check_window_start
            )

            # Create batch for matches
            batch_result = create_batch_for_matches(
                subscription, matching_decisions, check_window_start, check_window_end
            )

            notifications_created += batch_result.get("decisions_added", 0)
            checked_count += 1

            # Update last_checked
            subscription.last_checked = now
            subscription.save(update_fields=["last_checked"])

            logger.info(
                f"Subscription {subscription.id} ({subscription.check_frequency}): "
                f"created {batch_result.get('decisions_added', 0)} notifications"
            )

        except Exception as e:
            logger.error(
                f"Error processing subscription {subscription.id}: {e}", exc_info=True
            )
            continue

    logger.info(
        f"Checked {checked_count} subscriptions, created {notifications_created} notifications"
    )
    return {
        "notifications_created": notifications_created,
        "checked_count": checked_count,
    }


def create_notifications_for_matches(subscription, matching_decisions):
    """
    Create Notification objects for each matching decision.
    Uses bulk_create with ignore_conflicts to avoid duplicates.

    This is the current approach used by check tasks to create individual
    notifications for each matching decision.
    """
    notifications_to_create = []

    for decision in matching_decisions:
        # Determine match reason and details
        match_reason, match_details = determine_match_reason(subscription, decision)

        notifications_to_create.append(
            Notification(
                user=subscription.user,
                subscription=subscription,
                decision=decision,
                match_reason=match_reason,
                match_details=match_details,
            )
        )

    # Use bulk_create with ignore_conflicts to handle unique constraint
    # Note: bulk_create with ignore_conflicts=True returns an empty list,
    # so we count before creating rather than after
    count = len(notifications_to_create)

    Notification.objects.bulk_create(notifications_to_create, ignore_conflicts=True)

    return count


def _decisions_already_batched(subscription, decisions) -> set[int]:
    """
    Return the IDs of *decisions* that already belong to ANY batch of
    *subscription*.

    Extracted so the race window it opens (read now, insert later) is explicit:
    under concurrency this can legitimately report nothing while
    ``NotificationBatchDecision.unique_subscription_decision`` still rejects
    the insert — see ``create_batch_for_matches`` and
    notifications/tests/unit/test_batch_dedup.py.
    """
    return set(
        NotificationBatchDecision.objects.filter(
            subscription=subscription, decision__in=decisions
        ).values_list("decision_id", flat=True)
    )


def compute_batch_aggregate_stats(batch):
    """Aggregate statistics from the batch's actual junction rows.

    Never from a single call's ``new_decisions``: a batch can receive decisions
    across several checks, and the stats must describe the whole batch.
    """
    rows = (
        NotificationBatchDecision.objects.filter(batch=batch)
        .select_related("decision__decision_type")
        .only(
            "decision__amount",
            "decision__decision_type__uid",
        )
    )
    amounts = [
        float(row.decision.amount)
        for row in rows
        if row.decision.amount is not None
    ]
    decision_types = {}
    for row in rows:
        uid = row.decision.decision_type.uid if row.decision.decision_type else None
        if uid:
            decision_types[uid] = decision_types.get(uid, 0) + 1

    stats = {}
    if amounts:
        stats.update(
            total_amount=sum(amounts),
            avg_amount=sum(amounts) / len(amounts),
            min_amount=min(amounts),
            max_amount=max(amounts),
        )
    if decision_types:
        stats["decision_type_counts"] = decision_types
        # Backward compatibility for readers that still use the old key.
        stats["decision_types"] = decision_types
    return stats


def create_batch_for_matches(
    subscription, matching_decisions, check_window_start, check_window_end
):
    """
    Create a NotificationBatch and NotificationBatchDecision objects for matching decisions.

    This is the preferred approach for manual checks (check_single_subscription),
    grouping multiple matches into a single batch to prevent notification spam.

    Idempotent under concurrency: two overlapping checks of the same
    subscription (e.g. two triggers in one post-import run) cannot both keep a
    batch for the same decision.  The pre-check below is only an optimisation —
    the authoritative guard is ``unique_subscription_decision`` on the
    junction table, enforced when the rows are inserted (see the race guard
    further down).

    Args:
        subscription: NotificationSubscription instance
        matching_decisions: QuerySet or list of Decision instances that matched
        check_window_start: datetime when check started
        check_window_end: datetime when check ended

    Returns:
        dict with batch_id and decisions_added count
    """

    from django.db import transaction

    # Convert to list if it's a QuerySet
    decisions_list = list(matching_decisions)

    if not decisions_list:
        logger.info(f"No decisions to batch for subscription {subscription.id}")
        return {"batch_id": None, "decisions_added": 0}

    # Filter out decisions that already exist in any batch for this subscription
    existing_decision_ids = _decisions_already_batched(
        subscription, decisions_list
    )

    new_decisions = [d for d in decisions_list if d.id not in existing_decision_ids]

    if not new_decisions:
        # Find the most recent batch for this subscription that overlaps with the check window
        # (for email re-sending if the batch hasn't been emailed yet)
        existing_batch = (
            NotificationBatch.objects.filter(
                subscription=subscription,
                check_window_end__gte=check_window_start,
                check_window_start__lte=check_window_end,
            )
            .order_by("-created_at")
            .first()
        )
        logger.info(
            f"All {len(decisions_list)} decisions already exist in batches for subscription {subscription.id}"
        )
        return {
            "batch_id": existing_batch.id if existing_batch else None,
            "decisions_added": 0,
            "all_duplicates": True,
            "batch_already_emailed": existing_batch.email_sent if existing_batch else True,
        }

    logger.info(
        f"Subscription {subscription.id}: {len(new_decisions)} new decisions, "
        f"{len(existing_decision_ids)} already in batches"
    )

    try:
        from notifications.models import NotificationBatchGroup
        from notifications.services.batch_grouping import resolve_digest_period

        # Resolve the presentation/email group once, at creation time.  Do not
        # derive it later from created_at (digest-hour changes must not move
        # historical batches).
        from django.db import IntegrityError

        period = resolve_digest_period(subscription.user, check_window_end)
        group = None
        if period is not None:
            try:
                group, _ = NotificationBatchGroup.objects.get_or_create(
                    subscription=subscription,
                    period_start=period[0],
                    period_end=period[1],
                    defaults={
                        "user": subscription.user,
                        "local_date": timezone.localtime(period[1]).date(),
                    },
                )
            except IntegrityError:
                # Concurrent creators race on the unique constraint: the
                # winner's row is the only valid result.
                group = NotificationBatchGroup.objects.get(
                    subscription=subscription,
                    period_start=period[0],
                    period_end=period[1],
                )

        with transaction.atomic():
            # Create or get existing batch for this time window
            batch, created = NotificationBatch.objects.get_or_create(
                subscription=subscription,
                check_window_start=check_window_start,
                check_window_end=check_window_end,
                defaults={
                    "user": subscription.user,
                    # Written authoritatively below, from the rows the batch
                    # actually owns.
                    "match_count": 0,
                    "aggregate_stats": {},
                    "group": group,
                },
            )

            if created:
                logger.info(
                    f"Created new batch {batch.id} for subscription {subscription.id}"
                )
            elif group is not None and batch.group_id != group.id:
                batch.group = group
                batch.save(update_fields=["group"])

            rows_in_batch_before = NotificationBatchDecision.objects.filter(
                batch=batch
            ).count()

            # Create batch decisions (only for new decisions)
            batch_decisions_to_create = []
            for decision in new_decisions:
                match_reason, match_details = determine_match_reason(
                    subscription, decision
                )

                batch_decisions_to_create.append(
                    NotificationBatchDecision(
                        batch=batch,
                        subscription=subscription,
                        decision=decision,
                        match_reason=match_reason,
                        match_details=match_details,
                    )
                )

            # Bulk create - duplicates already filtered out, but use
            # ignore_conflicts for safety.  NOTE: with ignore_conflicts=True
            # Django cannot report which rows were inserted, so the batch's own
            # rows are counted right after.
            NotificationBatchDecision.objects.bulk_create(
                batch_decisions_to_create, ignore_conflicts=True
            )

            decisions_added = NotificationBatchDecision.objects.filter(
                batch=batch
            ).count()

            # ── Race guard ─────────────────────────────────────────────
            # The pre-check above is a read-then-write, and the check window
            # is now()-derived, so two overlapping checks of the same
            # subscription both see "nothing batched yet" and both create a
            # batch.  The loser's junction rows are then dropped by
            # ``unique_subscription_decision`` — which is how the loss is
            # detected here: a batch that this call *created* and that owns no
            # decisions is a duplicate and must not survive (it used to show up
            # in the UI as an extra notification with no content).
            if created and decisions_added == 0:
                batch_id = batch.id
                owner_batch = (
                    NotificationBatchDecision.objects.filter(
                        subscription=subscription, decision__in=new_decisions
                    )
                    .select_related("batch")
                    .first()
                )
                owner_batch_id = owner_batch.batch_id if owner_batch else None
                batch.delete()
                logger.warning(
                    f"Discarded duplicate batch {batch_id} for subscription "
                    f"{subscription.id}: all {len(new_decisions)} decision(s) "
                    f"were already batched by a concurrent check "
                    f"(kept batch {owner_batch_id})"
                )
                return {
                    "batch_id": owner_batch_id,
                    "decisions_added": 0,
                    "batch_created": False,
                    "all_duplicates": True,
                    "batch_already_emailed": (
                        owner_batch.batch.email_sent if owner_batch else True
                    ),
                }

            # ``decisions_added`` is what THIS call added (callers sum it as
            # "notifications created"); ``match_count`` is the batch's total and
            # is authoritative — a count that outruns the junction rows is what
            # showed a phantom "1 decision" empty batch in the UI.
            decisions_added -= rows_in_batch_before
            batch.match_count = NotificationBatchDecision.objects.filter(
                batch=batch
            ).count()
            batch.aggregate_stats = compute_batch_aggregate_stats(batch)
            batch.save(update_fields=["match_count", "aggregate_stats"])

            if group is not None and decisions_added > 0:
                bounds = NotificationBatchDecision.objects.filter(
                    batch__group=group
                ).aggregate(
                    publish_start=Min("decision__publish_timestamp"),
                    publish_end=Max("decision__publish_timestamp"),
                )
                NotificationBatchGroup.objects.filter(pk=group.pk).update(
                    total_match_count=F("total_match_count") + decisions_added,
                    decision_publish_start=bounds["publish_start"],
                    decision_publish_end=bounds["publish_end"],
                )

            logger.info(
                f"Batch {batch.id}: Added {decisions_added} decisions "
                f"(total in batch: {batch.match_count})"
            )

            # NOTE: AI summary dispatch deliberately does NOT live here.
            # Summaries must finish BEFORE the consolidated email (so it can
            # include the per-decision one-liners), so the scheduled path
            # chains them via ``dispatch_summaries_then_email`` and the manual
            # path (``check_single_subscription``) dispatches explicitly.

            return {
                "batch_id": batch.id,
                "decisions_added": decisions_added,
                "batch_created": created,
            }

    except Exception as e:
        logger.error(
            f"Error creating batch for subscription {subscription.id}: {e}",
            exc_info=True,
        )
        return {"batch_id": None, "decisions_added": 0, "error": str(e)}


def _subscription_criteria_hash(subscription) -> str:
    """
    Build a stable hash of a subscription's matching criteria.

    Two subscriptions with the same hash will match the exact same set of
    decisions for a given time window, so the matching query only needs to
    run once per unique hash.

    Includes all fields that affect find_matching_decisions():
    - Target: organization, entity, relationship_org, relationship_entity,
              person_name, signer_name
    - Filters: keywords, keyword_match_operator, amount_min, amount_max,
              decision_types
    """
    import hashlib
    import json

    criteria = {
        "organization_id": subscription.organization_id,
        "entity_id": subscription.entity_id,
        "relationship_org_id": subscription.relationship_org_id,
        "relationship_entity_id": subscription.relationship_entity_id,
        "person_name": (subscription.person_name or "").strip().lower(),
        "signer_name": (subscription.signer_name or "").strip().lower(),
        "keywords": sorted(subscription.keywords) if subscription.keywords else None,
        "keyword_match_operator": subscription.keyword_match_operator,
        "amount_min": str(subscription.amount_min) if subscription.amount_min else None,
        "amount_max": str(subscription.amount_max) if subscription.amount_max else None,
        "decision_types": (
            sorted(subscription.decision_types)
            if subscription.decision_types
            else None
        ),
    }
    raw = json.dumps(criteria, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


@shared_task
def check_all_active_subscriptions(lookback_days: int = 1):
    """
    Fan-out task: check ALL active subscriptions for new matching decisions.

    Called by the post-import orchestrator after a global daily import completes.

    Groups subscriptions by user and dispatches one per-user chord:
        check_user_subscriptions(user_id, [sub_ids], lookback_days)
          → dispatch_summaries_then_email(user_id)

    Each user's chord fires independently — user A's email doesn't wait for
    user B's checks to finish.  The callback runs the user's AI batch
    summaries FIRST and only then sends the consolidated email, so the email
    can include the per-decision one-liners.

    Only checks subscriptions with check_frequency='daily' or 'weekly' that
    are due for a check.  Manual-only subscriptions are skipped.

    Args:
        lookback_days: How many days back to check (default: 1 for yesterday's data).

    Returns:
        dict with total/dispatched/skipped/users counts.
    """
    from notifications.constants import CHECK_FREQUENCY_DAILY, CHECK_FREQUENCY_WEEKLY

    now = timezone.now()

    active_subscriptions = (
        NotificationSubscription.objects.filter(
            is_active=True,
            check_frequency__in=[CHECK_FREQUENCY_DAILY, CHECK_FREQUENCY_WEEKLY],
        )
        .select_related("user")
        .order_by("user_id")
    )

    total = active_subscriptions.count()

    # Group due subscription IDs by user
    user_subscriptions: dict[int, list[int]] = {}
    skipped = 0

    for subscription in active_subscriptions:
        try:
            should_check = False

            if subscription.check_frequency == CHECK_FREQUENCY_DAILY:
                should_check = True
            elif subscription.check_frequency == CHECK_FREQUENCY_WEEKLY:
                if subscription.last_checked is None:
                    should_check = True
                elif (now - subscription.last_checked).days >= 7:
                    should_check = True

            if not should_check:
                skipped += 1
                continue

            user_subscriptions.setdefault(subscription.user_id, []).append(
                subscription.id
            )

        except Exception as e:
            logger.error(
                f"Error dispatching check for subscription {subscription.id}: {e}",
                exc_info=True,
            )
            skipped += 1

    dispatched = sum(len(subs) for subs in user_subscriptions.values())

    logger.info(
        f"Bulk notification check: "
        f"{dispatched} dispatched across {len(user_subscriptions)} users, "
        f"{skipped} skipped out of {total} total"
    )

    if not user_subscriptions:
        logger.info("No subscriptions to check, skipping consolidated emails")
        return {
            "status": "dispatched",
            "total": total,
            "dispatched": 0,
            "skipped": skipped,
            "users": 0,
        }

    # Dispatch one chord per user — each fires independently
    for user_id, subscription_ids in user_subscriptions.items():
        chord(
            check_user_subscriptions.s(
                user_id=user_id,
                subscription_ids=subscription_ids,
                lookback_days=lookback_days,
            )
        )(dispatch_summaries_then_email.s(user_id=user_id))

    return {
        "status": "dispatched",
        "total": total,
        "dispatched": dispatched,
        "skipped": skipped,
        "users": len(user_subscriptions),
    }


@shared_task
def check_user_subscriptions(user_id, subscription_ids, lookback_days=1):
    """
    Check all subscriptions for a single user, with criteria deduplication.

    Subscriptions with identical matching criteria (same target + same filters)
    share a single find_matching_decisions() query.  Each subscription still
    gets its own NotificationBatch (so users can manage them independently),
    but the expensive DB query runs only once per unique criteria set.

    This task does NOT send emails — the chord callback handles that.

    Args:
        user_id: User ID
        subscription_ids: List of subscription IDs to check
        lookback_days: How many days back to check

    Returns:
        dict with user_id, batches_created, total_decisions, errors,
        batch_ids (all touched batches) and new_batch_ids (batches that
        received new decisions and need a summary before the email)
    """
    check_window_end = timezone.now()
    check_window_start = check_window_end - timedelta(days=lookback_days)

    subscriptions = NotificationSubscription.objects.filter(
        id__in=subscription_ids
    ).select_related(
        "user", "organization", "entity", "relationship_org", "relationship_entity"
    )

    # Group subscriptions by criteria hash for deduplication
    criteria_groups: dict[str, list[NotificationSubscription]] = {}
    for sub in subscriptions:
        criteria_hash = _subscription_criteria_hash(sub)
        criteria_groups.setdefault(criteria_hash, []).append(sub)

    logger.info(
        f"User {user_id}: {len(subscriptions)} subscriptions, "
        f"{len(criteria_groups)} unique criteria sets"
    )

    batches_created = 0
    total_decisions = 0
    errors = 0
    batch_ids = []
    new_batch_ids = []

    for criteria_hash, group_subs in criteria_groups.items():
        try:
            # Use the first subscription in the group to run the query
            primary_sub = group_subs[0]

            matching_decisions = find_matching_decisions(
                primary_sub, check_window_start
            )

            if not matching_decisions:
                logger.debug(
                    f"Criteria group {criteria_hash[:8]}: no matching decisions"
                )
                # Still update last_checked for all subs in the group
                for sub in group_subs:
                    sub.last_checked = timezone.now()
                    sub.save(update_fields=["last_checked"])
                continue

            matching_list = list(matching_decisions)
            logger.info(
                f"Criteria group {criteria_hash[:8]}: {len(matching_list)} matches, "
                f"creating batches for {len(group_subs)} subscriptions"
            )

            # Create a batch for EACH subscription in the group
            # (each needs its own batch for independent user management)
            for sub in group_subs:
                batch_result = create_batch_for_matches(
                    sub, matching_list, check_window_start, check_window_end
                )

                if batch_result.get("batch_id"):
                    batches_created += 1
                    total_decisions += batch_result.get("decisions_added", 0)
                    batch_ids.append(batch_result["batch_id"])
                    # Batches that actually got new decisions need a summary
                    # run before the email (batches reached via the
                    # all-duplicates path don't).
                    if batch_result.get("decisions_added", 0) > 0:
                        new_batch_ids.append(batch_result["batch_id"])

                # Update last_checked
                sub.last_checked = timezone.now()
                sub.save(update_fields=["last_checked"])

        except Exception as e:
            errors += 1
            logger.error(
                f"Error checking criteria group {criteria_hash[:8]} "
                f"for user {user_id}: {e}",
                exc_info=True,
            )
            # Still try to update last_checked
            for sub in group_subs:
                try:
                    sub.last_checked = timezone.now()
                    sub.save(update_fields=["last_checked"])
                except Exception:
                    pass

    logger.info(
        f"User {user_id}: check complete — {batches_created} batches, "
        f"{total_decisions} decisions, {errors} errors"
    )

    return {
        "user_id": user_id,
        "batches_created": batches_created,
        "total_decisions": total_decisions,
        "errors": errors,
        "batch_ids": batch_ids,
        "new_batch_ids": new_batch_ids,
    }


def _filter_summarisable_batch_ids(user_id, new_batch_ids):
    """Apply the user-level AI toggle only.

    The per-subscription new-decision allowance and the shared cache check are
    applied inside ``summarize_notification_batch``, because only the task can
    see which decisions are already cached (a cache hit costs nothing and must
    be allowed even when the user is out of budget).
    """
    from notifications.tasks.ai_summary_tasks import mark_summary_skipped

    preference = NotificationPreference.get_for_user_id(user_id)

    batches = list(
        NotificationBatch.objects.filter(id__in=new_batch_ids).select_related(
            "subscription"
        )
    )
    batches_by_id = {batch.id: batch for batch in batches}
    # Preserve the caller's order (it drives the summary dispatch order).
    batches = [
        batches_by_id[batch_id]
        for batch_id in new_batch_ids
        if batch_id in batches_by_id
    ]

    if not preference.ai_summary_enabled:
        for batch in batches:
            mark_summary_skipped(
                batch,
                AISummarySkipReason.USER_DISABLED,
                "AI summaries are disabled in notification preferences",
            )
        logger.info(f"User {user_id}: AI summaries disabled, skipping all")
        return []

    return [batch.id for batch in batches]


@shared_task
def dispatch_summaries_then_email(*args, user_id=None):
    """
    Chord callback after ``check_user_subscriptions``: run the user's AI
    batch summaries first, then send the consolidated email.

    Replaces ``send_consolidated_email_for_user`` as the chord callback of
    ``check_all_active_subscriptions``.  Previously the email fired
    immediately while summaries ran async via ``transaction.on_commit`` —
    so the email could never include the AI one-liners.  Now:

    - Batches that received new decisions (``new_batch_ids`` from the header
      result) each get a ``summarize_notification_batch`` task inside an
      inner chord whose callback sends the email — AI-disabled or empty
      batches just take the fast SKIPPED path.
    - With no new batches, the email is sent directly with the header
      result.

    Args:
        *args: Results from the chord header task (check_user_subscriptions).
        user_id: The user ID (passed via .s(user_id=...)).

    Returns:
        dict with user_id, summaries_dispatched and the email outcome (or
        ``email_deferred: True`` when the inner chord owns the email).
    """
    from celery import group

    from notifications.tasks.ai_summary_tasks import summarize_notification_batch

    if user_id is None:
        logger.error("dispatch_summaries_then_email called without user_id")
        return {
            "user_id": None,
            "summaries_dispatched": 0,
            "success": False,
        }

    # Unwrap the chord header result the same way the email task does.
    header_result = None
    if args:
        candidate = args[0]
        if isinstance(candidate, (list, tuple)) and len(candidate) == 1:
            candidate = candidate[0]
        if isinstance(candidate, dict) and "batch_ids" in candidate:
            header_result = candidate

    new_batch_ids = (
        (header_result or {}).get("new_batch_ids") or []
        if header_result is not None
        else []
    )

    # User-level AI gate + daily ceiling (§6.4 / WI-7).  Batches that cannot
    # be summarised are marked SKIPPED and still emailed.
    if new_batch_ids:
        new_batch_ids = _filter_summarisable_batch_ids(user_id, new_batch_ids)

    if not new_batch_ids:
        logger.info(
            f"User {user_id}: no new batches needing summaries, "
            f"sending email directly"
        )
        return send_consolidated_email_for_user(*args, user_id=user_id)

    logger.info(
        f"User {user_id}: dispatching {len(new_batch_ids)} batch summary "
        f"task(s); email follows once summaries finish"
    )

    chord(
        group(
            summarize_notification_batch.s(batch_id)
            for batch_id in new_batch_ids
        )
    )(
        # The inner chord body receives the summary results; forward the
        # original header result so the email still covers exactly the
        # batches created in this run.
        send_consolidated_email_for_user.s(
            user_id=user_id, header_result=header_result
        )
    )

    return {
        "user_id": user_id,
        "summaries_dispatched": len(new_batch_ids),
        "email_deferred": True,
    }


@shared_task
def send_consolidated_email_for_user(*args, user_id=None, header_result=None):
    """
    Send a single consolidated email to a user summarizing their new batches
    from the current check run only.

    Called as the callback of a per-user chord after check_user_subscriptions
    (or, via ``dispatch_summaries_then_email``, after the batch summaries)
    completes.  Only emails the batches created by the just-finished header
    task — not any stale un-emailed batches from previous runs.

    Args:
        *args: Results from the chord header task (check_user_subscriptions).
               Expected to contain a dict with 'batch_ids' (list of ints).
        user_id: The user ID to send the email to (passed via .s(user_id=...)).
        header_result: Optional explicit header result override.  Used when
               this task is the body of the summaries chord — its *args hold
               the summary results, not the subscription-check result.

    Returns:
        dict with user_id, batches_emailed, success
    """
    from django.contrib.auth import get_user_model

    if user_id is None:
        logger.error("send_consolidated_email_for_user called without user_id")
        return {"user_id": None, "batches_emailed": 0, "success": False}

    # User-level email controls (§6.4).  Digest modes leave the batches
    # un-emailed for the scheduled digest task, which sends them once.
    from django.db import IntegrityError

    try:
        preference = NotificationPreference.get_for_user_id(user_id)
    except IntegrityError:
        logger.error(f"User {user_id} not found, cannot read email preference")
        return {"user_id": user_id, "batches_emailed": 0, "success": False}
    if not preference.email_enabled:
        logger.info(f"User {user_id}: email disabled, keeping batches unread")
        return {
            "user_id": user_id,
            "batches_emailed": 0,
            "success": True,
            "email_disabled": True,
        }
    if preference.email_mode != EmailMode.EVERY_RUN:
        logger.info(
            f"User {user_id}: email mode is {preference.email_mode}, "
            f"deferring to the digest"
        )
        return {
            "user_id": user_id,
            "batches_emailed": 0,
            "success": True,
            "email_deferred": True,
        }

    User = get_user_model()

    # Extract batch IDs from the chord header results.
    # Celery delivers chord header results as a LIST of per-task results,
    # even when the header is a single task — so unwrap one level when the
    # first element is a list.  Fall back to the old behaviour (all
    # un-emailed) only when no usable result is present at all.
    if (
        isinstance(header_result, dict)
        and "batch_ids" in header_result
    ):
        # Explicit override (summaries-chord path)
        pass
    else:
        header_result = None
        if args:
            candidate = args[0]
            if isinstance(candidate, (list, tuple)) and len(candidate) == 1:
                candidate = candidate[0]
            if isinstance(candidate, dict) and "batch_ids" in candidate:
                header_result = candidate

    batch_ids_from_run = (
        header_result["batch_ids"] if header_result is not None else None
    )

    if batch_ids_from_run is not None:
        if not batch_ids_from_run:
            # No batches were created in this run — nothing to email
            logger.info(
                f"User {user_id}: no new batches created in this run, "
                f"skipping email"
            )
            return {"user_id": user_id, "batches_emailed": 0, "success": True}

        # Only email the batches created in this run
        unemailed_batches = (
            NotificationBatch.objects.filter(
                email_sent=False, user_id=user_id, id__in=batch_ids_from_run
            )
            .select_related(
                "group",
                "subscription__organization",
                "subscription__entity",
            )
            .order_by("-created_at")
        )
    else:
        # Fallback: no batch IDs from header — query recent un-emailed
        # batches only.  Batches older than 2h are from previous runs and
        # must NOT be emailed here (prevents stale batches leaking into
        # every subsequent day's email when the fallback fires).
        logger.warning(
            f"User {user_id}: no batch_ids from chord header, "
            f"falling back to recent un-emailed batches"
        )
        recent_cutoff = timezone.now() - timedelta(hours=2)
        unemailed_batches = (
            NotificationBatch.objects.filter(
                email_sent=False, user_id=user_id, created_at__gte=recent_cutoff
            )
            .select_related(
                "group",
                "subscription__organization",
                "subscription__entity",
            )
            .order_by("-created_at")
        )

    if not unemailed_batches.exists():
        logger.info(f"User {user_id}: no un-emailed batches, skipping email")
        return {"user_id": user_id, "batches_emailed": 0, "success": True}

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"User {user_id} not found, cannot send consolidated email")
        return {"user_id": user_id, "batches_emailed": 0, "success": False}

    # Never send email to users whose email hasn't been verified.
    # SES rejects unverified identities; this also prevents sending
    # to test/placeholder addresses (e.g. admin@example.com).
    if not getattr(user, "email_verified", False):
        logger.warning(
            f"User {user_id} ({user.email}) email not verified — "
            f"skipping consolidated notification email"
        )
        return {"user_id": user_id, "batches_emailed": 0, "success": True}

    user_language = getattr(user, "preferred_language", "en") or "en"

    # Build batch data for the template
    return _send_unemailed_batches(user, unemailed_batches, user_language)


def _send_unemailed_batches(user, unemailed_batches, user_language=None):
    """Send one consolidated email for ``unemailed_batches`` and mark them sent.

    Shared by the per-run path and the digest task, so both render the same
    batch data and honour the same ``email_verified`` rule.

    Batches are grouped by subscription and group (i.e. one section per
    subscription per digest period), with the sections' decision counts and AI
    bullets merged.  The email section is therefore the same set the group
    detail page renders, and "View Matches" can link to that group.  Shared
    one-liners are composed at send time so a batch that was skipped earlier
    still renders bullets another user paid for.
    """
    from collections import OrderedDict

    from core.email_service import NotificationEmailService
    from core.services.decision_projections import (
        build_shareable_one_liners_by_decision,
    )

    user_language = user_language or getattr(
        user, "preferred_language", "en"
    ) or "en"

    sections = OrderedDict()
    batch_ids_to_mark = []
    group_ids_to_mark = set()
    subscription_ids = set()
    total_decisions = 0
    latest_period_end = None

    for batch in unemailed_batches:
        batch_ids_to_mark.append(batch.id)
        subscription_ids.add(batch.subscription_id)
        total_decisions += batch.match_count
        if batch.group_id:
            group_ids_to_mark.add(batch.group_id)
            if (
                latest_period_end is None
                or batch.group.period_end > latest_period_end
            ):
                latest_period_end = batch.group.period_end

        # One section per subscription *per group*: the email section and the
        # group detail page must contain the same decisions.  Batches without
        # a group (every_run users) keep the old per-subscription grouping.
        section_key = (batch.subscription_id, batch.group_id)
        section = sections.setdefault(
            section_key,
            {
                "id": batch.id,
                "group_id": batch.group_id,
                "subscription_id": batch.subscription_id,
                "period_start": (
                    batch.group.period_start if batch.group_id else None
                ),
                "period_end": batch.group.period_end if batch.group_id else None,
                "subscription_name": (
                    batch.subscription.alias
                    or f"Subscription #{batch.subscription.id}"
                ),
                "organization_name": (
                    batch.subscription.organization.label
                    if batch.subscription.organization
                    else None
                ),
                "entity_name": (
                    batch.subscription.entity.name
                    if batch.subscription.entity
                    else None
                ),
                "decision_count": 0,
                "batch_ids": [],
                "ai_summary_status": batch.ai_summary_status,
                "ai_summary_items": [],
            },
        )
        section["decision_count"] += batch.match_count
        section["batch_ids"].append(batch.id)
        section["ai_summary_items"].extend(batch.ai_summary_items or [])
        if batch.ai_summary_status in ("COMPLETED", "PARTIAL"):
            section["ai_summary_status"] = batch.ai_summary_status

    decision_rows = list(
        NotificationBatchDecision.objects.filter(
            batch_id__in=batch_ids_to_mark
        ).values("batch_id", "decision_id", "decision__ada", "decision__subject")
    )
    shared = build_shareable_one_liners_by_decision(
        {row["decision_id"] for row in decision_rows}
    )

    # Merge by decision_id: batch snapshot first, then the live shared cache.
    batch_to_sections = {}
    for section in sections.values():
        for batch_id in section["batch_ids"]:
            batch_to_sections[batch_id] = section

    for section in sections.values():
        by_decision = {
            item.get("decision_id"): item
            for item in section["ai_summary_items"]
            if item.get("decision_id")
        }
        for row in decision_rows:
            if batch_to_sections.get(row["batch_id"]) is not section:
                continue
            entry = shared.get(row["decision_id"])
            if entry and row["decision_id"] not in by_decision:
                by_decision[row["decision_id"]] = {
                    "decision_id": row["decision_id"],
                    "ada": row["decision__ada"],
                    "subject": row["decision__subject"],
                    "one_liner": entry["one_liner"],
                }
        section["ai_summary_items"] = list(by_decision.values())

    # Keep the email a teaser: long digests clip in Gmail and are slow to
    # render.  The full list is always available on the group/period page.
    max_sections = getattr(
        settings, "NOTIFICATION_EMAIL_MAX_SECTIONS", 10
    )
    max_items = getattr(
        settings, "NOTIFICATION_EMAIL_MAX_ITEMS_PER_SECTION", 5
    )
    all_sections = list(sections.values())
    batch_data_list = all_sections[:max_sections]
    for section in batch_data_list:
        items = section["ai_summary_items"]
        if len(items) > max_items:
            section["more_items_count"] = len(items) - max_items
            section["ai_summary_items"] = items[:max_items]
    more_sections_count = max(len(all_sections) - len(batch_data_list), 0)

    email_sent = NotificationEmailService.send_consolidated_batch_summary(
        user_email=user.email,
        username=user.username or user.email,
        batches=batch_data_list,
        total_decisions=total_decisions,
        subscription_count=len(subscription_ids),
        digest_period_end=latest_period_end,
        more_sections_count=more_sections_count,
        language=user_language,
    )

    if email_sent:
        now = timezone.now()
        NotificationBatch.objects.filter(id__in=batch_ids_to_mark).update(
            email_sent=True,
            email_sent_at=now,
        )
        if group_ids_to_mark:
            NotificationBatchGroup.objects.filter(
                id__in=group_ids_to_mark
            ).update(
                email_sent=True,
                email_sent_at=now,
            )
        logger.info(
            f"Consolidated email sent to {user.email}: "
            f"{len(batch_ids_to_mark)} batches, {total_decisions} decisions"
        )
        return {
            "user_id": user.id,
            "batches_emailed": len(batch_ids_to_mark),
            "success": True,
        }

    logger.error(f"Failed to send consolidated email to {user.email}")
    return {
        "user_id": user.id,
        "batches_emailed": 0,
        "success": False,
    }


@shared_task
def send_notification_digests():
    """Hourly beat task: send each due user's un-emailed batches once.

    Daily digests fire at each of the user's configured local hours.  Weekly
    digests fire at those hours on Monday.  Because the batches are marked
    ``email_sent`` after a successful send, a second run in the same hour —
    or any later run — sends nothing.  Users on ``every_run`` are untouched:
    their email is sent by ``send_consolidated_email_for_user`` per run.
    """
    now = timezone.localtime()
    hour = now.hour
    is_monday = now.weekday() == 0

    preferences = (
        NotificationPreference.objects.filter(
            email_enabled=True,
            email_mode__in=[EmailMode.DAILY_DIGEST, EmailMode.WEEKLY_DIGEST],
        )
        .select_related("user")
        .order_by("user_id")
    )

    users = 0
    emails = 0
    for preference in preferences:
        if hour not in preference.get_digest_hours():
            continue
        if preference.email_mode == EmailMode.WEEKLY_DIGEST and not is_monday:
            continue
        users += 1
        result = send_digest_for_user(preference.user_id)
        if result.get("batches_emailed"):
            emails += 1

    logger.info(
        f"Notification digests: {emails} email(s) for {users} due user(s)"
    )
    return {"status": "completed", "due_users": users, "emails_sent": emails}


@shared_task
def send_digest_for_user(user_id):
    """Send the un-emailed batches of every due group in one digest email."""
    from django.contrib.auth import get_user_model

    preference = NotificationPreference.get_for_user_id(user_id)
    if not preference.email_enabled or preference.email_mode == EmailMode.EVERY_RUN:
        return {
            "user_id": user_id,
            "batches_emailed": 0,
            "success": True,
        }

    User = get_user_model()
    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        logger.error(f"User {user_id} not found, cannot send digest")
        return {"user_id": user_id, "batches_emailed": 0, "success": False}

    if not getattr(user, "email_verified", False):
        logger.warning(
            f"User {user_id} ({user.email}) email not verified — "
            f"skipping notification digest"
        )
        return {"user_id": user_id, "batches_emailed": 0, "success": True}

    # Only send the groups whose digest period has actually ended.  Batches
    # detected after the boundary belong to the next period and must wait for
    # that digest; otherwise an email can mix two periods and its "View
    # Matches" link would point at a group that is not the email's group.
    now = timezone.now()
    unemailed_batches = (
        NotificationBatch.objects.filter(
            email_sent=False, user_id=user_id, match_count__gt=0
        )
        .filter(Q(group__isnull=True) | Q(group__period_end__lte=now))
        .select_related(
            "group",
            "subscription__organization",
            "subscription__entity",
        )
        .order_by("created_at")
    )

    if not unemailed_batches.exists():
        return {"user_id": user_id, "batches_emailed": 0, "success": True}

    return _send_unemailed_batches(user, unemailed_batches)
