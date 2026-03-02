# tests/test_db.py
import pytest
import pytest_asyncio
import aiosqlite
from datetime import datetime, timezone
from image_scraper.db import Database
from image_scraper.models import ImageResult, SearchCache


@pytest_asyncio.fixture
async def db(tmp_path):
    """In-memory database for each test."""
    database = Database(":memory:")
    await database.init()
    yield database
    await database.close()


def _make_result(id="1", category="cat") -> ImageResult:
    return ImageResult(
        id=id,
        category=category,
        detail_url=f"https://gettyimages.com/detail/{id}",
        thumbnail_url=f"https://media.gettyimages.com/{id}.jpg",
        scraped_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )


async def test_tables_created(db):
    async with db._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ) as cur:
        tables = {row[0] async for row in cur}
    assert "images" in tables
    assert "search_cache" in tables


async def test_upsert_and_fetch(db):
    r = _make_result()
    await db.upsert_results([r])
    rows = await db.fetch_results("cat")
    assert len(rows) == 1
    assert rows[0].id == "1"


async def test_upsert_overwrites_existing(db):
    r1 = _make_result()
    await db.upsert_results([r1])
    r2 = ImageResult(
        id="1",
        category="cat",
        detail_url="https://gettyimages.com/detail/1",
        thumbnail_url="https://media.gettyimages.com/updated.jpg",
        title="Updated",
        scraped_at=datetime(2026, 3, 2, tzinfo=timezone.utc),
    )
    await db.upsert_results([r2])
    rows = await db.fetch_results("cat")
    assert len(rows) == 1
    assert rows[0].title == "Updated"


async def test_fetch_returns_only_matching_category(db):
    await db.upsert_results([_make_result("1", "cat"), _make_result("2", "dog")])
    rows = await db.fetch_results("cat")
    assert all(r.category == "cat" for r in rows)
    assert len(rows) == 1


async def test_get_cache_returns_none_when_missing(db):
    result = await db.get_cache("cat")
    assert result is None


async def test_update_and_get_cache(db):
    await db.update_cache("cat", page_count=2)
    cache = await db.get_cache("cat")
    assert cache is not None
    assert cache.category == "cat"
    assert cache.page_count == 2


async def test_cache_freshness_via_db(db, monkeypatch):
    import image_scraper.models as m
    from datetime import timedelta
    fixed_now = datetime(2026, 3, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(m, "_utcnow", lambda: fixed_now)

    await db.update_cache("cat", page_count=1)
    cache = await db.get_cache("cat")
    # Just scraped → fresh
    assert cache.is_fresh() is True
