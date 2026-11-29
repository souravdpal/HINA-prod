import sys
import json
import asyncio
import re
from pathlib import Path
from typing import Any, Dict

from mcp.server.mcpserver import MCPServer

BASE_DIR = Path(__file__).resolve().parent.parent  # /home/sourav/hina_v4/python
MCP_HELPER_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
if str(MCP_HELPER_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_HELPER_DIR))

from core.browser_agent import fetch_and_parse_url  # noqa: E402
from core.web_evidence import build_search_payload  # noqa: E402
from subhelper.scraper import (
    research_web,
)
from subhelper.hina_ui import register_ui_tools, track

mcp = MCPServer("web-research")

# Registers `ui_send` on this MCP server so the model can stream
# status, text, tables, images, links, artifacts, and `done=True` to the frontend.
register_ui_tools(mcp)


def _search_time_range(query: str) -> str | None:
    if re.search(r"\b(?:today|right now|past 24 hours|this morning)\b", query, re.I):
        return "day"
    if re.search(r"\b(?:this week|past week|last week)\b", query, re.I):
        return "week"
    if re.search(r"\b(?:now|currently|current|latest|recent(?:ly)?)\b", query, re.I):
        return "month"
    return None


@mcp.tool()
@track(name="web_search")
async def web_search(
    query: str,
    max_sources: int = 8,
    max_images: int = 5,
    gl: str = "IN",
    hl: str = "en",
    fast: bool = False,
) -> str:
    """Search the web and return source-linked findings, excerpts, and diagnostics."""
    query = re.sub(
        r"^\s*(?:(?:please|can you|could you|would you|help me)\s+)*(?:search(?:\s+online|\s+the\s+web)?(?:\s+(?:for|about))?|look\s+up)\s+",
        "",
        (query or "").strip(),
        flags=re.IGNORECASE,
    )
    query = re.sub(r"\s+", " ", query).strip(" .,!?;:")[:500]
    if not query:
        return json.dumps({"error": "Enter a search query."})
    try:
        max_sources = max(1, min(12, int(max_sources)))
    except (TypeError, ValueError, OverflowError):
        max_sources = 8
    try:
        max_images = max(0, min(50, int(max_images)))
    except (TypeError, ValueError, OverflowError):
        max_images = 0
    res = await asyncio.to_thread(
        research_web,
        query,
        max_urls=6 if fast else 10,
        max_sources=max_sources,
        max_images=max_images,
        max_passages=8 if fast else 12,
        max_chars=5000 if fast else 10000,
        max_workers=6 if fast else 8,
        page_timeout=6.0 if fast else 12.0,
        searxng_timeout=8.0 if fast else 15.0,
        time_range=_search_time_range(query),
        include_ai_mode=not fast,
        include_searxng_images=max_images > 0,
        use_cache=not fast,
        gl=gl,
        hl=hl,
        ai_user_data_dir=BASE_DIR / ".chrome_profile",
        output_dir=BASE_DIR / "search_data",
    )

    data = {}
    if getattr(res, "json_path", None):
        try:
            data = json.loads(Path(res.json_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    if not data and hasattr(res, "to_dict"):
        data = res.to_dict()
    payload = build_search_payload(query, data if isinstance(data, dict) else {}, max_sources=max_sources, max_images=max_images)
    if not payload["summary"] and not payload["links"] and not payload["images"]:
        payload["error"] = "The search providers returned no usable results. Check the web-search service and try again."
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
@track(name="read_website")
async def read_website(url: str, max_chars: int = 12000) -> str:
    """Fetch a specific webpage URL and extract its clean readable main text."""
    try:
        result = await asyncio.to_thread(fetch_and_parse_url, url, max_chars)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"url": url, "error": str(e)}, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()