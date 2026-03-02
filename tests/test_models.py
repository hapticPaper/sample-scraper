# tests/test_models.py
from datetime import datetime, timezone
import pytest
from image_scraper.models import ImageResult, SearchCache


def test_image_result_requires_id_category_urls():
    with pytest.raises(Exception):
        ImageResult()  # missing required fields


def test_image_result_valid():
    r = ImageResult(
        id="12345",
        category="cat",
        detail_url="https://www.gettyimages.com/detail/photo/cat-royalty-free-image/12345",
        thumbnail_url="https://media.gettyimages.com/id/12345/photo/cat.jpg",
        scraped_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )
    assert r.id == "12345"
    assert r.photographer is None
    assert r.collection is None
    assert r.title is None


def test_image_result_full():
    r = ImageResult(
        id="99",
        category="dog",
        detail_url="https://www.gettyimages.com/detail/99",
        thumbnail_url="https://media.gettyimages.com/99.jpg",
        title="A happy dog",
        photographer="Jane Smith",
        collection="Getty Images",
        scraped_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )
    assert r.photographer == "Jane Smith"


def test_search_cache_fresh(monkeypatch):
    from datetime import timedelta
    import image_scraper.models as m

    fixed_now = datetime(2026, 3, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(m, "_utcnow", lambda: fixed_now)

    # scraped 1 day ago → fresh
    cache = SearchCache(
        category="cat",
        last_scraped=datetime(2026, 3, 1, tzinfo=timezone.utc),
        page_count=1,
    )
    assert cache.is_fresh() is True


def test_search_cache_stale(monkeypatch):
    import image_scraper.models as m

    fixed_now = datetime(2026, 3, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(m, "_utcnow", lambda: fixed_now)

    # scraped 6 days ago → stale
    cache = SearchCache(
        category="cat",
        last_scraped=datetime(2026, 2, 24, tzinfo=timezone.utc),
        page_count=1,
    )
    assert cache.is_fresh() is False


def test_image_result_serializes_to_dict():
    r = ImageResult(
        id="1",
        category="cat",
        detail_url="https://gettyimages.com/detail/1",
        thumbnail_url="https://media.gettyimages.com/1.jpg",
        scraped_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
    )
    d = r.model_dump()
    assert d["id"] == "1"
    assert "scraped_at" in d
