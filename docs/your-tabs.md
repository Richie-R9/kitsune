# Your tabs and approvals

Every tool is reachable by every agent, and the controls below decide what an agent is allowed to do:

| Control | What it covers | Configured in | Default |
| --- | --- | --- | --- |
| [Pause](#pause) | All agent commands, including reads | Toolbar popup | Off |
| [Protected tabs](#protecting-your-tabs) | Writes to your tabs and other clients' tabs | `KITSUNE_USER_TABS`, or per-tab handoff | Read-only |
| [Tool approvals](#tools-that-need-your-approval) | Checked tools (including inside scripts and batches) | Extension options | Cookies, storage, clipboard, sessions, history |
| [Ask-before-act](#ask-before-act) | Submits, payment pages, JS execution, cookie access | `browser_set_policy(ask=True)` or `KITSUNE_ASK_BEFORE_ACT=1` | Off |
| History permission | History and bookmark lookups | Extension options | Not granted |
| [Navigation domains](security.md#navigation-domains) | Sites agent tabs may load | Extension options (denied sites); `KITSUNE_ALLOWED_DOMAINS`, `KITSUNE_DENIED_DOMAINS` | All sites |
| `browser_set_policy` | URL allow/deny lists, read-only mode | Tool or bridge API | No limits |
| `KITSUNE_SCRIPTING=0` | Disables `browser_run_python` | MCP server environment | Python on |

!!! warning "Controls are guardrails, not a sandbox"
    `browser_run_python` runs local Python with your user permissions, and any local process with
    the bridge token can call the bridge API directly. See [Security](security.md).

## Pause

Toggle **Pause agents** in the toolbar popup to immediately halt every agent across all MCP clients
until you turn it back off.

**What Pause stops:**

- **All commands**—reads, writes, new tabs, scripts, batches, and trusted OS input—are refused with `paused_by_user`. Agents are instructed to inform you and wait rather than retry.
- **Running scripts** stop at their next browser call (earlier actions remain applied). New scripts do not start at all, so their local Python never executes. *(During the brief window after a bridge restart before the extension reconnects, a script may start, but its browser calls are still refused.)*
- **Terminal sign-in (`kitsune login <code>`)** is refused before you enter credentials, without consuming the code.

**What keeps working:**

- Only toggling the switch in the popup resumes agents—no tool, bridge route, or `browser_set_policy` call can unpause it, and the paused state persists across extension reloads and browser restarts.
- The toolbar icon displays `||` with title **Kitsune (paused)** (or an amber badge count if approval cards are waiting). *(Not shown in the [Chrome build](development.md#chrome-build-proof-of-concept).)*
- Popup controls (**Close agent tabs**, approvals, handoffs, **Take back**) and `browser_status` (reporting `paused: true`) continue working. Pending approvals stay queued, and anything approved while paused stays refused until you resume.
- In-flight commands finish, idle agent tab cleanup still runs, and anything already active inside a page (page timers, request intercepts, dialog policies, keep-alive pings) continues.
- Pause is scoped to the current browser profile.

## Protecting your tabs

Agents can read any tab, but writes, scrolling, hovering, focusing, navigation, reload, and close
on your tabs (or another MCP client's tabs) fail immediately with `user_tab_read_only`.

Instead, agents either open their own background tab (`browser.new_tab(url)` in a script, or
`browser_tabs action=new` on the legacy list) or request a handoff of yours:

1. The agent calls `browser_tabs action=request` with a `tab_id` (or `index` on the legacy list) and a `reason` ([details](api-reference.md#requesting-and-returning-a-tab)).
2. You approve or decline in the toolbar popup—or in your client's prompt when elicitation is supported (30-second timeout; first answer wins).
3. An approved tab belongs to that agent until you click **Take back** or its session ends. Handoff grants DOM actions only (never your real mouse or keyboard) and does not switch your active tab.

![Claude Code asks for the user's Wikipedia tab after researching in background tabs; the user approves in Kitsune's toolbar popup, the agent jumps the tab to the right section, and the user takes the tab back and closes the agent's tabs from the popup](https://raw.githubusercontent.com/junyeong-nero/kitsune/main/assets/demo-handoff.gif)

<sub>Real screen recording, sped up while the agent thinks (<a href="https://github.com/user-attachments/assets/532e8a65-2801-4a4c-89b4-2ec8cec7322b">watch the full 45-second video</a>).</sub>

- **Non-intrusive reads:** Reads never switch your view. Reads that require scrolling (`find load_more`, element/full-page screenshots) only run on a protected tab while it is hidden, and restore its scroll position afterward.
- **User activity pause:** Even on an agent's own tabs, your manual input pauses agent writes with a retryable `user_active` error.
- **Opting out:** Set `KITSUNE_USER_TABS=writable` (or `kitsune.connect(user_tabs="writable")` in the Python API) to let a client write your tabs without asking (`user_active` and ask-before-act still apply). Any value other than `read-only` or `writable` fails at startup. See [Tab permissions](api-reference.md#tab-permissions).

## Agent tab groups

In Firefox, tabs opened by an agent (and tabs opened by their pages) are automatically tucked into a
collapsed tab group so your tab bar stays clean. Click the group label anytime to expand it;
grouping never steals focus or switches your tab.

- **Naming & colors:** The first agent in a window gets an orange group named **Kitsune**. Additional MCP clients in the same window each get their own colored group labeled with their [owner ID](api-reference.md#tab-owners) (e.g., **Kitsune · claude-48213**).
- **Groups are visual only:** Dragging a tab into or out of a group does not change its owner, and Kitsune leaves moved tabs where you put them. Only an approved [handoff](#protecting-your-tabs) transfers a tab to an agent.
- **Persistence & cleanup:** Groups stay after a session ends; use **Close agent tabs** in the toolbar popup to clear them. After a browser restart, new agent tabs rejoin the existing group if all tabs in it still belong to that agent. Pinned agent tabs and tabs inside agent-created windows (`browser_create_window`) are not grouped.

??? note "Edge cases with your own Firefox tab groups"
    Kitsune never modifies your tab groups, and new agent tabs never land inside them (even with
    `browser.tabs.insertAfterCurrent` enabled). However, Firefox itself briefly places a tab into
    your group—and expands it—before Kitsune moves it to the agent's group in two cases:

    - The agent duplicates a tab inside your group (`browser_duplicate_tab`).
    - A page opens a new tab from a handed-over tab of yours, or from an agent tab you dragged into your group.

Disable grouping in `about:addons` → Kitsune → **Options** (**Group agent tabs into a tab group**);
existing groups remain untouched. Zen does not group agent tabs (see
[Supported browsers](browsers.md#tested)), nor do browsers without tab group support.

## When the agent needs you

### Sign-ins, CAPTCHAs, and trusted clicks

When a page hits a login wall, CAPTCHA, or button that rejects synthetic clicks, Kitsune attaches a
`needs_user` hint (`sign_in`, `human_check`, or `trusted_input`).

- The agent calls `browser_ask_user` (`browser_recover` with `action: "ask"` on the default surface). Complete the step in your browser, then choose **Accept** or **Decline** in your client's prompt (or reply in chat if your client doesn't support elicitation).
- For sign-ins and CAPTCHAs, `browser_resume` (`browser_recover` with `action: "resume"`) waits until the prompt clears ([details](api-reference.md#browser_ask_userreason-message-tab_idnone)).

### Terminal sign-in (`kitsune login`)

When you are working over SSH—or prefer not to type passwords into the browser window directly—the
agent can issue a short login code:

1. Run `kitsune login <code>` (or `uvx kitsune-browser-mcp login <code>`) in a terminal on the browser's machine.
2. Kitsune displays the target site and asks you to confirm (`y`).
3. Enter your ID, password, and any verification code in the terminal. Kitsune fills and submits the form directly; **the agent never sees what you typed.**

The toolbar popup also displays active requests with a **Decline** button. Terminal sign-in is the
only write that can reach one of your own tabs without a handoff: confirming `y` authorizes that
single fill-and-submit and nothing else. See [Terminal sign-in](api-reference.md#terminal-sign-in).

## Tools that need your approval

In `about:addons` → Kitsune → **Options**, select which tools must pause for your approval before
running. By default, `storage` and `history` tools require approval; `browser_run_python` does not.

When an agent invokes a checked tool, a card appears in the toolbar popup (and in your client's
prompt when elicitation is supported):

- **Allow once** — runs this single call.
- **Allow for this session** — allows future calls from this client until the bridge restarts.
- **Decline** — refuses the call.

Tool approvals are enforced inside `browser_run_python` scripts, batches, and workflows as well.
Standalone scripts you run via the Python API are not prompted.

!!! note "`browser_check` vs. `browser_click`"
    Each tool is checked by its own name. Because `browser_check` (`tab.check` in Python) clicks
    custom ARIA checkboxes, switches, and radios, requiring approval for `browser_click` alone does
    not cover `browser_check`—check both if you want to approve all clicks.

## Ask-before-act

Ask-before-act is an opt-in policy that holds high-impact actions—form submissions, submit/payment
buttons (e.g. *"Place order"*, *"결제하기"*), pressing Enter in form fields, agent JavaScript,
cookie/session/storage access, clipboard access, downloads, and payment-like URLs—until you approve
them ([full rules](api-reference.md#ask-before-act)).

- **Session-level (advisory):** Call `browser_set_policy(ask=True)`. Because the agent can also turn it off, this only guards against accidents.
- **Locked mode (enforced):** Set `KITSUNE_ASK_BEFORE_ACT=1` in your MCP client config, or start the bridge with `kitsune-bridge start --ask-before-act`:

    ```toml
    [mcp_servers.kitsune.env]
    KITSUNE_ASK_BEFORE_ACT = "1"
    ```

    Locked mode creates `~/.kitsune/ask-before-act-locked` (Windows: `%USERPROFILE%\.kitsune\ask-before-act-locked`), keeping every bridge locked until you remove the env var, delete the lock file, and run `kitsune-bridge stop`.

!!! note "Timing limit"
    Ask-before-act inspects the target right before acting; if the page dynamically navigates (e.g.,
    to a checkout page) mid-action, that change is not caught.

## Approving held actions

Any held action returns `needs_user` with `state.reason: "approval"` without running.

- **Clients with elicitation (Claude Code, Codex):** Your client prompts you directly with the action, target, and tab. Approving runs that single call without exposing a token to the agent. Declined or cancelled calls return `state.decision` (`declined` or `cancelled`); `browser_resume` (`browser_recover` with `action: "resume"`) re-prompts. Batch and workflow steps are not elicited directly—the agent repeats the held step as a direct call.
- **Other clients (`confirm_token` fallback):** Kitsune returns a single-use `confirm_token` (valid for 120 seconds, bound to that exact call). The agent asks you in chat, then retries with the token. Because an agent could technically pass the token without asking, this guards against accidents only—enable tool-call confirmation in your client for stronger control.

Every approval is recorded in `browser_audit` as `elicitation` or `token`
([Approval prompts](api-reference.md#approval-prompts)).
