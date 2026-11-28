"""Safe public webpage fetching, with a rendered-browser fallback for JavaScript sites."""

from __future__ import annotations

import ipaddress
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

PYTHON_DIR = Path(__file__).resolve().parents[2]
MCP_HELPER_DIR = Path(__file__).resolve().parents[1]
for import_root in (str(PYTHON_DIR), str(MCP_HELPER_DIR)):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from subhelper.scraper import (  # noqa: E402
    BLOCK_TAGS,
    CONTENT_SELECTORS,
    DEFAULT_HEADERS,
    JUNK_SELECTORS,
    JUNK_TAGS,
    MAX_DOWNLOAD_BYTES,
)


def clean_text(raw: str) -> str:
    noise_phrases = (
        "Copied to clipboard", "Failed to copy", "About this response", "0 files", "Show all Show less",
    )
    return "\n".join(
        line for line in raw.splitlines()
        if not any(noise in line for noise in noise_phrases)
    ).strip()


def _public_http_url(value: str) -> str:
    parsed = urlsplit(value if value.lower().startswith(("http://", "https://")) else f"https://{value}")
    host = (parsed.hostname or "").rstrip(".").casefold()
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        raise ValueError("Enter a public http or https website URL.")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Local network addresses cannot be read.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address and not address.is_global:
        raise ValueError("Local or private network addresses cannot be read.")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))


def _fetch_static(url: str, max_chars: int) -> dict[str, Any]:
    current = _public_http_url(url)
    resp = None
    for _ in range(5):
        resp = requests.get(current, headers=DEFAULT_HEADERS, timeout=15, stream=True, allow_redirects=False)
        if resp.status_code not in {301, 302, 303, 307, 308}:
            break
        location = resp.headers.get("Location")
        resp.close()
        if not location:
            raise requests.HTTPError("The page redirected without a destination.")
        current = _public_http_url(urljoin(current, location))
    if resp is None:
        raise requests.RequestException("No response from the website.")
    if resp.is_redirect:
        resp.close()
        raise requests.TooManyRedirects("The website redirected too many times.")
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
    for element in soup.select(JUNK_SELECTORS):
        element.decompose()
    main_node = soup.select_one(CONTENT_SELECTORS) or soup.body or soup
    blocks = [
        tag.get_text(" ", strip=True)
        for tag in main_node.find_all(BLOCK_TAGS)
        if len(tag.get_text(" ", strip=True)) >= 25
    ]
    content = "\n\n".join(blocks)
    if len(content) > max_chars:
        content = content[:max_chars] + "\n\n...[truncated]"
    return {"url": str(resp.url), "title": title, "content": content or "No readable text found on this page."}


def _fetch_rendered(url: str, max_chars: int) -> dict[str, Any]:
    from selenium import webdriver
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.chrome.options import Options

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1366,900")
    driver = webdriver.Chrome(options=options)
    try:
        driver.set_page_load_timeout(18)
        try:
            driver.get(_public_http_url(url))
        except TimeoutException:
            pass
        final_url = _public_http_url(driver.current_url)
        time.sleep(1.2)
        title, text = driver.execute_script(
            "return [document.title || '', document.body ? document.body.innerText : ''];"
        )
        content = clean_text(str(text or ""))[:max_chars]
        if not content:
            content = "No readable text was found after the page finished rendering."
        return {"url": final_url, "title": str(title or final_url)[:240], "content": content}
    finally:
        driver.quit()


def fetch_and_parse_url(url: str, max_chars: int = 12000) -> dict[str, Any]:
    normalized_url = _public_http_url(url)
    static_result = None
    static_error: Exception | None = None
    try:
        static_result = _fetch_static(normalized_url, max_chars)
    except Exception as error:
        static_error = error
    if static_result and len(str(static_result.get("content", ""))) >= 180:
        return static_result
    try:
        rendered = _fetch_rendered(normalized_url, max_chars)
        if len(str(rendered.get("content", ""))) >= 35 or not static_result:
            return rendered
    except Exception:
        if not static_result and static_error:
            raise static_error
    return static_result or {"url": normalized_url, "title": normalized_url, "content": "No readable text found."}
