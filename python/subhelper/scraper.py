"""
Unified Web Research Scraper Module
-----------------------------------
Combines:
  1. SearXNG multi-engine search -> concurrent page scraping -> boilerplate-stripped
     text, metadata, image extraction, and BM25 passage reranking.
  2. Google AI Mode (udm=50) via Selenium -> clean AI answer, follow-up questions,
     and `/goto?url=` citation resolution (with graceful fallback if blocked).

Requirements:
    pip install requests beautifulsoup4 selenium
    # Optional (recommended):
    pip install lxml undetected-chromedriver

Example:
    from web_scraper import research_web

    res = research_web(
        "who won midterms in us",
        max_urls=6,
        max_sources=8,
        max_images=5,
        gl="IN",
        hl="en",
    )
    print(res.text_data)       # Ready to pass directly to an LLM
    print(res.sources)         # Deduplicated source links & metadata
    print(res.images)          # Filtered image links
    print(res.json_path)       # Full JSON archive path
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from hashlib import sha1
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union
from urllib.parse import parse_qs, parse_qsl, quote_plus, urlencode, urljoin, urlparse, urlunparse

import requests
from bs4 import BeautifulSoup, FeatureNotFound, Tag
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

__all__ = [
    "ImageItem",
    "SourceItem",
    "PassageItem",
    "ResearchResult",
    "GoogleBlockedError",
    "GoogleAIModeScraper",
    "SeleniumSearchScraper",
    "research_web",
]

# --------------------------------------------------------------------------- #
# Configuration & Constants
# --------------------------------------------------------------------------- #

DEFAULT_SEARXNG_URL = os.getenv("SEARXNG_URL", "http://localhost:8080/search")
DEFAULT_ENGINES = "google,bing,duckduckgo,brave,startpage,wikipedia,github,stackoverflow"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
    "Accept-Language": "en-US,en;q=0.9",
}

RRF_K = 60
MAX_DOWNLOAD_BYTES = 2_000_000
CACHE_TTL_SECONDS = 24 * 3600
PER_DOMAIN_CONCURRENCY = 2

SKIP_EXTENSIONS = (
    ".pdf", ".zip", ".gz", ".tar", ".rar", ".7z", ".exe", ".dmg", ".mp3", ".mp4",
    ".avi", ".mov", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".xls", ".xlsx",
    ".ppt", ".pptx", ".doc", ".docx",
)
BLOCKED_DOMAINS = {"pinterest.com", "facebook.com", "instagram.com", "tiktok.com"}
TRACKING_PARAMS = {"fbclid", "gclid", "msclkid", "ref", "ref_src", "mc_cid", "mc_eid", "igshid"}

JUNK_TAGS = ["script", "style", "noscript", "svg", "iframe", "canvas", "template", "form"]
JUNK_SELECTORS = (
    "nav, footer, aside, [role=navigation], [role=banner], [role=contentinfo], "
    ".sidebar, .advert, .ads, .ad, .cookie, .cookies, #cookie-banner, .comments, "
    "#comments, .share, .social, .newsletter, .related, .breadcrumb"
)
CONTENT_SELECTORS = (
    "article, main, [role=main], #content, #main, .content, .post, .entry-content, .post-content"
)
BLOCK_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote", "td", "dd"]
NESTING_TAGS = {"li", "td", "blockquote", "dd"}
HEADINGS = {"h1", "h2", "h3", "h4"}
MIN_LINE_CHARS = 25

IMAGE_JUNK_RE = re.compile(
    r"(1x1|pixel|spacer|beacon|analytics|doubleclick|adservice|favicon|sprite|blank\.gif|logo-small)",
    re.IGNORECASE,
)

_BOT_CHALLENGE_RE = re.compile(
    r"(?:just a moment\.\.\.|attention required!\s*\|\s*cloudflare|"
    r"enable javascript and cookies to continue|"
    r"checking (?:your browser|if the site connection is secure)|"
    r"verify you are human|cloudflare ray id|"
    r"please complete the security check|"
    r"ddos protection by cloudflare|cf-browser-verification)",
    re.IGNORECASE,
)

STOPWORDS = set(
    "a an and are as at be by for from has have how in is it of on or that the this to was "
    "what when where which who why will with you your i we they not can do does did".split()
)

GOOGLE_DOMAIN_RE = re.compile(
    r"^(?:[^.]+\.)*google\.(?:com|co\.[a-z]{2}|com\.[a-z]{2}|[a-z]{2,3})$",
    re.IGNORECASE,
)

UI_NOISE_PATTERNS = [
    re.compile(r"^open sidebar$", re.IGNORECASE),
    re.compile(r"^new thread$", re.IGNORECASE),
    re.compile(r"^manage ai mode", re.IGNORECASE),
    re.compile(r"^see your search history", re.IGNORECASE),
    re.compile(r"^connected content apps", re.IGNORECASE),
    re.compile(r"^ai mode reply for ", re.IGNORECASE),
    re.compile(r"^ai can make mistakes", re.IGNORECASE),
    re.compile(r"^(good|bad) response$", re.IGNORECASE),
    re.compile(r"^more about this response$", re.IGNORECASE),
    re.compile(r"^(copied|copy|edit|share|submit|clear|save)$", re.IGNORECASE),
    re.compile(r"^failed to copy to clipboard", re.IGNORECASE),
    re.compile(r"^transcribing\.\.\.", re.IGNORECASE),
    re.compile(r"^add files, tools, and select a model", re.IGNORECASE),
    re.compile(r"^(microphone|stop|send)$", re.IGNORECASE),
    re.compile(r"^thanks for letting us know$", re.IGNORECASE),
    re.compile(r"^google may use account and system data", re.IGNORECASE),
    re.compile(r"^a copy of this chat", re.IGNORECASE),
]


# --------------------------------------------------------------------------- #
# Data Models
# --------------------------------------------------------------------------- #

@dataclass
class ImageItem:
    url: str
    alt: str = ""
    source_page: str = ""
    domain: str = ""
    origin: str = "page"  # "page" | "searxng"


@dataclass
class SourceItem:
    title: str
    url: str
    domain: str = ""
    snippet: str = ""
    origin: str = "web"  # "ai_mode" | "web" | "both"
    score: float = 0.0
    engines: List[str] = field(default_factory=list)


@dataclass
class PassageItem:
    url: str
    title: str
    text: str
    bm25: float = 0.0


@dataclass
class ResearchResult:
    id: str
    query: str
    text_data: str
    ai_answer: str = ""
    ai_mode_url: str = ""
    ai_mode_error: Optional[str] = None
    searxng_error: Optional[str] = None
    browser_search_errors: Dict[str, str] = field(default_factory=dict)
    sources: List[SourceItem] = field(default_factory=list)
    images: List[ImageItem] = field(default_factory=list)
    top_passages: List[PassageItem] = field(default_factory=list)
    follow_up_questions: List[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    json_path: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)


class GoogleBlockedError(RuntimeError):
    """Raised when Google serves a /sorry/ CAPTCHA or bot-challenge page."""


# --------------------------------------------------------------------------- #
# HTTP & URL Helpers
# --------------------------------------------------------------------------- #

def make_session(pool_size: int = 32) -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=2,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=pool_size, pool_maxsize=pool_size)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(DEFAULT_HEADERS)
    return session


SESSION = make_session()
_domain_locks: dict[str, threading.Semaphore] = {}
_domain_locks_guard = threading.Lock()


def _domain_semaphore(domain: str) -> threading.Semaphore:
    with _domain_locks_guard:
        return _domain_locks.setdefault(domain, threading.Semaphore(PER_DOMAIN_CONCURRENCY))


def normalize_url(url: str) -> str:
    try:
        p = urlparse(url.strip())
    except ValueError:
        return url
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    path = p.path.rstrip("/") or "/"
    return urlunparse((p.scheme.lower(), host, path, "", urlencode(query), ""))


def domain_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def is_scrapable(url: str) -> bool:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return False
    if p.path.lower().endswith(SKIP_EXTENSIONS):
        return False
    d = domain_of(url)
    return not any(d == b or d.endswith("." + b) for b in BLOCKED_DOMAINS)


def _make_soup(content: bytes) -> BeautifulSoup:
    try:
        return BeautifulSoup(content, "lxml")
    except FeatureNotFound:
        return BeautifulSoup(content, "html.parser")


def _is_bot_challenge(title: str, text: str) -> bool:
    combined = f"{title}\n{text[:2500]}".strip()
    if not combined:
        return False
    return bool(_BOT_CHALLENGE_RE.search(combined))


# --------------------------------------------------------------------------- #
# SearXNG Search + Page & Image Scraping
# --------------------------------------------------------------------------- #

def search_searxng(
    query: str,
    *,
    searxng_url: str = DEFAULT_SEARXNG_URL,
    limit: int = 10,
    max_pages: int = 2,
    engines: str = DEFAULT_ENGINES,
    categories: str = "general",
    language: str = "en",
    timeout: float = 15.0,
    time_range: Optional[str] = None,
    max_per_domain: int = 2,
) -> List[Dict[str, Any]]:
    """Query SearXNG, merge duplicates via RRF, and diversify domains."""
    merged: Dict[str, Dict[str, Any]] = {}
    position = 0

    for page in range(1, max_pages + 1):
        params: Dict[str, Any] = {
            "q": query,
            "format": "json",
            "pageno": page,
            "engines": engines,
            "categories": categories,
            "language": language,
        }
        if time_range:
            params["time_range"] = time_range

        resp = SESSION.get(searxng_url, params=params, timeout=timeout)
        resp.raise_for_status()
        batch = resp.json().get("results", [])
        if not batch:
            break

        for item in batch:
            url = (item.get("url") or "").strip()
            if not url:
                continue
            if categories == "general" and not is_scrapable(url):
                continue

            position += 1
            key = normalize_url(url)
            engines_hit = item.get("engines") or [item.get("engine") or ""]
            snippet = (item.get("content") or "").strip()
            img_src = (item.get("img_src") or "").strip()

            entry = merged.get(key)
            if entry is None:
                entry = merged[key] = {
                    "title": (item.get("title") or "").strip(),
                    "url": url,
                    "img_src": img_src,
                    "snippet": snippet,
                    "engines": set(),
                    "score": 0.0,
                }
            entry["engines"].update(e for e in engines_hit if e)
            if len(snippet) > len(entry["snippet"]):
                entry["snippet"] = snippet
            if img_src and not entry["img_src"]:
                entry["img_src"] = img_src
            entry["score"] += len(engines_hit) / (RRF_K + position)

    ranked = sorted(merged.values(), key=lambda e: e["score"], reverse=True)
    picked, overflow, per_domain = [], [], Counter()
    for e in ranked:
        d = domain_of(e["url"])
        if per_domain[d] < max_per_domain:
            per_domain[d] += 1
            picked.append(e)
        else:
            overflow.append(e)

    final = (picked + overflow)[:limit]
    for e in final:
        e["engines"] = sorted(e["engines"])
    return final


def _merge_web_search_results(
    query: str,
    result_sets: list[tuple[str, list[dict[str, Any]]]],
    limit: int,
) -> list[dict[str, Any]]:
    """Merge independent search providers, drop off-topic rows, and diversify domains."""
    merged: dict[str, dict[str, Any]] = {}
    for provider, batch in result_sets:
        for rank, item in enumerate(batch, start=1):
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("snippet") or "").strip()
            if not url or not title or not is_scrapable(url):
                continue
            if not SeleniumSearchScraper._relevant(query, title, snippet):
                continue
            key = normalize_url(url)
            row = merged.get(key)
            if row is None:
                row = merged[key] = {
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "engines": set(),
                    "score": 0.0,
                }
            engines = item.get("engines") or [provider]
            row["engines"].update(engine for engine in engines if engine)
            if len(snippet) > len(row["snippet"]):
                row["snippet"] = snippet
            if not row["title"] or len(title) > len(row["title"]):
                row["title"] = title
            provider_score = item.get("score")
            row["score"] += float(provider_score) if isinstance(provider_score, (int, float)) else 1.0 / (RRF_K + rank)

    ranked = sorted(merged.values(), key=lambda item: item["score"], reverse=True)
    selected: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    domain_counts: Counter[str] = Counter()
    for item in ranked:
        domain = domain_of(item["url"])
        if domain_counts[domain] < 2:
            domain_counts[domain] += 1
            selected.append(item)
        else:
            deferred.append(item)
    result = (selected + deferred)[:max(1, min(20, limit))]
    for item in result:
        item["engines"] = sorted(item["engines"])
    return result


def _is_valid_image_url(url: str, width: Optional[str] = None, height: Optional[str] = None) -> bool:
    if not url or url.startswith("data:") or url.lower().endswith(".svg"):
        return False
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        return False
    if IMAGE_JUNK_RE.search(url):
        return False
    for dim in (width, height):
        if dim and dim.isdigit() and int(dim) < 80:
            return False
    return True


def extract_images_from_soup(
    soup: BeautifulSoup,
    base_url: str,
    max_per_page: int = 8,
) -> List[ImageItem]:
    """Extract clean content image URLs (og:image, twitter:image, <img>) from a page."""
    images: List[ImageItem] = []
    seen: Set[str] = set()

    def _add(raw_url: str, alt: str = "", w: Optional[str] = None, h: Optional[str] = None) -> None:
        if len(images) >= max_per_page or not raw_url:
            return
        abs_url = urljoin(base_url, raw_url.strip())
        if not _is_valid_image_url(abs_url, w, h):
            return
        norm = normalize_url(abs_url)
        if norm in seen:
            return
        seen.add(norm)
        images.append(
            ImageItem(
                url=abs_url,
                alt=alt.strip(),
                source_page=base_url,
                domain=domain_of(abs_url),
                origin="page",
            )
        )

    for prop in ("og:image", "twitter:image"):
        tag = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        if tag and tag.get("content"):
            _add(str(tag["content"]))

    for img in soup.find_all("img"):
        src = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-original")
            or ""
        )
        if not src and img.get("srcset"):
            src = str(img["srcset"]).split(",")[0].strip().split(" ")[0]
        _add(
            str(src),
            alt=str(img.get("alt") or ""),
            w=str(img.get("width") or ""),
            h=str(img.get("height") or ""),
        )

    return images


def extract_main_text(soup: BeautifulSoup) -> str:
    """Boilerplate-stripped, paragraph-preserving text of the page's main content."""
    for tag in soup(JUNK_TAGS):
        tag.decompose()
    for tag in soup.select(JUNK_SELECTORS):
        try:
            tag.decompose()
        except Exception:
            pass

    candidates = soup.select(CONTENT_SELECTORS)
    root = max(candidates, key=lambda t: len(t.get_text(strip=True)), default=None)
    if root is None or len(root.get_text(strip=True)) < 300:
        root = soup.body or soup

    lines: List[str] = []
    seen: Set[str] = set()
    for el in root.find_all(BLOCK_TAGS):
        if el.name in NESTING_TAGS and el.find(BLOCK_TAGS):
            continue
        text = " ".join(el.get_text(" ", strip=True).split())
        if not text or text in seen:
            continue
        if el.name in HEADINGS:
            text = "# " + text
        elif el.name != "pre" and len(text) < MIN_LINE_CHARS:
            continue
        seen.add(text)
        lines.append(text)

    result = "\n".join(lines)
    if len(result) < 200:
        result = " ".join((soup.body or soup).get_text(" ", strip=True).split())
    return result


