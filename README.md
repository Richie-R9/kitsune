# Kitsune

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

Across 18 [WebArena-Pro](https://arxiv.org/abs/2611.17955) tasks on 16 sites (Pi + `google/antigravity-gemini-4-neon`, 2026-12-14–15),
**Kitsune tied for first on pass rate (10/18, 0 timeouts) while using 6.6×–7.0× fewer input tokens than single-action MCP servers**
(15% of Chrome DevTools MCP and Playwright MCP, 14% of `mozilla/firefox-mcp`, 73% of Aside, and 39% of EgoLite per attempt).

[![WebArena-Pro, 18 tasks on 16 sites, Pi + antigravity-gemini-4-neon, 2026-12-14–15. MCP servers: Kitsune 10/18, 215k input tokens and 17.0 tool calls per attempt; Chrome DevTools MCP 9/18, 1,428k, 33.6; Playwright MCP 9/18, 1,460k, 44.1; mozilla/firefox-mcp 7/18, 1,501k, 62.1. Agentic browsers: Aside 8/17, 294k, 13.9; EgoLite 10/18, 547k, 17.4.](https://raw.githubusercontent.com/junyeong-nero/kitsune/main/assets/benchmark-webarena-pro-pi-neon.svg)](https://junyeong-nero.github.io/kitsune/docs/benchmark/)

| Tool | Passed | Timeouts | Input / attempt | Calls / attempt |
| --- | ---: | ---: | ---: | ---: |
| **Kitsune** (`0.9.1`) | **10/18** | **0** | **215k** | 17.0 |
| EgoLite (`0.6.4.33`) | **10/18** | **0** | 547k | 17.4 |
| Aside (`2.26.1213`) | 8/17 | **0** | 294k | **13.9** |
| Chrome DevTools MCP (`1.16.0`) | 9/18 | **0** | 1,428k | 33.6 |
| Playwright MCP (`0.0.87`) | 9/18 | 1 | 1,460k | 44.1 |
| `mozilla/firefox-mcp` (`0.11.2`) | 7/18 | 4 | 1,501k | 62.1 |

- **Code execution vs. single-action MCP:** Code-first tools averaged 13.9–17.4 calls and 215k–547k input per attempt; single-action MCP servers averaged 33.6–62.1 calls and 1,428k–1,501k input.
- **Penpot canvas fixed in `0.9.1`:** Only Kitsune (26 calls, 465k) and Playwright MCP (79 calls, 3,434k) passed `wap-204`—7.4× fewer tokens for Kitsune. Only EgoLite passed `wap-193` (Notion).

<details>
<summary>Methodology and limitations</summary>

- **Setup:** `pi 1.10.0` with `google/antigravity-gemini-4-neon`, MCP `exposure: "direct"`, one attempt per task, 600 s timeout. Kitsune `0.9.1` (`851b0d4`) ran on 2026-12-14; the other five arms ran on 2026-12-15 against the same 18 tasks on a local Apple Silicon Colima site host (`wap-057` firefly and `wap-171` nextcloud excluded due to arm64 Rosetta PHP segfaults).
- **Environments:** MCP servers ran isolated headless browsers (fresh profile per attempt); Aside and EgoLite ran in their own Chromium apps on an existing profile (each call is a CLI command running a JS snippet). Aside ran 17 tasks because a shared `localhost` cookie blocked sign-in on `wap-227`.
- **Accounting:** Input tokens include cache reads and are provider usage counters, not billed cost. Timed-out cells (Playwright 1, mozilla 4) include Pi `partial_stream` tokens up to the 600 s cutoff as a lower bound (excluding them: Playwright 1,220k across 17 cells, mozilla 1,168k across 14).
- **Grading:** Backend state and exact-answer checks without an LLM judge, so scores are not directly comparable to the WebArena-Pro paper.
- **More data:** See the <a href="https://github.com/junyeong-nero/kitsune-benchmark/blob/main/docs/results/2026-12-15-webarena-pro-six-arm-pi-neon.md">full per-task report</a> and the <a href="https://junyeong-nero.github.io/kitsune/docs/benchmark/">benchmark page</a> for the earlier Claude Code 20-task run (2026-12-04) and history.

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
