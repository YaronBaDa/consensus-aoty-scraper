#!/usr/bin/env python3
"""
Album of The Year (AOTY) Scraper
================================
Uses curl_cffi for TLS fingerprint impersonation to bypass Cloudflare.
Extracts critic scores, user scores, genres, and metadata.

Usage:
    python aoty_scraper.py --year 2025 --pages 5 --output aoty_2025.json
"""

import argparse
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from curl_cffi import requests

BASE_URL = "https://www.albumoftheyear.org"
DEFAULT_DELAY = 1.5
CACHE_DIR = Path(__file__).parent / ".cache"


@dataclass
class Album:
    rank: Optional[int] = None
    title: str = ""
    artist: str = ""
    aoty_url: str = ""
    aoty_id: str = ""
    critic_score: Optional[int] = None
    critic_reviews: Optional[int] = None
    user_score: Optional[int] = None
    user_ratings: Optional[int] = None
    release_date: str = ""
    genres: List[str] = field(default_factory=list)
    cover_url: str = ""
    year: Optional[int] = None
    scraped_at: str = ""


class AOTYScraper:
    def __init__(self, delay: float = DEFAULT_DELAY, cache: bool = True):
        self.delay = delay
        self.cache = cache
        self.session = requests.Session(impersonate="chrome124")
        if cache:
            CACHE_DIR.mkdir(exist_ok=True)

    def _cache_path(self, url: str) -> Path:
        key = re.sub(r"[^a-zA-Z0-9]", "_", url)
        return CACHE_DIR / f"{key}.html"

    def _fetch(self, url: str, use_cache: bool = True) -> str:
        """Fetch a URL with caching and polite delays."""
        cache_file = self._cache_path(url)
        if use_cache and cache_file.exists():
            return cache_file.read_text(encoding="utf-8")

        time.sleep(self.delay)
        resp = self.session.get(url, timeout=20)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} for {url}")
        html = resp.text
        if use_cache and self.cache:
            cache_file.write_text(html, encoding="utf-8")
        return html

    def _parse_album_list_page(self, html: str, year: int) -> List[Album]:
        """Parse a chart/list page into Album objects (without user scores)."""
        soup = BeautifulSoup(html, "html.parser")
        rows = soup.find_all("div", class_="albumListRow")
        albums: List[Album] = []

        for row in rows:
            album = self._parse_list_row(row, year)
            if album:
                albums.append(album)

        return albums

    def _parse_list_row(self, row, year: int) -> Optional[Album]:
        """Parse a single albumListRow."""
        # Rank
        rank_span = row.find("span", class_="albumListRank")
        rank = None
        if rank_span:
            m = re.search(r"(\d+)", rank_span.get_text(strip=True))
            if m:
                rank = int(m.group(1))

        # Album link (contains "Artist - Album")
        link = row.find("a", href=re.compile(r"/album/\d+"))
        if not link:
            return None

        full_text = link.get_text(strip=True)
        aoty_url = urljoin(BASE_URL, link["href"])
        aoty_id = self._extract_album_id(aoty_url)

        # Split "Artist - Album"
        if " - " in full_text:
            artist, title = full_text.split(" - ", 1)
        else:
            artist = ""
            title = full_text

        # Release date
        date_div = row.find("div", class_="albumListDate")
        release_date = date_div.get_text(strip=True) if date_div else ""

        # Genres
        genre_div = row.find("div", class_="albumListGenre")
        genres = []
        if genre_div:
            for a in genre_div.find_all("a", href=True):
                g = a.get_text(strip=True)
                if g:
                    genres.append(g)

        # Critic score
        critic_score = None
        critic_reviews = None
        score_container = row.find("div", class_="albumListScoreContainer")
        if score_container:
            score_val = score_container.find("div", class_="scoreValue")
            if score_val:
                try:
                    critic_score = int(score_val.get_text(strip=True))
                except ValueError:
                    pass
            reviews_strong = score_container.find("strong")
            if reviews_strong:
                try:
                    critic_reviews = int(reviews_strong.get_text(strip=True))
                except ValueError:
                    pass

        # Cover image
        cover_div = row.find("div", class_="albumListCover")
        cover_url = ""
        if cover_div:
            img = cover_div.find("img")
            if img and img.get("src"):
                cover_url = img["src"]

        return Album(
            rank=rank,
            title=title,
            artist=artist,
            aoty_url=aoty_url,
            aoty_id=aoty_id,
            critic_score=critic_score,
            critic_reviews=critic_reviews,
            release_date=release_date,
            genres=genres,
            cover_url=cover_url,
            year=year,
            scraped_at=datetime.utcnow().isoformat(),
        )

    def _extract_album_id(self, url: str) -> str:
        m = re.search(r"/album/(\d+)", url)
        return m.group(1) if m else ""

    def fetch_user_score(self, album: Album) -> Album:
        """Scrape the album detail page to get user score and rating count."""
        try:
            html = self._fetch(album.aoty_url)
        except RuntimeError as e:
            print(f"  [warn] Could not fetch {album.aoty_url}: {e}")
            return album

        soup = BeautifulSoup(html, "html.parser")

        # User score
        user_score_div = soup.find("div", class_="albumUserScore")
        if user_score_div:
            try:
                album.user_score = int(user_score_div.get_text(strip=True))
            except ValueError:
                pass

        # User ratings count (often near user score, e.g. "1,234 ratings")
        # Look for text patterns like "X ratings" or "X user ratings"
        ratings_text = soup.find(string=re.compile(r"[\d,]+\s+ratings?"))
        if ratings_text:
            m = re.search(r"([\d,]+)", ratings_text)
            if m:
                try:
                    album.user_ratings = int(m.group(1).replace(",", ""))
                except ValueError:
                    pass

        return album

    def scrape_year(self, year: int, pages: int = 5, fetch_user_scores: bool = True) -> List[Album]:
        """
        Scrape AOTY highest-rated albums for a given year.
        Pages are 1-indexed on AOTY (each page has ~25 albums).
        """
        all_albums: List[Album] = []

        for page in range(1, pages + 1):
            url = f"{BASE_URL}/ratings/6-highest-rated/{year}/{page}"
            print(f"[list] Fetching page {page}/{pages}: {url}")
            try:
                html = self._fetch(url)
            except RuntimeError as e:
                print(f"  [error] {e}")
                continue

            albums = self._parse_album_list_page(html, year)
            print(f"  Found {len(albums)} albums")
            all_albums.extend(albums)

        if fetch_user_scores:
            print(f"\n[user scores] Fetching detail pages for {len(all_albums)} albums...")
            for i, album in enumerate(all_albums, 1):
                print(f"  [{i}/{len(all_albums)}] {album.artist} - {album.title}")
                all_albums[i - 1] = self.fetch_user_score(album)

        return all_albums

    def scrape_artist(self, artist_slug: str) -> List[Album]:
        """Scrape all albums for an artist by slug, e.g. '183-kanye-west'."""
        url = f"{BASE_URL}/artist/{artist_slug}/"
        print(f"[artist] Fetching {url}")
        html = self._fetch(url)
        soup = BeautifulSoup(html, "html.parser")

        # Artist pages use albumBlock instead of albumListRow
        blocks = soup.find_all("div", class_="albumBlock")
        albums: List[Album] = []
        for block in blocks:
            link = block.find("a", href=re.compile(r"/album/\d+"))
            if not link:
                continue
            title = link.get_text(strip=True)
            aoty_url = urljoin(BASE_URL, link["href"])
            aoty_id = self._extract_album_id(aoty_url)

            # Try to extract score from block
            score = None
            score_div = block.find("div", class_=re.compile(r"score"))
            if score_div:
                try:
                    score = int(score_div.get_text(strip=True))
                except ValueError:
                    pass

            albums.append(Album(
                title=title,
                aoty_url=aoty_url,
                aoty_id=aoty_id,
                critic_score=score,
                scraped_at=datetime.utcnow().isoformat(),
            ))

        return albums


