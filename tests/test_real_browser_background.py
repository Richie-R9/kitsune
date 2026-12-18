"""Background-only MCP end to end. No actual accounts, personal profiles or OS input."""

import asyncio
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import real_browser_harness as harness
from scripts.build_extension import build, project_version


class _Site(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        if self.path == "/private":
            self.send_header("Set-Cookie", "test_session=demo; Path=/; HttpOnly; SameSite=Lax")
            html = "<title>Personal draft</title><textarea>private notes</textarea>"
        else:
            label = "Welcome back" if "test_session=demo" in self.headers.get("Cookie", "") else "Guest"
            html = f"""<title>Test shop</title><h1>{label}</h1>
              <input id="field"><button id="preview" onclick="document.querySelector('output').textContent =
              document.querySelector('input').value">Preview</button><output></output>
              <form action="/sent"><button id="send" type="submit">Send</button></form>
              <div style="height:3000px"></div>"""
        self.end_headers()
        self.wfile.write(html.encode())

    def log_message(self, *args):
        pass


@asynccontextmanager
async def session(env):
    params = StdioServerParameters(command=sys.executable, args=["-m", "kitsune.background_server"], env=env)
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        yield client


async def call(client, name, **args):
    result = await client.call_tool("zen_" + name, args)
    if result.isError:
        raise AssertionError(result.content)
    return result.structuredContent or json.loads(result.content[0].text)


class RealBackgroundTests(harness.RealBrowserTestCase):
    variant = "signed"
    extension_id = harness.EXTENSION_ID
    BRIDGE_ENV = {"KITSUNE_BACKGROUND_ONLY": "1", "KITSUNE_DENIED_DOMAINS": "blocked.test"}

    @classmethod
    def setUpClass(cls):
        cls.site = harness.FixtureServer(_Site)
        cls.addClassCleanup(cls.site.stop)
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        # Build exactly the release variant, then let the harness point this copy at its private port.
        build(cls.variant, Path(temp.name, "extension"), project_version())
        with patch.object(harness, "REPO", Path(temp.name)), patch.object(harness, "EXTENSION_ID", cls.extension_id):
            super().setUpClass()

    @classmethod
    def wait_for_extension(cls, after_generation=0):
        # Ordinary /api/tabs is deliberately unavailable.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if cls.bridge.status().get("extension_build") == cls.variant:
                return
            time.sleep(.1)
        raise AssertionError(cls.bridge.log())

    @classmethod
    def parent(cls, expr):
        return cls.evaluate_for_artifacts("""(async () => {
          const win = Services.wm.getMostRecentWindow('navigator:browser');
          const {ExtensionParent} = ChromeUtils.importESModule('resource://gre/modules/ExtensionParent.sys.mjs');
          const tracker = ExtensionParent.apiManager.global.tabTracker;
          const tabs = win.gBrowser;
          """ + expr + "})()")

    def test_session_sharing_privacy_and_focus(self):
        origin = self.site.origin
        self.parent("win.openTrustedLinkIn(" + json.dumps(origin + "/private") + ", 'current');")
        deadline = time.monotonic() + 10
        while self.parent("return tabs.selectedBrowser.contentTitle") != "Personal draft":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.1)
        user = self.parent("""
          win.testSelects = 0;
          tabs.tabContainer.addEventListener('TabSelect', () => win.testSelects++);
          return tracker.getId(tabs.selectedTab);""")
        asyncio.run(self.exercise(user, origin))

    async def exercise(self, user, origin):
        async with session(self.bridge.env) as first, session(self.bridge.env) as second:
            self.assertEqual({t.name for t in (await first.list_tools()).tools},
                             {"zen_" + op for op in ("open", "tabs", "read", "navigate", "click", "fill", "scroll", "close")})
            self.assertEqual(await call(first, "tabs"), {"tabs": []})
            blocked = await call(first, "open", url="https://blocked.test/")
            self.assertEqual(blocked.get("code"), "domain_not_allowed", blocked)
            opened = await call(first, "open", url=origin + "/shop")
            self.assertTrue(opened.get("ok"), opened)
            tab = opened["tabId"]
            for client, target in ((first, user), (second, tab)):
                for op in ("read", "close"):
                    denied = await call(client, op, tab_id=target)
                    self.assertEqual(denied.get("code"), "tab_unavailable", denied)
                    self.assertNotIn("private", json.dumps(denied))
            self.assertEqual(await call(second, "tabs"), {"tabs": []})
            self.assertEqual([t["id"] for t in (await call(first, "tabs"))["tabs"]], [tab])
            page = await call(first, "read", tab_id=tab)
            self.assertIn("Welcome back", page.get("snapshot", ""), page)
            for op, args in (("fill", {"selector": "#field", "value": "draft123"}),
                             ("click", {"selector": "#preview"}), ("scroll", {"direction": "down"})):
                reply = await call(first, op, tab_id=tab, **args)
                self.assertNotIn("error", reply, reply)
            text = await call(first, "read", tab_id=tab, view="text")
            self.assertIn("draft123", text.get("text", ""), text)
            held = await call(first, "click", tab_id=tab, selector="#send")
            self.assertEqual(held.get("code"), "needs_user", held)
            self.assertNotIn("confirmToken", json.dumps(held))
            self.assertTrue((await call(first, "navigate", tab_id=tab, url=origin + "/second")).get("ok"))
            self.assertEqual(self.parent("return [tracker.getId(tabs.selectedTab), win.testSelects]"), [user, 0])
            # User selects an agent tab: the agent may neither see nor close it while active.
            self.parent(f"tabs.selectedTab = tracker.getTab({tab});")
            self.assertEqual(await call(first, "tabs"), {"tabs": []})
            self.assertEqual((await call(first, "close", tab_id=tab))["code"], "tab_unavailable")
            self.parent(f"tabs.selectedTab = tracker.getTab({user}); win.testSelects = 0;")
            closed = await call(first, "close", tab_id=tab)
            self.assertTrue(closed.get("ok"), closed)
            self.assertEqual(await call(first, "tabs"), {"tabs": []})
            self.assertEqual(self.parent("return [tracker.getId(tabs.selectedTab), win.testSelects]"), [user, 0])


class RealReducedPermissionTests(RealBackgroundTests):
    variant = "background"
    extension_id = "background@kitsune.local"
