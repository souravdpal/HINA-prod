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

from subhelper.yt_finder import get_top_video  # noqa: E402

mcp = ServerClass("YouTube Finder")


@mcp.tool()
async def yt_finder(query: str) -> str:
    """Find the single best matching YouTube video for a query and return its metadata and link."""
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise ValueError("query must not be empty")

    video = await asyncio.to_thread(get_top_video, cleaned_query)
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
