"""#745 in a real browser: KITSUNE_ALLOWED_DOMAINS limits where agent tabs load pages.

Opt-in via real_browser_harness.py. The bridge allows only 127.0.0.1, where the fixture site
serves; localhost reaches the same site under a host the list excludes. Every request the site
receives is recorded with its Host header, so a test can tell that a blocked load sent nothing.

#763: the options page's "Sites agents may not open" list. The page is opened in a tab and its
Save button clicked through a frame script, so options.js stores the list as it does for the user.
"""
from http.server import BaseHTTPRequestHandler
import json
import threading
import time

import real_browser_harness as harness

USER_OPENS_TAB = """(async () => {
  const win = Services.wm.getMostRecentWindow('navigator:browser');
  win.gBrowser.addTrustedTab(%s);
  return true;
})()"""
USER_CLOSES_TAB = """(async () => {
  const win = Services.wm.getMostRecentWindow('navigator:browser');
  for (const tab of [...win.gBrowser.tabs]) {
    if (tab.linkedBrowser.currentURI.spec === %s) win.gBrowser.removeTab(tab);
  }
  return true;
})()"""


# Opens the options page in a background tab, reads its denied domains, saves `save` (a string;
# null only reads) through the page's own Save button, and closes the tab.
OPTIONS = """(async () => {
  const policy = WebExtensionPolicy.getByID(%(extension)s);
  const url = `moz-extension://${policy.mozExtensionHostname}/options/options.html`;
  const win = Services.wm.getMostRecentWindow('navigator:browser');
  const sleep = ms => new Promise(resolve => win.setTimeout(resolve, ms));
  const tab = win.gBrowser.addTab(url, {triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
                                        inBackground: true});
  try {
    for (let i = 0; i < 100 && tab.linkedBrowser.currentURI.spec !== url; i++) await sleep(100);
    const name = 'kitsune-e2e-options-' + Math.random();
    const frame = (name, save) => {
      const text = id => content.document.getElementById(id)?.textContent;
      const read = () => ({ value: content.document.getElementById('denied-domains').value,
        status: text('denied-domains-saved'), bridge: text('bridge-domains') });
      const answer = () => {
        // options.js writes the bridge's line once it has read the stored list and asked the background page.
        if (content.document.readyState !== 'complete' || !text('bridge-domains')) return content.setTimeout(answer, 50);
        const before = read();
        if (save === null) return sendAsyncMessage(name, { before, after: before });
        content.document.getElementById('denied-domains').value = save;
        content.document.getElementById('denied-domains-save').click();
        const saved = () => (text('denied-domains-saved')
          ? content.setTimeout(() => sendAsyncMessage(name, { before, after: read() }), 300) : content.setTimeout(saved, 50));
        saved();
      };
      answer();
    };
    let listener;
    const reply = new Promise((resolve, reject) => {
      listener = message => resolve(message.data);
      win.setTimeout(() => reject(new Error('the options page frame script did not answer')), 10000);
    });
    tab.linkedBrowser.messageManager.addMessageListener(name, listener);
    tab.linkedBrowser.messageManager.loadFrameScript('data:,' + encodeURIComponent(
      `(${frame})(${JSON.stringify(name)}, ${JSON.stringify(%(save)s)})`), false);
    try {
      return await reply;
    } finally {
      tab.linkedBrowser.messageManager.removeMessageListener(name, listener);
    }
  } finally {
    win.gBrowser.removeTab(tab);
  }
})()"""


