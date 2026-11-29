"""Shape browser-search results into compact, directly usable evidence."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = value.replace("[Highlight start]", "").replace("[Highlight end]", "")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"/[^\s\"']+search_data/research-[^\s\"']+\.json", "", text)
    return text[:limit].strip()


def _is_failed_source(item: dict[str, Any]) -> bool:
    for key in ("status_code", "http_status", "status"):
        val = item.get(key)
        if isinstance(val, int) and val >= 400:
            return True
        if isinstance(val, str) and val.strip().isdigit() and int(val.strip()) >= 400:
            return True
    title = str(item.get("title") or "").strip().lower()
    snippet = str(item.get("snippet") or item.get("text") or "").strip().lower()
    if item.get("error") and not snippet:
        return True
    if re.match(r"^(?:404\b|page not found\b|not found\b|error 404\b)", title):
        return True
    return False


def _public_result_url(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    url = value.strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if "google.com/goto" in parsed.netloc.casefold():
        return ""
    return url[:1000]


def build_search_payload(query: str, data: dict[str, Any], *, max_sources: int = 8, max_images: int = 20) -> dict[str, Any]:
    """Keep source excerpts and page passages attached to their exact URLs."""
    links: list[dict[str, str]] = []
    source_by_url: dict[str, dict[str, str]] = {}
    seen_urls: set[str] = set()
    for source in data.get("sources", []) if isinstance(data.get("sources"), list) else []:
        if not isinstance(source, dict) or _is_failed_source(source):
            continue
        url = _public_result_url(source.get("url"))
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        link = {
            "title": _clean_text(source.get("title") or source.get("domain") or url, 200),
            "url": url,
            "snippet": _clean_text(source.get("snippet"), 700),
        }
        links.append(link)
        source_by_url[url] = link
        if len(links) >= max(1, min(12, max_sources)):
            break

    findings: list[dict[str, str]] = []
    seen_passages: set[tuple[str, str]] = set()
    for passage in data.get("top_passages", []) if isinstance(data.get("top_passages"), list) else []:
        if not isinstance(passage, dict) or _is_failed_source(passage):
            continue
        url = _public_result_url(passage.get("url"))
        text = _clean_text(passage.get("text"), 1600)
        title = _clean_text(passage.get("title") or source_by_url.get(url, {}).get("title") or url, 200)
        key = (url, text.casefold())
        if not url or len(text) < 60 or key in seen_passages:
            continue
        seen_passages.add(key)
        findings.append({"title": title, "url": url, "text": text})
        if len(findings) >= 8:
            break

    # Search snippets remain useful when scraping is blocked or a page is brief.
    for link in links:
        snippet = link.get("snippet", "")
        key = (link["url"], snippet.casefold())
        if len(findings) >= 8 or len(snippet) < 60 or key in seen_passages:
            continue
        seen_passages.add(key)
        findings.append({"title": link["title"], "url": link["url"], "text": snippet})

    # Only pass page text and snippets into the evidence summary. Search-engine
    # generated answers can be fluent but may mix claims from unrelated results.
    summary = "\n\n".join(
        f"{item['title']} ({item['url']}): {item['text']}" for item in findings[:5]
    )

    images = []
    if max_images > 0:
        for image in data.get("images", []) if isinstance(data.get("images"), list) else []:
            if not isinstance(image, dict):
                continue
            url = _public_result_url(image.get("url"))
            if not url:
                continue
            images.append({
                "url": url,
                "alt": _clean_text(image.get("alt"), 180),
                "source_page": _public_result_url(image.get("source_page")),
            })
            if len(images) >= min(50, max_images):
                break

    return {
        "query": query,
        "summary": summary,
        "findings": findings,
        "links": links,
        "images": images,
        "search_status": {
            "sources": len(links),
            "readable_excerpts": len(findings),
            "pages_with_excerpts": len({item["url"] for item in findings}),
        },
        "search_errors": {
            key: _clean_text(data.get(key), 300)
            for key in ("ai_mode_error", "searxng_error")
            if data.get(key)
        },
        "browser_search_errors": {
            str(key)[:60]: _clean_text(value, 240)
            for key, value in (data.get("browser_search_errors") or {}).items()
            if isinstance(key, str) and value
        } if isinstance(data.get("browser_search_errors"), dict) else {},
    }