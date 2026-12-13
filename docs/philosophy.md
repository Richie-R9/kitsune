# Philosophy

Two principles guide every trade-off in Kitsune. When a feature conflicts with them, the principles win.

## 1. The user's browser belongs to the user

The agent is a guest in a browser someone is actively using.

- Agent work opens in background tabs; your active view stays put.
- User tabs, window focus, and real input are off-limits unless you explicitly allow them.
- Refuse unsafe actions with clear guidance rather than silently acting somewhere else.
- Never trade away non-interference for speed—and document honestly where protections have limits.

## 2. Fewer, sharper tools

Every tool definition and description line consumes model context on every turn.

- Keep the default tool surface small and each contract crisp.
- Enforce safety limits (approvals, protected tabs, domain filters) in code, not in prompts.
- Report accurately what happened (`dispatched`, `observed`, or `unknown`) and let the agent decide what to do next.
- Add a tool or parameter only when it removes more agent work than it adds.
