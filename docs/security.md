# Security

!!! tip "Recommended setup"
    - Use a **dedicated browser profile** containing only the accounts the agent needs (no banking, primary email, or work SSO).
    - Enable [tool approvals](your-tabs.md#tools-that-need-your-approval) or [ask-before-act](your-tabs.md#ask-before-act) for actions you want to review first.
    - Treat saved sessions, screenshots, and logs as sensitive—never paste real secrets into bug reports.

## What Kitsune protects against

The local bridge enforces three boundary checks:

- **Web pages calling the local API:** The HTTP API requires a bearer token and sends no CORS headers.
- **DNS rebinding:** Requests with a `Host` header other than `127.0.0.1` or `localhost` are rejected.
- **Malicious pages posing as the extension:** The WebSocket server accepts only `moz-extension://` origins (plus explicit `chrome-extension://` IDs listed in `KITSUNE_CHROME_EXTENSION_IDS`, unset by default; see [Chrome build](development.md#chrome-build-proof-of-concept)).

## What Kitsune does not protect against

Approvals, user-tab protection, and `browser_set_policy` are **guardrails, not a sandbox**.

### Prompt injection and local execution

- **Prompt injection:** Any web page can contain hidden instructions targeting your agent, and the agent acts with every account signed into that browser profile.
- **Local processes:** Any process running as your OS user can read `~/.kitsune/token` and call the bridge API directly.
- **Python scripting (`browser_run_python`):** Enabled by default, this executes local Python with full host file, network, and environment access—code can bypass the browser API entirely. Require approval for it in extension options, or set `KITSUNE_SCRIPTING=0` for clients you do not trust with local execution.
- **Site helpers (`KITSUNE_HELPERS=1`, off by default):** When enabled, scripts load Python modules from `~/.kitsune/helpers/` ([Site helpers](python-api.md#site-helpers)) with the same trust as scripts, without displaying the helper's source in the tool call. Because a page could persuade an agent to write persistent code there, each helper file (and its notes) requires your explicit approval in the toolbar popup—and re-approval after any edit. Kitsune does not audit the code: read the file before approving, or leave helpers disabled. *(Deleting a file stops it from loading; click **Decline** in the popup to dismiss its card. As with all checks, this is not a sandbox: local Python can `exec` any file directly.)*

### Sensitive data and sign-ins

- **Sensitive page fields:** Read tools heuristically redact passwords, OTPs, card numbers, secret-named, masked, and autofilled fields ([Sensitive-field redaction](api-reference.md#sensitive-field-redaction)), but detection is not exhaustive, and `browser_evaluate` (developer build) can read anything the page can.
- **Typed text & transcripts:** The [audit log](api-reference.md#audit-log) redacts typed text and stored secrets, but the web page and your MCP client's chat transcript still receive values typed by the agent.
- **Terminal sign-in (`kitsune login`):** Keeps credentials out of tool results, chat transcripts, audit logs, and bridge logs by filling them directly on the origin you confirm ([Terminal sign-in](api-reference.md#terminal-sign-in)). It does **not** protect against:
    - a phishing or lookalike site (always verify the site name shown in your terminal before confirming);
    - an agent running `browser_evaluate` on the developer build;
    - your username/ID appearing in screenshots or echoed back by the site after a failed login (only the password is masked);
    - another local process with the bridge token sending a fill command.

### Browser state and actions

- **Cookies, storage, sessions, and clipboard:** Require your approval by default—only waive approval for agents you trust with your accounts.
- **Action-triggered downloads:** Action results report newly started downloads (`id`, filename, and state; never directory or URL, and filename is omitted in ask mode). Because browser download IDs increment monotonically, a gap between IDs can indicate other downloads occurred ([Downloads an action starts](api-reference.md#downloads-an-action-starts)).
- **History and bookmarks:** Disabled until opted in via Kitsune's options. Lookups default to 30 days, redact token-like URL parameters, and are logged ([History and bookmarks](api-reference.md#history-and-bookmarks)).
- **Authenticated actions:** MCP tool annotations are advisory hints only. Use [tool approvals](your-tabs.md#tools-that-need-your-approval) and [ask-before-act](your-tabs.md#ask-before-act) to hold sensitive actions. Elicitation prompts bypass the agent; the `confirm_token` fallback is a second step, not cryptographic proof of human approval.

### Extension settings isolation

Settings stored inside the extension—required tool approvals, **Sites agents may not open**, Pause,
and site helper decisions—live in extension storage. On the developer build, Kitsune removes the
storage API from the content-script context before executing agent JavaScript, and blocks extension
pages from loading in frames so agent JS cannot tamper with settings (if a browser prevents removing
the API, agent JS returns `not_supported`). Local Python (`browser_run_python`) is outside this
boundary and can read or modify browser profile files like any local process.

!!! info "Reporting security issues"
    If you find a way to bypass one of Kitsune's protections, report it privately following the
    [security policy](https://github.com/junyeong-nero/kitsune/security/policy)—do not open a public issue.

## Navigation domains

Restrict which websites agent tabs are allowed to load using environment variables, extension
options, or both.

### Configuring lists

**Via environment variables (bridge-wide):** Set comma-separated domains in your MCP client
environment, then run `kitsune-bridge stop` so the bridge restarts with them:

```bash
KITSUNE_ALLOWED_DOMAINS=shop-a.example,shop-b.example
KITSUNE_DENIED_DOMAINS=bank.example
```

**Via extension options (denied list, instant):** Open `about:addons` → Kitsune → **Options** →
**Sites agents may not open** (one domain per line). Changes take effect immediately without a
restart, persist in the browser profile even while disconnected, and combine with the bridge's
environment lists. *(The options page shows the bridge's lists as read-only and cannot widen them;
the allowed list is environment-only.)*

**Matching rules:**

- Each entry matches an exact host or any subdomain (`.` + entry): `example.com` covers `docs.example.com`.
- IP addresses follow the same suffix rule (`0.1` would match `127.0.0.1`), so always write full IP addresses.
- **Deny wins** over allow. An empty allowed list permits everything except denied domains.
- Invalid entries fail startup (environment) or reject saving (extension options) and name the bad entry.

### How enforcement works

Domain limits apply to top-level `http(s)` loads in agent tabs and handed-over user tabs:

- **Blocked before sending:** `browser_tabs` `new`, `browser_navigate`, and tab duplication to/from a disallowed domain are refused upfront.
- **Cancelled in-flight:** Link clicks, form posts, server redirects, JS `location` changes, and popups opened by agent tabs are cancelled by the extension before any request leaves the browser.
- **Back/forward cache:** If `browser_navigate_back` lands on a disallowed page from cache, Kitsune immediately steps back and fails the call.

When blocked, the agent receives `domain_not_allowed` (`retryable: false`) along with `state.url`,
`state.allowedDomains`, and `state.deniedDomains`:

- If a navigation-capable action triggered the block, that call fails directly.
- Asynchronous blocks (e.g. a timed redirect, or a redirect after [terminal sign-in](api-reference.md#terminal-sign-in)) attach a `warning` to the active or next call on that tab—or appear in `navigation_warnings` (with `operation` index) in `browser_run_python`.
- A blocked popup remains open as an empty agent tab (close it with `state.tabId`).
- `browser_status` and `browser_get_policy` display the active lists. `browser_set_policy(allowed_domains=..., denied_domains=...)` can only **tighten** them (adding denied domains or narrowing allowed ones); widening fails with `policy_locked`. Agent-added restrictions last until the bridge restarts.

### Scope limits

Navigation domains govern where agent tabs navigate—not every network request a page can make:

- Your own tabs are unrestricted.
- Subresources on an allowed page (images, scripts, frames, `fetch`, WebSockets, beacons) can still contact any domain.
- `about:`, `data:`, `file:`, and extension URLs are not filtered.
- Tools that accept a URL without loading a tab (downloads, cookies, etc.) are not filtered.
- With `KITSUNE_USER_TABS=writable`, explicit navigations/duplicates on your tabs are checked, but back/forward/reload and subsequent page-initiated loads on your tabs are not.
- Already-open pages are not unloaded when lists tighten, and page-initiated `history.back()` served from bfcache is not checked.
- Tabs opened before the bridge starts with domain lists become restricted as soon as the extension connects; the lists remain cached in the extension until the next bridge connects.
- The [Chrome build](development.md#chrome-build-proof-of-concept) cannot cancel in-flight loads—only explicit navigations are refused.
