# Contributing to Kitsune

Thanks for your interest in Kitsune! Bug reports, fixes, docs improvements, browser compatibility
reports, and new features are all welcome. This guide covers how to get set up and what a pull
request needs to be merged.

For the full developer reference (Chrome build, real-browser harness, sign-in demo, site build),
see [docs/development.md](docs/development.md).

## Ways to contribute

- **Report a bug** or a site where Kitsune misbehaves: [open an issue](https://github.com/junyeong-nero/kitsune/issues/new).
- **Pick up an issue**: look for [`good first issue`](https://github.com/junyeong-nero/kitsune/labels/good%20first%20issue)
  and [`help wanted`](https://github.com/junyeong-nero/kitsune/labels/help%20wanted).
- **Improve the docs** in `docs/` (published at [junyeong-nero.github.io/kitsune/docs](https://junyeong-nero.github.io/kitsune/docs/)).
- **Test on your browser and OS**: Firefox, Zen, LibreWolf, macOS, Linux, and Windows each behave
  a little differently. Reports from real setups are valuable.

> **Security issues:** do not open a public issue. Follow [SECURITY.md](SECURITY.md) to report
> privately.

## Before you start

Kitsune is guided by two principles ([Philosophy](docs/philosophy.md)):

1. **The user's browser belongs to the user.** Agent work stays in background tabs; user tabs,
   focus, and real input are off-limits unless the user allows them.
2. **Fewer, sharper tools.** Every tool definition costs model context on every turn.

Changes that conflict with these will likely be declined, so **open an issue first** for new
tools, new tool parameters, new permissions, or anything that changes how Kitsune interacts with
the user's tabs. Small bug fixes and docs fixes can go straight to a pull request.

## Reporting bugs

Please include:

- Kitsune version and the `build` field from `browser_status`
- Browser name and version, and your OS
- MCP client (Claude Code, Codex, Pi, ...) and the tool calls involved
- Expected vs. actual behavior, ideally on a minimal page

Redact secrets: never paste tokens, cookies, or passwords. [Troubleshooting](docs/troubleshooting.md)
covers many common errors.

## Development setup

**Prerequisites:** [uv](https://docs.astral.sh/uv/getting-started/installation/), Python 3.10+,
Node.js 22+, and a Firefox-based browser (Firefox, Zen, or LibreWolf).

```bash
git clone https://github.com/<your-username>/kitsune
cd kitsune
uv sync
```

1. **Load the developer extension:** open `about:debugging` → *This Firefox* → *Load Temporary
   Add-on…* and pick `extension/manifest.json`. After editing extension files, click **Reload**
   there and reload any open tabs you test on.
2. **Point your MCP client at your working tree**, e.g. for Claude Code:

   ```bash
   claude mcp add --scope user kitsune -- uv run --directory /path/to/kitsune kitsune
   ```

3. **After changing bridge code** (`src/kitsune/bridge.py` and friends), stop the running bridge
   so the next call starts a fresh one:

   ```bash
   uv run kitsune-bridge stop
   ```

## Running tests

Run these before opening a pull request:

```bash
# Python unit tests
uv run python -m unittest discover -s tests -q

# Node content-script and extension harnesses
for test in tests/*.cjs; do node "$test"; done
```

Run a single file with `-p`, e.g. `uv run python -m unittest discover -s tests -p test_pause.py -q`.

**Real-browser suites** (`tests/test_real_browser*.py`) are skipped unless you point them at a
browser binary. Run the relevant ones if you touch `extension/`, the bridge, or anything
user-visible in the browser:

```bash
KITSUNE_E2E_BROWSER=/Applications/Firefox.app/Contents/MacOS/firefox \
  uv run python -m unittest discover -s tests -p 'test_real_browser_pause.py' -v
```

Each suite runs on a temporary headless profile with its own bridge, so your normal profile is
untouched.

A few tests are platform-specific (CI runs on Ubuntu and Windows). If one fails locally only on
your OS and is unrelated to your change, say so in the pull request.

## Project conventions

**Tests come with changes.** Bug fixes should include a test that fails without the fix. Pick the
lightest layer that reproduces it: a Python unit test, a `tests/*.cjs` harness, or a real-browser
suite.

**Tool schemas have size budgets.** Tool definitions are sent on every turn, and CI tracks their
size. If you change a tool's description or parameters:

- check sizes with `uv run python scripts/tool_schema_size.py`;
- update snapshots with `--update` only when the growth is intentional, and explain it in the PR;
- follow the schema conventions in [docs/development.md](docs/development.md#tool-definition-budgets)
  (enforced by tests).

**The signed extension cannot run dynamic code.** Mozilla's add-on policy forbids executing code
not in the package. `scripts/build_extension.py signed` strips `// @kitsune-dev-only:start` …
`// @kitsune-dev-only:end` regions and fails on `eval`, `new Function`, `innerHTML` assignment,
string timers, and similar. Implement page operations as named handlers in
`extension/content/content.js`, and keep anything that runs agent-supplied code inside dev-only
regions. Verify with:

```bash
uv run python scripts/build_extension.py signed
```

**Docs stay in sync.**

- `docs/index.md` includes `README.md`, and `landing/` mirrors README copy. Update both together.
- `README.md` is also the PyPI description: use absolute GitHub URLs for links and images, and
  keep the `<!-- mcp-name: ... -->` comment.
- Check the site builds without warnings:

  ```bash
  uv run --only-group docs python scripts/build_site.py /tmp/kitsune-site
  ```

**Leave releases to maintainers.** Don't bump versions in `pyproject.toml`, `extension/manifest.json`,
or `server.json`; see [docs/releasing.md](docs/releasing.md).

## Commits and branches

Commits follow [Conventional Commits](https://www.conventionalcommits.org/):
`type(scope): summary (#issue)`.

- **Types:** `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `chore`, `ci`
- **Scope:** the area touched, e.g. `extension`, `bridge`, `tabs`, `script`, `login`, `downloads`
- **Summary:** describe the resulting behavior, and reference the issue when there is one

```text
fix(pause): a script does not start while paused (#762)
feat(tabs): group agent tabs into a collapsed tab group per client (#742)
docs(security): email as a second reporting channel
```

Name branches `type/short-description`, e.g. `fix/new-tab-window` or `feat/agent-tab-groups`.

## Pull requests

1. Fork the repository and create a branch from `main`.
2. Keep each pull request focused on one change; split unrelated fixes.
3. Use a Conventional Commits title and this description template:

   ```markdown
   ## Summary
   - What changed and why. For bug fixes, the root cause.

   ## Verification
   - Commands you ran and their results (e.g. `test_pause.py`: 12/12 passed).
   - Browser and version for real-browser runs (e.g. Zen 1.26b, Firefox 157.0).

   Closes #123
   ```

4. Make sure CI passes. It runs the bridge lifecycle, security, and extension harnesses on Ubuntu
   and Windows, plus trusted-input tests against a real Firefox.

The maintainer reviews pull requests as time allows and may ask for changes or tests. Thanks for
your patience!

## License

Kitsune is [MIT licensed](LICENSE). By contributing, you agree that your contributions will be
licensed under the same license.
