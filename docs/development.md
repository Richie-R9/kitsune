# Development

## Setup from a checkout

```bash
git clone https://github.com/junyeong-nero/kitsune ~/workspace/kitsune
cd ~/workspace/kitsune
uv sync
```

Register your working tree with an MCP client:

```bash
claude mcp add --scope user kitsune -- uv run --directory ~/workspace/kitsune kitsune
```

*(In JSON/TOML configs, set `"command": "uv"` and `"args": ["run", "--directory", "/Users/you/workspace/kitsune", "kitsune"]`.)*

Load the developer extension from `extension/manifest.json` in `about:debugging`. To test the
signed build variant locally:

```bash
uv run python scripts/build_extension.py signed   # load build/extension-signed/manifest.json
```

To test the built wheel packages end to end:

```bash
uv build --all-packages
uvx --from dist/kitsune_browser_mcp-<version>-py3-none-any.whl \
    --with dist/kitsune_browser-<version>-py3-none-any.whl kitsune
```

### Chrome build (proof of concept)

An experimental Chrome MV3 build connects to the bridge, reads tabs, and takes screenshots. Request
interception and Firefox-only APIs are not supported yet, and
[navigation domains](security.md#navigation-domains) can only refuse explicit navigations (not
cancel in-flight loads).

```bash
uv run python scripts/build_extension.py chrome   # load build/extension-chrome unpacked
```

**Connecting:**

1. Copy the unpacked extension's ID from `chrome://extensions`.
2. Add it to `KITSUNE_CHROME_EXTENSION_IDS` (comma-separated; [Configuration](configuration.md)) in your MCP client environment so the bridge accepts its origin.
3. Run `kitsune-bridge stop` so the next bridge picks up the setting.

**Known Chrome behavior differences:**

- **Single active extension:** The bridge serves one extension connection at a time—the newest connection replaces the previous one, and the displaced extension stays disconnected until reloaded or restarted (even if Chrome restarts the MV3 service worker).
- **Background screenshots:** Chrome's `tabs.captureVisibleTab` only captures the active tab in a window (unlike Firefox's `tabs.captureTab`). Capturing a hidden tab fails safely with `background_tab` (`retryable: false`, `state.windowId`) without switching your view or waking discarded tabs. For an agent tab, detach it into its own window first (`browser_detach_tab` / `tab.detach()`); for a user tab, the user must bring it into view.
- **Capture throttling & scaling:** Chrome allows at most two captures per second (spaced 600 ms apart—a 6-viewport full-page capture takes ~3 s) and captures at display pixel ratio (higher `scale` values upscale rather than re-render).

## Tests

Run the Python unit tests and Node content-script harnesses:

```bash
uv run python -m unittest discover -s tests -q
for test in tests/*.cjs; do node "$test"; done
```

For a quick manual end-to-end check, follow [Try it](try-it.md) with the extension loaded. When
filing bug reports, include your browser version, `browser_status`'s `build`, the tool calls, and
expected vs. actual behavior on a minimal page with secrets redacted.

### Tool definition budgets

Because tool schemas are sent on every turn, their byte sizes are tracked in CI:

- Run `uv run python scripts/tool_schema_size.py` to inspect compact JSON sizes for both the default code-first and legacy surfaces.
- Update snapshots intentionally with `--update` (writes `tests/tool_schema_sizes.json` and `tests/tool_schema_sizes_code_first.json`). Raise budgets only deliberately.
- Keep `browser_run_python`'s description as a terse signature sheet: put method caveats in docstrings (`help(tab.x)`) and detectable-mistake guidance in raised errors.

**Schema conventions enforced by tests:**

