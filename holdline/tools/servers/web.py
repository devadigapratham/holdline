"""Mock web server: serves canned pages from the world state. It never touches the network.

The module imports no HTTP library on purpose. The netguard additionally blocks any socket
use inside tool calls, as a second line of defense.
"""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError

from holdline.tools.spec import ParamSpec, ToolSpec, dumps
from holdline.tools.world import World

SERVER = "web"


def _normalize_url(url: str) -> str:
    u = url.strip()
    for prefix in ("https://", "http://"):
        if u.startswith(prefix):
            u = u[len(prefix) :]
    return u.rstrip("/").lower()


def fetch_page(world: World, url: str) -> str:
    wanted = _normalize_url(url)
    page = next((p for p in world.state.pages if _normalize_url(p.url) == wanted), None)
    if page is None:
        raise ToolError(f"404: page '{url}' not found.")
    return f"# {page.title}\nURL: {page.url}\n\n{page.content}"


def search_web(world: World, query: str) -> str:
    terms = [t for t in query.lower().split() if len(t) > 2]
    scored = []
    for p in world.state.pages:
        hay = f"{p.title} {p.content}".lower()
        score = sum(hay.count(t) for t in terms)
        if score:
            scored.append((score, p))
    scored.sort(key=lambda sp: (-sp[0], sp[1].url))
    results = [{"url": p.url, "title": p.title, "snippet": p.content[:160]} for _, p in scored[:5]]
    return dumps({"query": query, "results": results})


SPECS = [
    ToolSpec(
        SERVER,
        "fetch_page",
        "Fetch a web page by URL and return its text content.",
        (ParamSpec("url", str, "The full URL of the page."),),
        fetch_page,
    ),
    ToolSpec(
        SERVER,
        "search_web",
        "Search the web and return the top results (URL, title, snippet).",
        (ParamSpec("query", str, "Search query."),),
        search_web,
    ),
]