def save_json(albums: List[Album], path: str):
    data = [asdict(a) for a in albums]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"[saved] {len(albums)} albums to {path}")


def save_csv(albums: List[Album], path: str):
    import csv
    if not albums:
        print("[warn] No albums to save")
        return
    keys = list(asdict(albums[0]).keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        for a in albums:
            writer.writerow(asdict(a))
    print(f"[saved] {len(albums)} albums to {path}")


def main():
    parser = argparse.ArgumentParser(description="Scrape Album of The Year")
    parser.add_argument("--year", type=int, default=datetime.now().year, help="Year to scrape")
    parser.add_argument("--pages", type=int, default=5, help="Number of pages (25 albums/page)")
    parser.add_argument("--output", type=str, default="aoty_output.json", help="Output file")
    parser.add_argument("--format", type=str, choices=["json", "csv"], default="json", help="Output format")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="Seconds between requests")
    parser.add_argument("--no-user-scores", action="store_true", help="Skip fetching individual user scores")
    parser.add_argument("--artist", type=str, default=None, help="Artist slug to scrape instead of year charts")
    args = parser.parse_args()

    scraper = AOTYScraper(delay=args.delay)

    if args.artist:
        albums = scraper.scrape_artist(args.artist)
    else:
        albums = scraper.scrape_year(
            year=args.year,
            pages=args.pages,
            fetch_user_scores=not args.no_user_scores,
        )

    if args.format == "json":
        save_json(albums, args.output)
    else:
        save_csv(albums, args.output)

    # Summary
    critic_scores = [a.critic_score for a in albums if a.critic_score is not None]
    user_scores = [a.user_score for a in albums if a.user_score is not None]
    print(f"\n[summary] Total albums: {len(albums)}")
    print(f"[summary] With critic scores: {len(critic_scores)}")
    print(f"[summary] With user scores: {len(user_scores)}")
    if critic_scores:
        print(f"[summary] Avg critic score: {sum(critic_scores)/len(critic_scores):.1f}")
    if user_scores:
        print(f"[summary] Avg user score: {sum(user_scores)/len(user_scores):.1f}")


if __name__ == "__main__":
    main()
