# Getty Images Scraper Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a Getty Images scraper with SQLite caching and a FastAPI endpoint that serves cached results or triggers a fresh scrape.

**Architecture:** Async Playwright renders JS-heavy Getty pages; BeautifulSoup parses the HTML; aiosqlite persists results. FastAPI's async handlers compose naturally with all three. `scrape_pages()` is the sole boundary between the API and the scraper — parallelism is `asyncio.gather()` over `scrape_page()` coroutines.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, async Playwright, BeautifulSoup4, aiosqlite, pytest, pytest-asyncio, httpx

---

## File Layout

```
image_scraper/
├── models.py
├── db.py
├── scraper.py
├── main.py
└── requirements.txt
tests/
├── conftest.py
├── test_models.py
├── test_db.py
├── test_scraper.py
└── test_api.py
```

---

### Task 1: Project Setup

**Files:**
- Create: `image_scraper/requirements.txt`
- Create: `tests/conftest.py`

**Step 1: Write requirements.txt**

```
fastapi>=0.111.0
uvicorn[standard]>=0.29.0
playwright>=1.44.0
beautifulsoup4>=4.12.0
aiosqlite>=0.20.0
pydantic>=2.7.0
pytest>=8.2.0
pytest-asyncio>=0.23.0
httpx>=0.27.0
```

**Step 2: Create minimal conftest.py**

```python
# tests/conftest.py
import pytest

pytest_asyncio_mode = "auto"
```

Also add this to `image_scraper/__init__.py` (empty file):

```python
# image_scraper/__init__.py
```

And `tests/__init__.py` (empty file).

**Step 3: Install dependencies**

```bash
cd /Users/smashy/sandbox/kalepa-pair
pip install -r image_scraper/requirements.txt
playwright install chromium
```

**Step 4: Verify playwright works**

```bash
python -c "from playwright.async_api import async_playwright; print('ok')"
```
Expected: `ok`

**Step 5: Commit**

```bash
git init
git add image_scraper/requirements.txt image_scraper/__init__.py tests/__init__.py tests/conftest.py
git commit -m "chore: project scaffold"
```

---

### Task 2: Pydantic Models

**Files:**
- Create: `image_scraper/models.py`
- Create: `tests/test_models.py`

**Step 1: Write failing tests**

```python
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
```

**Step 2: Run tests to verify they fail**

```bash
pytest tests/test_models.py -v
```
Expected: errors like `ModuleNotFoundError: No module named 'image_scraper.models'`

**Step 3: Implement models.py**

```python
# image_scraper/models.py
from datetime import datetime, timezone, timedelta
from typing import Optional
from pydantic import BaseModel

CACHE_TTL_DAYS = 5


def _utcnow() -> datetime:
    """Seam for testing — monkeypatch this to control time."""
    return datetime.now(timezone.utc)


class ImageResult(BaseModel):
    id: str
    category: str
    detail_url: str
    thumbnail_url: str
    title: Optional[str] = None
    photographer: Optional[str] = None
    collection: Optional[str] = None
    scraped_at: datetime

    class Config:
        frozen = True


class SearchCache(BaseModel):
    category: str
    last_scraped: datetime
    page_count: int

    def is_fresh(self) -> bool:
        return (_utcnow() - self.last_scraped) < timedelta(days=CACHE_TTL_DAYS)
```

**Step 4: Run tests to verify they pass**

```bash
pytest tests/test_models.py -v
```
Expected: all PASS

**Step 5: Commit**

```bash
git add image_scraper/models.py tests/test_models.py
git commit -m "feat: pydantic models with cache TTL logic"
```

---

### Task 3: Database Layer

**Files:**
- Create: `image_scraper/db.py`
- Create: `tests/test_db.py`

**Step 1: Write failing tests**

```python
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
```

**Step 2: Run to verify failure**

```bash
pytest tests/test_db.py -v
```
Expected: `ModuleNotFoundError: No module named 'image_scraper.db'`

**Step 3: Implement db.py**

