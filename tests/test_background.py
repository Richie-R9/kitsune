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

    def test_first_request_after_slow_reconnect(self):
        from unittest.mock import patch
        from kitsune import background_server as server
        waiting = {"background_only": True}
        ready = {**waiting, "extension_connected": True, "extension_build": "signed"}
        with patch.object(server, "client") as client, patch.object(server.time, "sleep"), \
                patch.object(server.time, "monotonic", side_effect=[0, 1, 41]):
            client.get.side_effect = [waiting, waiting, ready]
            client.post.return_value = {"ok": True}
            self.assertTrue(server.request("newTab", url="https://example.com")["ok"])
            client.post.assert_called_once()

    def test_warm_only_when_connected_in_background_mode(self):
        from unittest.mock import patch
        from kitsune import bridge
        info = {"version": bridge.BRIDGE_VERSION, "build": "signed"}
        with patch.multiple(bridge, BACKGROUND_ONLY=True, extension_ws=object(), extension_info=info,
                            _keep_alive_tasks={}, pending_commands={}):
            self.assertTrue(bridge._bridge_busy())
            with patch.object(bridge, "extension_ws", None):
                self.assertFalse(bridge._bridge_busy())
            with patch.object(bridge, "BACKGROUND_ONLY", False):
                self.assertFalse(bridge._bridge_busy())


class ExpansionTests(unittest.TestCase):
    def test_no_additional_parameters(self):
        for args in ({"action": "screenshot", "fullPage": True}, {"action": "screenshot", "path": "/tmp/x"},
                     {"action": "wait", "selector": "#a", "text": "a"}, {"action": "wait", "timeout": 999999},
                     {"action": "wait", "timeout": True}, {"action": "wait", "text": ""},
                     {"action": "keypress", "selector": "#field", "key": "F11"},
                     {"action": "keypress", "selector": "#field", "key": "Enter", "modifiers": ["Meta"]},
                     {"action": "selectOption", "selector": "#opt", "value": "x", "byText": 1}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                background.command({"tabId": 7, **args})
        self.assertTrue(background.command({"action": "screenshot", "tabId": 1})["imagePreview"])
        self.assertEqual(background.command({"action": "wait", "text": "done", "tabId": 1})["timeout"], 8000)

    def test_images(self):
        for content in ("data:image/svg+xml;base64,AAAA", "data:image/png;base64,SGVsbG8=",
                        "data:image/png;base64,!!!", "data:image/jpeg;base64," + "A" * 951000):
            self.assertEqual(background.image_result({"dataUrl": content})["code"], "invalid_image")
        self.assertNotIn("dataUrl", background.result_for_agent({"ok": True, "dataUrl": "x"}))

    def test_local_rules(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"
            path.write_text(json.dumps({"readOnly": ["Example.org"], "noScreenshots": ["admin.example.org"],
                                        "requireAccount": {"mail.google.com": {"google": "test@example.org"}}}))
            rules = background.AccessRules(path)
            for action in ("click", "fill", "selectOption", "keypress"):
                self.assertTrue(rules.disallowed("foo.example.org", action))
                self.assertFalse(rules.disallowed("notexample.org", action))
            self.assertFalse(rules.disallowed("example.org", "closeTab"))
            self.assertTrue(rules.disallowed("admin.example.org", "screenshot"))
            self.assertIn("test@example.org", rules.markers("mail.google.com")[0])
            self.assertFalse(rules.markers("google.com"))
            for raw in ('{"typo":[]}', '{"block":[],"block":[]}', '{"block":"secret"}',
                        '{"allowOnly":["https://test"]}', '{"requireAccount":{"foo":{"google":"invalid"}}}'):
                path.write_text(raw)
                with self.assertRaises(ValueError):
                    background.AccessRules(path)
            with self.assertRaises(OSError):
                background.AccessRules(Path(tmp) / "missing")

    def test_stale_policy_blocks_calls(self):
        from pathlib import Path
        from unittest.mock import patch
        from kitsune import background_server as server
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "client") as client:
            path = Path(tmp) / "policy.json"
            with patch.dict(server.os.environ, {"KITSUNE_BACKGROUND_POLICY": str(path)}):
                self.assertEqual(server.request("tabs")["code"], "invalid_policy")
                path.write_text('{"block":["blocked.test"]}')
                client.get.return_value = {"background_only": True, "policy_digest": "old"}
                self.assertEqual(server.request("tabs")["code"], "policy_changed")
            client.post.assert_not_called()
