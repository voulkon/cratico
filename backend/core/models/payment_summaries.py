from django.db import models


class EntityPaymentSummary(models.Model):
    """Daily Β.2.2 payment total for one counterpart across all organizations."""

    entity_id = models.BigIntegerField()
    issue_date_day = models.DateField()
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["entity_id", "issue_date_day"],
                name="core_eps_entity_day_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=["issue_date_day"],
                name="core_eps_day_idx",
            ),
        ]

    def __str__(self):
        return f"Entity payment summary {self.entity_id} on {self.issue_date_day}"


class OrganizationPaymentSummary(models.Model):
    """Daily Β.2.2 payment total for one organization across all counterparts."""

    organization_id = models.CharField(max_length=255)
    issue_date_day = models.DateField()
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization_id", "issue_date_day"],
                name="core_ops_org_day_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=["issue_date_day"],
                name="core_ops_day_idx",
            ),
        ]

    def __str__(self):
        return (
            f"Organization payment summary {self.organization_id} "
            f"on {self.issue_date_day}"
        )


class PairPaymentSummary(models.Model):
    """Daily Β.2.2 payment total for one organization/counterpart pair."""

    organization_id = models.CharField(max_length=255)
    entity_id = models.BigIntegerField()
    issue_date_day = models.DateField()
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization_id", "entity_id", "issue_date_day"],
                name="core_pps_org_entity_day_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=["issue_date_day"],
                name="core_pps_day_idx",
            ),
            models.Index(
                fields=["entity_id", "issue_date_day"],
                name="core_pps_entity_day_idx",
            ),
        ]

    def __str__(self):
        return (
            f"Pair payment summary {self.organization_id}/{self.entity_id} "
            f"on {self.issue_date_day}"
        )
