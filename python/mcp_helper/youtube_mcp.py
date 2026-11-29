"""MCP server exposing yt_finder to find the single best YouTube video for a query."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import re
from subhelper.yt_finder import get_top_video  # noqa: E402
from subhelper.scraper import research_web  # noqa: E402

mcp = ServerClass("YouTube Finder")


@mcp.tool()
async def yt_finder(query: str) -> str:
    """Find the single best matching YouTube video for a query and return its metadata and link."""
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise ValueError("query must not be empty")

    video = None
    try:
        video = await asyncio.to_thread(get_top_video, cleaned_query)
    except Exception:
        video = None

    if not video:
        try:
            web_res = await asyncio.to_thread(
                research_web,
                f"site:youtube.com {cleaned_query}",
                max_urls=5,
                max_sources=5,
                max_images=0,
                max_passages=3,
                include_ai_mode=False,
                use_cache=True,
            )
            for src in getattr(web_res, "sources", []) or []:
                url = str(getattr(src, "url", "") or "")
                m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
                if m:
                    vid_id = m.group(1)
                    video = {
                        "id": vid_id,
                        "url": f"https://www.youtube.com/watch?v={vid_id}",
                        "title": str(getattr(src, "title", "") or f"YouTube video ({vid_id})")[:180],
                        "channel": "YouTube",
                        "duration": "",
                        "thumbnail": f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg",
                    }
                    break
        except Exception:
            video = None

    if not video:
        return json.dumps(
            {
                "query": cleaned_query,
                "found": False,
                "error": f"No YouTube video matched '{cleaned_query}'.",
                "links": [],
            },
            ensure_ascii=False,
        )

    channel = video.get("channel") or "YouTube"
    duration = f" ({video['duration']})" if video.get("duration") else ""
    description = f"{channel}{duration}".strip()
    return json.dumps(
        {
            "query": cleaned_query,
            "found": True,
            "video": video,
            "summary": f"Best YouTube match: {video['title']}{duration} by {channel}.",
            "links": [
                {
                    "url": video["url"],
                    "title": video["title"],
                    "description": description,
                }
            ],
        },
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run()