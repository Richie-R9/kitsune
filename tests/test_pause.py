"""Pause (#762): the bridge, the script runner and the MCP server while the user has Kitsune paused.

The extension is the switch's authority (tests/pause.cjs); it tells the bridge over its WebSocket.
The owned-bridge tests run `python -m kitsune.bridge` in a temporary KITSUNE_HOME/HOME on spare ports
(test_bridge_security.Bridge) with a scripted extension on the real WebSocket; the in-process tests
patch bridge.extension_info and mock every OS call. tests/test_real_browser_pause.py uses the real
popup in a real browser.
"""
import asyncio
import inspect
import json
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from kitsune import bridge, playwright_tools, script_runner, server, tools

from test_bridge_security import Bridge, _request
from test_elicitation_approval import ElicitationTestCase, FakeExtension
from test_history_lookup import HistoryExtension
from test_script_runner import Client
from test_trusted_keys import POINT, Extension

# The extension's refusal (extension/background/background.js pausedError), as the bridge receives it.
HINT = ("The user paused Kitsune in the browser's toolbar popup, and only they can resume it there. "
        "Tell the user and wait; do not retry, open other tabs or work around it.")
EXTENSION_REFUSAL = {"error": "Kitsune is paused by the user; nothing was done", "code": "paused_by_user",
                     "retryable": False, "hint": HINT, "state": {"paused": True}}


def assert_refused(test, result):
    test.assertEqual(result, EXTENSION_REFUSAL)
    test.assertIn("only they can resume it", result["hint"])
    test.assertIn("do not retry, open other tabs or work around it", result["hint"])


class PausableExtension(HistoryExtension):
    """A scripted extension that reports the popup's switch, as background.js sendPaused does."""

    def pause(self, bridge_process, paused=True):
        self.ws.send(json.dumps({"type": "paused", "paused": paused}))
        deadline = time.monotonic() + 5
        while bridge_process.status().get("paused", False) is not paused:
            assert time.monotonic() < deadline, bridge_process.log()
            time.sleep(0.02)

    def sent(self):
        with self.lock:
            return [command["action"] for command in self.commands]


class OwnedBridgePauseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bridge = Bridge(temp.name)
        self.bridge.start()
        self.addCleanup(self.bridge.stop)
        self.extension = PausableExtension(self.bridge, {
            "click": {"ok": True}, "getSnapshot": {"snapshot": "- heading"}, "newTab": {"ok": True, "tabId": 5},
            "screenPoint": POINT, "checkTabWrite": {"ok": True}, "restoreActiveTab": {"ok": True, "restored": True},
            "requestTab": {"ok": True, "tabId": 3, "owned": True}})
        self.addCleanup(self.extension.close)

    def call(self, path, body=None, status=200):
        headers = self.bridge.auth()
        if body is not None:
            headers["Content-Type"] = "application/json"
        code, _, text = _request(self.bridge.http_port, "GET" if body is None else "POST", path, headers,
                                 self.bridge.host, None if body is None else json.dumps(body), timeout=20)
        self.assertEqual(code, status, text)
        return json.loads(text)

    def test_status_reports_it_and_admitted_calls_are_refused_before_the_extension(self):
        self.assertNotIn("paused", self.call("/api/status"))
        self.extension.pause(self.bridge)
        self.assertIs(self.call("/api/status")["paused"], True)
        self.assertIs(self.call("/api/status?diagnostics=true")["paused"], True)
        # Writes, a new tab and OS input are refused at admission: no ownership probe, no screen
        # point, no approval question reaches the extension.
        for path, body in (("/api/click", {"tabId": 5, "ref": "e1"}), ("/api/new-tab", {"url": "https://example.com/"}),
                           ("/api/trusted-click", {"tabId": 5, "selector": "#go"}),
                           ("/api/trusted-type", {"tabId": 5, "selector": "#q", "text": "x"}),
                           ("/api/trusted-press-key", {"tabId": 5, "selector": "#q", "keys": "Enter"}),
                           ("/api/trusted-drag", {"tabId": 5, "selector": "#a", "to": "#b"}),
                           ("/api/js", {"tabId": 5, "code": "1"}), ("/api/reload-extension", {})):
            with self.subTest(path=path):
                assert_refused(self, self.call(path, body, status=403))
        # A container, keep-alive pings, a tab pool and a cached page text are refused as a whole, so a
        # script stops there too instead of reading refusals inside a 200 reply.
        commands = [{"action": "click", "ref": "e1"}, {"action": "sleep", "ms": 60000}, {"action": "snapshot"}]
        for path, body in (("/api/batch", {"tabId": 5, "commands": commands}),
                           ("/api/workflow", {"name": "x", "tabId": 5}),
                           ("/api/retry", {"tabId": 5, "command": commands[0]}),
                           ("/api/broadcast", {"tabIds": [5], "command": commands[0]}),
                           ("/api/keep-alive", {"tabIds": [5], "intervalSeconds": 10}),
                           ("/api/tab-pool", {"size": 2}), ("/api/pool-acquire", {}),
                           ("/api/page-text", {"tabId": 5}),
                           ("/api/helper-approval", {"domain": "example.com", "sha256": "a" * 64, "load": True})):
            with self.subTest(path=path):
                assert_refused(self, self.call(path, body, status=403))
        self.assertEqual(self.extension.sent(), [])
        # Stopping keep-alive pings is no agent work.
        self.assertIn("stopped", json.dumps(self.call("/api/keep-alive-stop", {})))
        # The bridge's own reads still answer.
        self.assertIs(self.call("/api/health")["extension_connected"], True)
        self.assertIn("entries", self.call("/api/audit", {"limit": 5}))
        self.assertIn("lines", self.call("/api/logs", {}))
        self.assertIn("readonly", self.call("/api/get-policy"))
        # Resumed in the popup: the next call goes through, with nothing restarted.
        self.extension.pause(self.bridge, False)
        self.assertNotIn("paused", self.call("/api/status"))
        self.assertEqual(self.call("/api/click", {"tabId": 5, "ref": "e1"}), {"ok": True})
        self.assertEqual(self.extension.sent(), ["click"])

    def test_the_extensions_refusal_of_a_read_is_not_retryable(self):
        # The extension refuses what the bridge does not admit (reads); the bridge marks other coded
        # refusals of a read retryable.
        self.extension.replies["getSnapshot"] = dict(EXTENSION_REFUSAL)
        assert_refused(self, self.call("/api/snapshot", {"tabId": 5}))
        assert_refused(self, self.call("/api/snapshot?tabId=5"))

    def test_no_agent_callable_path_changes_the_state(self):
        self.extension.pause(self.bridge)
        # browser_set_policy: no field of the policy API is the switch.
        for body in ({"paused": False}, {"paused": False, "readonly": False, "ask": False},
                     {"pause": False, "resume": True, "allow": [], "deny": []}):
            policy = self.call("/api/set-policy", body)["policy"]
            self.assertFalse({"paused", "pause", "resume"} & set(policy), policy)
            self.assertIs(self.call("/api/status")["paused"], True)
        self.assertNotIn("paused", inspect.signature(tools.browser_set_policy).parameters)
        # The HTTP API: no route sets it, and a status request's query or body does not either.
        for path in ("/api/pause", "/api/unpause", "/api/paused", "/api/set-paused", "/api/setPaused"):
            for body in ({"paused": False}, None):
                with self.subTest(path=path, body=body):
                    self.assertEqual(self.call(path, body, status=404), {"error": "Not found"})
        # /api/resume is browser_resume's: it continues a stopped container call, not a paused browser.
        self.assertEqual(self.call("/api/resume", {"paused": False}, status=404)["code"], "checkpoint_not_found")
        self.assertIs(self.call("/api/status?paused=false")["paused"], True)
        self.assertEqual(self.call("/api/mcp-activity", {"paused": False}), {"ok": True})
        # Only the extension's socket reports it; a client of the HTTP API has no way onto that socket.
        assert_refused(self, self.call("/api/click", {"tabId": 5, "ref": "e1", "paused": False}, status=403))
        self.assertIs(self.call("/api/status")["paused"], True)
        self.assertEqual(self.extension.sent(), [])

    def test_a_reconnected_extension_reports_again(self):
        # The state belongs to the connection: a browser that restarts paused says so when it connects.
        self.extension.pause(self.bridge)
        self.extension.close()
        deadline = time.monotonic() + 5
        while self.bridge.status()["extension_connected"]:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        self.assertNotIn("paused", self.bridge.status())
        again = PausableExtension(self.bridge, {})
        self.addCleanup(again.close)
        again.pause(self.bridge)
        assert_refused(self, self.call("/api/click", {"tabId": 5, "ref": "e1"}, status=403))


