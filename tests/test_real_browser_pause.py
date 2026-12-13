"""#762 in a real browser: the toolbar popup's Pause switch stops every agent command until the user
turns it off, and survives an extension reload and a browser restart.

Opt-in via real_browser_harness.py. The switch is clicked in the extension's real toolbar popup,
opened as in test_real_browser_handoff; nothing else sets the state. What a page received is read in
the browser's parent process, since a paused extension answers no agent read.

No OS input is ever sent: browser_trusted_click is aimed at the user's own tab, which refuses it
with user_tab_read_only whenever the pause does not (tests/test_pause.py mocks the OS calls).
"""
import asyncio
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import time
from unittest.mock import patch

from kitsune.task_modes import OWNER_HEADER
import real_browser_harness as harness
from test_bridge_security import _request
from test_real_browser_handoff import EXTENSION_RELOADS, POPUP, POPUP_CLOSES
from test_real_browser_tool_approvals import _mcp

# Reads the popup's Pause switch and, with click, clicks the element with that id once it can be.
PAUSE_FRAME = r"""(name, click) => {
  const doc = content.document;
  const toggle = doc.getElementById('pause-switch');
  const ready = doc.readyState === 'complete' && !!toggle && !toggle.disabled;
  const target = click && doc.getElementById(click);
  let clicked = false;
  if (ready && target && !target.disabled) {
    target.click();
    clicked = true;
  }
  const text = id => doc.getElementById(id)?.textContent ?? null;
  sendAsyncMessage(name, {ready, clicked, checked: toggle?.checked ?? null, note: text('pause-note'),
    section: doc.getElementById('pause')?.className ?? null, count: text('count'), result: text('result')});
}"""
# The toolbar button as the user sees it: the badge text and the tooltip background.js set.
TOOLBAR = """(async () => {
  const {ExtensionParent} = ChromeUtils.importESModule('resource://gre/modules/ExtensionParent.sys.mjs');
  const action = ExtensionParent.apiManager.global.browserActionFor(WebExtensionPolicy.getByID(%s).extension);
  return {badge: action.action.getProperty(null, 'badgeText'), title: action.action.getProperty(null, 'title')};
})()"""
# The titles of the open tabs whose URL starts with a prefix, read without the extension.
TITLES = """(async () => [...Services.wm.getEnumerator('navigator:browser')].flatMap(win => win.gBrowser.tabs)
  .filter(tab => tab.linkedBrowser.currentURI.spec.startsWith(%s)).map(tab => tab.linkedBrowser.contentTitle))()"""
REFUSED = ("paused_by_user", False, {"paused": True})
OWNER = "e2e-pause"