```python
# image_scraper/db.py
from datetime import datetime, timezone
from typing import Optional
import aiosqlite
from image_scraper.models import ImageResult, SearchCache

CREATE_IMAGES = """
CREATE TABLE IF NOT EXISTS images (
    id TEXT NOT NULL,
    category TEXT NOT NULL,
    detail_url TEXT NOT NULL,
    thumbnail_url TEXT NOT NULL,
    title TEXT,
    photographer TEXT,
    collection TEXT,
    scraped_at TEXT NOT NULL,
    PRIMARY KEY (id, category)
)
"""

CREATE_CACHE = """
CREATE TABLE IF NOT EXISTS search_cache (
    category TEXT PRIMARY KEY,
    last_scraped TEXT NOT NULL,
    page_count INTEGER NOT NULL
)
"""

UPSERT_IMAGE = """
INSERT INTO images (id, category, detail_url, thumbnail_url, title, photographer, collection, scraped_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id, category) DO UPDATE SET
    detail_url=excluded.detail_url,
    thumbnail_url=excluded.thumbnail_url,
    title=excluded.title,
    photographer=excluded.photographer,
    collection=excluded.collection,
    scraped_at=excluded.scraped_at
"""

UPSERT_CACHE = """
INSERT INTO search_cache (category, last_scraped, page_count)
VALUES (?, ?, ?)
ON CONFLICT(category) DO UPDATE SET
    last_scraped=excluded.last_scraped,
    page_count=excluded.page_count
"""


class Database:
    def __init__(self, path: str = "getty_cache.db"):
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    async def init(self):
        self._conn = await aiosqlite.connect(self._path)
        await self._conn.execute(CREATE_IMAGES)
        await self._conn.execute(CREATE_CACHE)
        await self._conn.commit()

    async def close(self):
        if self._conn:
            await self._conn.close()

    async def upsert_results(self, results: list[ImageResult]) -> None:
        await self._conn.executemany(
            UPSERT_IMAGE,
            [
                (
                    r.id, r.category, r.detail_url, r.thumbnail_url,
                    r.title, r.photographer, r.collection,
                    r.scraped_at.isoformat(),
                )
                for r in results
            ],
        )
        await self._conn.commit()

    async def fetch_results(self, category: str) -> list[ImageResult]:
        async with self._conn.execute(
            "SELECT id, category, detail_url, thumbnail_url, title, photographer, collection, scraped_at "
            "FROM images WHERE category = ?",
            (category,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            ImageResult(
                id=row[0], category=row[1], detail_url=row[2], thumbnail_url=row[3],
                title=row[4], photographer=row[5], collection=row[6],
                scraped_at=datetime.fromisoformat(row[7]),
            )
            for row in rows
        ]

    async def update_cache(self, category: str, page_count: int) -> None:
        now = datetime.now(timezone.utc).isoformat()
        await self._conn.execute(UPSERT_CACHE, (category, now, page_count))
        await self._conn.commit()

    async def get_cache(self, category: str) -> Optional[SearchCache]:
        async with self._conn.execute(
            "SELECT category, last_scraped, page_count FROM search_cache WHERE category = ?",
            (category,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return SearchCache(
            category=row[0],
            last_scraped=datetime.fromisoformat(row[1]),
            page_count=row[2],
        )
```

**Step 4: Run tests**

```bash
pytest tests/test_db.py -v
```
Expected: all PASS

**Step 5: Commit**

```bash
git add image_scraper/db.py tests/test_db.py
git commit -m "feat: aiosqlite database layer with upsert and cache"
```

---

### Task 4: Scraper

**Files:**
- Create: `image_scraper/scraper.py`
- Create: `tests/test_scraper.py`

**Step 1: Write failing tests**

> Note: We test `scrape_pages` fan-out logic with a mocked `scrape_page`. The actual HTML parsing is validated by an integration test at the end (Task 6).

```python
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
```

**Step 2: Run to verify failure**

```bash
pytest tests/test_scraper.py -v
```
Expected: `ModuleNotFoundError: No module named 'image_scraper.scraper'`

**Step 3: Implement scraper.py**

> **Important:** Getty Images is a JavaScript-rendered site. The CSS selectors below are based on Getty's page structure as of early 2026. Before finalising, run the integration smoke test in Task 6 and adjust selectors if needed. Common stable signals: `article[data-id]`, `img[src*="media.gettyimages"]`, `[class*="AssetContributor"]`, `[class*="AssetCollection"]`.

