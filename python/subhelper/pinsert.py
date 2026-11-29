"""Selenium Pinterest image scraper: 50-60 clean, full-resolution images per query.

How it works
  * Opens the search page in real Chrome, scrolls like a person, and harvests the rendered DOM
    after EVERY scroll step. Pinterest virtualizes its grid (it removes off-screen pins), so
    results must be collected incrementally, not at the end.
  * For each image it reads `srcset` and takes the largest variant (usually `originals/`).
  * Drops promoted pins, video pins, avatars, tiny thumbnails and extreme banner shapes.
  * Dedupes by the 32-char image hash, so one picture at several sizes counts once.

Honest limits
  * No stealth or fingerprint spoofing. If Pinterest shows a captcha or login wall, this raises
    PinterestBlocked and the caller can fall back to another source.
  * Runs 3 headless Chrome workers in parallel (configurable). Headless Chrome announces itself as
    "HeadlessChrome" and is blocked more often than a visible window, and 3 simultaneous browsers
    from one IP look more bot-like. If you see PinterestBlocked, try headless=False or workers=1.
  * Parallel workers scroll slightly different searches ("saree", "saree ideas", "saree inspiration")
    so they don't collect the same pins. Results from the exact query always rank first.
  * Memory: each Chrome needs roughly 400-600 MB.
  * Pinterest's terms restrict automated scraping and the images belong to their creators.
    Keep `pin_url` for attribution and don't redistribute. Official API v5 is the safe route.
"""

from __future__ import annotations

import logging
import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote_plus, urljoin

log = logging.getLogger("pinterest_selenium")

BASE = "https://www.pinterest.com"
HARD_MIN, HARD_MAX = 50, 60
_PINIMG_RE = re.compile(r"^https://i\.pinimg\.com/(?:originals|\d+x)/[A-Za-z0-9/_.-]+\.(?:jpg|jpeg|png|webp)$", re.I)
_HASH_RE = re.compile(r"/([0-9a-f]{32})\.[a-z0-9]+$", re.I)
_PROMOTED_RE = re.compile(r"\bpromoted by\b|^\s*promoted\s*$", re.I | re.M)  # ad label, not any title containing the word
_PIN_ID_RE = re.compile(r"/pin/(\d+)")
_STOPWORDS = {"a", "an", "the", "of", "in", "on", "for", "and", "or", "to", "with", "image", "images", "photo", "pic"}
_CACHE: dict[tuple, tuple[float, list[dict[str, Any]]]] = {}
_CACHE_TTL = 600.0

# Runs inside the page. Returns one record per visible pin image.
_JS_HARVEST = r"""
const out = [];
for (const img of document.querySelectorAll('img[src*="i.pinimg.com"]')) {
  const box = img.closest('[data-test-id="pin"], [data-test-id="pinWrapper"], [data-grid-item], [role="listitem"]');
  const link = (box && box.querySelector('a[href*="/pin/"]')) || img.closest('a[href*="/pin/"]');
  out.push({
    src: img.currentSrc || img.src || "",
    srcset: img.getAttribute("srcset") || "",
    alt: img.alt || "",
    href: link ? link.getAttribute("href") : "",
    w: img.naturalWidth || 0,
    h: img.naturalHeight || 0,
    text: box ? (box.innerText || "").slice(0, 240) : "",
    video: !!(box && box.querySelector("video")),
  });
}
return out;
"""


class PinterestBlocked(RuntimeError):
    """Pinterest served a captcha/login wall or no pins at all."""


def _image_key(url: str) -> str:
    m = _HASH_RE.search(url)
    return m.group(1).lower() if m else url.rsplit("/", 1)[-1].lower()


def _variant_url(url: str, variant: str) -> str:
    return re.sub(r"i\.pinimg\.com/(?:originals|\d+x)/", f"i.pinimg.com/{variant}/", url, count=1)


def _best_from_srcset(srcset: str, fallback: str) -> str:
    """Pick the entry with the highest density descriptor (e.g. '4x' -> originals)."""
    best_url, best_score = fallback, -1.0
    for part in (srcset or "").split(","):
        bits = part.strip().split()
        if not bits:
            continue
        url = bits[0]
        score = 1.0
        if len(bits) > 1:
            m = re.match(r"([\d.]+)[xw]$", bits[1])
            if m:
                score = float(m.group(1))
        if score > best_score and _PINIMG_RE.match(url):
            best_url, best_score = url, score
    return best_url


