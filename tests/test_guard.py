import unittest
from datetime import UTC, datetime
from unittest.mock import patch

import bridge
import guard

HOME = {"status": "Online", "pool_pump": "1", "spa_pump": "0"}
ROWS = [
    "Filter Pump 08:00 17:00 All",
    "Clner/Sp3 10:00 11:00 All",
    "Clner/Sp3 13:00 14:00 Off",
]
NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.p = guard.Preview({"timezone": "UTC"}, lambda: HOME)
        self.p.schedule(ROWS, 600)
        clock = patch("guard.datetime").start()
        self.addCleanup(patch.stopall)
        clock.now.return_value = NOW

    def test_rejections(self):
        for key, bad in [
            ("status", "Offline"),
            ("pool_pump", "0"),
            ("pool_pump", "unknown"),
            ("spa_pump", "1"),
            ("spa_pump", None),
        ]:
            self.assertEqual(guard.plan({**HOME, key: bad}, ROWS, NOW, 60)[0], 0)

    def test_limits(self):
        for h, m, want in [
            (7, 0, 0),
            (9, 30, 30),
            (10, 10, 0),
            (12, 0, 60),
            (16, 40, 15),
            (16, 41, 0),
        ]:
            self.assertEqual(
                guard.window(ROWS, NOW.replace(hour=h, minute=m), 60)[0], want
            )

    def test_ambiguity(self):
        for rows in [ROWS[:-1], ROWS + [ROWS[-1]], ROWS + [ROWS[0]]]:
            self.assertEqual(guard.window(rows, NOW, 60)[0], 0)

    def test_stop(self):
        p = self.p
        rev = p.request("preview", "ON")
        p.check(rev)
        self.assertEqual(p.snapshot()["preview"], "ON")
        p.probe = lambda: {**HOME, "pool_pump": "0"}
        p.check(rev)
        self.assertEqual(p.snapshot()["preview"], "OFF")
        self.assertFalse(p.tick())

    def test_pending(self):
        p = self.p
        rev = p.request("preview", "ON")
        p.request("preview", "OFF")
        p.check(rev)
        self.assertFalse(p.deadline)

    def test_stale_and_retained(self):
        p = self.p
        self.assertFalse(p.request("preview", "ON", True))
        p.schedule(ROWS, 0)
        self.assertFalse(p.request("preview", "ON"))
        self.assertFalse(p.deadline)

    def test_failed_read(self):
        def fail():
            raise TimeoutError

        self.p.probe = fail
        self.p.check(self.p.request("preview", "ON"))
        self.assertFalse(self.p.deadline)

    def test_discovery(self):
        configs = list(bridge.preview_configs())
        self.assertEqual(len(configs), 5)
        self.assertEqual(
            {c["command_topic"] for _, c in configs if "command_topic" in c},
            {"webtouch_bridge/preview/set", "webtouch_bridge/duration/set"},
        )