def scrape_page(
    url: str,
    max_chars: int = 8000,
    timeout: float = 10.0,
    cache_dir: Optional[Path] = None,
    max_images_per_page: int = 8,
) -> Dict[str, Any]:
    """Fetch a URL and return cleaned text, metadata, and extracted images. Never raises."""
    blank: Dict[str, Any] = {
        "url": url,
        "final_url": url,
        "status_code": None,
        "page_title": "",
        "text": "",
        "images": [],
        "error": None,
    }

    cache_file = (
        cache_dir / f"{sha1(normalize_url(url).encode()).hexdigest()}.json"
        if cache_dir
        else None
    )
    if cache_file and cache_file.exists() and (time.time() - cache_file.stat().st_mtime < CACHE_TTL_SECONDS):
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if _is_bot_challenge(str(cached.get("page_title") or ""), str(cached.get("text") or "")):
                cache_file.unlink(missing_ok=True)
            else:
                cached["text"] = cached["text"][:max_chars]
                return cached
        except (OSError, ValueError, KeyError):
            pass

    sem = _domain_semaphore(domain_of(url))
    try:
        with sem:
            resp = SESSION.get(url, timeout=(5, timeout), stream=True, allow_redirects=True)
            try:
                resp.raise_for_status()
                ctype = resp.headers.get("Content-Type", "").lower()
                if ctype and not any(t in ctype for t in ("html", "xml", "text/plain")):
                    return {**blank, "status_code": resp.status_code, "error": f"unsupported content-type: {ctype}"}
                body = bytearray()
                for chunk in resp.iter_content(16384):
                    body.extend(chunk)
                    if len(body) >= MAX_DOWNLOAD_BYTES:
                        break
                status, final_url = resp.status_code, resp.url
            finally:
                resp.close()

        if "text/plain" in ctype:
            text = " ".join(bytes(body).decode("utf-8", "replace").split())
            title = domain_of(final_url)
            images: List[Dict[str, Any]] = []
        else:
            soup = _make_soup(bytes(body))
            title = soup.title.get_text(" ", strip=True) if soup.title else domain_of(final_url)
            images = [asdict(im) for im in extract_images_from_soup(soup, final_url, max_images_per_page)]
            text = extract_main_text(soup)

        if _is_bot_challenge(title, text):
            return {
                **blank,
                "final_url": final_url,
                "status_code": status,
                "error": "Blocked by bot verification",
            }

        result = {
            **blank,
            "final_url": final_url,
            "status_code": status,
            "page_title": title,
            "text": text,
            "images": images,
        }
        if cache_file:
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
        result["text"] = text[:max_chars]
        return result
    except Exception as exc:
        return {**blank, "error": f"{type(exc).__name__}: {exc}"}


