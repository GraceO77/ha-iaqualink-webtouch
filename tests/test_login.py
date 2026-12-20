import unittest
from unittest.mock import Mock, patch

import bridge


class Login(unittest.TestCase):
    def tearDown(self):
        bridge.configure_login({})

    @patch("account.enroll")
    def test_existing(self, enroll):
        for opts in (
            {},
            {"username": "", "password": ""},
            {"username": None, "password": None},
        ):
            bridge.configure_login(opts)
            self.assertFalse(bridge.configured)
            self.assertIsNone(bridge.login_error)
        enroll.assert_not_called()

    @patch("account.enroll")
    def test_config(self, enroll):
        opts = {"username": " example ", "password": " fixture ", "timezone": "UTC"}
        bridge.configure_login(opts)
        enroll.assert_awaited_once_with("example", " fixture ")
        self.assertEqual(opts, {"timezone": "UTC"})
        self.assertIsNone(bridge.login_error)
        r = Mock()
        r.client_address = ("172.30.32.2", 1)
        bridge.Setup.do_POST(r)
        r.send_error.assert_called_once_with(403)
        bridge.Setup.do_GET(r)
        self.assertNotIn(b"<form", r.wfile.write.call_args.args[0])

    @patch("account.launch")
    @patch("account.enroll", side_effect=ValueError("private fixture"))
    def test_failed(self, enroll, launch):
        for opts in [
            {"username": "example"},
            {"password": "fixture"},  # pragma: allowlist secret - test fixture
            {"username": "example", "password": "fixture"},  # pragma: allowlist secret - test fixture
        ]:
            bridge.configure_login(opts)
            for _ in range(2):
                self.assertEqual(bridge.fetch({})["authenticated"], "OFF")
                self.assertNotIn("private fixture", bridge.status)
                self.assertEqual(bridge.probe({}), {})
        launch.assert_not_called()
        enroll.assert_awaited_once()