class _Site(BaseHTTPRequestHandler):
    requests = []  # (host, path)
    lock = threading.Lock()

    def do_GET(self):
        host = self.headers.get("Host", "")
        with self.lock:
            self.requests.append((host.split(":")[0], self.path))
        port = self.server.server_address[1]
        other = f"http://localhost:{port}"
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", f"{other}/redirected")
            self.end_headers()
            return
        body = {
            "/page": f"<title>page</title><a id=away href='{other}/away'>away</a>"
                     f"<a id=popup target=_blank href='{other}/popup'>popup</a>"
                     f"<button id=script onclick=\"location.href='{other}/script'\">go</button>"
                     "<a id=local href='/next'>next</a>",
            "/later": f"<title>later</title><script>setTimeout(() => location.href = '{other}/later', 1000)</script>",
        }.get(self.path, f"<title>{self.path}</title><h1>{self.path}</h1>")
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class _NavigationDomainCase(harness.RealBrowserTestCase):
    BRIDGE_ENV = {"KITSUNE_ALLOWED_DOMAINS": "127.0.0.1"}
    LISTS = (["127.0.0.1"], [])  # the allowed and denied domains a refusal reports

    @classmethod
    def setUpClass(cls):
        cls.site = harness.FixtureServer(_Site)
        cls.addClassCleanup(cls.site.stop)
        super().setUpClass()
        cls.other = cls.site.origin.replace("127.0.0.1", "localhost")

    def setUp(self):
        with _Site.lock:
            _Site.requests.clear()

    def post(self, path, body):
        """(HTTP status, reply) of a bridge request that may be refused with 403."""
        headers = {**self.bridge.auth(), "Content-Type": "application/json"}
        status, _, text = harness._request(self.bridge.http_port, "POST", path, headers, self.bridge.host,
                                           json.dumps(body), timeout=90)
        return status, json.loads(text)

    def localhost_requests(self):
        with _Site.lock:
            return [path for host, path in _Site.requests if host == "localhost"]

    def tab(self, tab_id):
        return next((t for t in self.call("/api/tabs")["tabs"] if t["id"] == tab_id), None)

    def assert_blocked(self, result, path):
        self.assert_error(result, "domain_not_allowed", False)
        state = result["state"]
        self.assertEqual(state["url"], self.other + path, result)
        self.assertEqual((state["allowedDomains"], state["deniedDomains"]), self.LISTS, result)
        self.assertIn("Kitsune's options, or KITSUNE_ALLOWED_DOMAINS", result["hint"])

    def parent(self, script, *args):
        debugger = harness.RemoteDebugger(self.browser.rdp_port)
        try:
            return debugger.evaluate_in_parent(script % tuple(json.dumps(a) for a in args))
        finally:
            debugger.close()

    def assert_popup_opens_nothing(self):
        tab = self.open_tab(self.site.origin + "/page")
        before = {t["id"] for t in self.call("/api/tabs")["tabs"]}
        result = self.call("/api/click", {"tabId": tab, "selector": "#popup"})
        self.assert_blocked(result, "/popup")
        opened = {t["id"]: t for t in self.call("/api/tabs")["tabs"] if t["id"] not in before}
        for tab_id, opened_tab in opened.items():
            self.addCleanup(self.call, "/api/close-tab", {"tabId": tab_id})
            self.assertNotIn("localhost", opened_tab["url"], opened)
        self.assertEqual(self.localhost_requests(), [])
        return tab, result