# --------------------------------------------------------------------------- #
# Chunking & BM25 Reranking
# --------------------------------------------------------------------------- #

def tokenize(text: str) -> List[str]:
    return [t for t in re.findall(r"\w+", text.lower()) if t not in STOPWORDS and len(t) > 1]


def chunk_text(text: str, target_words: int = 160, overlap_words: int = 30) -> List[str]:
    chunks, current, count = [], [], 0
    for para in text.split("\n"):
        words = para.split()
        if not words:
            continue
        if count + len(words) > target_words and current:
            chunks.append(" ".join(current))
            tail = " ".join(current).split()[-overlap_words:]
            current, count = [" ".join(tail)], len(tail)
        current.append(para)
        count += len(words)
    if current:
        chunks.append(" ".join(current))
    return [c for c in chunks if len(c.split()) >= 15]


def bm25_rank(query: str, chunks: List[PassageItem], k1: float = 1.5, b: float = 0.75) -> List[PassageItem]:
    q_terms = list(dict.fromkeys(tokenize(query)))
    if not chunks or not q_terms:
        return chunks
    docs = [tokenize(c.text) for c in chunks]
    n = len(docs)
    avg_len = sum(len(d) for d in docs) / n or 1.0
    df = Counter(t for d in docs for t in set(d))
    for chunk, doc in zip(chunks, docs):
        tf, dl, score = Counter(doc), len(doc), 0.0
        for t in q_terms:
            if t not in tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * dl / avg_len))
        chunk.bm25 = round(score, 4)
    return sorted(chunks, key=lambda c: c.bm25, reverse=True)


