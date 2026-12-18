# Background tabs in Zen

This fork adds a restricted local MCP server to Kitsune 0.9.2. The regular Kitsune commands and the original README describe the full project. Use the entry point below for background-only operation.

## Using the server

Ask your MCP client to use Zen for a task. For example, “Use Zen to open the project repository in the background, summarize the latest release, and close your tab.”

- Start with `zen_open` and a complete HTTP or HTTPS URL. New tabs use the browser's normal session. A private window, another profile or a container may have different logins.
- Use `zen_tabs` to list this server process's inactive web tabs. Use the returned tab ID with `zen_read`, `zen_navigate`, `zen_click`, `zen_fill`, `zen_scroll` and `zen_close`. There is no default to the currently selected tab.
- Selecting an agent tab hides it from subsequent commands while it is active. An action already in progress may still finish. Moving back to another tab makes it available again. Use **Pause agents** in the Kitsune popup to stop new requests.
- If an action needs review, finish it yourself in Zen. Pin drafts you want to keep. The standard extension can close idle, unpinned agent tabs after five minutes. Its popup controls cleanup.
- A new MCP server process gets a fresh owner ID. Use the extension popup to clean up any leftover agent tabs from a previous process.

## What the restrictions cover

The bridge exposes a narrow HTTP endpoint plus status and shutdown. It checks browser-reported ownership and activity before targeted requests, keeps ask-before-act on and withholds confirmation tokens. The tool list omits native input, window manipulation, tab handoffs, arbitrary Python or JavaScript, direct cookie and clipboard access, uploads, downloads and history. The server waits up to 35 seconds for the extension on a cold start. It never retries a submitted action.

The shared browser profile is a trust boundary. Accessible sites can still carry out signed-in actions, autosave, start downloads or show pop-ups. Prompts on web pages may be malicious. Heuristic detection of sensitive actions is incomplete. Content returned to the agent enters its model context. These restrictions apply to this server, and do not sandbox local programs, shell tools or the extension itself. Use a separate profile when account isolation matters.

The standard signed add-on retains its broad permissions and sends the local bridge a tab inventory for filtering. Only matching inactive tabs are returned to the MCP client. For additional limits, set **Sites agents may not open** under Kitsune's options, or configure `KITSUNE_ALLOWED_DOMAINS` or `KITSUNE_DENIED_DOMAINS` in the server environment and restart the bridge. These lists govern top-level navigation. A page's subrequests can still reach other sites.

## Install and update

Use the [signed 0.9.2 add-on](https://github.com/junyeong-nero/kitsune/releases/tag/v0.9.2) in one browser profile. The release XPI SHA-256 is `9705bb9f7744f1331e3b19771908eb43abd9d20f8be73f74f1f4d2608fddc449`. For controlled updates, turn off automatic updates for this extension only and review new releases regularly. Update the server and add-on together.

From a checkout with Python 3.12 and uv, build an isolated runtime. Choose a new runtime path for each reviewed update so you can roll back.

```sh
base="$HOME/Library/Application Support/Kitsune Background"
mkdir -p "$base" build
uv venv --python 3.12 "$base/runtime"
uv export --locked --no-dev --extra mcp --no-emit-project --no-emit-workspace --output-file build/background-requirements.txt
uv pip install --python "$base/runtime/bin/python" --require-hashes -r build/background-requirements.txt
uv build --wheel --out-dir build/release
uv pip install --python "$base/runtime/bin/python" --no-deps build/release/kitsune_browser-0.9.2-py3-none-any.whl
uv pip check --python "$base/runtime/bin/python"
```

Register the absolute path of that Python executable with arguments `-I -m kitsune.background_server` as a local stdio server. Set `KITSUNE_HOME` to a private data directory, such as `$base/data` expanded to an absolute path. Use `NO_PROXY=localhost,127.0.0.1`. The server launches its own restricted bridge on demand and the bridge exits after five idle minutes. Avoid running the full Kitsune server alongside it. The extension connects to only one bridge.

To stop the bridge, run the following with the same data directory as the registered server. Disable the MCP entry first if you want to keep it stopped. To remove browser access, disable or remove Kitsune in Zen's add-ons manager.

```sh
KITSUNE_HOME="$base/data" "$base/runtime/bin/python" -I -m kitsune.bridge stop
```

## Development

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests -p test_background.py
KITSUNE_E2E_BROWSER=/Applications/Zen.app/Contents/MacOS/zen uv run --locked python -m unittest discover -s tests -p test_real_browser_background.py -v
uv run --locked python scripts/build_extension.py background --zip dist/kitsune-background-0.9.2-unsigned.zip
```

The browser tests use temporary profiles, a local fixture with a synthetic HttpOnly cookie, and two actual MCP clients. They test both extension variants, including zero tab selections during ordinary operations, a blocked submit and refusing to close the tab the user selected.

The experimental **Kitsune Background** extension has its own ID, no upstream update URL and no cookie, clipboard, browsing-data, history, bookmark, session or downloads permission. It only injects the page helper on demand. It still needs site access and web-request permissions. Test the unpacked manifest in a temporary profile via `about:debugging`. This build is unsigned and has not been submitted to Mozilla. Use only one extension at a time.
