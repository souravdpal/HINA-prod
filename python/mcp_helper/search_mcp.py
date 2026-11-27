import sys
import json
import asyncio
from pathlib import Path
from typing import Any, Dict

import requests
from bs4 import BeautifulSoup
from mcp.server.mcpserver import MCPServer

BASE_DIR = Path(__file__).resolve().parent.parent  # /home/sourav/hina_v4/python
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from subhelper.scraper import (
    research_web,
    DEFAULT_HEADERS,
    JUNK_TAGS,
    JUNK_SELECTORS,
    CONTENT_SELECTORS,
    BLOCK_TAGS,
    MAX_DOWNLOAD_BYTES,
)
from subhelper.hina_ui import register_ui_tools, track

mcp = MCPServer("web-research")

# Registers `ui_send` on this MCP server so the model can stream
# status, text, tables, images, links, artifacts, and `done=True` to the frontend.
register_ui_tools(mcp)


def _clean_text(raw: str) -> str:
    noise_phrases = (
        "Copied to clipboard",
        "Failed to copy",
        "About this response",
        "0 files",
        "Show all Show less",
    )
    lines = [
        line for line in raw.splitlines()
        if not any(noise in line for noise in noise_phrases)
    ]
    return "\n".join(lines).strip()


def _fetch_and_parse_url(url: str, max_chars: int = 12000) -> Dict[str, Any]:
    resp = requests.get(url, headers=DEFAULT_HEADERS, timeout=15, stream=True)
    resp.raise_for_status()

    chunks = []
    total = 0
    for chunk in resp.iter_content(chunk_size=16384):
        if not chunk:
            continue
        chunks.append(chunk)
        total += len(chunk)
        if total >= MAX_DOWNLOAD_BYTES:
            break

    html = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")

    title = soup.title.get_text(strip=True) if soup.title else url

    for tag in soup(JUNK_TAGS):
        tag.decompose()
    for el in soup.select(JUNK_SELECTORS):
        el.decompose()

    main_node = soup.select_one(CONTENT_SELECTORS) or soup.body or soup
    blocks = []
    for tag in main_node.find_all(BLOCK_TAGS):
        txt = tag.get_text(" ", strip=True)
        if len(txt) >= 25:
            blocks.append(txt)

    content = "\n\n".join(blocks)
    if len(content) > max_chars:
        content = content[:max_chars] + "\n\n...[truncated]"

    return {
        "url": str(resp.url),
        "title": title,
        "content": content or "No readable text found on this page.",
    }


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
    """Search the web and return compact source-linked evidence for Hina to summarize."""
    res = await asyncio.to_thread(
        research_web,
        query,
        max_urls=3 if fast else 6,
        max_sources=max_sources,
        max_images=max_images,
        max_passages=3 if fast else 8,
        max_chars=2500 if fast else 8000,
        max_workers=4 if fast else 8,
        page_timeout=6.0 if fast else 10.0,
        searxng_timeout=6.0 if fast else 15.0,
        include_ai_mode=not fast,
        include_searxng_images=max_images > 0,
        use_cache=not fast,
        gl=gl,
        hl=hl,
        ai_user_data_dir=BASE_DIR / ".chrome_profile",
        output_dir=BASE_DIR / "search_data",
    )

    data = (
        json.loads(Path(res.json_path).read_text(encoding="utf-8"))
        if getattr(res, "json_path", None)
        else {}
    )
    links = []
    for s in data.get("sources", []):
        url = s.get("url", "").strip()
        if not url or "google.com/goto" in url:
            continue
        snippet = (
            s.get("snippet", "")
            .replace("[Highlight start]", "")
            .replace("[Highlight end]", "")
            .strip()
        )
        links.append({
            "title": s.get("title") or s.get("domain") or url,
            "url": url,
            "snippet": snippet,
        })

    images = [
        {
            "url": img["url"],
            "alt": img.get("alt") or "",
            "source_page": img.get("source_page") or "",
        }
        for img in data.get("images", [])
        if img.get("url")
    ]

    raw_summary = data.get("ai_answer") or data.get("text_data") or ""
    summary = _clean_text(raw_summary)

    payload = {
        "query": query,
        "summary": summary,
        "links": links,
        "images": images,
    }
    if not summary and not links and not images:
        payload["error"] = "The search providers returned no usable results. Check the web-search service and try again."
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
@track(name="read_website")
async def read_website(url: str, max_chars: int = 12000) -> str:
    """Fetch a specific webpage URL and extract its clean readable main text."""
    try:
        result = await asyncio.to_thread(_fetch_and_parse_url, url, max_chars)
        return json.dumps(result, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"url": url, "error": str(e)}, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