# --------------------------------------------------------------------------- #
# Google AI Mode (Selenium) Scraper
# --------------------------------------------------------------------------- #

class GoogleAIModeScraper:
    """Selenium-based scraper for Google AI Mode (udm=50)."""

    BASE_URL = "https://www.google.com/search"
    ANSWER_READY_SELECTOR = 'button[aria-label="Good response"], button[aria-label="Thumbs up"]'

    def __init__(
        self,
        headless: bool = True,
        timeout: int = 30,
        proxy: Optional[str] = None,
        user_data_dir: Optional[str] = None,
        use_undetected: bool = True,
    ) -> None:
        self.headless = headless
        self.timeout = timeout
        self.proxy = proxy
        self.user_data_dir = user_data_dir
        self.use_undetected = use_undetected
        self.driver: Any = None

    def __enter__(self) -> "GoogleAIModeScraper":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @staticmethod
    def build_ai_mode_url(query: str, hl: str = "en", gl: str = "US") -> str:
        return f"{GoogleAIModeScraper.BASE_URL}?q={quote_plus(query)}&udm=50&hl={hl}&gl={gl}"

    def start(self) -> None:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options

        if self.use_undetected:
            try:
                import undetected_chromedriver as uc  # type: ignore

                uc_options = uc.ChromeOptions()
                if self.headless:
                    uc_options.add_argument("--headless=new")
                if self.proxy:
                    uc_options.add_argument(f"--proxy-server={self.proxy}")
                if self.user_data_dir:
                    uc_options.add_argument(f"--user-data-dir={self.user_data_dir}")
                uc_options.add_argument("--window-size=1366,900")
                self.driver = uc.Chrome(options=uc_options)
                return
            except ImportError:
                logger.debug("undetected-chromedriver not installed; using standard Selenium.")

        options = Options()
        if self.headless:
            options.add_argument("--headless=new")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--window-size=1366,900")
        options.add_argument(f"--user-agent={DEFAULT_HEADERS['User-Agent']}")
        if self.proxy:
            options.add_argument(f"--proxy-server={self.proxy}")
        if self.user_data_dir:
            options.add_argument(f"--user-data-dir={self.user_data_dir}")

        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        self.driver = webdriver.Chrome(options=options)
        self.driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
        )

    def close(self) -> None:
        if self.driver is not None:
            try:
                self.driver.quit()
            except Exception:
                pass
            finally:
                self.driver = None

    def _dismiss_consent_if_present(self) -> None:
        from selenium.common.exceptions import WebDriverException
        from selenium.webdriver.common.by import By

        for xpath in (
            "//button[.//div[contains(text(), 'Reject all')]]",
            "//button[contains(., 'Reject all')]",
            "//button[contains(., 'Accept all')]",
        ):
            buttons = self.driver.find_elements(By.XPATH, xpath)
            if buttons:
                try:
                    buttons[0].click()
                    time.sleep(1.0)
                    return
                except WebDriverException:
                    continue

    def _check_for_block(self) -> None:
        current_url = self.driver.current_url
        page_text = self.driver.page_source.lower()
        if "/sorry/" in current_url or "unusual traffic from your computer" in page_text:
            raise GoogleBlockedError(
                f"Google triggered /sorry/ CAPTCHA at {current_url}. "
                "Pass user_data_dir, use_undetected=True, headless=False, or a residential proxy."
            )

    def _wait_for_ai_response(self) -> None:
        from selenium.common.exceptions import TimeoutException
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        wait = WebDriverWait(self.driver, self.timeout)
        try:
            wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, self.ANSWER_READY_SELECTOR)))
            time.sleep(random.uniform(0.8, 1.5))
        except TimeoutException:
            self._check_for_block()
            deadline = time.time() + 10.0
            prev_len = -1
            while time.time() < deadline:
                body = self.driver.find_elements(By.CSS_SELECTOR, "main, #rcnt, #center_col")
                curr_len = len(body[0].text) if body else len(self.driver.page_source)
                if curr_len > 100 and curr_len == prev_len:
                    return
                prev_len = curr_len
                time.sleep(0.75)

    @staticmethod
    def _is_ui_noise(text: str) -> bool:
        cleaned = text.strip()
        if not cleaned or len(cleaned) < 4:
            return True
        return any(pat.search(cleaned) for pat in UI_NOISE_PATTERNS)

    @staticmethod
    def _is_google_url(url: str) -> bool:
        if "/goto?url=" in url:
            return False
        netloc = urlparse(url).netloc.split(":")[0]
        return bool(GOOGLE_DOMAIN_RE.match(netloc))

    @staticmethod
    def _clean_block_text(el: Tag) -> str:
        text = " ".join(el.get_text(" ", strip=True).split())
        return re.sub(r"\s+([.,;:!?])", r"\1", text).strip()

    @staticmethod
    def parse_ai_mode_html(html: str, query: str, page_url: str) -> Dict[str, Any]:
        soup = BeautifulSoup(html, "html.parser")
        container = (
            soup.select_one('[role="main"]')
            or soup.select_one("main")
            or soup.select_one("#center_col")
            or soup.body
        )

        # 1. Extract cited sources before decomposing
        raw_sources: Dict[str, SourceItem] = {}
        for anchor in soup.find_all("a", href=True):
            href = anchor["href"]
            is_goto = "/goto?url=" in href
            is_external = href.startswith("http") and not GoogleAIModeScraper._is_google_url(href)
            if not (is_goto or is_external):
                continue

            full_url = urljoin("https://www.google.com", href) if is_goto else href
            title = " ".join(anchor.get_text(" ", strip=True).split()) or anchor.get("aria-label", "").strip()
            if not title or GoogleAIModeScraper._is_ui_noise(title):
                continue

            snippet = ""
            if anchor.find_parent(["p", "li"]) is None:
                parent = anchor.find_parent(["div", "article"])
                if parent and not parent.find(["p", "ul", "ol"]):
                    parent_text = GoogleAIModeScraper._clean_block_text(parent)
                    if parent_text and parent_text != title:
                        trimmed = parent_text[len(title) :].strip(" ·-\n") if parent_text.startswith(title) else parent_text
                        if 15 <= len(trimmed) <= 450:
                            snippet = trimmed

            existing = raw_sources.get(full_url)
            if existing is None or (not existing.snippet and snippet):
                raw_sources[full_url] = SourceItem(title=title, url=full_url, snippet=snippet, origin="ai_mode")

        # 2. Extract clean AI answer text
        answer_text = ""
        if container:
            for tag in container.select(
                "script, style, noscript, svg, nav, footer, form, "
                '[role="navigation"], [role="dialog"], button[aria-label*="response"]'
            ):
                tag.decompose()

            block_tags = {"p", "li", "h1", "h2", "h3", "h4", "blockquote", "pre", "div"}
            leaf_blocks: List[str] = []
            seen: Set[str] = set()
            for el in container.find_all(list(block_tags)):
                if el.name == "div" and el.find(list(block_tags)):
                    continue
                text = GoogleAIModeScraper._clean_block_text(el)
                if not text or text in seen:
                    continue
                if el.name == "li" and not text.startswith(("- ", "• ", "* ")):
                    text = f"- {text}"
                seen.add(text)
                leaf_blocks.append(text)

            start_idx, end_idx = 0, len(leaf_blocks)
            query_norm = " ".join(query.lower().split())
            for i, blk in enumerate(leaf_blocks):
                low = blk.lower()
                if low.startswith("ai mode reply for "):
                    start_idx = i + 1
                elif low == query_norm and i < len(leaf_blocks) // 2:
                    start_idx = max(start_idx, i + 1)
                elif low.startswith("ai can make mistakes") and i > start_idx:
                    end_idx = i
                    break

            cleaned_lines = [
                blk
                for blk in leaf_blocks[start_idx:end_idx]
                if not GoogleAIModeScraper._is_ui_noise(blk)
                and not re.match(r"^[^.]{2,40}\s*\(\.[a-z]{2,6}\)$", blk, re.IGNORECASE)
            ]
            answer_text = "\n\n".join(cleaned_lines).strip()

        # 3. Extract follow-up questions
        follow_ups: List[str] = []
        for btn in soup.select('button, [role="button"]'):
            label = " ".join(btn.get_text(" ", strip=True).split())
            if label.endswith("?") and 12 < len(label) < 160 and not GoogleAIModeScraper._is_ui_noise(label):
                if label not in follow_ups:
                    follow_ups.append(label)

        return {
            "answer": answer_text,
            "url": page_url,
            "sources": list(raw_sources.values()),
            "follow_up_questions": follow_ups,
        }

    @staticmethod
    def resolve_goto_urls(sources: List[SourceItem], timeout: int = 8) -> List[SourceItem]:
        deduped: Dict[str, SourceItem] = {}
        for src in sources:
            resolved = src.url
            if "/goto?url=" in src.url:
                try:
                    resp = SESSION.get(src.url, allow_redirects=True, timeout=timeout)
                    resolved = resp.url
                except requests.RequestException:
                    pass
            src.url = resolved
            src.domain = domain_of(resolved)
            key = normalize_url(resolved)
            existing = deduped.get(key)
            if existing is None or (not existing.snippet and src.snippet):
                deduped[key] = src
        return list(deduped.values())

    def scrape(self, query: str, hl: str = "en", gl: str = "US", resolve_urls: bool = True) -> Dict[str, Any]:
        if self.driver is None:
            raise RuntimeError("Driver not started.")
        target_url = self.build_ai_mode_url(query=query, hl=hl, gl=gl)
        self.driver.get(target_url)
        self._dismiss_consent_if_present()
        self._check_for_block()
        self._wait_for_ai_response()

        parsed = self.parse_ai_mode_html(self.driver.page_source, query, self.driver.current_url)
        if resolve_urls and parsed["sources"]:
            parsed["sources"] = self.resolve_goto_urls(parsed["sources"])
        return parsed


