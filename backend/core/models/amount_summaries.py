from django.db import models

from core.constants.act_types import PAYMENT_DECISION_TYPE_UID


class DecisionAmountSummary(models.Model):
    """Denormalized effective total for one decision.

    Kept in a narrow 1:1 table instead of a column on ``core_decision`` so a
    delta is a HOT update with ``fillfactor=70`` rather than a wide heap
    rewrite touching every decision index. Reads join on the primary key
    (``amount_summary__total_amount``).

    The immutable predicate/group columns (``organization_id`` and the
    ``issue_date_{day,month,year}`` copies) are denormalized and written once at
    insert. They let the organization aggregate drive from this table via
    ``core_das_org_day_idx`` instead of scanning ``core_decision`` and joining
    by PK — the bare ``decision_id -> total_amount`` satellite would otherwise
    force a full scan or ~316k random PK probes (see
    docs/performance/04.amount-denormalization, §3.1).

    The index leads with ``organization_id`` then ``issue_date_day``: that one
    index serves the day/month/year groupings (month and year are monotone in
    day, so a small sort suffices) *and* the ``issue_date_day`` date-range
    filter, all without touching ``core_decision``. It excludes
    ``total_amount``, so amount deltas never touch it and stay HOT.
    """

    decision = models.OneToOneField(
        "core.Decision",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="amount_summary",
    )
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Immutable denormalized copies (no FK constraint / cascade). Populated by
    # the init trigger / backfill; never updated.
    organization_id = models.CharField(max_length=255, null=True, blank=True)
    issue_date_day = models.DateField(null=True, blank=True)
    issue_date_month = models.DateField(null=True, blank=True)
    issue_date_year = models.IntegerField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["organization_id", "issue_date_day"],
                name="core_das_org_day_idx",
            ),
            models.Index(
                fields=["organization_id", "issue_date_year"],
                name="core_das_org_year_idx",
                include=["total_amount"],
            ),
            # Date-bounded month/day charts filter on issue_date_day. A
            # standalone month index cannot use that predicate; cover the day
            # range instead so the grouped query stays index-only.
            models.Index(
                fields=["organization_id", "issue_date_day"],
                name="core_das_org_day_cover_idx",
                include=[
                    "issue_date_month",
                    "issue_date_year",
                    "total_amount",
                ],
            ),
        ]

    def __str__(self):
        return f"Decision amount summary for {self.decision_id}"


class RelationshipAmountSummary(models.Model):
    """Denormalized effective total for one decision/entity relationship.

    The ``organization_id`` / ``entity_id`` copies are denormalized so
    counterpart reads filter the summary directly instead of joining
    ``core_decision``/``core_decisionentityrelationship``. The
    ``(organization_id, entity_id)`` index serves the dominant
    "top counterparts for an organization" shape (filter org, group by entity).

    ``entity_id`` is written once at insert and kept in sync by a trigger when
    the live relationship is re-pointed (counterpart recovery); it is immutable
    only for normal inserts. ``organization_id`` stays immutable.

    The AFM↔organization page additionally needs the decision's date and type
    plus a distinct decision count for a single pair. Those are copied here too
    (``decision_id``, ``decision_type_id``, ``issue_date_{day,month,year}``),
    so ``relationship_date_range_api``, ``relationship_statistics_api`` and
    ``relationship_decision_types_api`` can scan one narrow pair range of
    ``core_ras_org_entity_day_idx`` instead of walking every relationship for
    the entity and probing ``core_decision`` 15k times.
    """

    relationship = models.OneToOneField(
        "core.DecisionEntityRelationship",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="amount_summary",
    )
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Denormalized predicate columns. ``organization_id`` is immutable;
    # ``entity_id`` is kept in sync by the relationship re-point trigger.
    organization_id = models.CharField(max_length=255, null=True, blank=True)
    entity_id = models.BigIntegerField()
    # Immutable copies of the parent decision (no FK / cascade). Populated by
    # the init trigger and the backfill rows pass; never updated.
    decision_id = models.BigIntegerField(null=True, blank=True)
    decision_type_id = models.CharField(max_length=255, null=True, blank=True)
    issue_date_day = models.DateField(null=True, blank=True)
    issue_date_month = models.DateField(null=True, blank=True)
    issue_date_year = models.IntegerField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["organization_id", "entity_id"],
                name="core_ras_org_entity_idx",
            ),
            # The pair's date range / chart / decision types. The key filters
            # the pair and the day range; the includes make the sums, distinct
            # decision count, type grouping and month/year buckets index-only.
            models.Index(
                fields=["organization_id", "entity_id", "issue_date_day"],
                name="core_ras_org_entity_day_idx",
                include=[
                    "total_amount",
                    "decision_id",
                    "decision_type_id",
                    "issue_date_month",
                    "issue_date_year",
                ],
            ),
            # Source range scan for the daily payment rollup refresh.  The
            # refresh reads one date window at a time, so the index leads with
            # the day and is partial on the payment type to stay small.
            models.Index(
                fields=["issue_date_day"],
                name="core_ras_pay_day_src_idx",
                condition=models.Q(
                    decision_type_id=PAYMENT_DECISION_TYPE_UID
                ),
                include=[
                    "organization_id",
                    "entity_id",
                    "total_amount",
                ],
            ),
        ]

    def __str__(self):
        return f"Relationship amount summary for {self.relationship_id}"