class _Page(BaseHTTPRequestHandler):
    """A page whose button counts its clicks in the title."""

    def do_GET(self):
        body = (b"<!doctype html><title>pause page</title><p>Pause fixture</p>"
                b"<button id=act onclick=\"document.title='acted:' + (window.acts=(window.acts||0)+1)\">Act</button>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _PauseSuite(harness.RealBrowserTestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = harness.FixtureServer(_Page)
        cls.addClassCleanup(cls.site.stop)
        super().setUpClass()
        # The suite's own bridge requests and its MCP servers are one client: each closes the other's tabs.
        auth = cls.bridge.auth
        owner = patch.object(cls.bridge, "auth", side_effect=lambda: {**auth(), OWNER_HEADER: OWNER})
        owner.start()
        cls.addClassCleanup(owner.stop)

    def setUp(self):
        self.env = dict(self.bridge.env, KITSUNE_OWNER_ID=OWNER)
        self.addCleanup(self.parent, POPUP_CLOSES % json.dumps(harness.EXTENSION_ID))
        self.addCleanup(self.resume)

    def parent(self, script):
        debugger = harness.RemoteDebugger(self.browser.rdp_port)
        try:
            return debugger.evaluate_in_parent(script)
        finally:
            debugger.close()

    def popup(self, click=None):
        return self.parent(POPUP % {"extension": json.dumps(harness.EXTENSION_ID),
                                    "frame": json.dumps(PAUSE_FRAME), "click": json.dumps(click)})

    def paused(self):
        return self.bridge.status().get("paused", False)

    def set_paused(self, on):
        """Turn the popup's switch on or off, as the user does, and wait until the bridge knows."""
        deadline = time.monotonic() + 30
        clicked = False
        while time.monotonic() < deadline:
            state = self.popup()
            if state["ready"] and state["checked"] is on and self.paused() is on:
                self.parent(POPUP_CLOSES % json.dumps(harness.EXTENSION_ID))
                return state
            if state["ready"] and state["checked"] is not on and not clicked:
                clicked = self.popup("pause-switch")["clicked"]
            time.sleep(0.3)
        self.fail(f"the popup's switch did not turn {'on' if on else 'off'}: {self.popup()} {self.bridge.status()}")

    def resume(self):
        if self.paused():
            self.set_paused(False)

    def request(self, path, body=None):
        """(HTTP status, decoded reply): a refusal at the bridge's admission answers 403."""
        headers = self.bridge.auth()
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, _, text = _request(self.bridge.http_port, "GET" if body is None else "POST", path, headers,
                                   self.bridge.host, None if body is None else json.dumps(body), timeout=90)
        return status, json.loads(text)

    def assert_refused(self, result):
        self.assertEqual((result.get("code"), result.get("retryable"), result.get("state")), REFUSED, result)
        self.assertIn("Tell the user and wait; do not retry, open other tabs or work around it", result["hint"])

    def titles(self):
        return self.parent(TITLES % json.dumps(self.site.origin))

    def toolbar(self):
        return self.parent(TOOLBAR % json.dumps(harness.EXTENSION_ID))

    def agent_tab(self):
        tab = self.assert_ok(self.call("/api/new-tab", {"url": self.site.origin + "/", "wait": True, "timeout": 15000}))
        self.addCleanup(self.close_tab, tab["tabId"])
        return tab["tabId"]

    def close_tab(self, tab_id):
        self.resume()
        self.request("/api/close-tab", {"tabId": tab_id})

    def wait_for_paused_extension(self, after_generation):
        """wait_for_extension for a paused browser: it lists no tabs, so the status answers for it."""
        deadline = time.monotonic() + harness.START_TIMEOUT
        while time.monotonic() < deadline:
            status = self.bridge.status()
            if (status["extension_connected"] and status["extension_generation"] > after_generation
                    and status.get("paused")):
                return status
            time.sleep(0.1)
        self.fail("the extension did not come back paused:\n" + self.bridge.log()[-2000:] + self.browser.log())


class RealBrowserPauseTests(_PauseSuite):
    def test_every_call_is_refused_until_the_popup_resumes(self):
        tab = self.agent_tab()
        user_tab = next(t["id"] for t in self.call("/api/tabs")["tabs"] if not t["owned"])
        self.assertEqual(self.toolbar(), {"badge": "", "title": "Kitsune"})
        state = self.set_paused(True)
        self.assertEqual(state["section"], "pause paused")
        self.assertIn("Paused: every agent command is refused", state["note"])
        self.assertEqual(self.toolbar(), {"badge": "||", "title": "Kitsune (paused)"})
        self.assertIs(self.call("/api/status")["paused"], True)

        # Reads are refused by the extension; writes, OS input, containers, keep-alive pings and a
        # page text the cache could answer at the bridge's admission.
        for path, body, status in (
            ("/api/snapshot", {"tabId": tab}, 200), ("/api/page-text", {"tabId": tab}, 403), ("/api/tabs", None, 200),
            ("/api/batch", {"tabId": tab, "commands": [{"action": "click", "selector": "#act"},
                                                     {"action": "snapshot"}]}, 403),
            ("/api/keep-alive", {"tabIds": [tab], "intervalSeconds": 10}, 403),
            ("/api/screenshot", {"tabId": tab}, 500), ("/api/query", {"tabId": tab, "selector": "button"}, 403),
            ("/api/click", {"tabId": tab, "selector": "#act"}, 403),
            ("/api/new-tab", {"url": self.site.origin + "/second"}, 403),
            ("/api/navigate", {"tabId": tab, "url": self.site.origin + "/elsewhere"}, 403),
            ("/api/js", {"tabId": tab, "code": "document.title = 'scripted'"}, 403),
            ("/api/close-tab", {"tabId": tab}, 403), ("/api/reload-extension", {}, 403),
            ("/api/trusted-click", {"tabId": user_tab, "selector": "body"}, 403),
            ("/api/history-search", {"query": "pause"}, 200),
        ):
            with self.subTest(path=path):
                code, result = self.request(path, body)
                self.assertEqual(code, status, result)
                self.assert_refused(result)
        self.assertEqual(self.titles(), ["pause page"], "nothing reached the page, opened a tab or closed one")

        # No agent-callable path lifts it: not the policy API, not a route.
        self.assertNotIn("paused", self.call("/api/set-policy", {"paused": False, "readonly": False})["policy"])
        for path in ("/api/pause", "/api/unpause", "/api/set-paused"):
            self.assertEqual(self.request(path, {"paused": False}), (404, {"error": "Not found"}))
        self.assertIs(self.call("/api/status")["paused"], True)
        self.assert_refused(self.request("/api/snapshot", {"tabId": tab})[1])
        # The bridge's own reads answer.
        self.assertIs(self.call("/api/health", {})["extension_connected"], True)
        self.assertTrue(any(entry["action"] == "newTab" and entry["ok"]
                            for entry in self.call("/api/audit", {"limit": 50})["entries"]))

        # Turning the switch off lets the next call through; nothing was restarted or queued.
        generation = self.bridge.status()["extension_generation"]
        state = self.set_paused(False)
        self.assertEqual(state["section"], "pause")
        self.assertEqual(self.toolbar(), {"badge": "", "title": "Kitsune"})
        status = self.call("/api/status")
        self.assertNotIn("paused", status)
        self.assertEqual(status["extension_generation"], generation)
        self.assertEqual(self.titles(), ["pause page"])
        self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": "#act"}))
        self.assertEqual(self.titles(), ["acted:1"])
        self.assertIn("Pause fixture", self.call("/api/page-text", {"tabId": tab})["text"])
        # The same OS click now gets past the pause, to the refusal that protects the user's tab.
        code, result = self.request("/api/trusted-click", {"tabId": user_tab, "selector": "body"})
        self.assertEqual(result.get("code"), "user_tab_read_only", result)

    def test_the_popups_own_requests_work_while_paused(self):
        self.agent_tab()
        self.set_paused(True)
        self.assertEqual(self.titles(), ["pause page"])
        deadline = time.monotonic() + 20
        while (state := self.popup())["count"] != "1":
            self.assertLess(time.monotonic(), deadline, state)
            time.sleep(0.3)
        self.assertTrue(self.popup("close-all")["clicked"])
        while self.titles():
            self.assertLess(time.monotonic(), deadline, "Close agent tabs did not close the agent's tab")
            time.sleep(0.3)
        state = self.popup()
        self.assertIn("Closed 1 tab", state["result"])
        self.assertIs(state["checked"], True, "closing tabs does not resume")
        self.assertIs(self.paused(), True)

    def test_the_state_survives_an_extension_reload(self):
        tab = self.agent_tab()
        self.set_paused(True)
        generation = self.bridge.status()["extension_generation"]
        # As about:debugging's Reload does: the agent's own browser_reload_extension is refused.
        self.assertEqual(self.request("/api/reload-extension", {})[0], 403)
        self.parent(EXTENSION_RELOADS % json.dumps(harness.EXTENSION_ID))
        self.wait_for_paused_extension(generation)
        self.assert_refused(self.request("/api/snapshot", {"tabId": tab})[1])
        self.assert_refused(self.request("/api/click", {"tabId": tab, "selector": "#act"})[1])
        self.assertEqual(self.toolbar(), {"badge": "||", "title": "Kitsune (paused)"})
        self.assertIs(self.popup()["checked"], True)
        self.assertEqual(self.titles(), ["pause page"])
        self.set_paused(False)
        self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": "#act"}))
        self.assertEqual(self.titles(), ["acted:1"])

    async def tool(self, session, name, arguments):
        result = await session.call_tool(name, arguments)
        return result.isError, json.loads(result.content[-1].text)

    def test_mcp_tools_report_the_pause(self):
        async def run():
            # The direct tools (KITSUNE_SCRIPTING=0 in the harness environment).
            async with _mcp(self.env, name="kitsune-e2e-pause") as session:
                page = self.site.origin + "/"
                error, opened = await self.tool(session, "browser_tabs", {"action": "new", "url": page})
                self.assertFalse(error, opened)
                tabs = self.call("/api/tabs")["tabs"]
                tab_id = next(t["id"] for t in tabs if t["url"] == page)  # the core browser_tabs answers by index
                self.addCleanup(self.close_tab, tab_id)
                user_tab = next(t["id"] for t in tabs if not t["url"].startswith(self.site.origin))
                await asyncio.to_thread(self.set_paused, True)
                error, status = await self.tool(session, "browser_tools_call", {"name": "browser_status"})
                self.assertFalse(error, status)
                self.assertIs(status["paused"], True)
                for name, arguments in (
                    ("browser_snapshot", {}), ("browser_click", {"target": "#act"}),
                    ("browser_tabs", {"action": "new", "url": page}), ("browser_tabs", {"action": "list"}),
                    ("browser_tools_call", {"name": "browser_trusted_click",
                                            "arguments": {"selector": "body", "tab_id": user_tab}}),
                ):
                    with self.subTest(tool=name, arguments=arguments):
                        error, result = await self.tool(session, name, arguments)
                        self.assertTrue(error, result)
                        self.assert_refused(result)
                error, batch = await self.tool(session, "browser_tools_call", {"name": "browser_batch", "arguments": {
                    "tab_id": tab_id, "commands": [{"action": "click", "selector": "#act"}]}})
                self.assert_refused(batch)
                # browser_set_policy is no way out.
                error, policy = await self.tool(session, "browser_tools_call", {
                    "name": "browser_set_policy", "arguments": {"readonly": False, "ask": False}})
                self.assertFalse(error, policy)
                self.assertIs(self.paused(), True)
                self.assert_refused((await self.tool(session, "browser_snapshot", {}))[1])
                self.assertEqual(self.titles(), ["pause page"])
                await asyncio.to_thread(self.set_paused, False)
                error, clicked = await self.tool(session, "browser_click", {"target": "#act"})
                self.assertFalse(error, clicked)
                self.assertEqual(self.titles(), ["acted:1"])

        asyncio.run(asyncio.wait_for(run(), 120))

    def test_a_script_stops_at_its_next_operation(self):
        async def run():
            async with _mcp(dict(self.env, KITSUNE_SCRIPTING="1"), name="kitsune-e2e-pause-script") as session:
                error, opened = await self.tool(session, "browser_tabs",
                                                {"action": "new", "url": self.site.origin + "/"})
                self.assertFalse(error, opened)
                error, selected = await self.tool(session, "browser_run_python", {"code": "result = tab.id"})
                self.assertFalse(error, selected)
                self.addCleanup(self.close_tab, selected["result"])
                # One click, then reads until the user pauses; the second click must never run.
                code = ("tab.click('#act')\n"
                        "for _ in range(120):\n    tab.info()\n    time.sleep(0.25)\n"
                        "tab.click('#act')\nresult = 'finished'")
                running = asyncio.create_task(self.tool(session, "browser_run_python", {"code": code, "timeout": 60}))
                deadline = time.monotonic() + 20
                while await asyncio.to_thread(self.titles) != ["acted:1"]:
                    self.assertLess(time.monotonic(), deadline, "the script's first click did not land")
                    await asyncio.sleep(0.2)
                await asyncio.to_thread(self.set_paused, True)
                error, stopped = await asyncio.wait_for(running, 30)
                self.assertTrue(error, stopped)
                self.assertEqual((stopped["code"], stopped["retryable"]), ("script_operation_failed", False), stopped)
                self.assert_refused(stopped["failed_operation"])
                self.assertIn("tell them and wait", stopped["hint"])
                operations = stopped["operations"]
                self.assertEqual((operations[0]["route"], operations[0]["status"]), ("/api/click", "ok"), operations)
                self.assertEqual((operations[-1]["route"], operations[-1]["status"]), ("/api/page-info", "failed"),
                                 operations)
                # A script called while paused does not start: its local Python would run although every
                # browser call is refused. Here the session has a current tab and the script calls nothing.
                probe = Path(self.bridge.home, "paused-script-ran")
                error, refused = await self.tool(session, "browser_run_python",
                                                 {"code": f"open({str(probe)!r}, 'w').close()\nresult = 'ran'"})
                self.assertTrue(error, refused)
                self.assert_refused(refused)
                self.assertFalse(probe.exists(), "the script's Python ran while paused")
                self.assertEqual(self.titles(), ["acted:1"], "completed work is not replayed, nothing else ran")
                await asyncio.to_thread(self.set_paused, False)
                error, done = await self.tool(session, "browser_run_python", {"code": "result = tab.info()['title']"})
                self.assertFalse(error, done)
                self.assertEqual(done["result"], "acted:1")

        asyncio.run(asyncio.wait_for(run(), 150))


class RealBrowserPauseRestartTests(_PauseSuite):
    # The suites install the extension as a temporary add-on, which the browser removes when it
    # quits, with its storage. A permanently installed extension keeps its storage.local across
    # restarts; these keep a temporary one's too, as Mozilla documents for testing storage.
    PROFILE_PREFS = {"extensions.webextensions.keepStorageOnUninstall": True,
                     "extensions.webextensions.keepUuidOnUninstall": True}

    def test_the_state_survives_a_browser_restart(self):
        self.set_paused(True)
        debugger = harness.RemoteDebugger(self.browser.rdp_port)
        try:
            debugger.evaluate_in_parent(
                "(setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eAttemptQuit), 100), true)")
        finally:
            debugger.close()
        self.browser.process.wait(timeout=60)
        self.assertNotIn("paused", self.bridge.status(), "no extension is connected")
        generation = self.bridge.status()["extension_generation"]
        self.browser.start()
        self.wait_for_paused_extension(generation)
        self.assert_refused(self.request("/api/tabs")[1])
        self.assert_refused(self.request("/api/new-tab", {"url": self.site.origin + "/"})[1])
        self.assertEqual(self.titles(), [])
        self.assertEqual(self.toolbar(), {"badge": "||", "title": "Kitsune (paused)"})
        self.assertIs(self.popup()["checked"], True)
        # Only the popup resumes it, and then at once.
        self.set_paused(False)
        tab = self.agent_tab()
        self.assertEqual(self.titles(), ["pause page"])
        self.assertIn("Pause fixture", self.call("/api/page-text", {"tabId": tab})["text"])
