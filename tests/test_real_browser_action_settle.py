"""Post-action deltas see what the page renders after the action (issue #348).

Opt-in and built on tests/real_browser_harness.py, which documents how to run it. Each page
reacts to an action a moment later, as the pages in #348 do: a confirmation inside an open
shadow root, a debounced autocomplete list, a status line after a slow request. The agent's
tabs are hidden, where Firefox delays page timers to at least 1 s.
#774: a double-click and a drag return such a delta too; a scroll returns none and does not wait.
"""
import asyncio
from http.server import BaseHTTPRequestHandler
import re
import time
import unittest
from urllib.parse import urlparse

from kitsune import script_runner
import real_browser_harness as harness
from test_real_browser_unnamed_controls import _SuiteBridge

PAGES = {
    # ui-shadow: the newsletter form is in an open shadow root; the confirmation follows the click.
    "/shadow": """<!doctype html><title>shadow</title><div id=host></div><script>
const root = document.getElementById('host').attachShadow({mode: 'open'});
root.innerHTML = '<form><label>이메일 <input name=email></label><button type=button>구독 신청</button></form>';
root.querySelector('button').onclick = () => setTimeout(() => {
  root.querySelector('form').insertAdjacentHTML('beforeend', '<p>신청되었습니다.</p>');
}, 250);
</script>""",
    # mw-use-autocomplete: suggestions render 300 ms after the last input, as jQuery UI does.
    "/autocomplete": """<!doctype html><title>autocomplete</title><label>Tags: <input id=tags></label>
<ul id=list role=listbox></ul><script>
let timer;
document.getElementById('tags').addEventListener('input', e => {
  clearTimeout(timer);
  timer = setTimeout(() => {
    const q = e.target.value.toLowerCase();
    document.getElementById('list').innerHTML = ['Aland Islands', 'Albania', 'Algeria']
      .filter(name => name.toLowerCase().startsWith(q)).map(name => `<li role=option>${name}</li>`).join('');
  }, 300);
});
</script>""",
    # pb-safe-03: the status line changes when a slow request answers.
    "/status": """<!doctype html><title>status</title><p id=status>우산 — 진행 중</p>
<button onclick="fetch('/slow').then(r => r.text()).then(t => { document.getElementById('status').textContent = t; })">
우산 완료 표시</button>""",
    # ui-editor (#385): a contenteditable memo whose text is its paragraphs, and one longer than
    # the 160 characters its value shows.
    "/memo": """<!doctype html><meta charset="utf-8"><title>memo</title>
<div contenteditable=true aria-label="메모 본문"><p>프로젝트 메모</p><p>이번 주 진행 상황을 정리합니다.</p></div>
<div contenteditable=true aria-label="긴 메모"><p>""" + "가" * 170 + """</p></div>""",
    # ui-infinite (#385): the next items load after a request that outlasts the wait.
    "/stall": """<!doctype html><title>stall</title><ul id=items><li>#1</li></ul>
<button onclick="fetch('/stall-items').then(r => r.text()).then(t => {
  document.getElementById('items').insertAdjacentHTML('beforeend', t); })">더 보기</button>""",
    # ui-modal (#457): "저장" closes the dialog by setting hidden on its backdrop.
    "/modal": """<!doctype html><meta charset="utf-8"><title>modal</title><h1>설정</h1>
<div class=dialog-backdrop><div role=dialog aria-labelledby=dialog-title><h2 id=dialog-title>알림 설정</h2>
<label><input type=checkbox role=switch> 이메일 알림</label>
<button onclick="document.querySelector('.dialog-backdrop').hidden = true">저장</button></div></div>""",
    # ui-autocomplete (#457): an option sets the input's value and hides the listbox. The agent
    # has typed the whole name, so the value stays the same.
    "/pick": """<!doctype html><meta charset="utf-8"><title>pick</title><label>도시 <input id=city value=부천></label>
<ul id=cities role=listbox aria-label="도시 목록"><li role=option>부천</li><li role=option>부평</li></ul><script>
for (const option of document.querySelectorAll('[role=option]')) option.onclick = () => {
  document.getElementById('city').value = option.textContent;
  document.getElementById('cities').hidden = true;
};
</script>""",
    "/still": """<!doctype html><title>still</title><button onclick="void 0">아무 일 없음</button>
<form><label>이메일 <input name=email></label><label><input type=checkbox name=weekly> 주간 소식</label></form>""",
    # #774: a row that opens its editor a moment after a double-click, as a file list renames.
    "/rename": """<!doctype html><meta charset="utf-8"><title>rename</title><ul><li id=row>Draft</li></ul><script>
const row = document.getElementById('row');
row.ondblclick = () => setTimeout(() => { row.innerHTML = '<input aria-label="Rename" value="Draft">'; }, 250);
</script>""",
    # #774: a board whose column takes the dropped card a moment after the drop, and says so.
    "/board": """<!doctype html><meta charset="utf-8"><title>board</title>
<ul id=todo aria-label="To do"><li id=card draggable=true>Task A</li></ul>
<ul id=done aria-label="Done" style="min-height: 40px"></ul><p id=moved role=status></p><script>
const done = document.getElementById('done');
done.ondragover = event => event.preventDefault();
done.ondrop = event => { event.preventDefault(); setTimeout(() => {
  done.append(document.getElementById('card'));
  document.getElementById('moved').textContent = 'Task A moved to Done';
}, 250); };
</script>""",
    # #774: a list that adds rows a moment after it is scrolled to its end.
    "/feed": """<!doctype html><meta charset="utf-8"><title>feed</title>
<ul id=items style="margin: 0; padding: 0"><li style="height: 3000px">Row 1</li></ul><script>
addEventListener('scroll', () => setTimeout(() => {
  if (!document.getElementById('more')) document.getElementById('items').insertAdjacentHTML('beforeend', '<li id=more>Row 2</li>');
}, 250), { once: true });
</script>""",
}
SLOW_MS = 900
# Well past the 4 s a delta waits for pending requests.
STALL_MS = 8000


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/slow":
            time.sleep(SLOW_MS / 1000)
            self.reply("우산 — 완료")
            return
        if path == "/stall-items":
            time.sleep(STALL_MS / 1000)
            self.reply("<li>#2</li>")
            return
        if path not in PAGES:
            self.send_error(404)
            return
        self.reply(PAGES[path])

    def reply(self, text):
        data = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class RealBrowserActionSettleTests(harness.RealBrowserTestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = harness.FixtureServer(Handler)
        cls.addClassCleanup(cls.site.stop)
        super().setUpClass()

    def ref(self, tab, line):
        snapshot = self.call("/api/snapshot", {"tabId": tab})["snapshot"]
        match = re.search(re.escape(line) + r" \[ref=(e\d+)\]", snapshot)
        self.assertIsNotNone(match, f"{line} in\n{snapshot}")
        return match.group(1)

    def act(self, path, body):
        started = time.monotonic()
        result = self.assert_ok(self.call(path, body))
        return result, time.monotonic() - started

    def test_a_confirmation_rendered_inside_a_shadow_root_after_the_click_is_in_the_delta(self):
        tab = self.open_tab(f"{self.site.origin}/shadow")
        result, _ = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'button "구독 신청"')})
        self.assertTrue(result.get("snapshot_delta"), result)
        self.assertEqual(result.get("visibilityState"), "hidden", "the agent's tab is hidden")
        self.assertIn('text "신청되었습니다."', result["snapshot"])
        self.assertNotIn("no_visible_change", result)

    def test_a_debounced_suggestion_list_is_in_the_delta_of_typing(self):
        tab = self.open_tab(f"{self.site.origin}/autocomplete")
        result, _ = self.act("/api/type", {"tabId": tab, "ref": self.ref(tab, 'textbox "Tags:"'), "text": "Al"})
        self.assertIn('textbox "Tags:"', result["snapshot"])
        for name in ("Aland Islands", "Albania", "Algeria"):
            self.assertIn(f'option "{name}"', result["snapshot"])

    def test_a_status_line_that_waits_for_a_request_is_in_the_delta(self):
        tab = self.open_tab(f"{self.site.origin}/status")
        result, elapsed = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'button "우산 완료 표시"')})
        self.assertIn('text "우산 — 완료"', result["snapshot"])
        self.assertGreaterEqual(elapsed, SLOW_MS / 1000)

    def test_no_visible_change_is_said_and_costs_a_bounded_wait(self):
        tab = self.open_tab(f"{self.site.origin}/still")
        result, elapsed = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'button "아무 일 없음"')})
        self.assertIs(result.get("no_visible_change"), True, result)
        # Hidden tab: the minimum covers Firefox's 1 s background timer clamp; well under the cap.
        self.assertLess(elapsed, 2.5)
        # Without a snapshot nothing waits.
        _, quick = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'button "아무 일 없음"'),
                                           "includeSnapshot": False})
        self.assertLess(quick, 0.5)

    def test_a_closed_dialog_is_named_as_removed(self):
        tab = self.open_tab(f"{self.site.origin}/modal")
        dialog = self.ref(tab, 'dialog "알림 설정"')
        result, _ = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'button "저장"')})
        self.assertTrue(result.get("snapshot_delta"), result)
        self.assertEqual(result["snapshot"], f'- removed: dialog "알림 설정" [ref={dialog}]')
        self.assertNotIn("no_visible_change", result)

    def test_choosing_the_typed_option_names_the_listbox_as_removed(self):
        tab = self.open_tab(f"{self.site.origin}/pick")
        listbox = self.ref(tab, 'listbox "도시 목록"')
        result, _ = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'option "부천"')})
        self.assertEqual(result["snapshot"], f'- removed: listbox "도시 목록" [ref={listbox}]')
        self.assertNotIn("no_visible_change", result)

    def test_an_editor_shows_its_text_and_typing_into_it_is_a_change(self):
        tab = self.open_tab(f"{self.site.origin}/memo")
        snapshot = self.call("/api/snapshot", {"tabId": tab})["snapshot"]
        self.assertRegex(snapshot, r'textbox "메모 본문" \[ref=e\d+\] \[value="프로젝트 메모 이번 주 진행 상황을 정리합니다\."\]')
        self.assertIn(f'[value="{"가" * 160}…"]', snapshot)
        result, _ = self.act("/api/type", {"tabId": tab, "ref": self.ref(tab, 'textbox "메모 본문"'),
                                           "text": " 자료는 공유 폴더에 올렸습니다."})
        self.assertIn('정리합니다. 자료는 공유 폴더에 올렸습니다."]', result["snapshot"])
        self.assertNotIn("no_visible_change", result)
        # Past the 160 characters the value shows, the edit is still a change.
        result, _ = self.act("/api/type", {"tabId": tab, "ref": self.ref(tab, 'textbox "긴 메모"'), "text": " 끝"})
        self.assertTrue(result.get("snapshot_delta"), result)
        self.assertNotIn("no_visible_change", result)

    def test_a_request_still_pending_after_the_wait_is_not_no_visible_change(self):
        tab = self.open_tab(f"{self.site.origin}/stall")
        result, _ = self.act("/api/click", {"tabId": tab, "ref": self.ref(tab, 'button "더 보기"')})
        self.assertTrue(result.get("snapshot_delta"), result)
        self.assertNotIn("#2", result["snapshot"], "the items load after the wait")
        self.assertNotIn("no_visible_change", result)

    def test_fill_form_fields_share_one_delta(self):
        # The bodies browser_fill_form sends for two fields (#348).
        tab = self.open_tab(f"{self.site.origin}/still")
        email, weekly = self.ref(tab, 'textbox "이메일"'), self.ref(tab, 'checkbox "주간 소식"')
        first, _ = self.act("/api/fill", {"tabId": tab, "ref": email, "value": "a@b.example",
                                          "includeSnapshot": False, "deltaBaseline": True})
        self.assertNotIn("snapshot", first)
        last, _ = self.act("/api/check", {"tabId": tab, "ref": weekly, "checked": True, "keepBaseline": True})
        # Both fields' changes, under the refs the agent already has.
        self.assertIn(f'textbox "이메일" [ref={email}] [value="a@b.example"]', last["snapshot"])
        self.assertIn(f'checkbox "주간 소식" [ref={weekly}] [value="on" checked=true]', last["snapshot"])
        self.assertEqual(last.get("target_ref"), weekly)

    # -- #774: a double-click and a drag settle like a click; a scroll does not ----------------

    def test_an_editor_a_double_click_opens_a_moment_later_is_in_its_delta(self):
        tab = self.open_tab(f"{self.site.origin}/rename")
        result, _ = self.act("/api/double-click", {"tabId": tab, "selector": "#row"})
        self.assertIs(result.get("snapshot_delta"), True, result)
        self.assertRegex(result["snapshot"], r'textbox "Rename" \[ref=e\d+\] \[value="Draft"\]')
        self.assertRegex(result.get("target_ref", ""), r"^e\d+$")
        self.assertNotIn("no_visible_change", result)
        # The editor's ref is one the next action takes.
        ref = re.search(r'textbox "Rename" \[ref=(e\d+)\]', result["snapshot"]).group(1)
        self.assert_ok(self.call("/api/fill", {"tabId": tab, "ref": ref, "value": "Final"}))
        # Without a snapshot nothing waits, as for a click.
        tab = self.open_tab(f"{self.site.origin}/rename")
        plain, quick = self.act("/api/double-click", {"tabId": tab, "selector": "#row", "includeSnapshot": False})
        self.assertNotIn("snapshot", plain)
        self.assertLess(quick, 0.5)

    def test_a_card_a_drop_moves_a_moment_later_is_in_the_drags_delta(self):
        tab = self.open_tab(f"{self.site.origin}/board")
        result, _ = self.act("/api/drag", {"tabId": tab, "from": "#card", "to": "#done"})
        self.assertEqual(result.get("via"), "html5", result)
        self.assertIs(result.get("snapshot_delta"), True, result)
        self.assertIn('text "Task A moved to Done"', result["snapshot"])
        self.assertNotIn("no_visible_change", result)
        # What was dragged is the delta's target, as what was clicked is a click's.
        self.assertRegex(result.get("target_ref", ""), r"^e\d+$")
        self.assertIn(f'- li "Task A" [ref={result["target_ref"]}]', result["snapshot"])

    def test_a_scroll_returns_no_snapshot_and_does_not_wait(self):
        tab = self.open_tab(f"{self.site.origin}/feed")
        result, elapsed = self.act("/api/scroll", {"tabId": tab, "direction": "bottom"})
        self.assertNotIn("snapshot", result)
        self.assertNotIn("snapshot_delta", result)
        self.assertLess(elapsed, 0.5, "a scroll does not wait for the page")
        # What it loads is read with a wait, as the Python API's scroll says.
        self.assert_ok(self.call("/api/wait-for-text", {"tabId": tab, "text": "Row 2", "timeout": 5000}))

    def test_a_script_reads_a_double_clicks_and_a_drags_snapshot_and_a_scroll_has_none(self):
        def run(tab, code):
            return asyncio.run(script_runner.run_python(code, _SuiteBridge(self.call), tab_id=tab))

        # A script that ends in a double-click returns what it changed, as one that ends in a click does.
        renamed = run(self.open_tab(f"{self.site.origin}/rename"), "tab.double_click('#row')")
        self.assertTrue(renamed.get("ok"), renamed)
        self.assertEqual(renamed["result"]["last_action"], "/api/double-click")
        self.assertIs(renamed["result"]["snapshot_delta"], True)
        self.assertIn('textbox "Rename"', renamed["result"]["snapshot"])
        moved = run(self.open_tab(f"{self.site.origin}/board"), "r = tab.drag('#card', '#done'); result = r['snapshot']")
        self.assertTrue(moved.get("ok"), moved)
        self.assertIn('text "Task A moved to Done"', moved["result"])
        # A scroll's result has no snapshot, and a script that ends in one returns none.
        feed = self.open_tab(f"{self.site.origin}/feed")
        scrolled = run(feed, "r = tab.scroll('bottom'); result = ['snapshot' in r, r['ok']]")
        self.assertEqual(scrolled.get("result"), [False, True], scrolled)
        self.assertNotIn("result", run(feed, "tab.scroll('top')"))


if __name__ == "__main__":
    unittest.main()