class SeleniumPinterestScraper:
    def __init__(
        self,
        headless: bool = True,
        workers: int = 3,
        variants: tuple[str, ...] = ("{q}", "{q} ideas", "{q} inspiration"),
        profile_dir: str | None = None,
        max_aspect: float = 3.0,
        min_display_width: int = 150,
        max_seconds: float = 60.0,
        max_stagnant: int = 6,
    ) -> None:
        self.headless = headless
        self.workers = max(1, min(workers, 4))
        self.variants = variants
        self._lock = threading.Lock()
        self.profile_dir = profile_dir  # optional persistent Chrome profile (e.g. one you logged into yourself)
        self.max_aspect = max_aspect
        self.min_display_width = min_display_width
        self.max_seconds = max_seconds
        self.max_stagnant = max_stagnant

    # ---------- parsing (pure Python, unit-tested offline) ----------
    def _normalize(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        if raw.get("video"):
            return None
        if _PROMOTED_RE.search(raw.get("text") or ""):
            return None
        src = (raw.get("src") or "").strip()
        url = _best_from_srcset(raw.get("srcset") or "", src)
        if not _PINIMG_RE.match(url):  # also rejects avatars like /75x75_RS/
            return None
        w, h = int(raw.get("w") or 0), int(raw.get("h") or 0)
        if w and w < self.min_display_width:
            return None
        if w and h and max(w, h) / max(1, min(w, h)) > self.max_aspect:
            return None
        href = raw.get("href") or ""
        m = _PIN_ID_RE.search(href)
        pin_id = m.group(1) if m else ""
        pin_url = urljoin(BASE, href) if href else ""
        alt = re.sub(r"\s+", " ", raw.get("alt") or "").strip()[:180] or "Pinterest image"
        return {
            "key": _image_key(url),
            "pin_id": pin_id,
            "url": url,
            "thumb": _variant_url(url, "474x"),
            "width": 0,
            "height": 0,
            "alt": alt,
            "pin_url": pin_url,
            "source_page": pin_url or BASE,
            "domain": "",
        }

    def _merge(self, raws: list[dict[str, Any]], items: list[dict[str, Any]], seen: set[str], origin: int = 0) -> int:
        """Thread-safe: several workers merge into the same list/set. origin 0 = the exact query."""
        added = 0
        normalized = [i for i in (self._normalize(r) for r in raws) if i]
        with self._lock:
            for item in normalized:
                ids = {item["key"]} | ({"pin:" + item["pin_id"]} if item["pin_id"] else set())
                if ids & seen:
                    continue
                seen |= ids
                item["_o"], item["_n"] = origin, len(items)
                items.append(item)
                added += 1
        return added

    @staticmethod
    def _rank(query: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        tokens = {t for t in re.findall(r"\w+", query.lower()) if t not in _STOPWORDS and len(t) > 1}

        def key(item: dict[str, Any]) -> tuple[int, int, int]:
            hit = any(t in item["alt"].lower() for t in tokens)
            # alt-text matches first, then exact-query results before variant-query results,
            # then arrival order (Pinterest's own ranking within a worker)
            return (0 if hit else 1, 0 if item.get("_o", 0) == 0 else 1, item.get("_n", 0))

        return sorted(items, key=key)

    # ---------- browser ----------
    def _make_driver(self):
        from selenium import webdriver  # imported lazily so parsing tests need no Selenium
        from selenium.webdriver.chrome.options import Options

        opts = Options()
        if self.headless:
            opts.add_argument("--headless=new")
        opts.add_argument("--window-size=1400,2200")
        opts.add_argument("--lang=en-US")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--no-sandbox")
        if self.profile_dir:
            opts.add_argument(f"--user-data-dir={self.profile_dir}")
        opts.page_load_strategy = "eager"
        return webdriver.Chrome(options=opts)  # Selenium Manager fetches a matching chromedriver

    @staticmethod
    def _dismiss_overlays(driver) -> None:
        """Best effort: close signup/cookie popups the way a user would (Esc, then a close button)."""
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys

        try:
            driver.switch_to.active_element.send_keys(Keys.ESCAPE)
            for btn in driver.find_elements(By.CSS_SELECTOR, 'button[aria-label*="lose"], [data-test-id="closeup-close"]')[:2]:
                if btn.is_displayed():
                    btn.click()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _block_reason(driver) -> str:
        try:
            body = (driver.find_element("tag name", "body").text or "")[:2000].lower()
        except Exception:  # noqa: BLE001
            return "page not readable"
        for needle in ("captcha", "unusual traffic", "access denied", "verify you are human"):
            if needle in body:
                return needle
        return ""

    def _variant_queries(self, query: str) -> list[str]:
        out: list[str] = []
        for template in self.variants:
            q = template.format(q=query).strip()
            if q and q not in out:
                out.append(q)
        return out[: self.workers] or [query]

    def _worker(self, query: str, origin: int, want: int, items: list, seen: set, stop: threading.Event) -> None:
        from selenium.common.exceptions import TimeoutException
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        time.sleep(origin * 1.0)  # stagger launches: avoids a chromedriver-download race and a burst of requests
        if stop.is_set():
            return
        driver = self._make_driver()
        try:
            driver.get(f"{BASE}/search/pins/?q={quote_plus(query)}&rs=typed")
            try:
                WebDriverWait(driver, 20).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, 'img[src*="i.pinimg.com"]'))
                )
            except TimeoutException:
                raise PinterestBlocked(self._block_reason(driver) or f"no pins rendered for {query!r}")
            deadline = time.time() + self.max_seconds
            stagnant = 0
            while time.time() < deadline and not stop.is_set():
                added = self._merge(driver.execute_script(_JS_HARVEST), items, seen, origin)
                if len(items) >= want:
                    stop.set()  # enough collected overall: tell the other workers to wrap up
                    break
                stagnant = stagnant + 1 if added == 0 else 0
                if stagnant >= self.max_stagnant:
                    break
                if stagnant == 2:
                    self._dismiss_overlays(driver)
                driver.execute_script("window.scrollBy(0, Math.floor(window.innerHeight * 0.85));")
                time.sleep(random.uniform(0.7, 1.3))
        finally:
            try:
                driver.quit()
            except Exception:  # noqa: BLE001
                pass

    def _browse(self, query: str, want: int) -> list[dict[str, Any]]:
        queries = self._variant_queries(query)
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        stop = threading.Event()
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=len(queries)) as pool:
            futures = [pool.submit(self._worker, q, i, want, items, seen, stop) for i, q in enumerate(queries)]
            for fut in futures:
                try:
                    fut.result()
                except Exception as exc:  # noqa: BLE001 - one failed worker must not kill the others
                    errors.append(str(exc) or repr(exc))
                    log.warning("worker failed: %s", exc)
        if not items and errors:
            raise PinterestBlocked("; ".join(errors))
        return items

    # ---------- public ----------
    def search_images(self, query: str, min_results: int = HARD_MIN, max_results: int = HARD_MAX) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return []
        max_results = max(1, min(max_results, HARD_MAX))
        min_results = max(1, min(min_results, max_results))
        items = self._browse(query, math.ceil(max_results * 1.25))
        results = self._rank(query, items)[:max_results]
        if len(results) < min_results:
            log.warning("only %d clean images for %r (wanted >= %d)", len(results), query, min_results)
        for r in results:
            for internal in ("key", "_o", "_n"):
                r.pop(internal, None)
        return results


