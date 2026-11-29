"""MCP server exposing search_pinterest to return >= 50 Pinterest image results."""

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

from subhelper.pinsert import search_pinterest_images  # noqa: E402

mcp = ServerClass("Pinterest Image Search")


@mcp.tool()
async def search_pinterest(query: str, max_results: int = 50) -> str:
    """Search Pinterest for high-resolution aesthetic images (returns at least 50 results when available)."""
    cleaned = (query or "").strip()
    if not cleaned:
        raise ValueError("query must not be empty")
    bounded = max(50, min(80, int(max_results or 50)))
    images = await asyncio.to_thread(search_pinterest_images, cleaned, bounded)
    return json.dumps(
        {
            "query": cleaned,
            "count": len(images),
            "images": images,
            "summary": f"Found {len(images)} Pinterest images for '{cleaned}'.",
        },
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run()