import json
import logging
import random
import concurrent.futures
import time
import urllib.parse
from dataclasses import dataclass, asdict
from typing import List, Optional, Set

from selenium import webdriver
from selenium.common.exceptions import (
    TimeoutException,
    WebDriverException,
    StaleElementReferenceException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# Configure structured logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass
class ImageResult:
    image_url: str
    thumbnail_url: Optional[str]
    source_page_url: Optional[str]
    title: Optional[str]
    width: Optional[int]
    height: Optional[int]


class BingImageScraper:
    BASE_URL = "https://www.bing.com/images/search"

    def __init__(
        self,
        headless: bool = True,
        proxy: Optional[str] = None,
        timeout: int = 15,
        user_agent: Optional[str] = None,
    ):
        self.timeout = timeout
        self.options = Options()

        if headless:
            self.options.add_argument("--headless=new")

        # Standard stability flags for Linux/Docker/Server environments
        self.options.add_argument("--no-sandbox")
        self.options.add_argument("--disable-dev-shm-usage")
        self.options.add_argument("--disable-gpu")
        self.options.add_argument("--window-size=1920,1080")
        self.options.add_argument("--lang=en-US")

        # Standard desktop User-Agent
        ua = user_agent or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        )
        self.options.add_argument(f"user-agent={ua}")

        if proxy:
            self.options.add_argument(f"--proxy-server={proxy}")

        self.driver: Optional[webdriver.Chrome] = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def start(self) -> None:
        """Initializes the WebDriver instance."""
        if self.driver is None:
            logger.info("Starting Chrome WebDriver...")
            self.driver = webdriver.Chrome(options=self.options)
            self.driver.set_page_load_timeout(self.timeout)

    def close(self) -> None:
        """Safely quits the WebDriver instance."""
        if self.driver:
            logger.info("Closing Chrome WebDriver...")
            try:
                self.driver.quit()
            except Exception as exc:
                logger.warning(f"Error while closing driver: {exc}")
            finally:
                self.driver = None

    def _human_delay(self, min_sec: float = 0.8, max_sec: float = 2.0) -> None:
        time.sleep(random.uniform(min_sec, max_sec))

    def _scroll_and_load(self, target_count: int, max_scrolls: int = 60) -> int:
        """Scrolls down the page and clicks 'See more images' if present."""
        last_height = self.driver.execute_script("return document.body.scrollHeight")
        last_count = len(self.driver.find_elements(By.CSS_SELECTOR, "a.iusc"))
        scrolls = 0
        stalled_rounds = 0

        while scrolls < max_scrolls:
            cards = self.driver.find_elements(By.CSS_SELECTOR, "a.iusc")
            if len(cards) >= target_count:
                break

            # Bing lazy-loads more cards while the viewport moves, even when the
            # document height stays constant for a few scrolls.
            self.driver.execute_script("window.scrollBy(0, Math.max(window.innerHeight * 0.85, 600));")
            self._human_delay(0.35, 0.75)

            # Click "See more images" button if Bing pauses infinite scroll
            try:
                load_more_btn = self.driver.find_element(By.CSS_SELECTOR, ".btn_seemore")
                if load_more_btn.is_displayed():
                    load_more_btn.click()
                    self._human_delay(0.5, 1.0)
            except Exception:
                pass

            new_height = self.driver.execute_script("return document.body.scrollHeight")
            new_count = len(self.driver.find_elements(By.CSS_SELECTOR, "a.iusc"))
            if new_height <= last_height and new_count <= last_count:
                stalled_rounds += 1
            else:
                stalled_rounds = 0
            if stalled_rounds >= 4:
                break
            last_height = new_height
            last_count = new_count
            scrolls += 1
        return len(self.driver.find_elements(By.CSS_SELECTOR, "a.iusc"))

    def search(
        self,
        query: str,
        max_results: int = 30,
        safe_search: str = "Moderate",
        retries: int = 2,
    ) -> List[ImageResult]:
        """
        Searches Bing Images and returns structured ImageResult objects.
        
        :param query: Search keyword(s)
        :param max_results: Maximum number of image links to return
        :param safe_search: 'Off', 'Moderate', or 'Strict'
        :param retries: Number of retry attempts on transient page failures
        """
        if not self.driver:
            self.start()
        if int(max_results) < 1:
            raise ValueError("max_results must be a positive integer")

        params = {
            "q": query,
            "form": "HDRSC2",
            "first": 1,
            "adlt": safe_search.lower(),
        }
        collected: List[ImageResult] = []
        seen_urls: Set[str] = set()
        # Bing exposes a finite page of results at a time. Keep requesting pages
        # until the requested count is met or Bing stops returning new image URLs.
        page_size = 35
        page = 0
        result_offset = 1
        stalled_pages = 0
        while len(collected) < max_results:
            count_before_page = len(collected)
            page_params = dict(params)
            page_params["first"] = result_offset
            current_url = f"{self.BASE_URL}?{urllib.parse.urlencode(page_params)}"
            cards_on_page = 0
            for attempt in range(1, retries + 2):
                try:
                    logger.info("Fetching image result page %d for query '%s' (Attempt %d)...", page + 1, query, attempt)
                    self.driver.get(current_url)
                    WebDriverWait(self.driver, self.timeout).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "a.iusc"))
                    )
                    remaining = max_results - len(collected)
                    cards_on_page = self._scroll_and_load(target_count=min(remaining, page_size), max_scrolls=60)
                    for result in self._extract_results(max_results):
                        if result.image_url not in seen_urls:
                            seen_urls.add(result.image_url)
                            collected.append(result)
                            if len(collected) >= max_results:
                                return collected
                    break
                except TimeoutException:
                    logger.warning("Timeout loading image results for '%s' page %d (attempt %d).", query, page + 1, attempt)
                    if attempt > retries:
                        if collected:
                            return collected
                        raise
                    self._human_delay(2.0, 4.0)
                except WebDriverException as exc:
                    logger.error("WebDriver error on image page %d (attempt %d): %s", page + 1, attempt, exc)
                    if attempt > retries:
                        if collected:
                            return collected
                        raise
                    self.close()
                    self.start()
            result_offset += max(1, cards_on_page)
            if len(collected) == count_before_page:
                stalled_pages += 1
                if stalled_pages >= 2:
                    logger.info("Bing returned no new unique images for two pages; stopping at %d results.", len(collected))
                    break
            else:
                stalled_pages = 0
            page += 1
        return collected

    def _extract_results(self, max_results: int) -> List[ImageResult]:
        """Extracts full-resolution URLs from the `m` JSON attribute on `a.iusc` nodes."""
        results: List[ImageResult] = []
        seen_urls: Set[str] = set()

        elements = self.driver.find_elements(By.CSS_SELECTOR, "a.iusc")
        logger.info(f"Found {len(elements)} candidate elements on page.")

        for el in elements:
            if len(results) >= max_results:
                break

            try:
                raw_meta = el.get_attribute("m")
                try:
                    meta = json.loads(raw_meta) if raw_meta else {}
                except json.JSONDecodeError:
                    meta = {}
                media_url = meta.get("murl") or meta.get("turl")
                thumbnail_url = meta.get("turl")
                if not media_url:
                    # Bing occasionally renders a usable thumbnail before its
                    # metadata attribute becomes available. Keep those results
                    # so one search can still fill the requested gallery.
                    try:
                        image = el.find_element(By.CSS_SELECTOR, "img")
                        thumbnail_url = next(
                            (
                                candidate for candidate in (
                                    image.get_attribute("src"),
                                    image.get_attribute("data-src"),
                                    image.get_attribute("data-original"),
                                )
                                if isinstance(candidate, str) and candidate.startswith(("http://", "https://"))
                            ),
                            None,
                        )
                        media_url = thumbnail_url
                    except (WebDriverException, StaleElementReferenceException):
                        continue

                if (
                    not isinstance(media_url, str)
                    or not media_url.startswith(("http://", "https://"))
                    or media_url in seen_urls
                ):
                    continue

                seen_urls.add(media_url)
                results.append(
                    ImageResult(
                        image_url=media_url,
                        thumbnail_url=thumbnail_url,
                        source_page_url=meta.get("purl"),
                        title=meta.get("t"),
                        width=meta.get("mw"),
                        height=meta.get("mh"),
                    )
                )
            except (json.JSONDecodeError, StaleElementReferenceException, WebDriverException):
                continue

        logger.info(f"Successfully extracted {len(results)} unique image URLs.")
        return results


# --- Example Usage ---
if __name__ == "__main__":
    search_query = "golden retriever puppy"

    with BingImageScraper(headless=True) as scraper:
        images = scraper.search(query=search_query, max_results=20)

        # Return clean list of direct image URLs
        image_links = [img.image_url for img in images]
        print(json.dumps(image_links, indent=2))