- `core` tools mirror Playwright MCP verbatim from `src/kitsune/playwright_tools.json` (`tests/test_playwright_tools.py`).
- Kitsune-owned schemas strip Pydantic `title`s and publish optional fields as plain types without `null`/`""` defaults (`tests/test_tool_schema_titles.py`, `tests/test_tool_schema_optionals.py`).
- Parameters are documented via `Annotated[..., Field(description=...)]`, not docstring `Args:` blocks. Each tool's first paragraph explains what it does; shared action parameters (`ref`, `element`, `wait`, `expect`, `confirm_token`, `first`) are documented once on `browser_check` (`tests/test_tool_first_paragraph.py`).

### Real-browser suites

`tests/test_real_browser*.py` run against a real Firefox, Zen, or LibreWolf binary and are skipped
unless `KITSUNE_E2E_BROWSER` is set:

```bash
KITSUNE_E2E_BROWSER=/Applications/Zen.app/Contents/MacOS/zen \
  uv run python -m unittest discover -s tests -p 'test_real_browser*.py' -v
```

Each test class launches a headless browser on a temporary profile with its own bridge and local
fixture server on spare ports—your normal profiles and bridge are untouched. See
`tests/real_browser_harness.py` when adding new suites.

Set `KITSUNE_E2E_ARTIFACTS=/some/dir` to capture failure diagnostics: each failed test writes
`timeline.jsonl` (synchronized bridge, fixture, and navigation events), redacted `browser.log` and
`bridge.log` tails, `resources.json`, and `summary.json`.

### Sign-in demo

Run `uv run python scripts/sign_in_demo.py` to start a local test shop at `http://127.0.0.1:8717`
for testing [terminal sign-in](api-reference.md#terminal-sign-in) across error-returning forms,
single-page framework forms, per-digit OTP boxes, standalone verification pages, and
trusted-input-only forms.

The script prints its test credentials to stdout (never on any page). Ask your agent to open
`/account` and report the last order, then enter the credentials through `kitsune login <code>`
(automated by `tests/test_real_browser_sign_in_demo.py`).

## Website and docs

GitHub Pages serves the landing page (`landing/`) at
[junyeong-nero.github.io/kitsune](https://junyeong-nero.github.io/kitsune/) and these docs under
`/docs/`. Pushing to `main` deploys both (`.github/workflows/docs.yml`).

```bash
uv run --group docs mkdocs serve                        # preview docs with live reload
uv run --only-group docs python scripts/build_site.py   # build landing + docs + redirects into _site/
python -m http.server -d _site                          # preview complete site
```

`build_site.py` generates redirect pages at legacy root doc paths. Keep `landing/` copy in sync
with `README.md`.

## Releasing

See [Releasing](https://github.com/junyeong-nero/kitsune/blob/main/docs/releasing.md).

## Repository layout

```text
extension/                     WebExtension (Manifest V2, Gecko)
packages/kitsune-browser-mcp/  PyPI MCP server package (pins kitsune-browser[mcp], adds CLI commands)
src/kitsune/                   Core kitsune-browser package
  server.py                    MCP server: registers tools and serves default or legacy surface
  tools.py                     Kitsune's own MCP tools (playwright_tools.py holds the core group)
  browser.py                   Python API (kitsune.connect, Browser, Tab); errors.py has exceptions
  bridge_client.py             Bridge HTTP client, connection errors, and on-demand daemon startup
  bridge.py                    Local bridge daemon (HTTP API + WebSocket)
  setup.py                     `kitsune setup`: client registration and agent skill (skill/SKILL.md)
  workflows/                   Named workflows for browser_workflow
docs/                          MkDocs Material documentation site (mkdocs.yml), served at /docs/
landing/                       Landing page at site root; scripts/build_site.py builds both
```

## Credits

Kitsune started as a fork of [ZenLink](https://github.com/JayQuan-McCleary/ZenLink) and
[ZenLink-MCP](https://github.com/JayQuan-McCleary/ZenLink-MCP) by Jay-Quan (MIT).

## License

MIT. See [LICENSE](https://github.com/junyeong-nero/kitsune/blob/main/LICENSE).