class Paused(unittest.TestCase):
    """In-process: bridge.extension_info says paused, as after the extension's message."""

    def setUp(self):
        self.info = patch.dict(bridge.extension_info, {"paused": True})
        self.info.start()
        self.addCleanup(self.info.stop)

    def resume(self):
        bridge.extension_info["paused"] = False


class PausedAdmissionTests(Paused):
    def test_every_admitted_action_is_refused_before_policy_and_approval(self):
        for action, params in (("click", {"tabId": 5}), ("trustedClick", {"tabId": "not a tab"}),
                               ("navigate", {"url": "https://example.com/"}), ("sleep", {}), ("getSnapshot", {}),
                               ("fillCredentials", {"tabId": 5}), ("cookies", {"op": "get"})):
            with self.subTest(action=action):
                assert_refused(self, bridge._check_policy(action, params))
        # A handoff request goes on to the extension, which decides (tests/pause.cjs).
        self.assertIsNone(bridge._check_policy("requestTab", {"tabId": 5}))
        self.resume()
        self.assertIsNone(bridge._check_policy("click", {"tabId": 5}))
        del bridge.extension_info["paused"]
        self.assertIsNone(bridge._paused_error(), "an extension that never reports it is not paused")

    def test_ask_before_act_does_not_ask_while_paused(self):
        # Without the pause check a cookies step is held for the user's confirmation.
        with patch.dict(bridge._policy, {"ask": True}), \
                patch.object(bridge, "send_to_extension", new=AsyncMock(return_value={"ok": True})) as sent:
            assert_refused(self, asyncio.run(bridge.run_command({"action": "cookies", "op": "get"})))
            sent.assert_not_awaited()

    def test_a_container_steps_tool_approval_passes_the_refusal_on(self):
        # The extension refuses a new approval request; the step reports the pause, not a declined tool.
        self.resume()  # the bridge has not heard yet
        with patch.object(bridge, "_send_to_extension_raw", new=AsyncMock(return_value=dict(EXTENSION_REFUSAL))):
            assert_refused(self, asyncio.run(bridge._ask_tool_in_browser("browser_cookies", "{}")))

    def test_a_refused_step_is_failed_not_unknown(self):
        self.assertEqual(bridge._result_status(dict(EXTENSION_REFUSAL)), "failed")
        self.assertIn("paused_by_user", bridge._PERSISTENT_FAILURE_CODES)


class PausedOsInputTests(Paused):
    """The user pauses after the extension answered: the bridge sends nothing to the OS."""

    def setUp(self):
        super().setUp()
        self.timeline = []
        self.extension = Extension(self.timeline)
        self.os = {name: patch.object(bridge, name).start() for name in (
            "_focus_browser_window", "_browser_not_at_point", "_native_click_screen", "_mac_drag_screen",
            "_mac_post_char", "_mac_post_key", "_mac_post_chord")}
        for target in (
            patch.object(bridge.sys, "platform", "darwin"),
            patch.object(bridge, "_mac_click_backend", return_value="quartz"),
            patch.object(bridge, "_mac_keyboard_unavailable", return_value=None),
            patch.object(bridge, "_mac_drag_unavailable", return_value=None),
            patch.object(bridge, "_mac_window_at", return_value=(42, "Zen", (0, 0, 1920, 1080))),
            patch.object(bridge, "_mac_frontmost_pid", return_value=42),
            patch.object(bridge, "send_to_extension", new=lambda *a, **k: self.extension(*a, **k)),
            patch.object(bridge.asyncio, "sleep", new_callable=AsyncMock),
        ):
            target.start()
        self.addCleanup(patch.stopall)
        self.os["_browser_not_at_point"].return_value = None
        self.os["_native_click_screen"].return_value = {"ok": True, "backend": "quartz"}

    def actions(self):
        return [action for action, _ in self.timeline]

    def assert_no_os_input(self):
        for name, mock in self.os.items():
            mock.assert_not_called()

    def test_a_click_a_drag_and_keys_are_refused_and_the_users_tab_comes_back(self):
        for name, call in (
            ("click", lambda: bridge.trusted_click({"tabId": 396, "selector": "#go", "focus": True})),
            ("drag", lambda: bridge.trusted_drag({"tabId": 396, "selector": "#a", "to": "#b"})),
            ("type", lambda: bridge.trusted_type({"tabId": 396, "selector": "#q", "text": "secret"})),
            ("press", lambda: bridge.trusted_press_key({"tabId": 396, "selector": "#q", "keys": "Meta+V"})),
        ):
            with self.subTest(name=name):
                self.timeline.clear()
                assert_refused(self, asyncio.run(call()))
                self.assert_no_os_input()
                # The tab the extension showed for the input is given back: restoreActiveTab is not refused.
                self.assertEqual(self.actions()[-1], "restoreActiveTab")
                self.assertNotIn("agentInput", self.actions())
        # Resumed, the same click reaches the OS.
        self.resume()
        self.assertTrue(asyncio.run(bridge.trusted_click({"tabId": 396, "selector": "#go"}))["ok"])
        self.os["_native_click_screen"].assert_called_once()

    def test_typing_stops_at_the_key_after_the_pause(self):
        self.resume()
        self.os["_mac_post_char"].side_effect = lambda char: char == "b" and bridge.extension_info.update(paused=True)
        result = asyncio.run(bridge.trusted_type({"tabId": 396, "selector": "#q", "text": "abcd"}))
        self.assertEqual([call.args[0] for call in self.os["_mac_post_char"].call_args_list], ["a", "b"])
        self.assertEqual((result["code"], result["retryable"], result["state"]),
                         ("paused_by_user", False, {"paused": True, "keysSent": 2}))
        # What happened: two keys reached the page, so "nothing was done" would be wrong.
        self.assertEqual(result["error"], "Paused by the user while typing; 2 of 4 keys were sent, nothing more was typed")
        self.assertEqual(self.actions()[-1], "restoreActiveTab")


