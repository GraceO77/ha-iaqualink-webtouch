import unittest
from datetime import UTC, datetime

import account
import bridge
import browser
import schedule


class BridgeTests(unittest.TestCase):
    def test_rows(self):
        grid = [
            (str(i), text)
            for i, text in enumerate(
                [
                    "Header",
                    "Filter Pump 01:00 03:00 All",
                    "Clner/Sp3 01:10 01:30 Off",
                    "",
                    "",
                    "",
                    "",
                    "",
                ]
            )
        ]
        self.assertTrue(browser.parse(grid)["slots_complete"])
        self.assertFalse(browser.parse(grid[:-1])["slots_complete"])
        self.assertEqual(browser.parse(grid + [("8", "Unrecognised")])["unknown"], 1)
        got = schedule.summary(browser.parse(grid)["rows"], "UTC")
        self.assertEqual(got["enabled"], "OFF")
        self.assertIsNone(got["next_start"])

    def test_status(self):
        self.assertEqual(browser.parse_rpm("Filter Pump", "RPM: 1825"), 1825)
        self.assertEqual(browser.parse_rpm("Filter Pump", "RPM: 0"), 0)
        self.assertIsNone(browser.parse_rpm("Spa", "RPM: 1800"))
        for text in ("", "OFF", "RPM: -1", "RPM: 1.2", "RPM: 10000", "RPM: 45 W"):
            self.assertIsNone(browser.parse_rpm("Filter Pump", text))
        config = dict(bridge.discovery(600))[
            "homeassistant/sensor/webtouch_bridge/rpm/config"
        ]
        self.assertEqual(config["unit_of_measurement"], "rpm")
        self.assertTrue(config["force_update"])

    def test_calendar(self):
        rows = ["Clner/Sp3 01:30 02:00 Off", "Clner/Sp3 10:00 11:00 WkDays"]
        got = schedule.summary(
            rows, "Australia/Melbourne", datetime(2025, 1, 4, tzinfo=UTC)
        )
        self.assertEqual(got["next_start"], "2025-01-05T23:00:00+00:00")

    def test_controller(self):
        row = {
            "device_type": "iaqua",
            "serial_number": "fixture",
            "touchLink": "fixture",
        }
        for data in [[], [row, row], [dict(row, serial_number="different")]]:
            with self.assertRaises(LookupError):
                account.choose(data, "fixture")

    def test_read_only(self):
        for i in range(256):
            cmd = str(i)
            req = {"dt": "5", "command": cmd, "actionID": "fixture"}
            self.assertEqual(browser.allowed(req, cmd, "fixture"), i in (1, 2, 6, 17))
            self.assertFalse(browser.allowed(dict(req, text="payload"), cmd, "fixture"))
            self.assertFalse(browser.allowed(req, cmd, "other"))

    def test_discovery(self):
        items = list(bridge.discovery(600))
        self.assertEqual(len(items), 8)
        self.assertEqual(len({cfg["unique_id"] for _, cfg in items}), 8)
        self.assertTrue(all("command_topic" not in cfg for _, cfg in items))
