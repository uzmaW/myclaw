"""Self-contained MCP Apps UI resource, also used by the browser preview route."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

_UI_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def render_app_html() -> str:
    """Return the offline HTML module for MCP Apps hosts and `/mcp-app`.

    The npm SDK is vendored so an app iframe does not need a CDN or any other
    outbound request. Its ESM exports are exposed under one global for the
    small application module that follows it.
    """
    template = (_UI_DIR / "index.html").read_text(encoding="utf-8")
    sdk = (_UI_DIR / "vendor" / "ext-apps.js").read_text(encoding="utf-8")
    app = (_UI_DIR / "app.js").read_text(encoding="utf-8")
    # These are the local names exported by ext-apps 1.0.1's self-contained
    # `app-with-deps.js` bundle: `oc as App`, `O$ as PostMessageTransport`.
    bridge = "\nglobalThis.MCPApps = { App: oc, PostMessageTransport: O$ };\n"
    module = (sdk + bridge + app).replace("</script", "<\\/script")
    return template.replace("/*__MCP_APP_MODULE__*/", module)


__all__ = ["render_app_html"]
