# Getty Images Scraper — Design Doc
_2026-03-02_

## Overview

A Python service that scrapes Getty Images search results, caches them in SQLite, and exposes a REST API. Results are returned from cache when fresh (< 5 days old); otherwise a live scrape is triggered.

## Requirements

- Scrape `https://www.gettyimages.com/search/2/image-film?family=creative&phrase=<query>` and optionally `n` paginated pages
- Store results in SQLite with 5-day cache TTL per search category
- Expose `GET /images?category=<search>&pages=<n>` (pages defaults to 1)
- Fan-out page scraping in parallel via `asyncio.gather()`
- Pydantic models are the single source of truth for data shape

## Data Model

### `ImageResult` (Pydantic + SQLite row)

| Field | Type | Notes |
|---|---|---|
| `id` | `str` | Getty asset ID (primary key) |
| `category` | `str` | Search phrase |
| `detail_url` | `str` | Link to Getty detail page |
| `thumbnail_url` | `str` | Preview image src |
| `title` | `str \| None` | Alt text / caption |
| `photographer` | `str \| None` | Contributor name |
| `collection` | `str \| None` | e.g. "Getty Images" |
| `scraped_at` | `datetime` | UTC timestamp |

### `SearchCache` (Pydantic + SQLite row)

| Field | Type | Notes |
|---|---|---|
| `category` | `str` | Primary key |
| `last_scraped` | `datetime` | UTC timestamp |
| `page_count` | `int` | Pages scraped |

## Architecture

```
image_scraper/
├── models.py       # Pydantic: ImageResult, SearchCache
├── db.py           # aiosqlite: init, upsert, fetch, freshness check
├── scraper.py      # async Playwright + BS4: scrape_page(), scrape_pages()
├── main.py         # FastAPI: GET /images
└── requirements.txt
```

## Request Flow

1. `GET /images?category=cat&pages=2` arrives at FastAPI handler
2. Handler calls `db.is_fresh("cat")` — if True, return cached `images` rows as JSON
3. If stale/missing: call `scraper.scrape_pages("cat", 2)`
4. `scrape_pages` runs `asyncio.gather(scrape_page("cat", 1), scrape_page("cat", 2))`
5. Each `scrape_page`: launch Playwright browser context → load Getty URL → wait for image cards → parse HTML with BS4 → return `list[ImageResult]`
6. Results upserted into `images` table; `search_cache` row updated
7. Full result list serialized to JSON and returned

## Scraper URL Pattern

- Page 1: `https://www.gettyimages.com/search/2/image-film?family=creative&phrase={query}`
- Page N: `https://www.gettyimages.com/search/2/image-film?family=creative&phrase={query}&page={n}`

## Key Decisions

- **Async Playwright** over Selenium: Getty is JS-rendered; async Playwright composes naturally with FastAPI and `asyncio.gather()` fan-out
- **aiosqlite** for non-blocking DB access from async handlers
- **BeautifulSoup** for HTML parsing after Playwright renders the page
- **Upsert on `id`** so re-scraping the same category refreshes stale records without duplicates
- `scrape_pages()` is the sole interface between API and scraper — internal implementation can be swapped (proxies, rate limiting) without touching the API layer
