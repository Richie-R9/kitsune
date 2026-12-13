"""Site helpers (#743): per-domain Python modules an agent saved, for later scripts on that site.

A helpers directory (KITSUNE_HOME/helpers) holds <domain>.py, e.g. example.com.py, and optional
<domain>.md notes. Kitsune does not create it. A script gets the modules under one name, helpers
(SiteHelpers); a result names the helpers of its tabs' domains once per MCP session (hint).
Helpers are local Python with the same trust as scripts: nothing sandboxes them, and a script
runs one without showing its code. So they are off unless the user sets KITSUNE_HELPERS=1, and a
file is loaded or named only once the user approved its exact content (approval, #764).
"""
import ast
import hashlib
import os
import re
import sys
import threading
import time
import traceback
import types
from urllib.parse import urlsplit

from .errors import KitsuneError, failed

# What a script that reaches for helpers is told while they are off; only the user turns them on.
OFF = "Site helpers are off; the user turns them on with KITSUNE_HELPERS=1 in the MCP client's environment"


def attribute(domain: str) -> str:
    """The name a domain's helper has under helpers: dots and hyphens become underscores."""
    return re.sub(r"[.-]", "_", domain)


def available(directory: str | None) -> set[str]:
    """The domains with a helper file in directory; empty when it does not exist."""
    try:
        names = os.listdir(directory) if directory else []
    except OSError:
        return set()
    return {name[:-3] for name in names if name.endswith(".py") and len(name) > 3}


def site_domain(url) -> str | None:
    """A tab's domain for helpers: its http(s) hostname without a leading www., else None."""
    try:
        parts = urlsplit(url) if isinstance(url, str) else None
        host = parts.hostname if parts and parts.scheme in ("http", "https") else None
    except ValueError:
        return None
    if not host:
        return None
    return host[4:] if host.startswith("www.") else host


def helper_domain(domain: str, domains: set[str]) -> str | None:
    """The domain of domain's helper: its own file, else the nearest parent domain's; None without one."""
    if domain in domains:
        return domain
    if ":" in domain or re.fullmatch(r"[\d.]+", domain):
        return None  # an IP address has no parent domain
    labels = domain.split(".")
    return next((parent for parent in (".".join(labels[i:]) for i in range(1, len(labels))) if parent in domains),
                None)


# A hint lists this many of a helper's names, each up to NAME_LIMIT characters, then how many more.
NAMES_LISTED = 8
NAME_LIMIT = 40


# ── Approval (#764) ──
APPROVAL_ROUTE = "/api/helper-approval"


class HelperNotApproved(KitsuneError, AttributeError):
    """helpers.<name> for a file the user has not approved as it is now (#764); nothing was loaded.

    code is helper_not_approved and state.decision says why: pending (the file is new or changed and
    waits in the Kitsune toolbar popup), declined, or unchecked (no answer, as without a connected
    extension). An AttributeError, so hasattr(helpers, name) is False.
    """


def approval(directory: str, domain: str, client, *, load: bool = False) -> dict:
    """Read <domain>.py once and ask whether the user approved exactly these bytes.

    {source, modified} when they did: the bytes to run or describe, so what was checked is what is
    used. Otherwise the refusal (error, code helper_not_approved, retryable, hint, state), and the
    file is neither loaded nor named. The extension keeps the decisions, not KITSUNE_HOME, where a
    script can write; the bridge passes the question on, and only its answer approved approves.
    load: a script asked for the module, which the bridge records in its audit log.
    """
    path = os.path.join(directory, domain + ".py")
    try:
        with open(path, "rb") as file:
            source = file.read()
            modified = os.fstat(file.fileno()).st_mtime
        reply = client.request("POST", APPROVAL_ROUTE, start_bridge=False, timeout=15, json={
            "domain": domain, "path": path, "sha256": hashlib.sha256(source).hexdigest(), "size": len(source),
            "modified": int(modified * 1000), "load": load})
    except Exception as error:  # an unreadable file or a client that failed approves nothing
        reply = {"error": f"{type(error).__name__}: {error}"}
    decision = reply.get("decision") if isinstance(reply, dict) and not failed(reply) else None
    if decision == "approved":
        return {"source": source, "modified": modified}
    name = domain + ".py"
    if decision == "pending":
        error = f"Site helper {name} waits for the user's approval in the Kitsune toolbar popup"
        hint = (f"Nothing was loaded: the file is new or changed since the user approved it. Ask the user to "
                f"read {path} and approve it in the Kitsune toolbar popup, then run the script again. Do not "
                "load the file another way.")
    elif decision == "declined":
        error = f"The user declined site helper {name} in the Kitsune toolbar popup"
        hint = ("Nothing was loaded, and the user is not asked again until the file changes. Work without "
                "this helper; do not load the file another way.")
    else:
        decision = "unchecked"
        error = f"Site helper {name} was not loaded: the user's approval could not be checked"
        cause = str(reply.get("error") or "no answer")[:300] if isinstance(reply, dict) else "no answer"
        hint = (f"The Kitsune extension keeps the approvals and gave no answer ({cause}). Check that the "
                "browser runs with a current Kitsune extension, then run the script again. Do not load the "
                "file another way.")
    return {"error": error, "code": "helper_not_approved", "retryable": False, "hint": hint,
            "state": {"domain": domain, "path": path, "decision": decision}}


