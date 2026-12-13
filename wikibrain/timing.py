"""Keep source-reported times distinct and compare exact event intervals."""

from datetime import datetime, timedelta, timezone


def parse_instant(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("An instant needs a UTC offset")
    return instant.astimezone(timezone.utc)


def timing(anchor, candidate, window_minutes):
    def interval(record):
        if not record.get("event_start"):
            return None
        first = parse_instant(record["event_start"])
        last = parse_instant(record.get("event_end") or record["event_start"])
        if first > last:
            raise ValueError("Event interval is reversed")
        return first, last

    center = interval(anchor)
    observed = interval(candidate)
    if center is None or observed is None:
        return "unknown"
    window = timedelta(minutes=window_minutes)
    if observed[1] < center[0]:
        return "before" if center[0] - observed[1] <= window else "outside"
    if observed[0] > center[1]:
        return "after" if observed[0] - center[1] <= window else "outside"
    return "during"
