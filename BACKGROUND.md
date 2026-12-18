# Background tabs in Zen

This fork adds a restricted local MCP server to Kitsune 0.9.2. The regular Kitsune commands and the original README describe the full project. Use the entry point below for background-only operation.

## Using the server

Ask your MCP client to use Zen for a task. For example, “Use Zen to open the project repository in the background, summarize the latest release, and close your tab.”

- Start with `zen_open` and a complete HTTP or HTTPS URL. New tabs use the browser's normal session. A private window, another profile or a container may have different logins.
- Use `zen_tabs` to list this server process's inactive web tabs. Use the returned tab ID with `zen_read`, `zen_navigate`, `zen_click`, `zen_fill`, `zen_scroll` and `zen_close`. There is no default to the currently selected tab.
- Check the connection with `zen_status`. It reports the add-on version, pause state and whether a local access file and workspace launcher are enabled.
- For dynamic sites, use `zen_wait` with a selector, visible text or text that should disappear. It checks for page content when given no condition. Use `zen_read` with a selector to focus on part of a page. `zen_select` handles native dropdowns. `zen_key` sends ArrowUp, ArrowDown, Escape or Enter to a particular page element. Some sites require real user input. Stop for those.
- `zen_screenshot` returns the inactive web tab's viewport as an image. The server keeps it in memory and sends it to the model. It can contain sensitive pixels. The chat client can retain that image. Avoid sensitive pages.
- Selecting an agent tab hides it from subsequent commands while it is active. An action already in progress may still finish. Moving back to another tab makes it available again. Use **Pause agents** in the Kitsune popup to stop new requests.
- If an action needs review, finish it yourself in Zen. Pin drafts you want to keep. The standard extension can close idle, unpinned agent tabs after five minutes. Its popup controls cleanup.
- A new MCP server process gets a fresh owner ID. Use the extension popup to clean up any leftover agent tabs from a previous process.

## What the restrictions cover

The bridge exposes a narrow HTTP endpoint plus status and shutdown. It checks browser-reported ownership and activity before targeted requests, keeps ask-before-act on and withholds confirmation tokens. The tool list omits native input, window manipulation, tab handoffs, arbitrary Python or JavaScript, direct cookie and clipboard access, uploads, downloads and history. The server waits up to 55 seconds for the extension on a cold start. It never retries a submitted action.

The shared browser profile is a trust boundary. Accessible sites can still carry out signed-in actions, autosave, start downloads or show pop-ups. Prompts on web pages may be malicious. Heuristic detection of sensitive actions is incomplete. Content returned to the agent enters its model context. These restrictions apply to this server, and do not sandbox local programs, shell tools or the extension itself. Use a separate profile when account isolation matters.

The standard signed add-on retains its broad permissions and sends the local bridge a tab inventory for filtering. Only matching inactive tabs are returned to the MCP client. For additional limits, set **Sites agents may not open** under Kitsune's options, or configure `KITSUNE_ALLOWED_DOMAINS` or `KITSUNE_DENIED_DOMAINS` in the server environment and restart the bridge. These lists govern top-level navigation. A page's subrequests can still reach other sites.

## Local site and account checks

Set `KITSUNE_BACKGROUND_POLICY` to the absolute path of a private JSON file outside the checkout. The following example is illustrative. Replace the example hosts and account before using it.

```json
{
  "allowOnly": [],
  "block": ["bank.example"],
  "readOnly": ["portal.example"],
  "noScreenshots": ["accounts.google.com", "portal.example"],
  "requireAccount": {
    "mail.google.com": {"google": "club@example.org"},
    "portal.example": {"selector": "[data-current-account='club']"}
  }
}
```

- A domain covers its subdomains. A blank allow list permits all sites subject to existing restrictions. A block wins. Use hostnames without ports, paths or wildcards.
- Read-only sites refuse clicks, fills, dropdown changes and keys. Loading, scrolling or reading pages can still have side effects. These checks apply to the top-level host.
- Account checks look for a visible page marker before and after operations. The Google shortcut expects the English Google Account link with that email in parentheses. It does not sign in, switch accounts, verify identity cryptographically, or protect related domains automatically. Page markup can change or be misleading. Use separate containers or profiles for isolation.
- A missing marker stops access. The agent can still close its own inactive tab. On account-checked sites tab listings omit the title and URL. Recheck which account is active before sensitive changes.
- Set the file mode to 600. Restart the restricted bridge after editing. A missing, malformed or changed file blocks new MCP operations until the setup matches. Use the add-on's **Pause agents** control before a change if a task is in progress.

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