class SeleniumSearchScraper:
    """Collect ordinary result links from Bing or DuckDuckGo in an isolated browser."""

    ENGINE_SPECS = {
        "bing": {
            "url": "https://www.bing.com/search?q={query}&setlang={hl}&cc={gl}",
            "wait_selector": "li.b_algo",
        },
        "duckduckgo": {
            "url": "https://html.duckduckgo.com/html/?q={query}&kl={gl}-{hl}",
            "wait_selector": ".result",
        },
    }

    def __init__(self, engine: str, timeout: int = 14) -> None:
        if engine not in self.ENGINE_SPECS:
            raise ValueError("Choose Bing or DuckDuckGo.")
        self.engine = engine
        self.timeout = timeout
        self.last_error = ""

    @staticmethod
    def _resolved_url(href: str) -> str:
        parsed = urlparse(href)
        if parsed.hostname and parsed.hostname.endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
            target = parse_qs(parsed.query).get("uddg", [""])[0]
            return target or href
        return href

    @staticmethod
    def _query_terms(query: str) -> list[str]:
        normalized_query = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", query.casefold())
        terms = [term for term in tokenize(normalized_query) if term not in STOPWORDS and term not in {"online", "search", "web"}]
        if re.search(r"\b(?:thought|think|opinion|opinions|reaction|reactions|people|fans|players)\b", query, re.I):
            terms.extend(("reception", "reaction", "review", "community"))
        return list(dict.fromkeys(terms))

    @classmethod
    def _relevant(cls, query: str, title: str, snippet: str) -> bool:
        terms = cls._query_terms(query)
        if not terms:
            return True
        searchable = f"{title} {snippet}"
        wants_opinions = bool(re.search(
            r"\b(?:thought|think|opinion|opinions|reaction|reactions|reception|reviews?|fans?|players?)\b",
            query,
            re.I,
        ))
        if wants_opinions and not re.search(
            r"\b(?:review|reception|reaction|discussion|player|fan|community|audience|critic|impressions?)\w*\b",
            searchable,
            re.I,
        ):
            return False
        normalized_searchable = re.sub(
            r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", searchable.casefold()
        )
        haystack = set(tokenize(normalized_searchable))
        hits = sum(term in haystack for term in terms)
        required = 1 if len(terms) <= 2 else 2
        return hits >= required

    def _parse_results(self, html: str, query: str, limit: int) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        if self.engine == "bing":
            containers = soup.select("li.b_algo")
            for container in containers:
                anchor = container.select_one("h2 a[href]")
                if not anchor:
                    continue
                url = self._resolved_url(str(anchor.get("href") or "").strip())
                title = " ".join(anchor.get_text(" ", strip=True).split())
                snippet_node = container.select_one(".b_caption p, .b_algoSlug, p")
                snippet = " ".join(snippet_node.get_text(" ", strip=True).split()) if snippet_node else ""
                self._append_result(results, seen, query, url, title, snippet, limit)
        else:
            for anchor in soup.select("a.result__a[href]"):
                container = anchor.find_parent(class_=re.compile(r"result")) or anchor.parent
                snippet_node = container.select_one(".result__snippet") if container else None
                snippet = " ".join(snippet_node.get_text(" ", strip=True).split()) if snippet_node else ""
                url = self._resolved_url(str(anchor.get("href") or "").strip())
                title = " ".join(anchor.get_text(" ", strip=True).split())
                self._append_result(results, seen, query, url, title, snippet, limit)
        for rank, result in enumerate(results, start=1):
            result["score"] = 1.0 / (RRF_K + rank)
        return results

    def _append_result(
        self,
        results: list[dict[str, Any]],
        seen: set[str],
        query: str,
        url: str,
        title: str,
        snippet: str,
        limit: int,
    ) -> None:
        if len(results) >= limit:
            return
        if not url or not title or not is_scrapable(url) or not self._relevant(query, title, snippet):
            return
        domain = domain_of(url)
        if domain in {"bing.com", "duckduckgo.com", "google.com", "brave.com", "search.brave.com"}:
            return
        key = normalize_url(url)
        if key in seen:
            return
        seen.add(key)
        results.append({
            "title": title[:240], "url": url, "snippet": snippet[:700],
            "engines": [self.engine], "score": 0.0,
        })
        if len(results) >= limit:
            return

    def search(self, query: str, *, limit: int = 8, hl: str = "en", gl: str = "IN") -> list[dict[str, Any]]:
        from selenium import webdriver
        from selenium.common.exceptions import TimeoutException, WebDriverException
        from selenium.webdriver.chrome.options import Options
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        spec = self.ENGINE_SPECS[self.engine]
        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--window-size=1440,1000")
        options.add_argument(f"--user-agent={DEFAULT_HEADERS['User-Agent']}")
        driver = None
        try:
            driver = webdriver.Chrome(options=options)
            driver.set_page_load_timeout(self.timeout)
            try:
                driver.get(spec["url"].format(query=quote_plus(query), hl=hl, gl=gl.lower()))
            except TimeoutException:
                pass
            try:
                WebDriverWait(driver, min(self.timeout, 8)).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, spec["wait_selector"]))
                )
            except TimeoutException:
                pass
            return self._parse_results(driver.page_source, query, max(1, min(12, limit)))
        except (WebDriverException, OSError) as error:
            self.last_error = f"{type(error).__name__}: {error}"[:300]
            logger.info("%s Selenium search failed: %s", self.engine, error)
            return []
        finally:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:
                    pass


