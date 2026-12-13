# Troubleshooting

!!! tip "Start here"
    Ask your agent to run `browser_status` (or run `uvx --from kitsune-browser-mcp kitsune-bridge status`
    in a terminal). It returns a `diagnosis.code` and actionable `diagnosis.hint`
    ([Connection diagnosis](api-reference.md#connection-diagnosis)).

## Setup and installation

| Symptom | Fix |
| --- | --- |
| Server fails to start, or `uvx` not found | GUI apps don't inherit shell `PATH`—use the full path from `which uvx`. Run `uvx --from kitsune-browser-mcp kitsune-bridge status` in a terminal to see the underlying error. |
| First start times out | Run that `kitsune-bridge status` command once in a terminal to warm the `uv` cache, then reconnect. |
| `uv` cannot fetch package | Verify PyPI (or your mirror) is reachable. For `git+https://` installs, verify `git` is on `PATH`. |
| `Remove KITSUNE_CAPS from the MCP server environment` | Legacy env var removed—delete `KITSUNE_CAPS`, `KITSUNE_PUBLISH`, and `KITSUNE_MODE` from your client config. |
| Call hangs or returns `needs_user` (`state.detail: "tool_approval"`) | That tool requires your approval: approve it in the toolbar popup, or uncheck it in [extension options](your-tabs.md#tools-that-need-your-approval). |
| `tool_moved_to_python` | The [default tool surface](tools.md#default-tools) uses `browser_run_python`. Set `KITSUNE_SCRIPTING=0` to restore the legacy list. |
| Upgrade not picked up | Restart your MCP client; rerun `setup` to switch older configs to `@latest` ([Upgrading](installation.md#upgrading)). |
| Bridge restarts whenever another client opens | Clients are using different install sources or refs ([Compatibility](installation.md#extension-and-server-compatibility)). |
| `"needs the developer extension build"` | Signed builds cannot run agent JavaScript—load the [developer build](installation.md#developer-build). |
| `setup --list` shows `skill: not installed` | `setup` leaves custom launchers (checkouts, extras, pinned refs) alone—copy the [agent skill](installation.md#agent-skill) manually. |
| Need to restart the bridge | Run `kitsune-bridge stop` (from the same source as your clients); the next tool call starts a fresh bridge. |

## Connection

| Code | Fix |
| --- | --- |
| `extension_disconnected` | Check that Kitsune is enabled in `about:addons` in the open profile (temporary developer builds disappear after restart). It reconnects within 15 s. If Kitsune in another browser/profile took over the bridge, reload Kitsune in the browser you want to use. |
| `extension_version_mismatch` | Install matching extension and server versions, then reload open tabs. For `stale_developer_build`, click **Reload** in `about:debugging`. |
| `browser_window_unavailable` | Open a normal browser window, or enable **Run in Private Windows** for Kitsune in `about:addons`. |
| `new_tab_stalled`, `navigation_stalled` | The browser itself is failing to load pages—retrying won't help. Check `browser_status(diagnostics=true)` and restart or update the browser. |
| `host_permission_denied` | `not_granted`: grant site access in `about:addons`. `restricted_domain`: Mozilla-protected domains are off-limits to extensions. |
| `bridge_unavailable` | Inspect `state.logExcerpt` and `~/.kitsune/bridge.log`, or test with `kitsune-bridge start`. For `not_responding`, run `kitsune-bridge stop` and retry. |
| `port_conflict` | Another process holds port `47651`/`47652` (`lsof -nP -iTCP:47651 -sTCP:LISTEN`), or `KITSUNE_WS_PORT` doesn't match `WS_URL` in the extension. |
| `token_mismatch` | `KITSUNE_TOKEN` or `KITSUNE_HOME` differs between your client and the running bridge daemon. |

## Tabs and approvals

*(On the default surface, `browser_resume` and `browser_ask_user` are the `resume` and `ask`
actions of `browser_recover`; see [Default tools](tools.md#default-tools).)*

| Symptom | Fix |
| --- | --- |
| `user_tab_read_only` | Nothing ran. Open the URL in an agent tab, or request a [handoff](api-reference.md#requesting-and-returning-a-tab). |
| `needs_user` (`state.detail: "tab_handoff"`) | The handoff was declined or timed out. Request again or open an agent tab instead. |
| `needs_user` (`state.reason: "approval"`) | Nothing ran. Approve in the client prompt (elicitation) or have the agent retry with `confirm_token` after you confirm ([Approving held actions](your-tabs.md#approving-held-actions)). |
| `needs_user` (`state.decision: "declined"` / `"cancelled"`) | `declined`: stop and don't ask again. `cancelled`: call `browser_resume(call, resume_token)` to prompt again. |
| `needs_user` (`state.reason: "agent_request"`) | The agent needs your help (`sign_in`, `human_check`, `trusted_input`, `other`). Complete it in the browser, then answer the prompt ([When the agent needs you](your-tabs.md#when-the-agent-needs-you)). |
| `browser_resume` returns `needs_user` immediately | Clients without elicitation don't wait for approval—confirm in chat and repeat with `confirm_token`. |
| `stale_ref` | Take a fresh snapshot and use the new refs. |
| `paused_by_user` | **Pause agents** is active in the toolbar popup (icon shows `||`). Toggle it off there ([Pause](your-tabs.md#pause)). |
| `domain_not_allowed` | Blocked by **Sites agents may not open** in extension options (edit takes effect immediately) or `KITSUNE_ALLOWED_DOMAINS` / `KITSUNE_DENIED_DOMAINS` (update client env, then run `kitsune-bridge stop`). See [Navigation domains](security.md#navigation-domains). |
| `helper_not_approved` | A [site helper](python-api.md#site-helpers) file is new or edited (`pending`). Review the file at `state.path`, then click **Approve** or **Decline** in the toolbar popup. (`unchecked`: extension disconnected or file changed mid-check.) |
| Agent tabs appear in a **Kitsune** tab group | Normal Firefox behavior; toggle it off in extension options ([Agent tab groups](your-tabs.md#agent-tab-groups)). |
| Bridge updated, behavior unchanged | Reload the extension, then reload affected tabs so they pick up updated content scripts. |

## Pages and input

| Symptom | Fix |
| --- | --- |
| `Cannot access browser internal page` | `about:` pages cannot be scripted by extensions—use a regular web tab. |
| Click succeeded (`ok: true`) but nothing happened (`outcome_not_observed`) | The site requires trusted user input. Try one [`browser_trusted_click`](#trusted-clicks) and verify with a read. |
| Hover menu stays hidden | Synthetic hover cannot trigger CSS `:hover`. Try `browser_trusted_click` with `restore_pointer=False` on a harmless target, or ask the user. |
| Press-and-hold or hover-intent control ignores input | Pass `hold_ms` to clicks, or `duration_ms`/`steps` to hovers. Pointer-capturing drags that ignore `browser_drag` require `browser_trusted_drag` (macOS). |
| Hidden tab renders empty, or `hidden_or_covered` (`state.hiddenTab`) | Some SPAs skip painting background tabs ([Snapshot readiness](api-reference.md#snapshot-readiness)). Showing the tab changes the user's view, so ask first. |
| `browser_not_at_point` | Another window covers the target (often macOS full-screen Spaces or Zen's top menu strip), or the browser is minimized/headless. Exit full screen or scroll the target lower. |
| `tab_not_shown`, or tabs appear as `about:blank` (Zen) | Complete Zen's first-run welcome screen. |
| `value-attribute selectors are disabled` | Target sensitive inputs by snapshot ref or label instead of `[value=...]`. |
| "Continue with Google" opens nothing | See [Sign-in popups (OAuth/SSO)](#sign-in-popups-oauthsso) below. |

## Sign-in popups (OAuth/SSO)

Firefox's popup blocker only permits `window.open` popups from real user gestures, so synthetic
clicks on OAuth/SSO buttons are often blocked. When Kitsune detects this, the click returns a
`popup_blocked` warning (`state.reason: "script_popup"`) and a `needs_user` hint (`reason: "sign_in"`).

Two ways to proceed:

1. **Ask the user to click *(recommended)*:** Call `browser_ask_user` (`browser_recover(action="ask", ...)` on the default surface), then locate the new popup with `browser.tabs()` (`browser_tabs` on the legacy list).
2. **Use `browser_trusted_click`:** Sends a real OS click that opens the popup (note: moves the mouse pointer and may steal focus), then locate the popup via `browser.tabs()`.

## Trusted clicks

`browser_trusted_click` requires a visible, uncovered browser window. If another page element
covers the target, it refuses safely with `target_not_at_point`.

- **macOS:** Install a click backend via `uvx --from 'kitsune-browser-mcp[macos]' kitsune` or `brew install cliclick`, grant **Accessibility** permission to the app hosting the bridge (`state.app` names it on `permission_required`), then run `kitsune-bridge stop`. *(Because whichever client starts the bridge supplies its Python/`PATH`, add `[macos]` to every client.)*
- **Windows:** Works out of the box. `focus=True` locates the browser by window title (override with `KITSUNE_BROWSER_WINDOW_TITLE`). The browser window must be at the target point (`KITSUNE_BROWSER_PROCESS` if not `firefox`, `zen`, or `librewolf`).
- **Linux:** Requires `xdotool` under **X11** (Wayland is unsupported). Set `KITSUNE_BROWSER_PROCESS` if your browser isn't `firefox`, `zen`, `librewolf`, or `firefox-esr`. `focus=True` requires a window manager; HiDPI-scaled displays are refused.
