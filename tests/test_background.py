"""Unit and HTTP boundary tests for the opt-in background-only bridge."""

import json
import tempfile
import unittest

from kitsune import background
from kitsune.task_modes import OWNER_HEADER, USER_TABS_HEADER
from test_bridge_security import Bridge, _request


class BackgroundTests(unittest.TestCase):
    def test_strict_arguments(self):
        for invalid in (None, "123", True, 0, -1, 1.3, 2**53):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                background.command({"action": "snapshot", "tabId": invalid})
        for cmd in ({"action": "snapshot"}, {"action": "trustedClick", "tabId": 5},
                    {"action": "closeTab", "tabId": 5, "force": True},
                    {"action": "click", "selector": "#submit", "tabId": 5, "confirmToken": "x"},
                    {"action": "tabs", "ownerId": "other"}, {"action": "batch", "commands": []},
                    {"action": "js", "tabId": 5, "code": "1"}, {"action": "tabs", "userTabsWritable": True},
                    {"action": "click", "tabId": 5, "selector": {"tabId": 7}}):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                background.command(cmd)

    def test_web_urls_only(self):
        for url in ("file:///tmp/file", "about:config", "javascript:alert(1)", "data:text/plain,x",
                    "https://joe:secret@example.org", "https://[bad", "https://a:99999/", "https://a b/"):
            self.assertFalse(background.web_url(url))
        self.assertTrue(background.web_url("https://example.com/path?q=2"))

    def test_inventory_requires_explicit_ownership_and_background_state(self):
        tab = dict(id=1, owned=True, active=False, title="ok", url="https://site.test", windowId=88)
        data = {"tabs": [tab, dict(tab, id=2, owned=False), dict(tab, id=3, active=True),
                         dict(tab, id=4, url="https://secret.test"), dict(tab, id=5, url="about:home")]}
        self.assertFalse(background.visible_tabs(data, lambda url: True))
        data["ownershipByClient"] = True
        self.assertEqual(background.visible_tabs(data, lambda url: "secret" not in url),
                         {1: {"id": 1, "title": "ok", "url": "https://site.test"}})

    def test_no_approval_token_or_tab_metadata(self):
        for result in ({"code": "needs_user", "state": {"confirmToken": "secret"}},
                       {"ok": True, "opened_tabs": [{"url": "secret"}], "downloads": ["secret"]}):
            self.assertNotIn("secret", json.dumps(background.result_for_agent(result)))


class RestrictedHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.bridge = Bridge(temp.name, env={"KITSUNE_BACKGROUND_ONLY": "1"})
        cls.addClassCleanup(cls.bridge.stop)
        cls.bridge.start()

    def send(self, method, path, headers=None, data=None):
        return _request(self.bridge.http_port, method, path, {**self.bridge.auth(), **(headers or {})},
                        self.bridge.host, json.dumps(data) if data else None)

    def test_ordinary_api_closed(self):
        self.assertTrue(self.bridge.status()["background_only"])
        for route in ("tabs", "snapshot", "pageText", "windows", "js", "trusted-click", "newTab",
                      "save-session", "cookies", "clipboard", "set-policy", "batch", "audit", "request-tab"):
            for method in ("GET", "POST"):
                with self.subTest(route=route, method=method):
                    self.assertEqual(self.send(method, "/api/" + route)[0], 404)

    def test_no_writable_or_unidentified_requests(self):
        for headers in ({}, {OWNER_HEADER: "one", USER_TABS_HEADER: "writable"}):
            self.assertEqual(self.send("POST", "/api/background", headers, {"action": "tabs"})[0], 403)
        status, _, payload = self.send("POST", "/api/background", {OWNER_HEADER: "one"}, {"action": "tabs"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["code"], "extension_required")


class StartupTests(unittest.TestCase):
    def test_waits_for_hello_and_submits_only_once(self):
        from unittest.mock import patch
        from kitsune import background_server as server
        waiting = {"background_only": True}
        ready = {**waiting, "extension_connected": True, "extension_build": "signed"}
        with patch.object(server, "client") as client, patch.object(server.time, "sleep"):
            client.get.side_effect = [waiting, {**waiting, "extension_connected": True}, ready]
            client.post.return_value = {"error": "timeout"}
            self.assertEqual(server.request("newTab", url="https://example.com"), {"error": "timeout"})
            self.assertEqual(client.get.call_count, 3)
            client.post.assert_called_once_with("/api/background", {"action": "newTab", "url": "https://example.com"},
                                               timeout=95, start_bridge=False)

    def test_never_uses_general_bridge(self):
        from unittest.mock import patch
        from kitsune import background_server as server
        with patch.object(server, "client") as client:
            client.get.return_value = {"extension_connected": True, "extension_build": "signed"}
            self.assertIn("error", server.request("tabs"))
            client.post.assert_not_called()
