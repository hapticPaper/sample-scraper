# image_scraper/scraper.py
import asyncio
from datetime import datetime, timezone
from urllib.parse import quote_plus
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
from image_scraper.models import ImageResult

BASE_URL = "https://www.gettyimages.com/search/2/image-film"


def _page_url(query: str, page_num: int) -> str:
    encoded = quote_plus(query)
    url = f"{BASE_URL}?family=creative&phrase={encoded}"
    if page_num > 1:
        url += f"&page={page_num}"
    return url


def _parse_results(html: str, category: str) -> list[ImageResult]:
    """Parse Getty search result HTML into ImageResult objects.

    Selectors verified against Getty Images as of 2026-03. Re-run the
    integration smoke test (Task 6) if results come back empty after a
    site update.
    """
    soup = BeautifulSoup(html, "html.parser")
    results: list[ImageResult] = []
    now = datetime.now(timezone.utc)

    for article in soup.select("article[data-id]"):
        asset_id = article.get("data-id", "").strip()
        if not asset_id:
            continue

        link_tag = article.select_one("a[href*='/detail/']")
        detail_url = ""
        if link_tag and link_tag.get("href"):
            href = link_tag["href"]
            detail_url = href if href.startswith("http") else f"https://www.gettyimages.com{href}"

        img_tag = article.select_one("img")
        thumbnail_url = ""
        if img_tag:
            thumbnail_url = img_tag.get("src") or img_tag.get("data-src") or ""

        title_tag = (
            article.select_one("[class*='AssetCaption']")
            or article.select_one("figcaption")
            or article.select_one("[class*='caption']")
        )
        title = title_tag.get_text(strip=True) if title_tag else None

        photographer_tag = (
            article.select_one("[class*='AssetContributor']")
            or article.select_one("[class*='contributor']")
        )
        photographer = photographer_tag.get_text(strip=True) if photographer_tag else None

        collection_tag = (
            article.select_one("[class*='AssetCollection']")
            or article.select_one("[class*='collection']")
        )
        collection = collection_tag.get_text(strip=True) if collection_tag else None

        if not detail_url or not thumbnail_url:
            continue

        results.append(ImageResult(
            id=asset_id,
            category=category,
            detail_url=detail_url,
            thumbnail_url=thumbnail_url,
            title=title or None,
            photographer=photographer or None,
            collection=collection or None,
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
                await page.wait_for_selector("article[data-id]", timeout=15_000)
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
