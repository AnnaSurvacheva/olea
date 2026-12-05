from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def due_reminder_date(
    timezone: str, reminder_time: time, scheduled_for: datetime, interval: timedelta
) -> date | None:
    """Return the local date if its reminder falls in (tick - interval, tick]."""
    zone = ZoneInfo(timezone)
    end = scheduled_for.astimezone(UTC)
    start = end - interval
    days = {start.astimezone(zone).date(), end.astimezone(zone).date()}

    for day in sorted(days):
        wall = datetime.combine(day, reminder_time)
        candidates = [
            wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)
        ]
        # On overlap use the earlier UTC instant. In a gap, the forward
        # round trip moves the reminder by the size of the offset change.
        valid = []
        for instant in candidates:
            local = instant.astimezone(zone)
            if local.date() == day and local.replace(tzinfo=None) >= wall:
                valid.append(instant)
        if valid and start < min(valid) <= end:
            return day
    return None
