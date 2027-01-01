"""
Operational-day helpers.

The application's data day does not start at local midnight: it starts at
``OPERATIONAL_DAY_START_HOUR`` (default 06:00 Europe/Athens).  Between local
midnight and the day-start hour the previous calendar day is still the active
day, so analytics windows, hourly warmups and the dashboard keep showing the
last complete day while the nightly import and maintenance run.

One rule, used everywhere:

    anchor_date = local date shifted back by ``day_start_hour`` hours.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.utils import timezone
from loguru import logger

from core.services.feature_flag_service import feature_flags

DEFAULT_DAY_START_HOUR = 6


def get_day_start_hour() -> int:
    """Return the configured operational day-start hour (0-23, Athens time)."""
    try:
        value = int(
            feature_flags.get_value(
                "OPERATIONAL_DAY_START_HOUR", default=DEFAULT_DAY_START_HOUR
            )
        )
    except (TypeError, ValueError):
        logger.warning(
            "OPERATIONAL_DAY_START_HOUR is not an integer — using "
            f"{DEFAULT_DAY_START_HOUR}"
        )
        return DEFAULT_DAY_START_HOUR
    if not 0 <= value <= 23:
        logger.warning(
            f"OPERATIONAL_DAY_START_HOUR={value} out of range — using "
            f"{DEFAULT_DAY_START_HOUR}"
        )
        return DEFAULT_DAY_START_HOUR
    return value


def operational_date(now: datetime | None = None) -> date:
    """Return the active data day for ``now`` (default: now).

    At 2027-01-01 01:30 Athens (day start 06:00) the active day is
    2026-12-31; at 06:00 it becomes 2027-01-01.
    """
    local_now = timezone.localtime(now or timezone.now())
    return (local_now - timedelta(hours=get_day_start_hour())).date()
