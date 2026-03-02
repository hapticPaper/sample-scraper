# Getty Images Scraper

Scrapes Getty Images search results and serves them via a REST API. Results are cached in SQLite for 5 days; stale or missing cache triggers a fresh scrape.

## Requirements

- Python 3.11+
- Conda env `kalepa` (or any env with dependencies installed)

## Setup

```bash
conda activate kalepa
pip install -r image_scraper/requirements.txt
playwright install chromium
```

## Running the server

```bash
cd /Users/smashy/sandbox/kalepa-pair
python -m image_scraper.main
```

Server starts on `http://localhost:8080`.

## API

### `GET /images`

| Parameter  | Type | Required | Default | Description |
|---|---|---|---|---|
| `category` | string | yes | — | Getty Images search phrase |
| `pages`    | int    | no  | `1` | Number of result pages to scrape (≥ 1) |

**Behavior:**
- If cached results exist and are < 5 days old, returns them immediately (no scraping)
- If cache is missing or stale, launches Playwright, scrapes `pages` result pages in parallel, saves to SQLite, then returns results

**Examples:**

```bash
# Search for cats (1 page, ~60-70 results)
curl "http://localhost:8080/images?category=cat"

# Search for sunsets, scrape 3 pages in parallel
curl "http://localhost:8080/images?category=sunset&pages=3"

# Pretty-print
curl "http://localhost:8080/images?category=dog" | python -m json.tool | head -40
```

**Response** — JSON array of image objects:

```json
[
  {
    "id": "1500448395",
    "category": "cat",
    "detail_url": "https://www.gettyimages.com/detail/photo/cat-taking-a-selfie-royalty-free-image/1500448395",
    "thumbnail_url": "https://media.gettyimages.com/id/1500448395/photo/cat-taking-a-selfie.jpg?s=612x612&...",
    "title": "Cat taking a selfie",
    "photographer": "Kseniya Ovchinnikova",
    "collection": null,
    "scraped_at": "2026-03-02T20:00:00Z"
  },
  ...
]
```

## Running tests

Unit tests only (no network, ~0.2s):

```bash
cd /Users/smashy/sandbox/kalepa-pair
python -m pytest tests/ -v
```

Integration smoke test (hits live Getty Images, ~30-60s):

```bash
python -c "
import asyncio
from image_scraper.scraper import scrape_pages

async def main():
    results = await scrape_pages('cat', n_pages=1)
    print(f'Got {len(results)} results')
    if results:
        print(f'  id={results[0].id}')
        print(f'  photographer={results[0].photographer}')

asyncio.run(main())
"
```

## Interactive API docs

FastAPI generates docs automatically at `http://localhost:8080/docs`.

## Notes

- **Cache file:** `getty_cache.db` (SQLite) in the project root. Delete it to force a fresh scrape of all categories.
- **Selectors:** Getty Images uses schema.org `<meta itemprop="...">` tags for structured data. If results come back empty after a site update, re-run the smoke test and check the HTML structure.
- **Parallelism:** Multi-page scrapes fan out via `asyncio.gather` — each page opens its own Chromium context.
