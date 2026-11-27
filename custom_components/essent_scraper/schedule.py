"""Calendar-aligned schedule for the Essent integration.

Pure stdlib so it can be unit-tested without Home Assistant.
"""

from __future__ import annotations

from datetime import datetime, timedelta

INTERVALS = ("daily", "weekly", "monthly", "quarterly", "yearly", "off")
DEFAULT_INTERVAL = "daily"
DEFAULT_RUN_AT = "06:00"


def parse_run_at(value: str) -> tuple[int, int]:
    try:
        hour, minute = (int(part) for part in str(value).split(":", 1))
    except (TypeError, ValueError):
        return 6, 0
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return 6, 0


def _add_months(moment: datetime, months: int) -> datetime:
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    return moment.replace(year=year, month=month, day=1)


def next_run_at(
    interval: str, run_at: str, now: datetime | None = None
) -> datetime | None:
    """Next run: weekly Monday, monthly 1st, quarterly Jan/Apr/Jul/Oct 1st."""
    interval = str(interval or DEFAULT_INTERVAL).strip().lower()
    if interval == "off":
        return None
    if interval not in INTERVALS:
        interval = DEFAULT_INTERVAL

    current = now or datetime.now()
    hour, minute = parse_run_at(run_at or DEFAULT_RUN_AT)
    target = current.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if interval == "daily":
        if target <= current:
            target += timedelta(days=1)
    elif interval == "weekly":
        target += timedelta(days=(0 - target.weekday()) % 7)
        if target <= current:
            target += timedelta(days=7)
    elif interval == "monthly":
        target = target.replace(day=1)
        if target <= current:
            target = _add_months(target, 1)
    elif interval == "quarterly":
        target = target.replace(month=((target.month - 1) // 3) * 3 + 1, day=1)
        if target <= current:
            target = _add_months(target, 3)
    else:
        target = target.replace(month=1, day=1)
        if target <= current:
            target = target.replace(year=target.year + 1)
    return target