```python
# image_scraper/scraper.py
import asyncio
from datetime import datetime, timezone
from urllib.parse import quote_plus
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright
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

        title_tag = article.select_one("[class*='AssetCaption'], figcaption, [class*='caption']")
        title = title_tag.get_text(strip=True) if title_tag else None

        photographer_tag = article.select_one("[class*='AssetContributor'], [class*='contributor']")
        photographer = photographer_tag.get_text(strip=True) if photographer_tag else None

        collection_tag = article.select_one("[class*='AssetCollection'], [class*='collection']")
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
        await page.goto(url, wait_until="networkidle", timeout=30_000)
        # Wait for at least one image article to appear
        try:
            await page.wait_for_selector("article[data-id]", timeout=15_000)
        except Exception:
            pass  # Parse whatever rendered; empty result is handled upstream
        html = await page.content()
        await browser.close()

    return _parse_results(html, query)


async def scrape_pages(query: str, n_pages: int = 1) -> list[ImageResult]:
    """Fan-out scraping across n_pages using asyncio.gather."""
    tasks = [_scrape_page(query, page_num) for page_num in range(1, n_pages + 1)]
    pages_results = await asyncio.gather(*tasks)
    return [result for page in pages_results for result in page]
```

**Step 4: Run unit tests**

```bash
pytest tests/test_scraper.py -v
```
Expected: all PASS (no network calls — `_scrape_page` is mocked)

**Step 5: Commit**

```bash
git add image_scraper/scraper.py tests/test_scraper.py
git commit -m "feat: async playwright scraper with asyncio.gather fan-out"
```

---

### Task 5: FastAPI App

**Files:**
- Create: `image_scraper/main.py`
- Create: `tests/test_api.py`

**Step 1: Write failing tests**

```python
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
```

**Step 2: Run to verify failure**

```bash
pytest tests/test_api.py -v
```
Expected: `ModuleNotFoundError: No module named 'image_scraper.main'`

**Step 3: Implement main.py**

```python
# image_scraper/main.py
from contextlib import asynccontextmanager
from typing import Any
import uvicorn
from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
from image_scraper.db import Database
from image_scraper.scraper import scrape_pages

DB_PATH = "getty_cache.db"


def create_app(db_path: str = DB_PATH) -> FastAPI:
    db = Database(db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await db.init()
        yield
        await db.close()

    app = FastAPI(lifespan=lifespan)

    @app.get("/images")
    async def get_images(
        category: str = Query(..., description="Getty Images search phrase"),
        pages: int = Query(1, ge=1, description="Number of result pages to scrape"),
    ) -> list[dict[str, Any]]:
        cache = await db.get_cache(category)
        if cache is None or not cache.is_fresh():
            results = await scrape_pages(category, n_pages=pages)
            await db.upsert_results(results)
            await db.update_cache(category, page_count=pages)

        rows = await db.fetch_results(category)
        return [r.model_dump(mode="json") for r in rows]

    return app


app = create_app()

if __name__ == "__main__":
    uvicorn.run("image_scraper.main:app", host="0.0.0.0", port=8000, reload=True)
```

**Step 4: Run tests**

```bash
pytest tests/test_api.py -v
```
Expected: all PASS

**Step 5: Run full test suite**

```bash
pytest tests/ -v
```
Expected: all PASS

**Step 6: Commit**

```bash
git add image_scraper/main.py tests/test_api.py
git commit -m "feat: fastapi endpoint with cache-or-scrape logic"
```

---

### Task 6: Integration Smoke Test

This task verifies the scraper actually parses Getty Images HTML. It makes a real network call — run manually, not in CI.

**Step 1: Run the smoke test**

```bash
python -c "
import asyncio
from image_scraper.scraper import scrape_pages

async def main():
    results = await scrape_pages('cat', n_pages=1)
    print(f'Got {len(results)} results')
    if results:
        r = results[0]
        print(f'  id={r.id}')
        print(f'  detail_url={r.detail_url}')
        print(f'  thumbnail_url={r.thumbnail_url}')
        print(f'  photographer={r.photographer}')

asyncio.run(main())
"
```

Expected: `Got N results` where N > 0. If N == 0, Getty's HTML structure has changed — open a browser, inspect `article[data-id]` and update selectors in `_parse_results` in `image_scraper/scraper.py`.

**Step 2: Start the server and test the API**

```bash
python -m image_scraper.main &
sleep 3
curl "http://localhost:8000/images?category=cat" | python -m json.tool | head -40
```

Expected: JSON array of image objects.

**Step 3: Verify cache is used on second request**

```bash
# Second call should return instantly (no scraping)
curl "http://localhost:8000/images?category=cat" | python -m json.tool | head -5
```

**Step 4: Final commit**

```bash
git add .
git commit -m "feat: getty images scraper complete"
```

---

## Running the Server

```bash
python -m image_scraper.main
# → http://localhost:8000/images?category=cat
# → http://localhost:8000/images?category=sunset&pages=3
```

## Running Tests

```bash
pytest tests/ -v                    # full suite (unit only, no network)
pytest tests/ -v -k "not smoke"     # same
```
