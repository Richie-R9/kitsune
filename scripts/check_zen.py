"""On-demand or Monday maintenance for the macOS background installation.

No account access, updates or profile changes. Run this checkout's Python 3.12.
Use --monthly for the full checks or --scheduled to run them once per month.
"""

import argparse
import configparser
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
APP_SUPPORT = Path.home() / "Library/Application Support"
BASE = APP_SUPPORT / "Kitsune Background"
ZEN = Path("/Applications/Zen.app/Contents/MacOS/zen")
REPO = "https://api.github.com/repos/junyeong-nero/kitsune/"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
ORIGINAL = "kitsune@junyeong-nero.github.io"
CUSTOM = "background@kitsune.local"
RELEASE_SHA256 = "6056b26d3837482840a8021cfa94a0bb9a16a8c6617e38ade8bebe84b9501c27"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def github(endpoint):
    req = urllib.request.Request(REPO + endpoint, headers={"Accept": "application/vnd.github+json",
                                                           "User-Agent": "Kitsune-local-health"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def release():
    tag = github("releases/latest")["tag_name"]
    require(isinstance(tag, str) and re.fullmatch(r"v?[0-9A-Za-z._-]{1,64}", tag), "Invalid release metadata")
    print(f"Latest upstream release {tag}, local base {VERSION}", flush=True)
    require(tag.lstrip("v") == VERSION, "Review the upstream release before changing the installation")


def advisories():
    items = github("security-advisories?per_page=30")
    require(isinstance(items, list), "Could not read advisories")
    ids = [item["ghsa_id"] for item in items if not item.get("withdrawn_at")]
    require(not ids, "Review upstream advisories " + ", ".join(filter(lambda x: re.fullmatch(r"GHSA-[\w-]+", x), ids)))


def addon():
    root = APP_SUPPORT / "zen"
    profiles = configparser.ConfigParser(interpolation=None)
    profiles.read(root / "profiles.ini")
    defaults = {profiles[s]["Default"] for s in profiles if s.startswith("Install") and "Default" in profiles[s]}
    require(len(defaults) == 1, "Check which Zen profile is active")
    profile = root / defaults.pop()
    installed = json.loads((profile / "extensions.json").read_text())["addons"]
    active = [a for a in installed if a["id"] in (ORIGINAL, CUSTOM) and a["active"]]
    require(len(active) == 1, "Expected exactly one active Kitsune add-on")
    item = active[0]
    require(item["version"] == VERSION and item["signedState"] > 0, "Check the add-on version and signature")
    if item["id"] == ORIGINAL:
        require(str(item["applyBackgroundUpdates"]) == "0", "The upstream update setting changed")
        expected = RELEASE_SHA256
    else:
        expected = (BASE / "data" / "reviewed-xpi.sha256").read_text().strip()
    require(hashlib.sha256(Path(item["path"]).read_bytes()).hexdigest() == expected,
            "Active extension differs from the reviewed package")


def run(args, env=None, duration=120):
    # Keep tool logs and locally configured account names out of scheduled reports.
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, timeout=duration)
    require(result.returncode == 0, f"Exit {result.returncode}. Rerun this check locally for diagnostics.")


def installation():
    data = BASE / "data"
    for path in [BASE, data, data / "token", data / "access.json"]:
        require(path.stat().st_mode & 0o077 == 0, "Check permissions on the private data directory or files")
    python = BASE / "runtime-v2/bin/python"
    run(["uv", "pip", "check", "--python", python])
    # Compare the deployed files against reviewed source before importing the runtime.
    packages = list((BASE / "runtime-v2/lib").glob("python*/site-packages/kitsune"))
    require(len(packages) == 1, "Cannot locate installed server")
    for path in (ROOT / "src/kitsune").rglob("*.py"):
        installed = packages[0] / path.relative_to(ROOT / "src/kitsune")
        require(installed.read_bytes() == path.read_bytes(), f"Deployment differs from source in {path.name}")
    env = {k: v for k, v in os.environ.items() if not k.startswith("KITSUNE_")}
    env.update(KITSUNE_HOME=str(data), KITSUNE_BACKGROUND_ONLY="1", NO_PROXY="localhost,127.0.0.1")
    run([python, "-I", "-c", """
from pathlib import Path
import os
from kitsune import background, background_server, bridge_control, version
policy = background.AccessRules(Path(os.environ['KITSUNE_HOME']) / 'access.json')
tools = {t.name for t in background_server.server._tool_manager.list_tools()}
expected = set('open tabs read scroll fill click navigate close screenshot select key wait status'.split())
if tools != {'zen_' + tool for tool in expected}:
    raise SystemExit('Review tools')
status = bridge_control.status()
if status is not None and (status.get('background_only') is not True or
        status.get('build') != version.BRIDGE_BUILD or status.get('policy_digest') != policy.digest):
    raise SystemExit('Check live bridge')
"""], env)


def tests(browser):
    with tempfile.TemporaryDirectory() as temp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("KITSUNE_")}
        env.update(KITSUNE_HOME=temp, KITSUNE_TOKEN="synthetic-test-only")
        if browser:
            env.update(KITSUNE_E2E_BROWSER=str(ZEN))
        name = "test_real_browser_background.py" if browser else "test_background.py"
        run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", name], env, duration=240)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monthly", action="store_true")
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    month = date.today().strftime("%Y-%m")
    stamp = BASE / "data" / "last-monthly-check"
    due = args.scheduled and (not stamp.exists() or stamp.read_text().strip() != month)
    failures = []

    def check(name, operation):
        try:
            operation()
        except Exception as exc:
            failures.append(name)
            reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            print(f"REVIEW {name} — {reason}", flush=True)
        else:
            print(f"OK {name}", flush=True)

    check("upstream release", release)
    check("upstream security advisories", advisories)
    check("installed Zen add-on", addon)
    check("locked dependency advisories", lambda: run(["uv", "audit", "--locked", "--no-dev"]))
    if args.monthly or due:
        previous = len(failures)
        check("runtime, policy and restricted tool list", installation)
        check("access controls and bridge tests", lambda: tests(False))
        check("two isolated Zen profiles", lambda: tests(True))
        if args.scheduled and len(failures) == previous:
            stamp.write_text(month + "\n")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
