import asyncio
import ipaddress
import json
import socket
import sys
from html.parser import HTMLParser
from dataclasses import asdict
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    from mcp.server.mcpserver import MCPServer as ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as ServerClass

PYTHON_DIR = Path(__file__).resolve().parent.parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from subhelper.image_helper import BingImageScraper  # noqa: E402

mcp = ServerClass("Image Search")


def _public_http_url(value: str) -> bool:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return False
    if parsed.port not in (None, 80, 443):
        return False
    try:
        addresses = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
        return bool(addresses) and all(ipaddress.ip_address(row[4][0]).is_global for row in addresses)
    except (OSError, ValueError):
        return False


class _ImageHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.images = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "meta" and attrs.get("property") in {"og:image", "og:image:url", "twitter:image"}:
            self.images.append((attrs.get("content", ""), attrs.get("property", "Page image")))
        elif tag in {"img", "source"}:
            alt = attrs.get("alt") or attrs.get("title") or "Page image"
            for key in ("src", "data-src", "data-original", "data-lazy-src", "data-image"):
                if attrs.get(key):
                    self.images.append((attrs[key], alt))
            for key in ("srcset", "data-srcset"):
                for candidate in (attrs.get(key) or "").split(","):
                    url = candidate.strip().split(" ", 1)[0]
                    if url:
                        self.images.append((url, alt))

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _public_http_url(newurl):
            raise HTTPError(newurl, code, "Redirect to a non-public address was blocked", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _scrape_site_images(url: str, max_results: int) -> str:
    if not _public_http_url(url):
        raise ValueError("Provide a public http(s) website URL; local and private-network addresses are blocked.")
    opener = build_opener(_SafeRedirect())
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; HinaImageScraper/1.0)"})
    with opener.open(request, timeout=15) as response:
        final_url = response.geturl()
        if not _public_http_url(final_url):
            raise ValueError("The page redirected to a non-public address and was blocked.")
        content_type = response.headers.get_content_type()
        if content_type not in {"text/html", "application/xhtml+xml"}:
            raise ValueError(f"The URL returned {content_type}, not an HTML page.")
        html = response.read(4_000_000).decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    parser = _ImageHTML()
    parser.feed(html)
    images, seen = [], set()
    for candidate, alt in parser.images:
        image_url = urljoin(final_url, candidate.strip())
        parsed = urlparse(image_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or image_url in seen:
            continue
        if any(ext in parsed.path.casefold() for ext in (".svg", ".ico")):
            continue
        seen.add(image_url)
        images.append({"url": image_url, "alt": alt[:180], "source_page_url": final_url})
        if len(images) >= max_results:
            break
    return json.dumps({"url": final_url, "title": parser.title.strip()[:200], "count": len(images), "images": images}, ensure_ascii=False)


def _search_images(
    query: str,
    max_results: int,
    safe_search: str,
) -> str:
    with BingImageScraper(headless=True, timeout=12) as scraper:
        results = scraper.search(
            query=query,
            max_results=max_results,
            safe_search=safe_search,
            retries=1,
        )
    images = [asdict(result) | {"provider": "bing"} for result in results]
    return json.dumps(
        {
            "query": query,
            "provider": "bing",
            "requested": max_results,
            "count": len(images),
            "complete": len(images) >= max_results,
            "images": images,
        },
        ensure_ascii=False,
    )


@mcp.tool()
async def search_images(
    query: str,
    max_results: int = 20,
    safe_search: Literal["Moderate", "Strict"] = "Moderate",
) -> str:
    """Search Bing Images, paging until the requested count is met or results are exhausted."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise ValueError("query must not be empty")
    if max_results < 1:
        raise ValueError("max_results must be a positive integer")

    return await asyncio.to_thread(
        _search_images,
        cleaned_query,
        max_results,
        safe_search,
    )


@mcp.tool()
async def scrape_images_from_url(url: str, max_results: int = 20) -> str:
    """Collect image URLs and alt text embedded in a specific public website page."""
    cleaned_url = (url or "").strip()
    if not cleaned_url or max_results < 1:
        raise ValueError("Provide a page URL and a positive max_results value.")
    return await asyncio.to_thread(_scrape_site_images, cleaned_url, max_results)


if __name__ == "__main__":
    mcp.run()
