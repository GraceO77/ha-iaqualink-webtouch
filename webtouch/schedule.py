"""First-page schedule summaries. Never represent schedule as physical pump state."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

DAYS = {
    name: {index}
    for index, name in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
}
DAYS.update(All=set(range(7)), Off=set(), WkEnds={5, 6}, WkDays=set(range(5)))


def summary(rows, zone, now=None):
    now = now or datetime.now(UTC)
    local = now.astimezone(ZoneInfo(zone))
    times = []
    filters = []
    cleaners = []
    enabled = False
    for row in rows:
        circuit, start, end, days = row.rsplit(" ", 3)
        pattern = DAYS[days]
        window = f"{start}–{end} {days}"
        if circuit == "Filter Pump":
            filters.append(window)
            continue
        if circuit != "Clner/Sp3":
            raise ValueError
        cleaners.append(window)
        if not pattern:
            continue
        enabled = True
        hh, mm = map(int, start.split(":"))
        for offset in range(8):
            when = (local + timedelta(days=offset)).replace(
                hour=hh, minute=mm, second=0, microsecond=0, fold=0
            )
            utc = when.astimezone(UTC)
            if (
                when.weekday() in pattern
                and utc > now
                and utc.astimezone(local.tzinfo) == when
            ):
                times.append(utc)
    return {
        "sync": now.isoformat(),
        "filters": "; ".join(filters) or "None",
        "cleaners": "; ".join(cleaners) or "None",
        "enabled": "ON" if enabled else "OFF",
        "next_start": min(times).isoformat() if times else None,
    }
