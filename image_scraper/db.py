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

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.init() has not been called")
        return self._conn

    async def init(self):
        self._conn = await aiosqlite.connect(self._path)
        await self._conn.execute(CREATE_IMAGES)
        await self._conn.execute(CREATE_CACHE)
        await self._conn.commit()

    async def close(self):
        if self._conn:
            await self._conn.close()

    async def upsert_results(self, results: list[ImageResult]) -> None:
        await self.conn.executemany(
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
        await self.conn.commit()

    async def fetch_results(self, category: str) -> list[ImageResult]:
        async with self.conn.execute(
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
        await self.conn.execute(UPSERT_CACHE, (category, now, page_count))
        await self.conn.commit()

    async def get_cache(self, category: str) -> Optional[SearchCache]:
        async with self.conn.execute(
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