class RealBrowserNavigationDomainTests(_NavigationDomainCase):
    def test_allowed_new_tab_loads_and_status_shows_the_lists(self):
        tab = self.open_tab(self.site.origin + "/page")
        self.assertEqual(self.tab(tab)["url"], self.site.origin + "/page")
        self.assertEqual(self.call("/api/status")["allowedDomains"], ["127.0.0.1"])
        self.assertEqual(self.call("/api/get-policy")["allowedDomains"], ["127.0.0.1"])

    def test_disallowed_new_tab_and_navigate_are_refused_before_dispatch(self):
        before = {t["id"] for t in self.call("/api/tabs")["tabs"]}
        status, result = self.post("/api/new-tab", {"url": self.other + "/new", "wait": True})
        self.assertEqual(status, 403)
        self.assert_blocked(result, "/new")
        self.assertEqual({t["id"] for t in self.call("/api/tabs")["tabs"]}, before, "no tab opened")
        tab = self.open_tab(self.site.origin + "/page")
        status, result = self.post("/api/navigate", {"url": self.other + "/nav", "tabId": tab})
        self.assertEqual(status, 403)
        self.assert_blocked(result, "/nav")
        self.assertEqual(self.tab(tab)["url"], self.site.origin + "/page")
        self.assertEqual(self.localhost_requests(), [])

    def test_link_click_to_a_disallowed_host_is_blocked(self):
        tab = self.open_tab(self.site.origin + "/page")
        started = time.monotonic()
        result = self.call("/api/click", {"tabId": tab, "selector": "#away"})
        self.assert_blocked(result, "/away")
        self.assertEqual(result["state"]["tabId"], tab)
        self.assertLess(time.monotonic() - started, 8, "the click does not wait for a load that never comes")
        self.assertEqual(self.tab(tab)["url"], self.site.origin + "/page")
        # An allowed link still loads.
        self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": "#local"}))
        self.assertEqual(self.localhost_requests(), [])

    def test_script_navigation_to_a_disallowed_host_is_blocked(self):
        tab = self.open_tab(self.site.origin + "/page")
        self.assert_blocked(self.call("/api/click", {"tabId": tab, "selector": "#script"}), "/script")
        self.assertEqual(self.tab(tab)["url"], self.site.origin + "/page")
        self.assertEqual(self.localhost_requests(), [])

    def test_target_blank_link_to_a_disallowed_host_opens_nothing(self):
        # The popup blocker drops the synthetic click's tab; Kitsune does not open the link itself.
        tab, result = self.assert_popup_opens_nothing()
        self.assertEqual(result["state"]["tabId"], tab)

    def test_server_redirect_to_a_disallowed_host_is_blocked(self):
        started = time.monotonic()
        result = self.call("/api/new-tab", {"url": self.site.origin + "/redirect", "wait": True, "timeout": 15000})
        tab = result.get("state", {}).get("tabId")
        if tab is not None:
            self.addCleanup(self.call, "/api/close-tab", {"tabId": tab})
        self.assert_blocked(result, "/redirected")
        self.assertLess(time.monotonic() - started, 8, "new_tab does not wait out its timeout")
        self.assertNotIn("localhost", self.tab(tab)["url"])

        page = self.open_tab(self.site.origin + "/page")
        self.assert_blocked(self.call("/api/navigate", {"url": self.site.origin + "/redirect", "tabId": page}),
                            "/redirected")
        self.assertNotIn("localhost", self.tab(page)["url"])
        self.assertEqual(self.localhost_requests(), [])

    def test_a_later_page_navigation_is_reported_by_the_next_call(self):
        tab = self.open_tab(self.site.origin + "/later")
        deadline = time.monotonic() + 10
        while not any(path == "/later" for host, path in _Site.requests if host == "127.0.0.1"):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.1)
        time.sleep(2.5)  # the page's timer fires after 1 s, in a background tab after about 1 s more
        result = self.call("/api/page-info", {"tabId": tab})
        self.assertNotIn("error", result)
        warning = result.get("warning") or {}
        self.assertEqual(warning.get("code"), "domain_not_allowed", result)
        self.assertEqual(warning["state"]["url"], self.other + "/later")
        self.assertNotIn("warning", self.call("/api/page-info", {"tabId": tab}), "reported once")
        self.assertEqual(self.tab(tab)["url"], self.site.origin + "/later")
        self.assertEqual(self.localhost_requests(), [])

    def test_the_users_own_tab_navigates_freely(self):
        url = self.other + "/users-own"
        self.parent(USER_OPENS_TAB, url)
        self.addCleanup(self.parent, USER_CLOSES_TAB, url)
        deadline = time.monotonic() + 15
        while not any(t["url"] == url and t["title"] == "/users-own" for t in self.call("/api/tabs")["tabs"]):
            self.assertLess(time.monotonic(), deadline, "the user's tab did not load")
            time.sleep(0.1)
        self.assertIn("/users-own", self.localhost_requests())
        # The agent cannot copy the user's tab there: the copy would be its own (review B1).
        user_tab = next(t["id"] for t in self.call("/api/tabs")["tabs"] if t["url"] == url)
        before = {t["id"] for t in self.call("/api/tabs")["tabs"]}
        refused = self.call("/api/duplicate-tab", {"tabId": user_tab})
        self.assert_blocked(refused, "/users-own")
        self.assertEqual({t["id"] for t in self.call("/api/tabs")["tabs"]}, before, "no copy opened")

    def test_set_policy_cannot_widen_the_lists(self):
        for body in ({"allowedDomains": ["127.0.0.1", "localhost"]}, {"allowedDomains": []}):
            with self.subTest(body=body):
                status, result = self.post("/api/set-policy", body)
                self.assertEqual((status, result["code"]), (403, "policy_locked"), result)
                self.assertIn("KITSUNE_ALLOWED_DOMAINS", result["error"])
        self.assertEqual(self.call("/api/get-policy")["allowedDomains"], ["127.0.0.1"])
        tab = self.open_tab(self.site.origin + "/page")
        self.assert_blocked(self.call("/api/click", {"tabId": tab, "selector": "#away"}), "/away")