def _load_requests_fallback():
    """Optional: your requests-based scraper, whichever module name you used."""
    for name in ("pinterest_scraper", "pinsert"):
        try:
            return __import__(name).PinterestImageScraper
        except Exception:  # noqa: BLE001
            continue
    return None


def search_pinterest_images(
    query: str, max_results: int = HARD_MAX, min_results: int = HARD_MIN, headless: bool = True,
    workers: int = 3, profile_dir: str | None = None,
) -> list[dict[str, Any]]:
    """Selenium first; tops up from the requests scraper only if Selenium came back short."""
    cache_key = (query.strip().lower(), max_results, min_results)
    cached = _CACHE.get(cache_key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        return [dict(r) for r in cached[1]]

    results: list[dict[str, Any]] = []
    try:
        results = SeleniumPinterestScraper(headless=headless, workers=workers, profile_dir=profile_dir).search_images(
            query, min_results, max_results
        )
    except PinterestBlocked as exc:
        log.warning("pinterest blocked selenium: %s", exc)
    except Exception as exc:  # noqa: BLE001 - e.g. Chrome missing, driver mismatch
        log.warning("selenium scrape failed: %s", exc)

    if len(results) < min_results:
        fallback = _load_requests_fallback()
        if fallback:
            seen = {_image_key(r["url"]) for r in results}
            for item in fallback().search_images(query, min_results=1, max_results=max_results):
                if len(results) >= max_results:
                    break
                if _image_key(item["url"]) not in seen:
                    seen.add(_image_key(item["url"]))
                    results.append(item)
    if results:
        _CACHE[cache_key] = (time.time(), [dict(r) for r in results])
    return results[:max_results]


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    found = search_pinterest_images(" ".join(sys.argv[1:]) or "saree")
    print(f"{len(found)} images")
    for row in found[:5]:
        print(row["url"], "|", row["alt"][:60])