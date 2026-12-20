import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import account
import bridge
import browser


class SecurityTests(unittest.TestCase):
    def test_private_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "test.json"
            account.save(p, {})
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(TypeError):
                account.save(p, object())
            self.assertEqual(list(p.parent.iterdir()), [p])
            self.assertEqual(p.read_text(), "{}")

    def test_launch(self):
        pw = Mock()
        browser.launch_browser(pw, True)
        self.assertTrue(pw.chromium.launch.call_args.kwargs["chromium_sandbox"])

    def test_no_silent_fallback(self):
        with (
            patch("account.state") as state,
            patch("account.launch", return_value="fixture"),
            patch(
                "bridge.subprocess.run",
                side_effect=subprocess.CalledProcessError(3, ["browser"]),
            ) as run,
        ):
            state.exists.return_value = True
            self.assertEqual(bridge.fetch({})["connected"], "OFF")
            run.assert_called_once()
            self.assertNotIn("--compatibility", run.call_args.args[0])
            self.assertNotIn("SUPERVISOR_TOKEN", run.call_args.kwargs["env"])
            bridge.fetch({"chromium_sandbox": False})
            self.assertIn("--compatibility", run.call_args.args[0])
