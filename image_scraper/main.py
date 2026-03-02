# image_scraper/main.py
from contextlib import asynccontextmanager
from typing import Any
import uvicorn
from fastapi import FastAPI, Query
from image_scraper.db import Database
from image_scraper.scraper import scrape_pages

DB_PATH = "getty_cache.db"


def create_app(db_path: str = DB_PATH) -> FastAPI:

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(db_path)
        await db.init()
        app.state.db = db
        yield
        await db.close()

    app = FastAPI(lifespan=lifespan)

    @app.get("/images")
    async def get_images(
        category: str = Query(..., description="Getty Images search phrase"),
        pages: int = Query(1, ge=1, description="Number of result pages to scrape"),
    ) -> list[dict[str, Any]]:
        db = Database(db_path)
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