Register the absolute path of that Python executable with arguments `-I -m kitsune.background_server` as a local stdio server. Set `KITSUNE_HOME` to a private data directory, such as `$base/data` expanded to an absolute path. Use `NO_PROXY=localhost,127.0.0.1`. Set `KITSUNE_PREWARM=1` to start the restricted bridge with the server. It remains available while the compatible add-on is connected and exits after five idle minutes without the add-on. Avoid running the full Kitsune server alongside it. The extension connects to only one bridge.

To stop the bridge, run the following with the same data directory as the registered server. Disable the MCP entry first if you want to keep it stopped. To remove browser access, disable or remove Kitsune in Zen's add-ons manager.

```sh
KITSUNE_HOME="$base/data" "$base/runtime/bin/python" -I -m kitsune.bridge stop
```

## Zen workspace routing

The custom **Kitsune Background** build adds a launcher. Keep just one Kitsune extension enabled. Create a workspace in Zen and use your usual cookie container for shared logins. Under Kitsune Background options, copy the local launcher URL. Create an exact-match rule for that URL in Zen Space Routing and choose the workspace. Enable **Start agent tabs on the routing page** in the add-on options. Test with a public page while another workspace is visible. The launcher contains no target URL or account data.

Zen handles the routing. The extension cannot create a workspace, verify the rule or select a space through a standard API. Without a matching rule, tabs can remain in the current workspace. Other rules for destination sites can still apply. The add-on recovers known agent tabs omitted by Zen's tab list by checking their tracked IDs. The standard signed add-on lacks this logic.

## Maintenance on macOS

Run `.venv/bin/python scripts/check_zen.py` for a one-time check of the upstream release and advisories, the installed XPI and the dependency lock. Add `--monthly` to check the restricted runtime, permissions, local configuration and disposable Zen profiles. A weekly scheduler can use `--scheduled` to run those longer checks on the first successful monthly check. This assumes the macOS runtime in `~/Library/Application Support/Kitsune Background/runtime-v2` and access file in `data/access.json`. The checks contact GitHub and query OSV through `uv audit` using public package versions. They do not install updates or open personal tabs.

Review changes to permissions, ownership, approvals and the local bridge before updating. Run `.venv/bin/python scripts/compare_signed_xpi.py /path/to/download.xpi` to compare the custom download with a fresh build. It prints a matching package’s SHA-256. Zen still needs to verify the signature. For a reviewed custom build, store its SHA-256 in `data/reviewed-xpi.sha256`. Each new custom extension release needs a fresh signature. Server-only changes can be deployed independently when the protocol remains compatible. Retain the previous runtime and XPI for rollback.

## Development

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests -p test_background.py
KITSUNE_E2E_BROWSER=/Applications/Zen.app/Contents/MacOS/zen uv run --locked python -m unittest discover -s tests -p test_real_browser_background.py -v
uv run --locked python scripts/build_extension.py background --zip dist/kitsune-background-0.9.2-unsigned.zip
```

The browser tests use temporary profiles, a local fixture with a synthetic HttpOnly cookie and two actual MCP clients. They exercise both builds, including tab isolation, screenshots, delayed content, dropdowns, account mismatch, blocked submissions and zero tab selections during ordinary operations. On Zen the custom build also exercises a real routing rule in a disposable workspace.

The experimental **Kitsune Background** extension has its own ID, no upstream update URL and no cookie, clipboard, browsing-data, history, bookmark, session or downloads permission. It only injects the page helper on demand. It still needs site access and web-request permissions. Test the unpacked manifest in a temporary profile via `about:debugging`. The local build step produces an unsigned ZIP. A permanent install requires signing through Mozilla. Use only one extension at a time.
