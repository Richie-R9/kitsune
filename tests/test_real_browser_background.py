"""Background-only MCP end to end. No actual accounts, personal profiles or OS input."""

import asyncio
import base64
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
        elif self.path == "/wrong":
            html = "<title>Wrong account</title><h1>private mailbox</h1>"
        else:
            label = "Welcome back" if "test_session=demo" in self.headers.get("Cookie", "") else "Guest"
            html = f"""<title>Test shop</title><h1>{label}</h1>
              <a aria-label="Google Account: Test Person (test@example.org)">Test Person</a>
              <select id="choice" onchange="this.nextElementSibling.textContent=this.value">
                <option>Red</option><option value="blue">Blue</option></select><span id="selected"></span>
              <input id="field" onkeydown="if(event.key==='ArrowDown') this.nextElementSibling.textContent='Down'">
              <span></span><button id="preview" onclick="document.querySelector('output').textContent =
              document.querySelector('input').value; setTimeout(() => document.getElementById('ready').hidden=false, 400)">Preview</button><output></output><div id="ready" hidden>Loaded async</div>
              <div onclick="this.nextElementSibling.textContent='Shown'">Details</div><span id="details"></span>
              <div class="cm-content" contenteditable="true">Original document</div>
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
    # The idle countdown starts before headless Zen has launched and loaded its add-on.
    idle_seconds = 20
    BRIDGE_ENV = {"KITSUNE_BACKGROUND_ONLY": "1", "KITSUNE_DENIED_DOMAINS": "blocked.test"}

    @classmethod
    def setUpClass(cls):
        cls.site = harness.FixtureServer(_Site)
        cls.addClassCleanup(cls.site.stop)
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        # Build exactly the release variant, then let the harness point this copy at its private port.
        build(cls.variant, Path(temp.name, "extension"), project_version())
        rules = Path(temp.name, "access.json")
        rules.write_text(json.dumps({"block": ["file-blocked.test"], "readOnly": ["localhost"],
                                     "noScreenshots": ["localhost"],
                                     "requireAccount": {"127.0.0.1": {"google": "test@example.org"}}}))
        cls.BRIDGE_ENV = {**cls.BRIDGE_ENV, "KITSUNE_BACKGROUND_POLICY": str(rules),
                          "KITSUNE_BRIDGE_IDLE_TIMEOUT": str(cls.idle_seconds)}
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
        self.configure_workspace()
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

    def configure_workspace(self):
        self.other_space = False

    async def exercise(self, user, origin):
        async with session(self.bridge.env) as first, session(self.bridge.env) as second:
            self.assertEqual({t.name for t in (await first.list_tools()).tools},
                             {"zen_" + op for op in ("open", "tabs", "read", "navigate", "click", "fill",
                                                     "scroll", "close", "wait", "key", "select", "status", "screenshot")})
            self.assertEqual(await call(first, "tabs"), {"tabs": []})
            blocked = await call(first, "open", url="https://blocked.test/")
            self.assertEqual(blocked.get("code"), "domain_not_allowed", blocked)
            self.assertEqual((await call(first, "open", url="https://file-blocked.test/"))["code"], "domain_not_allowed")
            if self.variant == "signed":
                restricted = await call(first, "open", url=origin.replace("127.0.0.1", "localhost") + "/shop")
                self.assertIn("tabId", restricted, restricted)
                target = restricted["tabId"]
                guest = await call(first, "read", tab_id=target)
                self.assertIn("Guest", guest.get("snapshot", ""), guest)
                for name, args in (("fill", {"selector": "#field", "value": "no"}),
                                   ("key", {"selector": "#field", "key": "ArrowUp"}), ("screenshot", {})):
                    self.assertEqual((await call(first, name, tab_id=target, **args))["code"], "site_restricted")
                self.assertTrue((await call(first, "close", tab_id=target))["ok"])
            wrong = await call(first, "open", url=origin + "/wrong")
            self.assertEqual(wrong.get("reason"), "account_unverified", wrong)
            self.assertNotIn("mailbox", json.dumps(wrong))
            target = wrong["tabId"]
            self.assertEqual((await call(first, "tabs"))["tabs"], [{"id": target, "accountCheck": True}])
            for name in ("read", "screenshot"):
                self.assertEqual((await call(first, name, tab_id=target))["reason"], "account_unverified")
            self.assertTrue((await call(first, "close", tab_id=target))["ok"])
            opened = await call(first, "open", url=origin + "/shop")
            self.assertTrue(opened.get("ok"), opened)
            tab = opened["tabId"]
            if self.variant == "signed":
                # Leave an owned tab idle past the deadline. Verify the same session still owns
                # it and the second client stays locked out after the pause.
                await asyncio.sleep(self.idle_seconds + 1.2)
                self.assertIsNone(self.bridge.process.poll())
                self.assertEqual((await call(first, "status"))["access_policy"], "configured")
            if self.other_space:
                self.assertTrue(self.parent(f"""return tracker.getTab({tab}).getAttribute('zen-workspace-id') === win.alt
                  && win.gZenWorkspaces.activeWorkspace === win.oldId;"""))
            for client, target in ((first, user), (second, tab)):
                for op in ("read", "close", "screenshot", "wait"):
                    denied = await call(client, op, tab_id=target)
                    self.assertEqual(denied.get("code"), "tab_unavailable", (user, tab, target, op, denied))
                    self.assertNotIn("private", json.dumps(denied))
            self.assertEqual(await call(second, "tabs"), {"tabs": []})
            self.assertEqual([t["id"] for t in (await call(first, "tabs"))["tabs"]], [tab])
            page = await call(first, "read", tab_id=tab)
            self.assertIn("Welcome back", page.get("snapshot", ""), page)
            self.assertTrue((await call(first, "status"))["background_only"])
            shot = await first.call_tool("zen_screenshot", {"tab_id": tab})
            image = shot.content[0]
            self.assertEqual(image.type, "image", getattr(image, "text", "")[:250])
            self.assertGreater(len(base64.b64decode(image.data, validate=True)), 500)
            self.assertIn(image.mimeType, ("image/png", "image/jpeg"))
            for op, args in (("wait", {}), ("wait", {"selector": "#choice"}),
                             ("select", {"selector": "#choice", "option": "Blue"}),
                             ("wait", {"text": "blue"}), ("key", {"selector": "#field", "key": "ArrowDown"}),
                             ("wait", {"text": "Down"}), ("fill", {"selector": "#field", "value": "draft123"}),
                             ("click", {"selector": "#preview"}), ("wait", {"text": "Loaded async"}),
                             ("wait", {"text_gone": "Guest"}), ("scroll", {"direction": "down"})):
                reply = await call(first, op, tab_id=tab, **args)
                self.assertNotIn("error", reply, (op, reply))
            part = await call(first, "read", tab_id=tab, view="text", selector="#selected")
            self.assertEqual(part.get("text", "").strip(), "blue", part)
            text = await call(first, "read", tab_id=tab, view="text")
            self.assertIn("draft123", text.get("text", ""), text)
            # Exercise the 0.9.3 selector fallback and editor guard through the restricted MCP API.
            clicked = await call(first, "click", tab_id=tab, selector='role=button[name="Details"]')
            self.assertNotIn("error", clicked, clicked)
            details = await call(first, "read", tab_id=tab, view="text", selector="#details")
            self.assertEqual(details.get("text", "").strip(), "Shown")
            refused = await call(first, "fill", tab_id=tab, selector=".cm-content", value="replacement")
            self.assertEqual(refused.get("code"), "not_editable", refused)
            editor = await call(first, "read", tab_id=tab, view="text", selector=".cm-content")
            self.assertEqual(editor.get("text", "").strip(), "Original document")
            held = await call(first, "click", tab_id=tab, selector="#send")
            self.assertEqual(held.get("code"), "needs_user", held)
            self.assertNotIn("confirmToken", json.dumps(held))
            self.assertTrue((await call(first, "navigate", tab_id=tab, url=origin + "/second")).get("ok"))
            self.assertEqual(self.parent("return [tracker.getId(tabs.selectedTab), win.testSelects]"), [user, 0])
            # User selects an agent tab: the agent may neither see nor close it while active.
            if self.other_space:
                self.parent("await win.gZenWorkspaces.changeWorkspaceWithID(win.alt);")
            self.parent(f"tabs.selectedTab = tracker.getTab({tab});")
            self.assertEqual(await call(first, "tabs"), {"tabs": []})
            self.assertEqual((await call(first, "screenshot", tab_id=tab))["code"], "tab_unavailable")
            self.assertEqual((await call(first, "close", tab_id=tab))["code"], "tab_unavailable")
            if self.other_space:
                self.parent("await win.gZenWorkspaces.changeWorkspaceWithID(win.oldId);")
            self.parent(f"tabs.selectedTab = tracker.getTab({user}); win.testSelects = 0;")
            closed = await call(first, "close", tab_id=tab)
            self.assertTrue(closed.get("ok"), closed)
            self.assertEqual(await call(first, "tabs"), {"tabs": []})
            self.assertEqual(self.parent("return [tracker.getId(tabs.selectedTab), win.testSelects]"), [user, 0])


class RealReducedPermissionTests(RealBackgroundTests):
    variant = "background"
    extension_id = "background@kitsune.local"

    @classmethod
    def extension_scripts(cls):
        return {"workspace-test.js": "browser.storage.local.set({workspaceRouting:true});"}

    def configure_workspace(self):
        self.other_space = self.parent("""
          const s = win.gZenWorkspaces;
          if (!s) return false;
          win.oldId = s.activeWorkspace;
          win.alt = (await s.createAndSaveWorkspace('Agent test')).uuid;
          await s.changeWorkspaceWithID(win.oldId);
          const {gZenSpaceRoutingManager: routes} = ChromeUtils.importESModule(
            "resource:///modules/zen/spacerouting/ZenSpaceRoutingManager.sys.mjs");
          const r = routes.createNewRoute();
          r.reference = WebExtensionPolicy.getByID("background@kitsune.local").getURL("kitsune-workspace.html");
          r.matchType = 'equal-to';
          r.openIn = win.alt;
          routes.updateRoute(r);
          return true;
        """)
