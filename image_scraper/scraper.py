# image_scraper/scraper.py
import asyncio
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
from image_scraper.models import ImageResult

BASE_URL = "https://www.gettyimages.com/search/2/image-film"

# Regex to extract the numeric asset ID from Getty detail URLs.
# Example: /detail/photo/cat-royalty-free-image/1500448395?searchscope=...
_DETAIL_ID_RE = re.compile(r"/(\d+)(?:\?|$)")


def _page_url(query: str, page_num: int) -> str:
    encoded = quote_plus(query)
    url = f"{BASE_URL}?family=creative&phrase={encoded}"
    if page_num > 1:
        url += f"&page={page_num}"
    return url


def _meta_content(article, itemprop: str) -> str:
    """Return the content attribute of the first <meta itemprop=…> inside article."""
    tag = article.find("meta", itemprop=itemprop)
    return tag["content"].strip() if tag and tag.get("content") else ""


def _parse_results(html: str, category: str) -> list[ImageResult]:
    """Parse Getty search result HTML into ImageResult objects.

    Getty embeds schema.org structured data as <meta itemprop="…"> tags
    inside each <article> element.  These are more stable than CSS class
    names (which are hashed/obfuscated) or data-* attributes that may
    disappear between site updates.

    Selectors verified against Getty Images as of 2026-03. Re-run the
    integration smoke test (Task 6) if results come back empty after a
    site update.
    """
    soup = BeautifulSoup(html, "html.parser")
    results: list[ImageResult] = []
    now = datetime.now(timezone.utc)

    for article in soup.select("article"):
        # Prefer the canonical acquireLicensePage URL; fall back to the
        # href on the anchor that links to a /detail/ path.
        detail_url = _meta_content(article, "acquireLicensePage")
        if not detail_url:
            link_tag = article.select_one("a[href*='/detail/']")
            if link_tag and link_tag.get("href"):
                href = link_tag["href"]
                detail_url = href if href.startswith("http") else f"https://www.gettyimages.com{href}"
        if not detail_url:
            continue

        # Extract numeric asset ID from the detail URL.
        id_match = _DETAIL_ID_RE.search(detail_url)
        asset_id = id_match.group(1) if id_match else ""
        if not asset_id:
            continue

        # Thumbnail: prefer the schema.org thumbnailUrl meta tag.
        thumbnail_url = _meta_content(article, "thumbnailUrl")
        if not thumbnail_url:
            img_tag = article.select_one("img")
            if img_tag:
                thumbnail_url = img_tag.get("src") or img_tag.get("data-src") or ""
        if not thumbnail_url:
            continue

        title = _meta_content(article, "caption") or _meta_content(article, "name") or None
        photographer = _meta_content(article, "creditText") or None
        # Collection data is not present in the search-result page HTML.
        collection = None

        results.append(ImageResult(
            id=asset_id,
            category=category,
            detail_url=detail_url,
            thumbnail_url=thumbnail_url,
            title=title or None,
            photographer=photographer or None,
            collection=collection,
            scraped_at=now,
        ))

    return results


async def _scrape_page(query: str, page_num: int) -> list[ImageResult]:
    url = _page_url(query, page_num)
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            )
        )
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="networkidle", timeout=30_000)
            try:
                # Wait for at least one article element with schema.org meta data.
                await page.wait_for_selector(
                    "article meta[itemprop='acquireLicensePage']", timeout=15_000
                )
            except PlaywrightTimeoutError:
                pass  # Parse whatever rendered; empty result returned if nothing loaded
            html = await page.content()
        finally:
            await browser.close()

    return _parse_results(html, query)


async def scrape_pages(query: str, n_pages: int = 1) -> list[ImageResult]:
    """Fan-out scraping across n_pages using asyncio.gather."""
    tasks = [_scrape_page(query, page_num) for page_num in range(1, n_pages + 1)]
    pages_results = await asyncio.gather(*tasks)
    return [result for page in pages_results for result in page]