class RealBrowserNavigationDomainHistoryTests(_NavigationDomainCase):
    """The lists start empty, so an agent tab can hold a page the user denies later."""

    BRIDGE_ENV = {}

    def wait_for_url(self, tab, url):
        deadline = time.monotonic() + 10
        while self.tab(tab)["url"] != url:
            self.assertLess(time.monotonic(), deadline, f"tab {tab} is at {self.tab(tab)['url']}, not {url}")
            time.sleep(0.1)

    def test_a_forward_step_onto_a_denied_page_is_stepped_back(self):
        first, cached = self.site.origin + "/first", self.other + "/cached"
        tab = self.open_tab(first)
        self.assert_ok(self.call("/api/navigate", {"url": cached, "tabId": tab}))
        self.assertTrue(self.call("/api/set-policy", {"deniedDomains": ["localhost"]})["ok"])
        self.assert_ok(self.call("/api/back", {"tabId": tab}))
        self.wait_for_url(tab, first)
        sent = len(self.localhost_requests())
        # The browser may show the denied page from its page cache, without a request to cancel.
        result = self.call("/api/forward", {"tabId": tab})
        self.assert_error(result, "domain_not_allowed", False)
        self.assertEqual((result["state"]["url"], result["state"]["deniedDomains"]), (cached, ["localhost"]))
        self.wait_for_url(tab, first)
        self.assertEqual(len(self.localhost_requests()), sent, "nothing was sent to the denied host")


# Agent JavaScript frames one of the extension's files and reports what it reaches there: the frame's
# document, and the extension API of the frame's world.
FRAMED_EXTENSION_FILE = """new Promise(done => {
  const frame = document.createElement('iframe');
  const reached = () => {
    const found = { document: false, api: false };
    try { found.document = frame.contentDocument !== null; } catch (e) {}
    try { found.api = typeof frame.contentWindow.wrappedJSObject.browser === 'object'; } catch (e) {}
    frame.remove();
    done(JSON.stringify(found));
  };
  frame.onload = () => setTimeout(reached, 300);
  setTimeout(reached, 3000);
  frame.src = browser.runtime.getURL(%s);
  document.body.append(frame);
})"""


class _OptionsDeniedDomainCase(_NavigationDomainCase):
    """The user denies localhost, the fixture site's other host, on the options page (#763)."""

    BRIDGE_ENV = {}
    LISTS = ([], ["localhost"])

    def options(self, save=None):
        """The options page's list before and after saving `save` there (None only reads)."""
        return self.parent(OPTIONS % {"extension": json.dumps(harness.EXTENSION_ID), "save": json.dumps(save)})

    def user_denies(self, text, in_force):
        """Save text as the options page's list; the bridge then reports in_force as the denied domains."""
        page = self.options(text)
        self.assertEqual(page["after"]["status"], "Saved.", page)
        self.wait_for_denied(in_force)
        return page

    def wait_for_denied(self, domains):
        deadline = time.monotonic() + 10
        while (status := self.call("/api/status")).get("deniedDomains", []) != domains:
            self.assertLess(time.monotonic(), deadline, status)
            time.sleep(0.1)
        self.assertEqual(self.call("/api/get-policy")["deniedDomains"], domains)

    def assert_agent_tabs_refuse_localhost(self):
        """new_tab, navigate, a link click and a redirect: nothing reaches the denied host."""
        sent = self.localhost_requests()
        before = {t["id"] for t in self.call("/api/tabs")["tabs"]}
        status, result = self.post("/api/new-tab", {"url": self.other + "/new", "wait": True})
        self.assertEqual(status, 403)
        self.assert_blocked(result, "/new")
        self.assertEqual({t["id"] for t in self.call("/api/tabs")["tabs"]}, before, "no tab opened")
        tab = self.open_tab(self.site.origin + "/page")
        status, result = self.post("/api/navigate", {"url": self.other + "/nav", "tabId": tab})
        self.assertEqual(status, 403)
        self.assert_blocked(result, "/nav")
        result = self.call("/api/click", {"tabId": tab, "selector": "#away"})
        self.assert_blocked(result, "/away")
        self.assertEqual(result["state"]["tabId"], tab)
        self.assert_blocked(self.call("/api/navigate", {"url": self.site.origin + "/redirect", "tabId": tab}),
                            "/redirected")
        self.assertNotIn("localhost", self.tab(tab)["url"])
        self.assertEqual(self.localhost_requests(), sent)


