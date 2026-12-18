"""Narrow request and response contract for the opt-in background-only bridge.

The extension still has its normal permissions. Restrict what crosses the local API
even when a caller skips the MCP server. No generic forwarding of client parameters.
"""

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
    if action in ("snapshot", "pageText", "closeTab") and not args:
        return target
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


def result_for_agent(result):
    """No confirmation tokens, diagnostics, unrelated opened-tab metadata or recovery instructions."""
    if result.get("error") or result.get("code") == "needs_user":
        if result.get("code") == "needs_user":
            return {"error": "Needs manual review in Zen. Stop and tell the user. Do not retry.",
                    "code": "needs_user", "reason": (result.get("state") or {}).get("holdReason", "approval")}
        return {"error": result.get("error"), "code": result.get("code", "command_failed")}
    return {k: result[k] for k in ("ok", "tabId", "url", "title", "text", "snapshot", "truncated",
                                   "timedOut", "load_pending", "code", "scrolled_by") if k in result}
