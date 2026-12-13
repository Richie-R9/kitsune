# Checkpoint and resume

When a `browser_batch`, `browser_parallel`, or `browser_workflow` call does not finish `ok`—or when
a direct tool call stops on `needs_user`—you can pick up where it left off with `browser_resume`
(or `browser_recover(action="resume", ...)` on the default tool surface).

!!! important "Core safety guarantee"
    A resume **never resends a write that already succeeded (`ok`)**, and only resends an `unknown`
    write after the caller explicitly observes and reports that it did not take effect.

## How checkpoints work

Any container call whose `status` is not `ok` saves a checkpoint and adds `call` and `resume_token`
to its response ([Container progress](api-reference.md#container-progress)):

```json
{
  "results": [
    { "ok": true },
    { "error": "Command timed out after 30s", "code": "timeout", "retryable": false }
  ],
  "progress": [
    { "index": 0, "action": "click", "tabId": 3, "status": "ok" },
    { "index": 1, "action": "submitForm", "tabId": 3, "status": "unknown" },
    { "index": 2, "action": "pageText", "tabId": 3, "status": "skipped" }
  ],
  "status": "unknown",
  "call": 42,
  "resume_token": "x3J..."
}
```

- **Credentials:** Resuming requires both `call` (the audit call ID) and the random `resume_token`.
- **Storage & TTL:** Checkpoints live in bridge memory only (never written to disk or audit logs, and only a hash of the token is stored). The bridge keeps up to **20** checkpoints, each expiring after **30 minutes** or on bridge restart.

## Using `browser_resume`

```python
browser_resume(call, resume_token, observed=None, wait=120)
```

*(On the default tool list: `browser_recover(action="resume", call=..., resume_token=..., observed=..., wait=120)`.)*

The response matches the shape of the original call. If it still does not finish `ok`, it keeps the
same `call` and rotates to a new `resume_token` (invalidating the previous token). Container resumes
have a fixed 300-second deadline.

### Step paths

Identify nested steps in `observed` using dot-separated indices:

| Path | Refers to |
| --- | --- |
| `"2"` | Top-level command `2` |
| `"0.1.3"` | Step `3` of sequence `1` inside the `parallel` at command `0` |
| `"1.2"` | Step `2` inside the `sequence` at command `1` |

### Resume behavior by step status

| Previous status | What resume does |
| --- | --- |
| `ok` | Skipped; reuses cached result (`resumed: "kept"`). *(An `ok` read inside a `sequence` reruns if a later step interpolates `${$N...}` from it.)* |
| `skipped` | Runs normally |
| `failed` | Runs again |
| `held` | Re-evaluated by ask-before-act (stays held while ask mode is on). Mark it `"applied"` in `observed` after confirming it via a direct call. |
| `unknown` read | Runs again |
| `unknown` write | Refused until `observed` specifies `"not_applied"` (resend) or `"applied"` (mark `ok`) |

- **What counts as a write:** All bridge [write actions](api-reference.md#action-errors), agent JavaScript, cookies, storage, clipboard, downloads, `broadcast`, `navigate`, `newTab`, `closeTab`, and `switchTab`.
- **Control-flow blocks:** `sequence` and `parallel` resume step by step; `if`, `while`, `try`, `retry`, and `broadcast` resume as a single unit (if one already executed an `ok` write, it only accepts `"applied"`).
- **Policy re-check:** `observed` maps paths of `unknown`, `held`, or `failed` steps to `"applied"` or `"not_applied"`. Every resumed step is checked against current policies again; confirmation tokens are never accepted inside a resume.

### Workflows

Workflow checkpoints record the file's SHA-256 hash—if the workflow file was modified in the
meantime, resuming fails with `workflow_changed`. Batch and workflow checkpoints preserve the
original default tab.

### Parallel

Each sequence resumes independently from its own progress record. A sequence refuses to run (sending
nothing) if a needed tab was closed (`tab_closed`), another sequence claimed a tab it writes
(`tab_owned`), or another active `parallel` call writes it (`tab_claimed`).

### Errors

Every error below except `resume_failed` sends nothing and preserves the checkpoint:

| `code` | HTTP | Cause |
| --- | --- | --- |
| `checkpoint_not_found` | 404 | Already finished `ok`, expired, evicted, currently resuming, or bridge restarted |
| `resume_token_invalid` | 403 | Token does not match the latest issued token |
| `workflow_changed` | 409 | Underlying workflow file changed since checkpoint creation |
| `observed_invalid` | 400 | `observed` references a non-observable step or uses an invalid value (`state.steps`) |
| `observed_required` | 400 | One or more `unknown` write steps require an observation (`state.steps`) |
| `resume_failed` | 200 | Internal error; `progress` shows what ran and the checkpoint is discarded |

### Audit log

Resumed steps appear in the [audit log](api-reference.md#audit-log) with
`parent: {call, path, resumed: true}`. Resume tokens are never logged.

## Direct calls

A direct tool call that stops unresolved on `needs_user`—an approval hold without elicitation, a
declined/unanswered [approval prompt](api-reference.md#approval-prompts), or a
[`browser_ask_user`](api-reference.md#browser_ask_userreason-message-tab_idnone) call—also attaches
`call` and `resume_token`. *(Tab handoff requests and tools without `confirm_token` are not
checkpointed.)*

Direct-call checkpoints live in the calling MCP server's memory under the same limits (20 entries,
30 minutes) and cannot be resumed by another client or after a server restart.

Calling `browser_resume(call, resume_token, wait=120)` restarts from the held step:

- **No duplicate writes:** Already-completed sub-steps are skipped (e.g., `browser_fill_form` skips filled fields; `browser_type(submit=true)` held at Enter only presses Enter).
- **Same policy rules:** Re-checks current policy and tab permissions—if the hold no longer applies, it runs immediately.
- **Waiting (`wait` = 0–300 s):** With elicitation, re-prompts for up to `wait` seconds (`wait=0` does not prompt). Without elicitation, returns `needs_user` immediately with a fresh token. For `sign_in` and `human_check` stops, polls the tab every second until the [`needs_user` hint](api-reference.md#needs_user-hints) clears.
- **`browser_ask_user`:** Checkpointed when dismissed/unanswered, or (without elicitation) while a `sign_in`/`human_check` hint is present; resuming re-asks or waits for the hint to clear.

| `code` | Cause |
| --- | --- |
| `current_tab_changed` | Agent switched current tab; re-select it or invoke the tool directly |
| `observed_invalid` | `observed` was passed (direct calls have no step list) |
| `resume_token_invalid` | Token is not the latest one |

## Without `browser_resume`

If a checkpoint has expired or been lost, inspect the page for any `unknown` steps and send a fresh
batch starting from the first non-`ok` step—or re-invoke the direct tool.