class RealBrowserOptionsDeniedDomainTests(_OptionsDeniedDomainCase):
    def test_a_domain_added_in_the_options_is_refused_until_it_is_removed(self):
        self.addCleanup(self.options, "")
        started = self.bridge.status()
        tab = self.open_tab(self.site.origin + "/page")
        self.assert_ok(self.call("/api/navigate", {"url": self.other + "/before", "tabId": tab}))
        self.assertNotIn("deniedDomains", started)
        page = self.user_denies(" LocalHost \n", ["localhost"])
        self.assertEqual((page["before"]["value"], page["after"]["value"]), ("", "localhost"))
        self.assert_agent_tabs_refuse_localhost()
        # The user's own tab loads the denied site.
        url = self.other + "/users-own"
        self.parent(USER_OPENS_TAB, url)
        self.addCleanup(self.parent, USER_CLOSES_TAB, url)
        deadline = time.monotonic() + 15
        while not any(t["url"] == url and t["title"] == "/users-own" for t in self.call("/api/tabs")["tabs"]):
            self.assertLess(time.monotonic(), deadline, "the user's tab did not load")
            time.sleep(0.1)
        # An entry the options page refuses is named and changes nothing.
        refused = self.options("localhost\nhttps://x.test/")["after"]
        self.assertEqual(refused["status"],
                         "Not saved: https://x.test/ is not a domain (write example.com; subdomains match too).")
        self.assertEqual(self.options()["after"]["value"], "localhost")
        # Removing it lifts the limit at once: the same bridge and the same extension connection.
        self.user_denies("", [])
        self.assert_ok(self.call("/api/navigate", {"url": self.other + "/after", "tabId": tab}))
        self.assert_ok(self.call("/api/navigate", {"url": self.site.origin + "/page", "tabId": tab}))
        self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": "#away"}))
        self.assertIn("/away", self.localhost_requests())
        ended = self.bridge.status()
        self.assertEqual(ended["extension_generation"], started["extension_generation"], "nothing reconnected")
        self.assertNotIn("deniedDomains", ended)

    def test_agent_javascript_cannot_reach_the_users_settings(self):
        # Agent JavaScript runs in the content script's world, whose extension API had storage: one
        # call emptied this list, and the denied site loaded. The same store holds the tools that
        # need approval, Pause and the approved site helpers.
        self.addCleanup(self.options, "")
        self.user_denies("localhost", ["localhost"])
        tab = self.open_tab(self.site.origin + "/page")
        seen = self.call("/api/js", {"tabId": tab, "code": "[typeof browser.storage, typeof chrome.storage].join()"})
        self.assertEqual(seen.get("result"), "undefined,undefined", seen)
        for code in ("browser.storage.local.set({deniedDomains: [], paused: false, approvalTools: []})",
                     "chrome.storage.local.clear()",
                     "new Promise(done => setTimeout(() => done(typeof browser.storage), 50))"):
            reply = self.call("/api/js", {"tabId": tab, "code": code})
            self.assertTrue("error" in reply or reply.get("result") == "undefined", reply)
        # Its own page's storage is the page's, as before.
        self.assertEqual(self.call("/api/js", {"tabId": tab, "code": "typeof localStorage"}).get("result"), "object")
        # Nor through a frame of one of the extension's own files, whose world has that API again and,
        # for the options page, buttons that save: no such file loads in a frame.
        for path in ("options/options.html", "popup/popup.html", "icons/icon-48.png", "manifest.json"):
            with self.subTest(frame=path):
                reply = self.call("/api/js", {"tabId": tab, "code": FRAMED_EXTENSION_FILE % json.dumps(path)})
                self.assertEqual(json.loads(reply.get("result", "null")), {"document": False, "api": False}, reply)
        time.sleep(1)
        self.assertEqual(self.call("/api/status").get("deniedDomains"), ["localhost"])
        self.assertEqual(self.options()["after"]["value"], "localhost")
        self.assert_agent_tabs_refuse_localhost()

    def test_the_list_survives_an_extension_reload(self):
        self.addCleanup(self.options, "")
        self.user_denies("localhost", ["localhost"])
        generation = self.bridge.status()["extension_generation"]
        self.assert_ok(self.call("/api/reload-extension", {}))
        self.wait_for_extension(after_generation=generation)
        # The reloaded extension read the list from its storage and sent it to the bridge again.
        self.wait_for_denied(["localhost"])
        self.assertEqual(self.options()["after"]["value"], "localhost")
        self.assert_agent_tabs_refuse_localhost()

    def test_the_list_survives_a_browser_restart(self):
        self.user_denies("localhost", ["localhost"])
        debugger = harness.RemoteDebugger(self.browser.rdp_port)
        try:
            debugger.evaluate_in_parent(
                "(setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eAttemptQuit), 100), true)")
        finally:
            debugger.close()
        self.browser.process.wait(timeout=60)
        generation = self.bridge.status()["extension_generation"]
        # The extension is a temporary add-on, so the restart installs it again; its storage stays.
        self.browser.start()
        self.wait_for_extension(after_generation=generation)
        self.addCleanup(self.options, "")
        self.wait_for_denied(["localhost"])
        self.assert_agent_tabs_refuse_localhost()