class PausedTerminalSignInTests(Paused):
    def setUp(self):
        super().setUp()
        entry = {"tabId": 9, "origin": "https://shop.example", "owner": "agent", "client": "agent", "userTab": False,
                 "status": "pending", "fills": 0, "typing": False, "submitted": False,
                 "expires": time.monotonic() + 300}
        requests = patch.dict(bridge._credential_requests, {"abcd-efgh": entry}, clear=True)
        requests.start()
        self.addCleanup(requests.stop)
        self.entry = entry
        self.sent = AsyncMock(return_value={"ok": True, "origin": "https://shop.example", "title": "Sign in",
                                            "fields": ["password"]})
        for target in (patch.object(bridge, "send_to_extension", new=self.sent),
                       patch.object(bridge, "_publish_sign_ins", new=AsyncMock())):
            target.start()
            self.addCleanup(target.stop)

    def credentials(self, op, **body):
        return asyncio.run(bridge._credentials({"op": op, "code": "abcd-efgh", **body}))

    def test_describe_and_fill_are_refused_and_the_request_stays_pending(self):
        for op, body in (("describe", {}), ("fill", {"values": {"password": "c0rrect-horse"}})):
            with self.subTest(op=op):
                result = self.credentials(op, **body)
                self.assertEqual((result["code"], result["retryable"], result["state"]),
                                 ("paused_by_user", False, {"paused": True}))
                # The terminal shows the hint to the user, who can resume.
                self.assertEqual(result["hint"],
                                 "Turn Pause off in the Kitsune toolbar popup, then run this command again.")
                self.assertNotIn("c0rrect-horse", json.dumps(result))
        self.sent.assert_not_awaited()
        self.assertEqual((self.entry["status"], self.entry["fills"]), ("pending", 0))
        # Resumed, the same code still signs in.
        self.resume()
        self.assertEqual(self.credentials("describe")["fields"], ["password"])
        # Declining in the terminal is the user's answer, paused or not.
        bridge.extension_info["paused"] = True
        self.assertEqual(self.credentials("decline"), {"ok": True})
        self.assertEqual(self.entry["status"], "declined")


class PausedScriptTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_script_stops_at_its_next_operation_and_cannot_catch_the_refusal(self):
        for call, route in (("tab.snapshot()", "/api/snapshot"), ("tab.click('e2')", "/api/click"),
                            ("browser.new_tab('https://example.com/')", "/api/new-tab"),
                            ("tab.wait_for(text='Saved', timeout=100)", "/api/wait-for-text")):
            with self.subTest(route=route):
                client = Client({route: dict(EXTENSION_REFUSAL)})
                code = ("tab.fill('#name', 'Ada')\n"
                        f"try:\n    {call}\n"
                        "except BaseException:\n    tab.fill('#other', 'must not run')\n")
                result = await script_runner.run_python(code, client, tab_id=7)
                self.assertEqual((result["ok"], result["code"], result["retryable"]),
                                 (False, "script_operation_failed", False), result)
                assert_refused(self, result["failed_operation"])
                # Completed work is reported, not replayed; nothing follows the refused operation.
                self.assertEqual([called for _, called, _ in client.calls], ["/api/fill", route])
                self.assertEqual([entry["status"] for entry in result["operations"]], ["ok", "failed"])
                self.assertIn("The user paused Kitsune: tell them and wait", result["hint"])
                self.assertIn("run only the remaining work in a new script", result["hint"])
                self.assertNotIn("Inspect the page", result["hint"])

    async def test_a_script_does_not_start_while_paused(self):
        # Its local Python would run although every browser call is refused: with or without a
        # current tab, and also when it makes no browser call at all.
        calls = []

        def request(method, route, **kwargs):
            calls.append(route)
            return {"status": "running", "paused": True} if route == "/api/status" else dict(EXTENSION_REFUSAL)

        for current, code in ((None, "result = tab.text()"), (7, "open('/nonexistent/x', 'w')")):
            with self.subTest(current=current), patch.object(playwright_tools, "_current_tab", current), \
                    patch.object(server._client, "request", side_effect=request), \
                    patch.object(script_runner, "run_python", new_callable=AsyncMock) as run:
                calls.clear()
                result = await server.browser_run_python(code)
            self.assertTrue(result.isError)
            assert_refused(self, json.loads(result.content[0].text))
            self.assertEqual(calls, ["/api/status", "/api/tabs"])
            run.assert_not_called()

    async def test_a_script_starts_as_before_when_not_paused(self):
        calls = []

        def request(method, route, **kwargs):
            calls.append(route)
            return {"status": "running"} if route == "/api/status" else {"tabs": []}

        with patch.object(playwright_tools, "_current_tab", 7), patch.object(server, "HELPERS_DIRECTORY", None), \
                patch.object(server._client, "request", side_effect=request), \
                patch.object(script_runner, "run_python", new_callable=AsyncMock, return_value={"ok": True}) as run:
            await server.browser_run_python("result = 1")
        self.assertEqual(calls, ["/api/status"], "one bridge-only read, nothing sent to the browser")
        run.assert_awaited_once()


class _PausableFake(FakeExtension):
    paused = False

    async def __call__(self, action, params=None, timeout=30):
        if self.paused and action != "checkTabWrite":
            return dict(EXTENSION_REFUSAL)
        return await super().__call__(action, params, timeout)


class PausedResumeTests(ElicitationTestCase):
    ask = True

    def setUp(self):
        super().setUp()
        self.extension = _PausableFake()
        for patcher in (patch.dict(server._direct_checkpoints, clear=True), patch.dict(bridge.extension_info)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_held_call_resumed_while_paused_keeps_its_checkpoint(self):
        # The rerun would be refused and the checkpoint gone: after the pause the same call and token
        # would answer checkpoint_not_found.
        self.extension.url = "https://example.test/form"
        result, held = self.call("browser_recover", {"action": "tool", "name": "browser_click",
                                                     "arguments": {"target": "#send"}})
        self.assertEqual((held["code"], held["state"]["reason"]), ("needs_user", "approval"))
        resume = {"action": "resume", "call": held["call"], "resume_token": held["resume_token"]}
        bridge.extension_info["paused"] = self.extension.paused = True
        result, refused = self.call("browser_recover", resume)
        self.assertTrue(result.isError)
        assert_refused(self, refused)
        self.assertIn(held["call"], server._direct_checkpoints)
        self.assertEqual(self.extension.actions("click"), [])
        bridge.extension_info["paused"] = self.extension.paused = False
        with patch.dict(bridge._policy, {"ask": False}):
            result, done = self.call("browser_recover", resume)
        self.assertFalse(result.isError, done)
        self.assertEqual(len(self.extension.actions("click")), 1)
        self.assertEqual(server._direct_checkpoints, {})


if __name__ == "__main__":
    unittest.main()
