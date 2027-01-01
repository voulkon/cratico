"""Daily Β.2.2 payment rollups for the slider overview.

The read path needs one payment total per day for an entity, an organization,
or an organization/entity pair.  Building these rollups from
``RelationshipAmountSummary`` keeps each page query to at most a few thousand
narrow rows instead of scanning every payment relationship.

Use ``refresh_payment_summaries`` for a date window and
``rebuild_payment_summaries`` for a backfill in fixed-size date chunks.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max, Min, Sum

from core.constants.act_types import PAYMENT_DECISION_TYPE_UID
from core.models.amount_summaries import RelationshipAmountSummary
from core.models.decisions import Decision
from core.models.entities import AFMEntity
from core.models.payment_summaries import (
    EntityPaymentSummary,
    OrganizationPaymentSummary,
    PairPaymentSummary,
)

BATCH_SIZE = 10000

_ENTITY_UNIQUE_FIELDS = ("entity_id", "issue_date_day")
_ORG_UNIQUE_FIELDS = ("organization_id", "issue_date_day")
_PAIR_UNIQUE_FIELDS = ("organization_id", "entity_id", "issue_date_day")


def resolve_entity_ids(*, afms=None, entity_ids=None):
    """Merge explicit entity ids with AFM lookups into one id set."""
    resolved = set(entity_ids or ())
    if afms:
        resolved.update(
            AFMEntity.objects.filter(afm__in=afms).values_list("id", flat=True)
        )
    return resolved


def _payment_source(start_date: date, end_date: date):
    return RelationshipAmountSummary.objects.filter(
        decision_type_id=PAYMENT_DECISION_TYPE_UID,
        issue_date_day__gte=start_date,
        issue_date_day__lte=end_date,
    )


def _replace_summary_rows(
    model,
    delete_qs,
    source_qs,
    group_fields,
    unique_fields,
):
    """Delete the scoped rows, then insert the grouped daily totals."""
    delete_qs.delete()
    grouped = (
        source_qs.values(*group_fields)
        .annotate(total_amount=Sum("total_amount"))
        .exclude(total_amount=0)
        .order_by()
    )
    written = 0
    batch = []
    for row in grouped.iterator(chunk_size=BATCH_SIZE):
        batch.append(model(**row))
        if len(batch) >= BATCH_SIZE:
            model.objects.bulk_create(
                batch,
                batch_size=BATCH_SIZE,
                update_conflicts=True,
                unique_fields=list(unique_fields),
                update_fields=["total_amount"],
            )
            written += len(batch)
            batch.clear()
    if batch:
        model.objects.bulk_create(
            batch,
            batch_size=len(batch),
            update_conflicts=True,
            unique_fields=list(unique_fields),
            update_fields=["total_amount"],
        )
        written += len(batch)
    return written


def refresh_payment_summaries(
    start_date: date,
    end_date: date,
    *,
    organization_ids=None,
    entity_ids=None,
):
    """Recompute daily summaries in ``[start_date, end_date]``.

    ``None`` for a filter means "all".  An organization filter also refreshes
    the affected entity totals, and an entity filter also refreshes the
    affected organization totals, so partial runs stay consistent.
    """
    if start_date > end_date:
        raise ValueError("start_date must be on or before end_date")

    org_filter = (
        set(organization_ids) if organization_ids is not None else None
    )
    entity_filter = set(entity_ids) if entity_ids is not None else None
    if org_filter is not None and not org_filter:
        return {"days_refreshed": 0, "rows_written": 0}
    if entity_filter is not None and not entity_filter:
        return {"days_refreshed": 0, "rows_written": 0}

    base = _payment_source(start_date, end_date)
    scoped_source = base
    if org_filter is not None:
        scoped_source = scoped_source.filter(organization_id__in=org_filter)
    if entity_filter is not None:
        scoped_source = scoped_source.filter(entity_id__in=entity_filter)

    rows_written = 0
    with transaction.atomic():
        if org_filter is None and entity_filter is None:
            entity_delete = EntityPaymentSummary.objects.filter(
                issue_date_day__gte=start_date,
                issue_date_day__lte=end_date,
            )
            entity_source = base
            org_delete = OrganizationPaymentSummary.objects.filter(
                issue_date_day__gte=start_date,
                issue_date_day__lte=end_date,
            )
            org_source = base
            pair_delete = PairPaymentSummary.objects.filter(
                issue_date_day__gte=start_date,
                issue_date_day__lte=end_date,
            )
            pair_source = base
        else:
            affected_entity_ids = set(entity_filter or ())
            affected_org_ids = set(org_filter or ())

            affected_entity_ids.update(
                scoped_source.values_list("entity_id", flat=True).distinct()
            )
            affected_org_ids.update(
                scoped_source.values_list("organization_id", flat=True).distinct()
            )

            existing_pair_rows = PairPaymentSummary.objects.filter(
                issue_date_day__gte=start_date,
                issue_date_day__lte=end_date,
            )
            if org_filter is not None and entity_filter is None:
                affected_entity_ids.update(
                    existing_pair_rows.filter(
                        organization_id__in=org_filter
                    )
                    .values_list("entity_id", flat=True)
                    .distinct()
                )
            if entity_filter is not None and org_filter is None:
                affected_org_ids.update(
                    existing_pair_rows.filter(entity_id__in=entity_filter)
                    .values_list("organization_id", flat=True)
                    .distinct()
                )

            if affected_entity_ids:
                entity_delete = EntityPaymentSummary.objects.filter(
                    issue_date_day__gte=start_date,
                    issue_date_day__lte=end_date,
                    entity_id__in=affected_entity_ids,
                )
                entity_source = base.filter(entity_id__in=affected_entity_ids)
            else:
                entity_delete = None
                entity_source = None

            if affected_org_ids:
                org_delete = OrganizationPaymentSummary.objects.filter(
                    issue_date_day__gte=start_date,
                    issue_date_day__lte=end_date,
                    organization_id__in=affected_org_ids,
                )
                org_source = base.filter(organization_id__in=affected_org_ids)
            else:
                org_delete = None
                org_source = None

            pair_delete = PairPaymentSummary.objects.filter(
                issue_date_day__gte=start_date,
                issue_date_day__lte=end_date,
            )
            pair_source = base
            if org_filter is not None:
                pair_delete = pair_delete.filter(organization_id__in=org_filter)
                pair_source = pair_source.filter(organization_id__in=org_filter)
            if entity_filter is not None:
                pair_delete = pair_delete.filter(entity_id__in=entity_filter)
                pair_source = pair_source.filter(entity_id__in=entity_filter)

        if entity_delete is not None:
            rows_written += _replace_summary_rows(
                EntityPaymentSummary,
                entity_delete,
                entity_source,
                _ENTITY_UNIQUE_FIELDS,
                _ENTITY_UNIQUE_FIELDS,
            )
        if org_delete is not None:
            rows_written += _replace_summary_rows(
                OrganizationPaymentSummary,
                org_delete,
                org_source,
                _ORG_UNIQUE_FIELDS,
                _ORG_UNIQUE_FIELDS,
            )
        rows_written += _replace_summary_rows(
            PairPaymentSummary,
            pair_delete,
            pair_source,
            _PAIR_UNIQUE_FIELDS,
            _PAIR_UNIQUE_FIELDS,
        )

    return {
        "days_refreshed": (end_date - start_date).days + 1,
        "rows_written": rows_written,
    }


def rebuild_payment_summaries(
    *,
    start_date=None,
    end_date=None,
    organization_ids=None,
    entity_ids=None,
    chunk_days: int = 31,
):
    """Rebuild daily summaries in date chunks.

    When dates are omitted, the bounds come from the scoped payment source.
    """
    if chunk_days < 1:
        raise ValueError("chunk_days must be at least 1")

    source = RelationshipAmountSummary.objects.filter(
        decision_type_id=PAYMENT_DECISION_TYPE_UID,
        issue_date_day__isnull=False,
    )
    if organization_ids is not None:
        source = source.filter(organization_id__in=organization_ids)
    if entity_ids is not None:
        source = source.filter(entity_id__in=entity_ids)

    bounds = source.aggregate(
        earliest=Min("issue_date_day"),
        latest=Max("issue_date_day"),
    )
    first = start_date or bounds["earliest"]
    last = end_date or bounds["latest"]

    if first is None or last is None:
        if start_date is None and end_date is None:
            with transaction.atomic():
                EntityPaymentSummary.objects.all().delete()
                OrganizationPaymentSummary.objects.all().delete()
                PairPaymentSummary.objects.all().delete()
        return {"days_refreshed": 0, "rows_written": 0}

    if first > last:
        return {"days_refreshed": 0, "rows_written": 0}

    total_days = 0
    total_rows = 0
    cursor = first
    while cursor <= last:
        window_end = min(last, cursor + timedelta(days=chunk_days - 1))
        result = refresh_payment_summaries(
            cursor,
            window_end,
            organization_ids=organization_ids,
            entity_ids=entity_ids,
        )
        total_days += result["days_refreshed"]
        total_rows += result["rows_written"]
        cursor = window_end + timedelta(days=1)

    return {"days_refreshed": total_days, "rows_written": total_rows}


def issue_days_for_import_window(imported_since, imported_until):
    """Payment issue days touched by decisions created in the import window."""
    return list(
        Decision.objects.filter(
            decision_type__uid=PAYMENT_DECISION_TYPE_UID,
            created_at__gte=imported_since,
            created_at__lt=imported_until,
            issue_date_day__isnull=False,
        )
        .values_list("issue_date_day", flat=True)
        .distinct()
    )


def refresh_payment_summaries_for_days(days):
    """Refresh each affected day, merging adjacent days into one window."""
    sorted_days = sorted({day for day in days if day is not None})
    if not sorted_days:
        return {"days_refreshed": 0, "rows_written": 0}

    total_days = 0
    total_rows = 0
    range_start = sorted_days[0]
    range_end = sorted_days[0]
    for day in sorted_days[1:]:
        if day == range_end + timedelta(days=1):
            range_end = day
            continue
        result = refresh_payment_summaries(range_start, range_end)
        total_days += result["days_refreshed"]
        total_rows += result["rows_written"]
        range_start = day
        range_end = day
    result = refresh_payment_summaries(range_start, range_end)
    total_days += result["days_refreshed"]
    total_rows += result["rows_written"]
    return {"days_refreshed": total_days, "rows_written": total_rows}
