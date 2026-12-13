# Windows

Kitsune runs natively on Windows with the same extension, MCP server, tools, and tab handoff as on
macOS and Linux. Follow the standard [Installation](installation.md) steps, keeping the
Windows-specific details below in mind.

## The data directory is private

The bridge stores its token, log, and lock files in `KITSUNE_HOME` (default:
`%USERPROFILE%\.kitsune`). Because Windows ignores POSIX `0700` permissions, the bridge sets a
Windows ACL restricting access to **your user account, `SYSTEM`, and `Administrators`**.

- The bridge only replaces the directory's ACL when it creates the directory or finds it empty.
- If `KITSUNE_HOME` points to an existing non-empty folder, the folder keeps its existing
  permissions, the bridge logs a warning, and only the `token` file is restricted. Point
  `KITSUNE_HOME` at a new or empty folder to keep logs and state private as well.
- Bridge listeners bind exclusively to `127.0.0.1` and refuse port sharing with other processes.

## OS clicks (`browser_trusted_click`)

Because `browser_trusted_click` moves your real mouse pointer, the bridge inspects the top-level
window at the target coordinates (`WindowFromPoint`) before clicking:

- The window must belong to a browser process (`firefox`, `zen`, or `librewolf`; set comma-separated
  `KITSUNE_BROWSER_PROCESS` for others) and match the tab's window bounds.
- Otherwise, the call fails safely with `browser_not_at_point` and clicks nothing—for example, if
  another app, the desktop, a browser menu, or a different browser window covers the spot, or if
  the browser is minimized or headless.
- With `focus=True`, failure to bring the browser to the foreground is refused with
  `state.reason: "not_frontmost"`.

See [`browser_trusted_click`](api-reference.md#browser_trusted_clickselector-x0-y0-coordinate_spaceviewport-focusfalse-tab_idnone-firstfalse-restore_pointertrue-buttonleft-click_count1-modifiersnone-hold_ms0)
for full parameter details.

## OS keyboard input

`browser_trusted_type` and `browser_trusted_press_key` use Windows `SendInput`: Unicode characters
for text (independent of keyboard layout) and virtual-key codes for named keys and shortcuts.

- **Foreground & focus guard:** Each call first clicks the target field like a trusted click, then
  verifies before every keystroke that the tab's window is still in the foreground and the field
  still has page focus; otherwise it aborts with `keyboard_focus_lost`. Because Windows'
  focus-stealing rules can block bringing the browser forward (`browser_not_at_point`), keep the
  browser window in front while running trusted input.
- **Blocked OS shortcuts:** `Meta` (Windows key) chords are denied (`key_denied`), along with
  `Alt+Tab`, `Shift+Alt+Tab`, `Alt+Escape`, `Control+Escape`, `Alt+Space`, and
  `Control+Shift+Escape`. Use standard `Control` editing shortcuts (`Control+V`, `Control+A`, etc.);
  `clear` uses `Control+A`.
- **Elevated browser (UIPI):** A browser running as Administrator ignores `SendInput` events from a
  non-elevated bridge. Partial delivery returns `keyboard_input_blocked`; Windows may also silently
  drop keys, so verify the field value afterward.

## Limitations

- **OS-level drag:** `browser_trusted_drag` is macOS-only and returns `unsupported_platform` on Windows.

## Verifying a checkout (contributors)

To run Windows bridge tests locally without touching your real `~/.kitsune`, point `KITSUNE_HOME`
at a temporary directory:

```powershell
$env:KITSUNE_HOME = Join-Path $env:TEMP ('kitsune-tests-' + [guid]::NewGuid())
$env:KITSUNE_TOKEN = 'synthetic-test-token-not-a-real-secret'
uv run --frozen python -m unittest discover -s tests -p test_windows_lifecycle.py -v
uv run --frozen python -m unittest discover -s tests -p test_bridge_lifecycle.py -q
uv run --frozen python -m unittest discover -s tests -p test_bridge_security.py -q
uv run --frozen python -m unittest discover -s tests -p test_bridge_websocket.py -q
node tests/tab_handoff_races.cjs
```

These suites verify lock contention, readable PID files under locks, crash restarts, safe PID
termination, private ACLs, signal cleanup, non-Unicode output, isolated homes, and port-takeover
protection (run in CI by the `Bridge platforms` workflow on Windows and Linux with Python 3.12 and
3.14).

### Real-browser handoff suite

Runs extension approve, decline, take-back, and reconnect flows against a disposable profile:

```powershell
$env:KITSUNE_E2E_BROWSER = 'C:\Program Files\Mozilla Firefox\firefox.exe'
uv run --frozen python -m unittest discover -s tests -p test_real_browser_handoff.py -k test_popup_approval -k test_popup_decline -k test_take_back -k test_session_end -k test_client_disconnect -k test_a_bridge_reconnect -k test_an_extension_reload -k test_a_grant_to_one_client -v
```

### Trusted-input suite (opt-in)

Requires a visible browser window and moves your real mouse and keyboard—run only when nobody is
using the machine:

```powershell
$env:KITSUNE_E2E_TRUSTED_INPUT = '1'
uv run --frozen python -m unittest discover -s tests -p test_real_browser_trusted_click.py -v
uv run --frozen python -m unittest discover -s tests -p test_real_browser_trusted_keys.py -v
uv run --frozen python -m unittest discover -s tests -p test_real_browser_terminal_sign_in.py -k RealBrowserTerminalSignInTrustedTests -v
```

These cover restored/maximized windows, refusal under overlapping apps or headless mode, typing
into synthetic-resistant fields, `Control+V` paste, focus-loss abort, and terminal sign-in. CI's
`trusted-input` job runs them on a single 1024×768 display at 100% scale (multi-monitor and other
DPI scales are not tested in CI).
