import asyncio
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Literal

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from subhelper.image_helper import BingImageScraper  # noqa: E402

mcp = ServerClass("Image Search")


def _search_images(
    query: str,
    max_results: int,
    safe_search: str,
) -> str:
    with BingImageScraper(headless=True, timeout=15) as scraper:
        results = scraper.search(
            query=query,
            max_results=max_results,
            safe_search=safe_search,
            retries=1,
        )
    return json.dumps(
        {
            "query": query,
            "count": len(results),
            "images": [asdict(result) for result in results],
        },
        ensure_ascii=False,
    )


@mcp.tool()
async def search_images(
    query: str,
    max_results: int = 50,
    safe_search: Literal["Moderate", "Strict"] = "Moderate",
) -> str:
    """Search Bing Images and return image URLs, thumbnails, source pages, and dimensions."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise ValueError("query must not be empty")
    if not 1 <= max_results <= 50:
        raise ValueError("max_results must be between 1 and 50")

    return await asyncio.to_thread(
        _search_images,
        cleaned_query,
        max_results,
        safe_search,
    )


if __name__ == "__main__":
    mcp.run()
