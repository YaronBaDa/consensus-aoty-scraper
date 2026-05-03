# Consensus AOTY Scraper

Scrapes **Album of The Year** (`albumoftheyear.org`) using `curl_cffi` browser fingerprint impersonation to bypass Cloudflare protection.

## What it collects

| Field | Source | Notes |
|-------|--------|-------|
| `rank` | List page | Position on chart |
| `title` | List page | Album name |
| `artist` | List page | Artist name |
| `critic_score` | List page | 0–100 |
| `critic_reviews` | List page | Number of reviews |
| `user_score` | Album detail page | 0–100 (requires extra fetch) |
| `user_ratings` | Album detail page | Number of user ratings |
| `release_date` | List page | e.g. "January 5, 2025" |
| `genres` | List page | Primary + secondary |
| `cover_url` | List page | CDN image URL |
| `aoty_id` | Derived | e.g. "1507961" |
| `aoty_url` | Derived | Full AOTY permalink |

## Install

```bash
pip install -r requirements.txt
```

## Usage

### Scrape a year (highest-rated albums)

```bash
python aoty_scraper.py --year 2025 --pages 2 --output aoty_2025.json
```

- `--pages 2` ≈ 50 albums (25 per page)
- Omit `--no-user-scores` to also fetch user scores from each album page (slower)

### Scrape an artist discography

```bash
python aoty_scraper.py --artist 183-kanye-west --output kanye.json
```

### CSV output

```bash
python aoty_scraper.py --year 2025 --pages 5 --output aoty.csv --format csv
```

### Options

| Flag | Default | Description |
|------|---------|-------------|
| `--year` | Current year | Year to scrape |
| `--pages` | 5 | Chart pages (25 albums/page) |
| `--delay` | 1.5 | Seconds between requests |
| `--no-user-scores` | False | Skip album detail pages |
| `--output` | `aoty_output.json` | Output file path |
| `--format` | `json` | `json` or `csv` |

## How it bypasses Cloudflare

Uses [`curl_cffi`](https://github.com/lexiforest/curl_cffi) to impersonate Chrome 124 at the TLS + HTTP/2 fingerprint level. This is enough to get past AOTY's Cloudflare challenge without Selenium or CAPTCHA solving.

## Rate limiting

- Default 1.5s delay between requests
- HTTP caching enabled (saves to `.cache/`)
- Polite scraping — respect the site

## Integration with Consensus

The output JSON can be merged into the main Consensus dataset by matching on `aoty_id` or cross-referencing via MusicBrainz/Discogs. AOTY provides:
- **Critic scores** (comparable to Metacritic)
- **User scores** (comparable to RYM, though smaller community)
