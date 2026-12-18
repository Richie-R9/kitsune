"""Narrow request and response contract for the opt-in background-only bridge.

The extension still has its normal permissions. Restrict what crosses the local API
even when a caller skips the MCP server. No generic forwarding of client parameters.
"""

import base64
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def web_url(value):
    if not isinstance(value, str) or '\\' in value or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme in ('http', 'https') and bool(url.hostname)
                and url.username is None and url.password is None and url.port != 0)
    except ValueError:
        return False


def command(request):
    """Translate exactly one supported operation. All page operations have explicit targets."""
    if not isinstance(request, dict):
        raise ValueError("Expected an object")
    args = request.copy()
    action = args.pop("action", None)
    if action == "tabs" and not args:
        return {"action": "tabs"}
    if action == "newTab" and args.keys() == {"url"} and web_url(args["url"]):
        return {"action": action, "url": args["url"], "wait": True}

    tab_id = args.pop("tabId", None)
    if type(tab_id) is not int or not 0 < tab_id < 2**53:
        raise ValueError("Use an explicit positive tab id from this session")
    target = {"action": action, "tabId": tab_id}
    if action == "closeTab" and not args:
        return target
    if action == "screenshot" and not args:
        return {**target, "imagePreview": True, "format": "png"}
    selector = args.get("selector")
    has_selector = isinstance(selector, str) and bool(selector.strip())
    if action in ("snapshot", "pageText") and (not args or (args.keys() == {"selector"} and has_selector)):
        return {**target, **args}
    if action == "wait":
        timeout = args.pop("timeout", 8000)
        if type(timeout) is not int or not 100 <= timeout <= 20000:
            raise ValueError("Use a timeout of 100 to 20000 milliseconds")
        if not args:
            args = {"content": True}
        elif (len(args) != 1 or not args.keys() <= {"selector", "text", "text_gone"}
              or not all(isinstance(v, str) and v.strip() for v in args.values())):
            raise ValueError("Choose one selector, text or text_gone condition")
        return {**target, "action": "waitForElement", **args, "timeout": timeout, "pollInterval": 200}
    if action == "selectOption" and args.keys() == {"selector", "value", "byText"} and has_selector:
        if isinstance(args["value"], str) and type(args["byText"]) is bool:
            return {**target, **args}
    if action == "keypress" and args.keys() == {"selector", "key"} and has_selector:
        if args["key"] in ("ArrowDown", "ArrowUp", "Escape", "Enter"):
            return {**target, **args}
    if action == "navigate" and args.keys() == {"url"} and web_url(args["url"]):
        return {**target, "url": args["url"]}
    if action in ("click", "fill"):
        selector = args.pop("selector", None)
        if isinstance(selector, str) and selector.strip():
            if action == "click" and not args:
                return {**target, "selector": selector}
            if action == "fill" and args.keys() == {"value"} and isinstance(args["value"], str):
                return {**target, "selector": selector, "value": args["value"]}
    if action == "scroll" and args.keys() == {"direction"} and args["direction"] in ("up", "down", "top", "bottom"):
        return {**target, "direction": args["direction"], "amount": 650}
    raise ValueError("Unsupported background operation, URL or arguments")


def visible_tabs(inventory, navigation_allowed):
    """Require proof of ownership from the connected extension. Never expose tab order or window IDs."""
    if inventory.get("ownershipByClient") is not True:
        return {}
    return {t["id"]: {"id": t["id"], "title": t.get("title", ""), "url": t["url"]}
            for t in inventory.get("tabs", []) if t.get("owned") is True and t.get("active") is False
            and web_url(t.get("url")) and navigation_allowed(t["url"])}


def image_result(result):
    """Accept only bounded, in-memory previews from captureTab."""
    data = result.get("dataUrl")
    if isinstance(data, str) and len(data) <= 950000:
        header, _, encoded = data.partition(",")
        signature = {"data:image/png;base64": b"\x89PNG\r\n\x1a\n", "data:image/jpeg;base64": b"\xff\xd8\xff"}.get(header)
        try:
            if signature and base64.b64decode(encoded, validate=True).startswith(signature):
                return {"dataUrl": data}
        except ValueError:
            pass
    return {"error": "Invalid or oversized viewport preview", "code": "invalid_image"}


def result_for_agent(result):
    """No confirmation tokens, diagnostics, unrelated opened-tab metadata or recovery instructions."""
    if result.get("error") or result.get("code") == "needs_user":
        if result.get("code") == "needs_user":
            return {"error": "Needs manual review in Zen. Stop and tell the user. Do not retry.",
                    "code": "needs_user", "reason": (result.get("state") or {}).get("holdReason", "approval")}
        return {"error": result.get("error"), "code": result.get("code", "command_failed")}
    return {k: result[k] for k in ("ok", "tabId", "url", "title", "text", "snapshot", "truncated",
                                   "timedOut", "load_pending", "code", "scrolled_by", "elapsed", "found", "ref") if k in result}


# Read only from a local file selected when the server starts. No MCP action writes it.
# Domains include all their subdomains. Account selectors never enter a tool result.
def _host(name):
    if (not isinstance(name, str) or len(name) > 253
            or any(not re.fullmatch(r"(?!-)[a-zA-Z0-9-]{1,63}(?<!-)", label) for label in name.split("."))):
        raise ValueError("Expected a hostname, without a scheme, port, path or wildcard")
    return name.lower()


def _account_marker(rule):
    if isinstance(rule, dict) and rule.keys() == {"selector"}:
        selector = rule["selector"]
        if isinstance(selector, str) and 0 < len(selector.strip()) <= 512:
            return selector
    if isinstance(rule, dict) and rule.keys() == {"google"}:
        email = rule["google"]
        if isinstance(email, str) and re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+", email):
            return f'a[aria-label*="Google Account" i][aria-label*="({email})" i]'
    raise ValueError("Expected a visible account selector or Google account email")


def _unique_objects(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("Duplicate policy key")
        obj[key] = value
    return obj


class AccessRules:
    """Parsed local restrictions. More specific sites cannot override broader denials."""

    def __init__(self, path=None):
        raw = Path(path).read_bytes() if path else b"{}"
        self.digest = hashlib.sha256(raw).hexdigest()
        data = json.loads(raw, object_pairs_hook=_unique_objects)
        keys = {"allowOnly", "block", "readOnly", "noScreenshots", "requireAccount"}
        if not isinstance(data, dict) or data.keys() - keys:
            raise ValueError("Unexpected access policy field")

        def domains(key):
            values = data.get(key, [])
            if not isinstance(values, list):
                raise ValueError("Expected a list of hostnames")
            return tuple(dict.fromkeys(_host(v) for v in values))

        self.allow = domains("allowOnly")
        self.block = domains("block")
        self.read_only = domains("readOnly")
        self.no_screenshots = domains("noScreenshots")
        accounts = data.get("requireAccount", {})
        if not isinstance(accounts, dict):
            raise ValueError("Expected per-site account checks")
        self.accounts = {_host(host): _account_marker(marker) for host, marker in accounts.items()}
        if len(self.accounts) != len(accounts):
            raise ValueError("Duplicate account domain")

    def markers(self, host):
        return [selector for domain, selector in self.accounts.items()
                if host == domain or host.endswith("." + domain)]

    def disallowed(self, host, action):
        if action == "screenshot":
            domains = self.no_screenshots
        elif action in ("click", "fill", "selectOption", "keypress"):
            domains = self.read_only
        else:
            return False
        return any(host == domain or host.endswith("." + domain) for domain in domains)
