from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class MissingEntity(models.Model):
    """Negative cache for Diavgeia entities that could not be fetched.

    Rows are shared across import chunks, workers and days.  An expired row is
    ignored and retried; a successful fetch removes the row.
    """

    class EntityType(models.TextChoices):
        ORGANIZATION = "organization", _("Organization")
        SIGNER = "signer", _("Signer")
        UNIT = "unit", _("Unit")

    entity_type = models.CharField(max_length=20, choices=EntityType.choices)
    uid = models.CharField(max_length=255)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_checked_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["entity_type", "uid"],
                name="core_missing_entity_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=["expires_at"],
                name="core_missing_entity_exp_idx",
            )
        ]
        verbose_name = _("Missing Entity")
        verbose_name_plural = _("Missing Entities")

    def __str__(self):
        return f"{self.entity_type}:{self.uid}"
