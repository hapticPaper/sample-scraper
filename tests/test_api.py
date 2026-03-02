# tests/test_api.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport
from image_scraper.models import ImageResult, SearchCache


def _make_result(id="1", category="cat") -> ImageResult:
    return ImageResult(
        id=id,
        category=category,
        detail_url=f"https://gettyimages.com/detail/{id}",
        thumbnail_url=f"https://media.gettyimages.com/{id}.jpg",
        scraped_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )


@pytest.fixture
def app():
    from image_scraper.main import create_app
    return create_app(db_path=":memory:")


async def test_images_returns_cached_when_fresh(app):
    fresh_cache = SearchCache(
        category="cat",
        last_scraped=datetime(2026, 3, 2, tzinfo=timezone.utc),
        page_count=1,
    )
    cached_results = [_make_result("1"), _make_result("2")]

    with (
        patch("image_scraper.main.Database") as MockDB,
        patch("image_scraper.main.scrape_pages") as mock_scrape,
    ):
        mock_db = AsyncMock()
        MockDB.return_value = mock_db
        mock_db.get_cache.return_value = fresh_cache
        mock_db.fetch_results.return_value = cached_results

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/images?category=cat")

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    mock_scrape.assert_not_called()


async def test_images_scrapes_when_stale(app, monkeypatch):
    import image_scraper.models as m
    fixed_now = datetime(2026, 3, 10, tzinfo=timezone.utc)
    monkeypatch.setattr(m, "_utcnow", lambda: fixed_now)

    stale_cache = SearchCache(
        category="cat",
        last_scraped=datetime(2026, 3, 1, tzinfo=timezone.utc),  # 9 days ago
        page_count=1,
    )
    fresh_results = [_make_result("99")]

    with (
        patch("image_scraper.main.Database") as MockDB,
        patch("image_scraper.main.scrape_pages", new=AsyncMock(return_value=fresh_results)),
    ):
        mock_db = AsyncMock()
        MockDB.return_value = mock_db
        mock_db.get_cache.return_value = stale_cache
        mock_db.fetch_results.return_value = fresh_results

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/images?category=cat")

    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_images_scrapes_when_no_cache(app):
    new_results = [_make_result("42")]

    with (
        patch("image_scraper.main.Database") as MockDB,
        patch("image_scraper.main.scrape_pages", new=AsyncMock(return_value=new_results)),
    ):
        mock_db = AsyncMock()
        MockDB.return_value = mock_db
        mock_db.get_cache.return_value = None
        mock_db.fetch_results.return_value = new_results

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/images?category=cat")

    assert resp.status_code == 200


async def test_pages_param_passed_to_scraper(app):
    with (
        patch("image_scraper.main.Database") as MockDB,
        patch("image_scraper.main.scrape_pages", new=AsyncMock(return_value=[])) as mock_scrape,
    ):
        mock_db = AsyncMock()
        MockDB.return_value = mock_db
        mock_db.get_cache.return_value = None
        mock_db.fetch_results.return_value = []

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.get("/images?category=dog&pages=3")

    mock_scrape.assert_called_once_with("dog", n_pages=3)


async def test_missing_category_returns_422(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/images")
    assert resp.status_code == 422
