# image_scraper/models.py
from datetime import datetime, timezone, timedelta
from typing import Optional
from pydantic import BaseModel, ConfigDict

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

    model_config = ConfigDict(frozen=True)


class SearchCache(BaseModel):
    category: str
    last_scraped: datetime
    page_count: int

    def is_fresh(self) -> bool:
        return (_utcnow() - self.last_scraped) < timedelta(days=CACHE_TTL_DAYS)