class RealBrowserOptionsAndEnvironmentDomainTests(_OptionsDeniedDomainCase):
    """The environment's lists and the options' list apply together."""

    BRIDGE_ENV = {"KITSUNE_ALLOWED_DOMAINS": "127.0.0.1,localhost", "KITSUNE_DENIED_DOMAINS": "denied.test"}
    LISTS = (["127.0.0.1", "localhost"], ["denied.test", "localhost"])

    def test_an_options_entry_denies_a_domain_the_environment_allows(self):
        self.addCleanup(self.options, "")
        tab = self.open_tab(self.site.origin + "/page")
        self.assert_ok(self.call("/api/navigate", {"url": self.other + "/before", "tabId": tab}))
        # The options page shows the environment's lists, which it cannot change.
        page = self.user_denies("localhost", ["denied.test", "localhost"])
        for when in ("before", "after"):
            self.assertTrue(page[when]["bridge"].endswith("Allowed: 127.0.0.1, localhost. Denied: denied.test."), page)
        self.assertEqual(self.call("/api/status")["allowedDomains"], ["127.0.0.1", "localhost"])
        self.assert_agent_tabs_refuse_localhost()
        # The environment's denied domain still applies, and an agent can drop neither.
        status, result = self.post("/api/new-tab", {"url": "http://www.denied.test/"})
        self.assertEqual((status, result["code"], result["state"]["deniedDomains"]),
                         (403, "domain_not_allowed", ["denied.test", "localhost"]), result)
        for kept in ("denied.test", "localhost"):
            status, result = self.post("/api/set-policy", {"deniedDomains": [kept]})
            self.assertEqual((status, result["code"]), (403, "policy_locked"), result)
        self.user_denies("", ["denied.test"])
        self.assert_ok(self.call("/api/navigate", {"url": self.other + "/after", "tabId": tab}))


class RealBrowserNavigationDomainPopupTests(_NavigationDomainCase):
    """With popups allowed, the page itself opens the tab, which inherits the agent's ownership."""

    PROFILE_PREFS = harness.POPUPS_ALLOWED

    def test_target_blank_popup_to_a_disallowed_host_loads_nothing(self):
        tab, result = self.assert_popup_opens_nothing()
        popup = result["state"]["tabId"]
        self.assertNotEqual(popup, tab, "the popup's own load was blocked")
        self.assertTrue(self.tab(popup)["owned"], result)


if __name__ == "__main__":
    import unittest
    unittest.main()
