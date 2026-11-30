"""Browser-backed search providers used by the unified research scraper."""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qs, quote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

from subhelper.scraper import (
    DEFAULT_HEADERS, GOOGLE_DOMAIN_RE, RRF_K, SESSION, STOPWORDS, UI_NOISE_PATTERNS,
    GoogleBlockedError, SourceItem, _BOT_CHALLENGE_RE, _domain_semaphore,
    _is_bot_challenge, _make_soup, domain_of, is_scrapable, normalize_url, tokenize,
)

logger = logging.getLogger(__name__)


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


