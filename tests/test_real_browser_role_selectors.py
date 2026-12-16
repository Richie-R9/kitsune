"""A CSS tag selector that names a role the snapshot printed, in a real browser (issue #628).

Opt-in and built on tests/real_browser_harness.py, which documents how to run it.
Snapshots print ARIA roles (`- article "…"`), and `article` in CSS matches <article> only. A query
or an action whose tag matches nothing, while elements carry it as their role, names the role selector.
#773: a snapshot lists an element that is only clickable as `button "name"`; role=button with that
name acts on it when no element with the button role matches.
"""
import asyncio
from http.server import BaseHTTPRequestHandler
import re
import unittest

from kitsune import script_runner
import real_browser_harness as harness

PAGES = {
    "/cards": """<!doctype html><title>Flights</title><main>
<div role="article" class="card">Flight from JFK to YYZ, $82</div>
<div role="article" class="card">Flight from EWR to YYZ, $95</div></main>""",
    "/tags": "<!doctype html><title>Posts</title><main><article>Post one</article></main>",
    # #773: the issue's reproduction (a handler inside a real role=button), a div with only a tabindex,
    # an explicit role, two clickable divs with one name, and a real button beside a div named like it.
    "/player": """<!doctype html><title>Player</title><main>
<div role="button" aria-label="Play song"><div onclick="document.title = 'Artist'">Artist</div></div>
<div tabindex="0" id="album">Album</div>
<div role="button" onclick="document.title = 'Queue'">Queue</div>
<div tabindex="0" onclick="document.title = 'Share 1'">Share</div>
<div tabindex="0" onclick="document.title = 'Share 2'">Share</div>
<button onclick="document.title = 'Like'">Like</button>
<div tabindex="0" onclick="document.title = 'Like count'">Like</div></main>
<script>document.getElementById('album').addEventListener('click', () => { document.title = 'Album'; });</script>""",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        page = PAGES.get(self.path)
        if page is None:
            self.send_error(404)
            return
        data = page.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class _SuiteBridge:
    """The script host's bridge client (script_runner.run_python), over the suite's own bridge."""

    def __init__(self, call):
        self.call = call

    def request(self, method, route, *, json=None, **_):
        return self.call(route, json)


class RealBrowserRoleSelectorTests(harness.RealBrowserTestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = harness.FixtureServer(Handler)
        cls.addClassCleanup(cls.site.stop)
        super().setUpClass()

    def test_query_and_click_on_a_role_tag_name_the_role_selector(self):
        tab = self.open_tab(f"{self.site.origin}/cards")
        self.assertIn('article "Flight from JFK to YYZ, $82"', self.call("/api/snapshot", {"tabId": tab})["snapshot"])
        for selector in ("article", "main article"):
            with self.subTest(selector=selector):
                result = self.call("/api/query", {"tabId": tab, "selector": selector, "fields": ["text"]})
                self.assertEqual(result["items"], [])
                self.assertIn('2 elements have role="article"', result["hint"])
                self.assertTrue(result["hint"].endswith("use [role=article]."), "query takes CSS only")
        found = self.call("/api/query", {"tabId": tab, "selector": "[role=article]", "fields": ["text"]})
        self.assertEqual(len(found["items"]), 2)
        self.assertNotIn("hint", found)

        for selector in ("article", "article >> nth=0"):
            with self.subTest(selector=selector):
                clicked = self.call("/api/click", {"tabId": tab, "selector": selector})
                self.assert_error(clicked, "not_found", True)
                self.assertIn("[role=article] in CSS, or role=article.", clicked["hint"])
        self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": "role=article >> nth=0"}))

    def test_a_tag_selector_with_no_such_role_keeps_its_hint(self):
        tab = self.open_tab(f"{self.site.origin}/tags")
        self.assertNotIn("hint", self.call("/api/query", {"tabId": tab, "selector": "section"}))
        clicked = self.call("/api/click", {"tabId": tab, "selector": "section"})
        self.assert_error(clicked, "not_found", True)
        self.assertNotIn("role=", clicked["hint"])
        self.assertEqual(len(self.call("/api/query", {"tabId": tab, "selector": "article"})["items"]), 1)

    def player(self, tab=None):
        """The player page, loaded anew; its tab."""
        if tab is None:
            return self.open_tab(f"{self.site.origin}/player")
        self.assert_ok(self.call("/api/navigate", {"tabId": tab, "url": f"{self.site.origin}/player", "wait": True}))
        return tab

    def title(self, tab):
        return self.call("/api/page-info", {"tabId": tab})["title"]

    def test_role_button_acts_on_what_the_snapshot_lists_as_a_button(self):
        tab = self.player()
        snapshot = self.call("/api/snapshot", {"tabId": tab})["snapshot"]
        for line in ('button "Play song"', 'button "Artist"', 'button "Album"', 'button "Queue"'):
            self.assertIn(f"- {line} [ref=", snapshot)
        self.assertEqual((snapshot.count('- button "Share" [ref='), snapshot.count('- button "Like" [ref=')), (2, 2))
        # The line's ref acts on it, as before.
        ref = re.search(r'- button "Artist" \[ref=(e\d+)\]', snapshot).group(1)
        self.assert_ok(self.call("/api/click", {"tabId": tab, "ref": ref}))
        self.assertEqual(self.title(tab), "Artist")
        # So does the line as a role selector: listed for an element without the role, not for one with it.
        for name, listed in (("Artist", True), ("Album", True), ("Queue", False), ("Like", False)):
            with self.subTest(name=name):
                self.player(tab)
                clicked = self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": f'role=button[name="{name}"]'}))
                self.assertEqual(self.title(tab), name)
                self.assertIs(clicked.get("listed_as_button"), True if listed else None, clicked)

    def test_two_listed_buttons_with_one_name_stay_ambiguous(self):
        tab = self.player()
        clicked = self.call("/api/click", {"tabId": tab, "selector": 'role=button[name="Share"]'})
        self.assert_error(clicked, "ambiguous_target", False)
        self.assertEqual((clicked["state"]["matches"], len(clicked["state"]["candidates"])), (2, 2), clicked)
        self.assertEqual(self.title(tab), "Player", "nothing was dispatched")
        first = self.assert_ok(self.call("/api/click", {"tabId": tab, "selector": 'role=button[name="Share"]',
                                                         "first": True}))
        self.assertIs(first.get("listed_as_button"), True, first)
        self.assertEqual(self.title(tab), "Share 1")
        # A name no line has is still not found.
        self.assert_error(self.call("/api/click", {"tabId": tab, "selector": 'role=button[name="Lyrics"]'}),
                          "not_found", True)

    def test_a_script_clicks_the_role_selector_of_a_listed_button(self):
        # The issue's call: tab.click('role=button[name="Artist"]') stopped the script with not_found.
        tab = self.player()
        code = ("waited = tab.wait_for(target='role=button[name=\"Artist\"]', timeout=2000)\n"
                "clicked = tab.click('role=button[name=\"Artist\"]')\n"
                "result = [waited['ok'], clicked.get('listed_as_button'), tab.info()['title']]")
        ran = asyncio.run(script_runner.run_python(code, _SuiteBridge(self.call), tab_id=tab))
        self.assertTrue(ran.get("ok"), ran)
        self.assertEqual(ran["result"], [True, True, "Artist"])
        self.assertEqual([entry["status"] for entry in ran["operations"]], ["ok", "ok", "ok"])


if __name__ == "__main__":
    unittest.main()