# --------------------------------------------------------------------------- #
# Unified One-Call Orchestrator
# --------------------------------------------------------------------------- #

def research_web(
    query: str,
    *,
    max_urls: int = 10,
    max_sources: int = 12,
    max_images: int = 10,
    max_passages: int = 10,
    max_chars: int = 8000,
    max_workers: int = 8,
    page_timeout: float = 10.0,
    searxng_timeout: float = 15.0,
    include_ai_mode: bool = True,
    include_searxng: bool = True,
    include_searxng_images: bool = True,
    searxng_url: str = DEFAULT_SEARXNG_URL,
    engines: str = DEFAULT_ENGINES,
    time_range: Optional[str] = None,
    gl: str = "US",
    hl: str = "en",
    ai_headless: bool = True,
    ai_undetected: bool = True,
    ai_user_data_dir: Optional[Union[str, Path]] = None,
    ai_proxy: Optional[str] = None,
    use_cache: bool = True,
    output_dir: Union[str, Path] = "./search_data",
) -> ResearchResult:
    """
    Run unified web research (three parallel browser searches + SearXNG scraping + BM25)
    in one call, save `research-<uuid>.json`, and return a `ResearchResult`.

    Key capacity parameters:
        max_urls     : Max web search URLs from SearXNG to fetch and scrape.
        max_sources  : Max total deduplicated source links (AI Mode + web) to return.
        max_images   : Max deduplicated image links to return.
        max_passages : Max BM25-ranked text passages to include.
    """
    started = time.monotonic()
    run_id = uuid.uuid4().hex
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "_cache" if use_cache else None

    ai_data: Dict[str, Any] = {"answer": "", "url": "", "sources": [], "follow_up_questions": []}
    ai_error: Optional[str] = None
    searx_items: List[Dict[str, Any]] = []
    searx_img_items: List[Dict[str, Any]] = []
    searx_error: Optional[str] = None
    bing_items: List[Dict[str, Any]] = []
    duckduckgo_items: List[Dict[str, Any]] = []
    browser_search_errors: Dict[str, str] = {}

    def _run_ai() -> None:
        nonlocal ai_data, ai_error
        try:
            with GoogleAIModeScraper(
                headless=ai_headless,
                proxy=ai_proxy,
                user_data_dir=str(ai_user_data_dir) if ai_user_data_dir else None,
                use_undetected=ai_undetected,
            ) as scraper:
                ai_data = scraper.scrape(query=query, hl=hl, gl=gl, resolve_urls=True)
        except Exception as exc:
            ai_error = f"{type(exc).__name__}: {exc}"
            logger.warning("Google AI Mode failed: %s", ai_error)

    def _run_searx_general() -> None:
        nonlocal searx_items, searx_error
        try:
            searx_items = search_searxng(
                query=query,
                searxng_url=searxng_url,
                limit=max_urls,
                engines=engines,
                categories="general",
                language=hl,
                timeout=searxng_timeout,
                time_range=time_range,
            )
        except Exception as exc:
            searx_error = f"{type(exc).__name__}: {exc}"
            logger.warning("SearXNG general search failed: %s", searx_error)

    def _run_searx_images() -> None:
        nonlocal searx_img_items
        try:
            searx_img_items = search_searxng(
                query=query,
                searxng_url=searxng_url,
                limit=max_images,
                max_pages=1,
                engines=engines,
                categories="images",
                language=hl,
                timeout=searxng_timeout,
            )
        except Exception as exc:
            logger.debug("SearXNG image search skipped/failed: %s", exc)

    def _run_browser_search(engine: str) -> None:
        nonlocal bing_items, duckduckgo_items
        try:
            scraper = SeleniumSearchScraper(engine, timeout=14)
            results = scraper.search(
                query, limit=max(6, min(10, max_urls)), hl=hl, gl=gl,
            )
            if scraper.last_error:
                browser_search_errors[engine] = scraper.last_error
            if engine == "bing":
                bing_items = results
            else:
                duckduckgo_items = results
        except Exception as exc:
            browser_search_errors[engine] = f"{type(exc).__name__}: {exc}"
            logger.info("%s browser search failed: %s", engine, exc)

    # Keep independent browser sessions isolated and run them alongside SearXNG.
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = []
        if include_ai_mode:
            futs.append(pool.submit(_run_ai))
        futs.append(pool.submit(_run_browser_search, "bing"))
        futs.append(pool.submit(_run_browser_search, "duckduckgo"))
        if include_searxng and max_urls > 0:
            futs.append(pool.submit(_run_searx_general))
        if include_searxng and include_searxng_images and max_images > 0:
            futs.append(pool.submit(_run_searx_images))
        for f in as_completed(futs):
            f.result()

    searx_items = _merge_web_search_results(
        query,
        [("searxng", searx_items), ("bing", bing_items), ("duckduckgo", duckduckgo_items)],
        max_urls,
    )

    # Scrape discovered web URLs concurrently
    scraped_pages: Dict[str, Dict[str, Any]] = {}
    if searx_items:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs_map = {
                pool.submit(scrape_page, it["url"], max_chars, page_timeout, cache_dir): it["url"]
                for it in searx_items
            }
            for fut in as_completed(futs_map):
                scraped_pages[futs_map[fut]] = fut.result()

    # Build BM25-ranked passages
    all_passages: List[PassageItem] = []
    for it in searx_items:
        page = scraped_pages.get(it["url"], {})
        body = page.get("text") or it.get("snippet") or ""
        for chunk in chunk_text(body):
            all_passages.append(PassageItem(url=it["url"], title=it["title"], text=chunk))
    top_passages = bm25_rank(query, all_passages)[:max_passages]

    # Merge & deduplicate sources (AI Mode + SearXNG) up to max_sources
    merged_sources: Dict[str, SourceItem] = {}
    for src in ai_data.get("sources", []):
        if not SeleniumSearchScraper._relevant(query, src.title, src.snippet):
            continue
        key = normalize_url(src.url)
        merged_sources[key] = src

    for it in searx_items:
        key = normalize_url(it["url"])
        existing = merged_sources.get(key)
        if existing:
            existing.origin = "both"
            existing.score = round(it["score"], 5)
            existing.engines = it["engines"]
            if not existing.snippet and it["snippet"]:
                existing.snippet = it["snippet"]
        else:
            merged_sources[key] = SourceItem(
                title=it["title"],
                url=it["url"],
                domain=domain_of(it["url"]),
                snippet=it["snippet"],
                origin="web",
                score=round(it["score"], 5),
                engines=it["engines"],
            )

    final_sources = sorted(
        merged_sources.values(),
        key=lambda source: (source.origin == "both", source.score),
        reverse=True,
    )[:max_sources]

    # Merge & deduplicate images (SearXNG images + scraped page images) up to max_images
    merged_images: Dict[str, ImageItem] = {}
    for img_it in searx_img_items:
        img_url = img_it.get("img_src") or img_it.get("url") or ""
        if _is_valid_image_url(img_url):
            key = normalize_url(img_url)
            merged_images.setdefault(
                key,
                ImageItem(
                    url=img_url,
                    alt=img_it.get("title", ""),
                    source_page=img_it.get("url", ""),
                    domain=domain_of(img_url),
                    origin="searxng",
                ),
            )

    for it in searx_items:
        page = scraped_pages.get(it["url"], {})
        for im in page.get("images", []):
            key = normalize_url(im["url"])
            merged_images.setdefault(key, ImageItem(**im))

    final_images = list(merged_images.values())[:max_images]

    # Assemble single LLM-ready text_data string
    sections: List[str] = []
    ai_answer = ai_data.get("answer", "").strip()
    if ai_answer:
        sections.append(f"## Google AI Mode Summary\n{ai_answer}")
    if top_passages:
        passages_block = "\n\n".join(
            f"[{idx}] {p.title} ({p.url})\n{p.text}"
            for idx, p in enumerate(top_passages, start=1)
        )
        sections.append(f"## Top Web Passages\n{passages_block}")

    text_data = "\n\n".join(sections).strip()

    result = ResearchResult(
        id=run_id,
        query=query,
        text_data=text_data,
        ai_answer=ai_answer,
        ai_mode_url=ai_data.get("url", ""),
        ai_mode_error=ai_error,
        searxng_error=searx_error,
        browser_search_errors=browser_search_errors,
        sources=final_sources,
        images=final_images,
        top_passages=top_passages,
        follow_up_questions=ai_data.get("follow_up_questions", []),
        elapsed_seconds=round(time.monotonic() - started, 2),
    )

    out_file = out_dir / f"research-{run_id}.json"
    result.json_path = str(out_file.resolve())
    tmp_file = out_file.with_suffix(".json.tmp")
    tmp_file.write_text(result.to_json(indent=2), encoding="utf-8")
    tmp_file.replace(out_file)
    return result