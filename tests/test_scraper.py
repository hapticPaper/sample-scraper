# tests/test_scraper.py
import pytest
from unittest.mock import AsyncMock, patch
from datetime import datetime, timezone
from image_scraper.models import ImageResult
from image_scraper.scraper import scrape_pages, _page_url


def _make_result(id: str) -> ImageResult:
    return ImageResult(
        id=id,
        category="cat",
        detail_url=f"https://gettyimages.com/detail/{id}",
        thumbnail_url=f"https://media.gettyimages.com/{id}.jpg",
        scraped_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )


def test_page_url_page_1():
    url = _page_url("cat", 1)
    assert url == "https://www.gettyimages.com/search/2/image-film?family=creative&phrase=cat"


def test_page_url_page_2():
    url = _page_url("cat", 2)
    assert "page=2" in url
    assert "phrase=cat" in url


def test_page_url_encodes_spaces():
    url = _page_url("happy cat", 1)
    assert "happy+cat" in url or "happy%20cat" in url


async def test_scrape_pages_calls_scrape_page_once_by_default():
    mock_page = AsyncMock(return_value=[_make_result("1")])
    with patch("image_scraper.scraper._scrape_page", mock_page):
        results = await scrape_pages("cat")
    mock_page.assert_called_once()
    assert len(results) == 1


async def test_scrape_pages_fans_out_for_n_pages():
    call_count = 0

    async def fake_scrape(query, page_num):
        nonlocal call_count
        call_count += 1
        return [_make_result(str(page_num))]

    with patch("image_scraper.scraper._scrape_page", fake_scrape):
        results = await scrape_pages("cat", n_pages=3)

    assert call_count == 3
    assert len(results) == 3  # one result per page


async def test_scrape_pages_merges_results():
    async def fake_scrape(query, page_num):
        return [_make_result(f"p{page_num}a"), _make_result(f"p{page_num}b")]

    with patch("image_scraper.scraper._scrape_page", fake_scrape):
        results = await scrape_pages("cat", n_pages=2)

    assert len(results) == 4
    ids = {r.id for r in results}
    assert ids == {"p1a", "p1b", "p2a", "p2b"}
