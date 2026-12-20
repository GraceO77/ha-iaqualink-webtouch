"""Local-only cleaner rehearsal. No equipment or schedule write transport."""

from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from schedule import DAYS

PREFIX = "webtouch_bridge/"


def window(rows, now, minutes):
    if not 15 <= minutes <= 240:
        return 0, "Invalid duration"
    filters = []
    busy = []
    off = 0
    for row in rows:
        label, a, b, days = row.rsplit(" ", 3)
        if label not in ("Clner/Sp3", "Filter Pump"):
            return 0, "Unknown circuit"
        if days == "Off":
            off += int(label == "Clner/Sp3")
            continue
        if b <= a:
            return 0, "Unsupported overnight schedule"
        if now.weekday() not in DAYS[days]:
            continue

        def stamp(val):
            h, m = map(int, val.split(":"))
            return now.replace(hour=h, minute=m, second=0, microsecond=0)

        start, end = stamp(a), stamp(b)
        if label == "Filter Pump" and start <= now < end:
            filters.append(end)
        if label == "Clner/Sp3" and end > now:
            busy.append(start)
    if off != 1:
        return 0, "Need exactly one disabled cleaner row"
    if len(filters) != 1:
        return 0, "Outside a unique filtration window"
    cutoff = filters[0] - timedelta(minutes=5)
    if busy:
        cutoff = min(cutoff, min(busy))
    if cutoff <= now:
        return 0, "Cleaner busy or cutoff reached"
    limit = min(minutes, int((cutoff - now).total_seconds() // 60))
    if limit < 15:
        return 0, "Cleaner overlap or insufficient filtration time"
    return limit, "Preview only"


def plan(home, rows, now, minutes):
    if home.get("status") != "Online":
        return 0, "Controller unavailable"
    if home.get("pool_pump") != "1":
        return 0, "Pump off or not confirmed"
    if home.get("spa_pump") != "0":
        return 0, "Spa active or unknown"
    return window(rows, now, minutes)


class Preview:
    def __init__(self, options, probe):
        self.lock = Lock()
        self.zone = ZoneInfo(options["timezone"])
        self.probe = probe
        self.duration = 60
        self.deadline = 0
        self.finish = None
        self.reason = "Idle - physical control locked"
        self.rows = []
        self.until = 0
        self.next_check = 0
        self.revision = 0
        self.next_request = 0

    def cancel(self, reason):
        self.revision += 1
        self.deadline = 0
        self.finish = None
        self.reason = reason

    def schedule(self, rows, ttl):
        with self.lock:
            if not rows or rows != self.rows:
                self.cancel(
                    "Schedule changed or unavailable"
                    if self.deadline
                    else "Idle - physical control locked"
                )
            self.rows = list(rows)
            self.until = monotonic() + ttl

    def request(self, key, payload, retained=False):
        with self.lock:
            if retained:
                return False
            if (
                key == "duration"
                and payload.isdecimal()
                and len(payload) <= 3
                and 15 <= int(payload) <= 240
            ):
                self.duration = int(payload)
                return False
            if key != "preview":
                return False
            if payload == "OFF":
                self.cancel("Stopped - no equipment changed")
                return False
            if payload != "ON" or self.deadline or monotonic() < self.next_request:
                return False
            self.next_request = monotonic() + 15
            if not self.rows or monotonic() >= self.until:
                self.cancel("Schedule unavailable")
                return False
            self.revision += 1
            self.reason = "Checking pump"
            return self.revision

    def check(self, revision):
        with self.lock:
            if revision != self.revision:
                return
            active = bool(self.deadline)
        started = monotonic()
        try:
            home = self.probe()
        except Exception:  # noqa: BLE001 - reject all failed reads
            home = {}
        with self.lock:
            if revision != self.revision:
                return
            t = monotonic()
            now = datetime.now(UTC).astimezone(self.zone)
            if t - started > 12 or t >= self.until:
                return self.cancel("Stale safety data")
            try:
                minutes, reason = plan(home, self.rows, now, self.duration)
            except (KeyError, ValueError, TypeError, AttributeError):
                return self.cancel("Invalid safety data")
            if not minutes and (
                not active
                or reason != "Cleaner overlap or insufficient filtration time"
            ):
                return self.cancel(reason)
            if not active:
                self.deadline = t + minutes * 60
                self.finish = (now + timedelta(minutes=minutes)).isoformat()
                self.reason = "Preview only - no equipment changed"
            self.next_check = t + 30

    def tick(self):
        with self.lock:
            t = monotonic()
            if self.deadline and (t >= self.deadline or t >= self.until):
                self.cancel("Preview ended")
            return self.revision if self.deadline and t >= self.next_check else None

    def snapshot(self):
        with self.lock:
            return {
                "preview": "ON" if self.deadline else "OFF",
                "duration": self.duration,
                "guard": self.reason,
                "remaining": max(0, int(self.deadline - monotonic() + 0.999)),
                "finish": self.finish or "None",
            }
