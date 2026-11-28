from django.db import models


class DecisionAmountSummary(models.Model):
    """Denormalized effective total for one decision.

    Kept in a narrow 1:1 table instead of a column on ``core_decision`` so a
    delta is a HOT update with ``fillfactor=70`` rather than a wide heap
    rewrite touching every decision index. Reads join on the primary key
    (``amount_summary__total_amount``).
    """

    decision = models.OneToOneField(
        "core.Decision",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="amount_summary",
    )
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    def __str__(self):
        return f"Decision amount summary for {self.decision_id}"


class RelationshipAmountSummary(models.Model):
    """Denormalized effective total for one decision/entity relationship."""

    relationship = models.OneToOneField(
        "core.DecisionEntityRelationship",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="amount_summary",
    )
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    def __str__(self):
        return f"Relationship amount summary for {self.relationship_id}"
