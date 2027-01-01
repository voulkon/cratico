from datetime import date

from api.redis_keys import (
    DATA_ANCHOR_LATEST_PUBLISH_DATE_KEY,
    DATA_ANCHOR_LATEST_PUBLISH_DATE_TTL,
)
from core.models.decisions import Decision
from core.services.operational_day import get_day_start_hour, operational_date
from django.core.cache import cache
from django.db.models import Max
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from loguru import logger


def _latest_publish_date():
    cached = cache.get(DATA_ANCHOR_LATEST_PUBLISH_DATE_KEY)
    if cached is not None:
        return date.fromisoformat(cached) if cached else None

    try:
        latest = Decision.objects.aggregate(Max("publish_date_day"))[
            "publish_date_day__max"
        ]
    except Exception:
        logger.exception("data_anchor: latest publish date query failed")
        return None

    cache.set(
        DATA_ANCHOR_LATEST_PUBLISH_DATE_KEY,
        latest.isoformat() if latest else "",
        DATA_ANCHOR_LATEST_PUBLISH_DATE_TTL,
    )
    return latest


@api_view(["GET"])
@permission_classes([AllowAny])
def data_anchor(request):
    """
    Return the active data day ("anchor") used by every dated analytics window.

    The day rolls over at the operational day-start hour (06:00 Athens by
    default), not at local midnight, so the dashboard keeps showing the last
    complete day while the nightly import runs.  Clients must compute their
    date ranges relative to ``anchor_date`` so their cache keys stay aligned
    with the warmed keys.
    """
    anchor = operational_date()
    latest = _latest_publish_date()

    return Response(
        {
            "anchor_date": anchor.isoformat(),
            "day_start_hour": get_day_start_hour(),
            "latest_publish_date": latest.isoformat() if latest else None,
            "anchor_has_data": bool(latest and latest >= anchor),
            "generated_at": timezone.now().isoformat(),
        }
    )
