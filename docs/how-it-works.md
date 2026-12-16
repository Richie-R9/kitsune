# How it works

## Architecture

```text
agent ──stdio──▶ kitsune (MCP server, one per agent)
                    │ HTTP 127.0.0.1:47651 + bearer token
                    ▼
                 bridge daemon (one per user, started on demand)
                    │ WebSocket 127.0.0.1:47652 (moz-extension:// only, + opted-in Chrome IDs)
                    ▼
                 Kitsune extension ──▶ tabs (content scripts)
```

1. Your MCP client launches `kitsune` over stdio.
2. If no bridge daemon is running, `kitsune` spawns one in the background (or replaces an older build). A file lock prevents concurrent agents from racing at startup.
3. The browser extension automatically reconnects to the bridge. The first tool call after a fresh start waits up to 16 seconds for it.
4. The bridge outlives individual agents, so subsequent clients reuse the same connection.

## Snapshots and refs

Instead of dumping raw HTML, Kitsune builds a compact, accessibility-style DOM tree of the page:

```text
- main ""
  - heading "Welcome" [ref=e0] [level=1]
  - button "Log in" [ref=e1]
```

- **Targeting:** Actions accept a ref (`e1`) or a selector. Write actions require a selector to match exactly one element (otherwise `ambiguous_target`), unless `first=True` is passed ([Strict selectors](api-reference.md#strict-selectors)).
- **Ref lifetime:** Refs stay valid across later snapshots as long as their DOM node remains attached in the same document. Navigation, node replacement, or an extension reload invalidates them (`element_removed`, `not_in_snapshot`, or `other_document`). Take a fresh snapshot to get new refs—never repeat a write just to refresh them ([Ref lifetime](api-reference.md#ref-lifetime)).
- **Rich reading:** `browser_snapshot(text=True)` returns visible text, URL, and title in a single bounded call. Because the tree is built from the DOM rather than Firefox's native accessibility tree, Kitsune can read and act inside shadow roots and iframes—including cross-origin frames ([Frames](api-reference.md#frames)).

## Post-action snapshots

Most actions return a bounded snapshot (up to 4,000 characters) showing what happened:

- **Clicks, double-clicks, drags, typing, and edits** return a compact delta showing the target and what changed, including `- removed: …` lines for elements that disappeared.
- **Opened menus or dialogs** are also returned under `opened_popup` with their items' refs ([Opened popups](api-reference.md#opened-popups)).
- **Form submits and navigations** return a full snapshot.
- **Scrolls** return no snapshot and wait for nothing, so repeated scrolling stays quick.

You can customize this behavior with `KITSUNE_POST_ACTION_SNAPSHOT` in the bridge environment
([Post-action snapshots](api-reference.md#post-action-snapshots)).