def _describe(directory: str, domain: str, source: bytes, modified: float) -> str:
    """One hint clause: the public functions and classes of source (the file's approved bytes), its
    notes and its modification date."""
    try:
        # Parsed, not imported: the MCP server does not run helper code.
        names = [node.name for node in ast.parse(source).body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and not node.name.startswith("_")]
    except (SyntaxError, ValueError) as error:  # a source that is not UTF-8 is a SyntaxError too
        names = [f"does not parse: line {error.lineno}" if getattr(error, "lineno", None) else "does not parse"]
    shown = [name if len(name) <= NAME_LIMIT else name[:NAME_LIMIT - 1] + "…" for name in names[:NAMES_LISTED]]
    if len(names) > NAMES_LISTED:
        shown.append(f"+{len(names) - NAMES_LISTED} more")
    details = [", ".join(shown)] if shown else []
    if os.path.isfile(os.path.join(directory, domain + ".md")):
        details.append(f"notes {domain}.md")
    details.append(f"modified {time.strftime('%Y-%m-%d', time.localtime(modified))}")
    name = attribute(domain)
    access = f"helpers.{name}" if name.isidentifier() else f"getattr(helpers, {name!r})"
    return f"{domain} ({'; '.join(details)}) -> help({access})"


def hint(directory: str, urls, shown: set[str], client) -> str | None:
    """The helpers line for tabs at urls: each helper domain not in shown whose file the user
    approved as it is (approval, asked through client), which is then added to shown."""
    domains = available(directory)
    found = []
    for url in urls:
        domain = site_domain(url)
        helper = helper_domain(domain, domains) if domain else None
        if helper and helper not in shown and helper not in found:
            found.append(helper)
    clauses = []
    for domain in found:
        checked = approval(directory, domain, client)
        if "source" in checked:  # a pending or declined helper is not named, and is asked about again
            shown.add(domain)
            clauses.append(_describe(directory, domain, checked["source"], checked["modified"]))
    return "; ".join(clauses) or None


class SiteHelpers:
    """Python helpers saved per site, in KITSUNE_HOME's helpers directory (helpers.directory,
    ~/.kitsune/helpers by default).

    <domain>.py, e.g. example.com.py, is helpers.example_com: dots and hyphens become underscores.
    A tab on that domain or its subdomains gets a hint naming it, once per session. Each script
    loads a helper from disk when it first uses it. Write plain functions that take a tab or the
    browser as arguments, e.g. def search(tab, query): ...; keep notes in <domain>.md. Helpers run
    as local Python with the same trust as scripts, and a page can talk an agent into saving bad
    code: read a helper before relying on it. Sites change, so a helper may no longer work.
    Off unless the user set KITSUNE_HELPERS=1. A new or changed file loads only once the user
    approved it in the Kitsune toolbar popup; until then helpers.<name> raises HelperNotApproved.
    """

    def __init__(self, directory: str | None, approved=None):
        """approved(domain) returns the bytes of <domain>.py the user approved, or raises HelperNotApproved."""
        self.directory = directory
        self._approved = approved
        self._modules = {}
        self._lock = threading.Lock()  # browser.parallel runs threads

    def __repr__(self):
        if self.directory is None:
            return f"<{OFF}>"
        names = sorted(attribute(domain) for domain in available(self.directory))
        return f"<site helpers in {self.directory}: {', '.join(names) or 'none'}>"

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if self.directory is None:
            raise AttributeError(OFF)
        with self._lock:
            if name not in self._modules:
                domains = sorted(domain for domain in available(self.directory) if attribute(domain) == name)
                if not domains:
                    raise AttributeError(f"No site helper {name}: {self.directory} has no <domain>.py for it")
                if len(domains) > 1:
                    files = ", ".join(f"{domain}.py" for domain in domains)
                    raise AttributeError(f"Site helper {name} is ambiguous: {files} in {self.directory} all map "
                                         "to it. Rename or remove all but one.")
                self._modules[name] = _load(os.path.join(self.directory, domains[0] + ".py"), f"helpers.{name}",
                                            self._approved(domains[0]))
            return self._modules[name]


def _load(path: str, module_name: str, source: bytes) -> types.ModuleType:
    """The helper file at path as a module, compiled from source: its bytes as the user approved them."""
    module = types.ModuleType(module_name)
    module.__file__ = path
    sys.modules[module_name] = module  # for dataclasses and help()
    try:
        exec(compile(source, path, "exec"), module.__dict__)
    except Exception as error:
        sys.modules.pop(module_name, None)
        line = next((frame.lineno for frame in reversed(traceback.extract_tb(error.__traceback__))
                     if frame.filename == path), None)
        where = f" at line {line}" if line else ""
        raise ImportError(f"Site helper {path} failed to import{where}: {type(error).__name__}: {error}") from error
    return module
