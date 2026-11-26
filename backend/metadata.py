"""Internet metadata lookup and local poster caching for Local Movie Browser."""

from __future__ import annotations

import difflib
import hashlib
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from backend.database import MovieDatabase

_USER_AGENT = "LocalMovieBrowser/1.0"
_HTTP_TIMEOUT = 12


def _normalize_title(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _score_candidate(
    query_title: str,
    query_year: int | None,
    cand_title: str,
    cand_year: int | None,
) -> float:
    q_norm = _normalize_title(query_title)
    c_norm = _normalize_title(cand_title)
    if not q_norm or not c_norm:
        return 0.0
    score = difflib.SequenceMatcher(None, q_norm, c_norm).ratio()
    if q_norm == c_norm:
        score += 0.15
    if query_year and cand_year:
        diff = abs(query_year - cand_year)
        if diff == 0:
            score += 0.30
        elif diff == 1:
            score += 0.10
        else:
            score -= 0.18
    return score


def _http_get_json(url: str, timeout: int = _HTTP_TIMEOUT) -> dict | list | None:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read().decode("utf-8", errors="replace")
        return json.loads(data)


def _guess_image_ext(url: str, content_type: str | None) -> str:
    ct = (content_type or "").lower()
    if "png" in ct:
        return ".png"
    if "webp" in ct:
        return ".webp"
    path = urllib.parse.urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def download_image(url: str, posters_dir: Path, prefix: str) -> str:
    """Download an image URL into ``posters_dir`` and return the saved filename."""
    if not url:
        return ""
    posters_dir.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        content = resp.read()
        if not content or len(content) < 256:
            return ""
        ext = _guess_image_ext(url, resp.headers.get("Content-Type"))

    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    filename = f"{prefix}_{digest}{ext}"
    target = posters_dir / filename
    tmp = posters_dir / f".{filename}.tmp"
    tmp.write_bytes(content)
    tmp.replace(target)
    return filename


def _fetch_tmdb(title: str, year: int | None, api_key: str) -> dict | None:
    """Fetch movie metadata from TMDB API v3."""
    if not api_key:
        return None
    params = {"api_key": api_key, "query": title, "include_adult": "false"}
    if year:
        params["year"] = str(year)
    search_url = f"https://api.themoviedb.org/3/search/movie?{urllib.parse.urlencode(params)}"
    payload = _http_get_json(search_url)
    results = (payload or {}).get("results") if isinstance(payload, dict) else None
    if not results and year:
        # Retry without year constraint in case release year differs slightly.
        params.pop("year", None)
        payload = _http_get_json(f"https://api.themoviedb.org/3/search/movie?{urllib.parse.urlencode(params)}")
        results = (payload or {}).get("results") if isinstance(payload, dict) else None
    if not results:
        return None

    best_item = None
    best_score = -1.0
    for item in results[:8]:
        cand_title = item.get("title") or item.get("original_title") or ""
        release_date = item.get("release_date") or ""
        cand_year = int(release_date[:4]) if len(release_date) >= 4 and release_date[:4].isdigit() else None
        score = _score_candidate(title, year, cand_title, cand_year)
        if score > best_score:
            best_score = score
            best_item = item

    if not best_item or best_score < 0.45:
        return None

    movie_tmdb_id = best_item.get("id")
    details: dict = best_item
    if movie_tmdb_id:
        detail_url = f"https://api.themoviedb.org/3/movie/{movie_tmdb_id}?api_key={urllib.parse.quote(api_key)}"
        try:
            fetched_details = _http_get_json(detail_url)
            if isinstance(fetched_details, dict) and fetched_details.get("id"):
                details = fetched_details
        except Exception:
            pass

    release_date = details.get("release_date") or ""
    parsed_year = int(release_date[:4]) if len(release_date) >= 4 and release_date[:4].isdigit() else year
    genres = [g["name"] for g in details.get("genres", []) if isinstance(g, dict) and g.get("name")]
    poster_path = details.get("poster_path") or ""
    backdrop_path = details.get("backdrop_path") or ""
    vote_avg = details.get("vote_average")
    runtime = details.get("runtime")

    return {
        "display_title": details.get("title") or title,
        "year": parsed_year,
        "genres": genres,
        "overview": (details.get("overview") or "").strip(),
        "rating": round(float(vote_avg), 1) if vote_avg else None,
        "runtime_minutes": int(runtime) if runtime else None,
        "content_rating": "",
        "poster_url": f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else "",
        "backdrop_url": f"https://image.tmdb.org/t/p/w1280{backdrop_path}" if backdrop_path else "",
        "metadata_source": "tmdb",
    }


def _fetch_itunes(title: str, year: int | None) -> dict | None:
    """Fetch movie metadata from the zero-config public iTunes Search API."""
    query_str = f"{title} {year}" if year else title
    params = {
        "term": query_str,
        "country": "US",
        "limit": "25",
    }
    url = f"https://itunes.apple.com/search?{urllib.parse.urlencode(params)}"
    payload = _http_get_json(url)
    results = [
        r for r in ((payload or {}).get("results") or [])
        if isinstance(r, dict) and r.get("kind") == "feature-movie"
    ]

    if not results and year:
        params["term"] = title
        payload = _http_get_json(f"https://itunes.apple.com/search?{urllib.parse.urlencode(params)}")
        results = [
            r for r in ((payload or {}).get("results") or [])
            if isinstance(r, dict) and r.get("kind") == "feature-movie"
        ]

    if not results:
        return None

    best_item = None
    best_score = -1.0
    for item in results:
        cand_title = item.get("trackName") or ""
        release_date = item.get("releaseDate") or ""
        cand_year = int(release_date[:4]) if len(release_date) >= 4 and release_date[:4].isdigit() else None
        score = _score_candidate(title, year, cand_title, cand_year)
        if score > best_score:
            best_score = score
            best_item = item

    if not best_item or best_score < 0.55:
        return None

    release_date = best_item.get("releaseDate") or ""
    parsed_year = int(release_date[:4]) if len(release_date) >= 4 and release_date[:4].isdigit() else year
    genre = (best_item.get("primaryGenreName") or "").strip()
    art = (best_item.get("artworkUrl100") or best_item.get("artworkUrl60") or "").strip()
    poster_url = re.sub(r"\d+x\d+bb", "600x600bb", art) if art else ""
    backdrop_url = re.sub(r"\d+x\d+bb", "1200x1200bb", art) if art else ""
    millis = best_item.get("trackTimeMillis")
    runtime = int(round(millis / 60000)) if isinstance(millis, (int, float)) and millis > 0 else None
    overview = (best_item.get("longDescription") or best_item.get("shortDescription") or "").strip()

    return {
        "display_title": (best_item.get("trackName") or title).strip(),
        "year": parsed_year,
        "genres": [genre] if genre else [],
        "overview": overview,
        "rating": None,
        "runtime_minutes": runtime,
        "content_rating": (best_item.get("contentAdvisoryRating") or "").strip(),
        "poster_url": poster_url,
        "backdrop_url": backdrop_url,
        "metadata_source": "itunes",
    }


_WIKI_GENRE_PATTERNS: list[tuple[str, str]] = [
    ("science fiction", "Sci-Fi"),
    ("sci-fi", "Sci-Fi"),
    ("action", "Action"),
    ("adventure", "Adventure"),
    ("animated", "Animation"),
    ("animation", "Animation"),
    ("biography", "Biography"),
    ("biographical", "Biography"),
    ("comedy", "Comedy"),
    ("crime", "Crime"),
    ("documentary", "Documentary"),
    ("drama", "Drama"),
    ("family", "Family"),
    ("fantasy", "Fantasy"),
    ("horror", "Horror"),
    ("mystery", "Mystery"),
    ("musical", "Musical"),
    ("romance", "Romance"),
    ("romantic", "Romance"),
    ("thriller", "Thriller"),
    ("war", "War"),
    ("western", "Western"),
    ("superhero", "Action"),
]


def extract_genres_from_categories(categories: list[str], extract_text: str = "") -> list[str]:
    """Extract clean canonical movie genres from Wikipedia categories and lead sentence."""
    found: list[str] = []
    film_cats = [c.lower() for c in categories if "film" in c.lower()]
    corpus = " ".join(film_cats)
    if not corpus and extract_text:
        corpus = extract_text[:300].lower()

    for keyword, label in _WIKI_GENRE_PATTERNS:
        if re.search(rf"\b{re.escape(keyword)}\b", corpus) and label not in found:
            found.append(label)
        if len(found) >= 4:
            break
    return found


def _fetch_wikipedia_enrichment(title: str, year: int | None) -> tuple[list[str], str]:
    """Fetch genres and lead overview from Wikipedia when IMDb suggestion is used."""
    query = f"{title} {year} film" if year else f"{title} film"
    search_url = (
        "https://en.wikipedia.org/w/api.php?"
        + urllib.parse.urlencode({
            "action": "query",
            "list": "search",
            "format": "json",
            "srlimit": "3",
            "srsearch": query,
        })
    )
    search_data = _http_get_json(search_url)
    hits = ((search_data or {}).get("query") or {}).get("search") or []
    if not hits:
        return [], ""

    # Prefer a hit whose title closely matches the movie title
    chosen_title = ""
    best_score = -1.0
    for hit in hits:
        ht = (hit.get("title") or "").strip()
        cleaned_ht = re.sub(r"\s*\([^)]*film[^)]*\)\s*$", "", ht, flags=re.IGNORECASE)
        score = _score_candidate(title, None, cleaned_ht, None)
        if "film" in ht.lower():
            score += 0.05
        if score > best_score:
            best_score = score
            chosen_title = ht

    if not chosen_title or best_score < 0.45:
        return [], ""

    info_url = (
        "https://en.wikipedia.org/w/api.php?"
        + urllib.parse.urlencode({
            "action": "query",
            "format": "json",
            "prop": "extracts|categories",
            "exintro": "1",
            "explaintext": "1",
            "cllimit": "40",
            "titles": chosen_title,
        })
    )
    info_data = _http_get_json(info_url)
    pages = ((info_data or {}).get("query") or {}).get("pages") or {}
    if not pages:
        return [], ""
    page = next(iter(pages.values()))
    extract = (page.get("extract") or "").strip()
    categories = [c.get("title", "") for c in page.get("categories", []) if isinstance(c, dict)]

    # Sanity check that the article is actually about a film
    if extract and "film" not in extract[:250].lower() and not any("film" in c.lower() for c in categories):
        return [], ""

    genres = extract_genres_from_categories(categories, extract)
    # Trim overly long encyclopedic intro to a concise synopsis
    if len(extract) > 420:
        cut = extract[:420].rsplit(".", 1)[0]
        extract = f"{cut}." if len(cut) > 120 else f"{extract[:417].rstrip()}..."
    return genres, extract


def _fetch_imdb_suggestion(title: str, year: int | None) -> dict | None:
    """Fallback metadata lookup using the public IMDb autocomplete endpoint + Wikipedia."""
    norm = _normalize_title(title)
    if not norm:
        return None
    first_char = norm[0] if norm[0].isalnum() else "x"
    encoded = urllib.parse.quote(title)
    url = f"https://v3.sg.media-imdb.com/suggestion/{first_char}/{encoded}.json"
    payload = _http_get_json(url)
    entries = (payload or {}).get("d") if isinstance(payload, dict) else None
    if not entries:
        return None

    best_item = None
    best_score = -1.0
    for item in entries:
        qid = (item.get("qid") or "").lower()
        q = (item.get("q") or "").lower()
        if qid and qid not in ("movie", "tvmovie"):
            continue
        if not qid and q and "feature" not in q:
            continue
        cand_title = item.get("l") or ""
        cand_year = item.get("y") if isinstance(item.get("y"), int) else None
        score = _score_candidate(title, year, cand_title, cand_year)
        if score > best_score:
            best_score = score
            best_item = item

    if not best_item or best_score < 0.48:
        return None

    matched_title = (best_item.get("l") or title).strip()
    matched_year = best_item.get("y") if isinstance(best_item.get("y"), int) else year
    img_info = best_item.get("i") if isinstance(best_item.get("i"), dict) else {}
    raw_img = (img_info.get("imageUrl") or "").strip()
    poster_url = raw_img.replace("._V1_.", "._V1_UX600_.") if "._V1_." in raw_img else raw_img
    stars = (best_item.get("s") or "").strip()

    genres: list[str] = []
    overview = ""
    try:
        genres, wiki_overview = _fetch_wikipedia_enrichment(matched_title, matched_year)
        overview = wiki_overview
    except Exception:
        pass

    if not overview and stars:
        overview = f"Starring: {stars}"

    return {
        "display_title": matched_title,
        "year": matched_year,
        "genres": genres,
        "overview": overview,
        "rating": None,
        "runtime_minutes": None,
        "content_rating": "",
        "poster_url": poster_url,
        "backdrop_url": "",
        "metadata_source": "imdb+wiki" if genres or overview != f"Starring: {stars}" else "imdb",
    }


def lookup_movie_metadata(title: str, year: int | None, tmdb_api_key: str = "") -> dict | None:
    """Query configured metadata providers in priority order."""
    providers: list[Callable[[], dict | None]] = []
    if tmdb_api_key:
        providers.append(lambda: _fetch_tmdb(title, year, tmdb_api_key))
    providers.append(lambda: _fetch_itunes(title, year))
    providers.append(lambda: _fetch_imdb_suggestion(title, year))

    for provider in providers:
        try:
            result = provider()
            if result:
                return result
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            continue
    return None


class MetadataWorker:
    """Background worker that enriches pending movies with internet metadata & cached posters."""

    def __init__(
        self,
        db: MovieDatabase,
        posters_dir: Path,
        get_tmdb_key: Callable[[], str],
        on_movie_updated: Callable[[dict], None] | None = None,
        on_queue_change: Callable[[int], None] | None = None,
        fetcher: Callable[[str, int | None, str], dict | None] | None = None,
    ) -> None:
        self._db = db
        self._posters_dir = posters_dir
        self._get_tmdb_key = get_tmdb_key
        self._on_movie_updated = on_movie_updated
        self._on_queue_change = on_queue_change
        self._fetcher = fetcher or lookup_movie_metadata
        self._queue: queue.Queue[int] = queue.Queue()
        self._queued_ids: set[int] = set()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="MetadataWorker", daemon=True)
        self._thread.start()
        self.enqueue_pending()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def pending_count(self) -> int:
        with self._lock:
            return len(self._queued_ids)

    def enqueue(self, movie_id: int) -> None:
        with self._lock:
            if movie_id in self._queued_ids:
                return
            self._queued_ids.add(movie_id)
            self._queue.put(movie_id)
            count = len(self._queued_ids)
        if self._on_queue_change:
            self._on_queue_change(count)

    def enqueue_pending(self) -> None:
        for movie in self._db.list_pending_movies():
            self.enqueue(int(movie["id"]))

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                movie_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                movie = self._db.get_movie(movie_id)
                if movie is not None:
                    self._process_movie(movie)
            finally:
                with self._lock:
                    self._queued_ids.discard(movie_id)
                    count = len(self._queued_ids)
                self._queue.task_done()
                if self._on_queue_change:
                    self._on_queue_change(count)

    def _process_movie(self, movie: dict) -> None:
        movie_id = int(movie["id"])
        query_title = movie.get("custom_query") or movie.get("clean_title") or movie.get("display_title")
        year = movie.get("year")
        tmdb_key = self._get_tmdb_key()

        meta = self._fetcher(query_title, year, tmdb_key)
        if not meta:
            updated = self._db.update_metadata(
                movie_id,
                metadata_source="",
                metadata_status="not_found",
            )
            if updated and self._on_movie_updated:
                self._on_movie_updated(updated)
            return

        poster_file = movie.get("poster_file") or ""
        backdrop_file = movie.get("backdrop_file") or ""

        poster_url = meta.get("poster_url") or ""
        if poster_url:
            try:
                downloaded = download_image(poster_url, self._posters_dir, f"poster_{movie_id}")
                if downloaded:
                    poster_file = downloaded
            except Exception:
                pass

        backdrop_url = meta.get("backdrop_url") or ""
        if backdrop_url:
            if backdrop_url == poster_url and poster_file:
                backdrop_file = poster_file
            else:
                try:
                    downloaded_bg = download_image(backdrop_url, self._posters_dir, f"backdrop_{movie_id}")
                    if downloaded_bg:
                        backdrop_file = downloaded_bg
                except Exception:
                    pass

        updated = self._db.update_metadata(
            movie_id,
            display_title=meta.get("display_title"),
            year=meta.get("year"),
            genres=meta.get("genres") or [],
            overview=meta.get("overview") or "",
            rating=meta.get("rating"),
            runtime_minutes=meta.get("runtime_minutes"),
            content_rating=meta.get("content_rating") or "",
            poster_file=poster_file,
            backdrop_file=backdrop_file,
            metadata_source=meta.get("metadata_source") or "",
            metadata_status="matched",
        )
        if updated and self._on_movie_updated:
            self._on_movie_updated(updated)
