# Kitsune

> **Zen fork** — See [Background tabs in Zen](BACKGROUND.md) for the restricted server, testing and updates. The instructions below install the full upstream toolset.

<!-- mcp-name: io.github.junyeong-nero/kitsune -->

![Kitsune: an orange fox in a browser window, connecting your browser and your AI agent](https://raw.githubusercontent.com/junyeong-nero/kitsune/main/assets/kitsune-hero.png)

[![kitsune-browser-mcp on PyPI](https://img.shields.io/pypi/v/kitsune-browser-mcp?label=kitsune-browser-mcp)](https://pypi.org/project/kitsune-browser-mcp/)
[![kitsune-browser on PyPI](https://img.shields.io/pypi/v/kitsune-browser?label=kitsune-browser)](https://pypi.org/project/kitsune-browser/)
[![Python](https://img.shields.io/pypi/pyversions/kitsune-browser-mcp)](https://pypi.org/project/kitsune-browser-mcp/)
[![Release](https://img.shields.io/github/v/release/junyeong-nero/kitsune)](https://github.com/junyeong-nero/kitsune/releases/latest)
[![License: MIT](https://img.shields.io/github/license/junyeong-nero/kitsune)](https://github.com/junyeong-nero/kitsune/blob/main/LICENSE)
[![Website](https://img.shields.io/badge/website-junyeong--nero.github.io%2Fkitsune-0c282a)](https://junyeong-nero.github.io/kitsune/)
[![Docs](https://img.shields.io/badge/docs-junyeong--nero.github.io%2Fkitsune%2Fdocs-orange)](https://junyeong-nero.github.io/kitsune/docs/)

**Delegate browser tasks. Keep your browser yours.**

Kitsune is an MCP server and browser extension that connects Claude Code, Codex, Pi, and other
MCP clients to the Firefox-based browser you already use. Built for everyday personal tasks—researching
products, comparing pages, and drafting forms—your agent works in its own background tabs while you
keep working in yours.

![An animated illustration in three scenes. The agent opens a shop in a background tab while your notes tab stays in front. The shop asks for a sign-in: you type your ID and password into your own terminal with kitsune login, and the agent never sees them. Then the agent asks for your notes tab, and you approve the handoff in Kitsune's toolbar popup](https://raw.githubusercontent.com/junyeong-nero/kitsune/main/assets/demo-overview.svg)

<sub>Background tabs, a password the agent never sees, and an explicit tab handoff. <a href="https://github.com/user-attachments/assets/532e8a65-2801-4a4c-89b4-2ec8cec7322b">Watch the 45-second screen recording →</a></sub>

## Why Kitsune?

I built Kitsune after getting tired of Playwright stealing focus from my active tab—and of keeping a
separate Chrome window open for my agent when I already use a Firefox-based browser.

- **Stay in your flow.** Agent tabs open in the background, collapsed into their own Firefox tab group. Selecting a tab for the agent never switches the tab you are viewing.
- **Your tabs stay read-only.** By default, agents can read your tabs but cannot type, navigate, scroll, or close them. To modify one of your tabs, the agent must request a handoff—and you can take it back anytime.
- **Keep your Firefox-based browser.** Reuse your existing sessions in Firefox, Zen, or LibreWolf without launching Chrome or installing WebDriver.
- **A small tool surface.** Three tools: local Python scripting for browser actions, tabs, and screenshots, plus dedicated controls for handoff, user help, and recovery.

> Kitsune reduces interruptions rather than eliminating them completely: site-opened popups and
> OS-level trusted input can still move focus. See
> [shared-browser limits](https://junyeong-nero.github.io/kitsune/docs/api-reference/#shared-browser).

## Get started

**1. Install the browser extension**

[Install the signed `.xpi`](https://junyeong-nero.github.io/kitsune/docs/installation/#1-install-the-browser-extension)
in Firefox or another [supported Firefox-based browser](https://junyeong-nero.github.io/kitsune/docs/browsers/).

**2. Register the MCP server**

<pre><code><a href="https://docs.astral.sh/uv/getting-started/installation/" title="Install uv (includes uvx)">uvx</a> kitsune-browser-mcp@latest setup</code></pre>

Setup auto-detects installed clients and installs the `kitsune-browser` agent skill where supported.
Use **Space** to toggle clients, **Enter** to save, then restart those clients (or run `/reload` in Pi).

**3. Try a prompt**

With your browser open, ask your agent:

> Research these three products in background tabs and compare them with links. Leave my current tab alone.

> Fill in a draft of this form. Don't submit it.

### Trust and safety

- **Local Python is not a sandbox.** `browser_run_python` runs locally with your user permissions. Set `KITSUNE_SCRIPTING=0` to disable it.
- **Approvals do not stop prompt injection.** Use a dedicated browser profile for sensitive accounts, restrict agent navigation with `KITSUNE_ALLOWED_DOMAINS`, and read the [security guide](https://junyeong-nero.github.io/kitsune/docs/security/).

## Benchmark

Across 20 [WebArena-Pro](https://arxiv.org/abs/2611.17955) tasks on 18 sites (Claude Code, 2026-12-04),
**pass rates were close across tools—the main separator was token cost.** Kitsune used **32%** of
Playwright MCP's input tokens per attempt and **15%** of `mozilla/firefox-mcp`'s.

[![WebArena-Pro, 20 tasks on 18 sites, Claude Code, 2026-12-04. MCP servers: Kitsune 11/20, 209k input tokens and 13.4 tool calls per attempt; Playwright MCP 10/20, 649k, 37.3; mozilla/firefox-mcp 11/20, 1,421k, 76.4. Agentic browsers, the same run: Aside 9/19, 319k, 14.9; EgoLite 12/20, 532k, 17.8.](https://raw.githubusercontent.com/junyeong-nero/kitsune/main/assets/benchmark-webarena-pro-20.svg)](https://junyeong-nero.github.io/kitsune/docs/benchmark/)

| Tool | Passed | Input / attempt | Calls / attempt |
| --- | ---: | ---: | ---: |
| **Kitsune** (`0.9.0`) | 11/20 | **209k** | **13.4** |
| Aside | 9/19 | 319k | 14.9 |
| EgoLite | **12/20** | 532k | 17.8 |
| Playwright MCP | 10/20 | 649k | 37.3 |
| `mozilla/firefox-mcp` | 11/20 | 1,421k | 76.4 |

- **Similar pass rates:** 16 of the 20 tasks produced the exact same pass/fail result across all five tools.
- **Where Kitsune lost:** Drawing on Penpot's canvas. `mozilla/firefox-mcp` and EgoLite passed; Kitsune scored 0 because Penpot's canvas rejects synthetic pointer events from a browser extension.

<details>
<summary>Methodology and limitations</summary>

- **Setup:** `claude-opus-5-5` on a Claude subscription, one attempt per task (2026-12-04). Kitsune `1104bad` (`0.9.0`).
- **Environments:** MCP servers ran headless Firefox on a fresh profile per attempt. Aside and EgoLite ran in their own apps on an existing profile (with a Korean UI on two sites); each call is a CLI command running a JS snippet.
- **Accounting:** Input and call averages exclude one task that timed out on four tools (timeouts produce no usage record). Aside ran 19 tasks because the harness could not sign it in for one task. Input tokens include cache reads and are not billed cost.
- **Grading:** The 20 tasks were sampled across 18 sites without looking at tool results. Grading uses backend state and answer checks without an LLM judge, so scores are not directly comparable to the WebArena-Pro paper.
- **More data:** See the <a href="https://github.com/junyeong-nero/kitsune-benchmark/blob/main/docs/results/2026-12-04-webarena-pro-six-arm-claude.md">full per-task report</a> (including a sixth tool, <code>dh1011/firefox-mcp</code>) and the <a href="https://junyeong-nero.github.io/kitsune/docs/benchmark/">benchmark page</a> for earlier runs.

</details>

[Read full results, methodology, and limitations →](https://junyeong-nero.github.io/kitsune/docs/benchmark/)

## Documentation

Explore the interactive demo at **[junyeong-nero.github.io/kitsune](https://junyeong-nero.github.io/kitsune/)**
or browse the full docs at **[junyeong-nero.github.io/kitsune/docs](https://junyeong-nero.github.io/kitsune/docs/)**:

| Guide | What it covers |
| --- | --- |
| [Installation](https://junyeong-nero.github.io/kitsune/docs/installation/) | Setup for every MCP client, version pinning, and upgrades |
| [Your tabs and approvals](https://junyeong-nero.github.io/kitsune/docs/your-tabs/) | Protected tabs, handoffs, Pause, per-tool approvals, and ask-before-act |
| [Tools](https://junyeong-nero.github.io/kitsune/docs/tools/) | Default code-first tools vs. the legacy Playwright-compatible surface |
| [Python API](https://junyeong-nero.github.io/kitsune/docs/python-api/) | Automate your browser from Python scripts (`pip install kitsune-browser`) |
| [Security](https://junyeong-nero.github.io/kitsune/docs/security/) | Threat model, navigation domain restrictions, and best practices |

More:
[Troubleshooting](https://junyeong-nero.github.io/kitsune/docs/troubleshooting/) ·
[FAQ](https://junyeong-nero.github.io/kitsune/docs/faq/) ·
[Benchmarks](https://github.com/junyeong-nero/kitsune-benchmark) ·
[API reference](https://junyeong-nero.github.io/kitsune/docs/api-reference/)
