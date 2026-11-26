"""Thread-safe SQLite persistence for scanned local movies and cached metadata."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class ScannedFile:
    """Represents a video file discovered on disk."""

    file_path: str
    file_name: str
    file_size: int
    modified_time: float
    clean_title: str
    year: int | None


def _row_to_dict(row: sqlite3.Row) -> dict:
    """Convert a SQLite row into an API-ready movie dictionary."""
    try:
        genres = json.loads(row["genres"] or "[]")
    except json.JSONDecodeError:
        genres = []

    return {
        "id": row["id"],
        "file_path": row["file_path"],
        "file_name": row["file_name"],
        "file_size": row["file_size"],
        "modified_time": row["modified_time"],
        "added_at": row["added_at"],
        "clean_title": row["clean_title"],
        "display_title": row["display_title"],
        "year": row["year"],
        "genres": genres,
        "overview": row["overview"],
        "rating": row["rating"],
        "runtime_minutes": row["runtime_minutes"],
        "content_rating": row["content_rating"],
        "poster_url": f"/posters/{row['poster_file']}" if row["poster_file"] else "",
        "backdrop_url": f"/posters/{row['backdrop_file']}" if row["backdrop_file"] else "",
        "poster_file": row["poster_file"],
        "backdrop_file": row["backdrop_file"],
        "metadata_source": row["metadata_source"],
        "metadata_status": row["metadata_status"],
        "custom_query": row["custom_query"],
        "updated_at": row["updated_at"],
    }


class MovieDatabase:
    """Thread-safe SQLite library store."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS movies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT UNIQUE NOT NULL,
                    file_name TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    modified_time REAL NOT NULL DEFAULT 0,
                    added_at REAL NOT NULL,
                    clean_title TEXT NOT NULL,
                    display_title TEXT NOT NULL,
                    year INTEGER,
                    genres TEXT NOT NULL DEFAULT '[]',
                    overview TEXT NOT NULL DEFAULT '',
                    rating REAL,
                    runtime_minutes INTEGER,
                    content_rating TEXT NOT NULL DEFAULT '',
                    poster_file TEXT NOT NULL DEFAULT '',
                    backdrop_file TEXT NOT NULL DEFAULT '',
                    metadata_source TEXT NOT NULL DEFAULT '',
                    metadata_status TEXT NOT NULL DEFAULT 'pending',
                    custom_query TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def list_movies(self) -> list[dict]:
        """Return all movies ordered by newest added first, then display title."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM movies ORDER BY added_at DESC, display_title COLLATE NOCASE ASC"
            ).fetchall()
            return [_row_to_dict(row) for row in rows]

    def get_movie(self, movie_id: int) -> dict | None:
        """Fetch a single movie by numeric ID."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
            return _row_to_dict(row) if row else None

    def get_movie_by_path(self, file_path: str) -> dict | None:
        """Fetch a single movie by normalized file path."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM movies WHERE file_path = ?", (file_path,)).fetchone()
            return _row_to_dict(row) if row else None

    def delete_movie(self, movie_id: int) -> dict | None:
        """Delete a movie row by numeric ID and return the removed movie if found."""
        with self._lock:
            row = self._conn.execute("SELECT * FROM movies WHERE id = ?", (movie_id,)).fetchone()
            if row is None:
                return None
            movie = _row_to_dict(row)
            self._conn.execute("DELETE FROM movies WHERE id = ?", (movie_id,))
            self._conn.commit()
            return movie

    def list_pending_movies(self) -> list[dict]:
        """Return movies waiting for metadata lookup."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM movies WHERE metadata_status = 'pending' ORDER BY added_at DESC"
            ).fetchall()
            return [_row_to_dict(row) for row in rows]

    def referenced_image_files(self) -> set[str]:
        """Return all poster/backdrop filenames currently referenced by movies."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT poster_file, backdrop_file FROM movies"
            ).fetchall()
            refs: set[str] = set()
            for row in rows:
                if row["poster_file"]:
                    refs.add(row["poster_file"])
                if row["backdrop_file"]:
                    refs.add(row["backdrop_file"])
            return refs

    def mark_all_pending(self) -> list[dict]:
        """Mark all movies as pending metadata refresh (e.g. after adding a TMDB key)."""
        now = time.time()
        with self._lock:
            self._conn.execute(
                "UPDATE movies SET metadata_status = 'pending', updated_at = ?",
                (now,),
            )
            self._conn.commit()
            return self.list_pending_movies()

    def sync_scanned_files(
        self, scanned_files: Iterable[ScannedFile]
    ) -> tuple[list[dict], list[dict], list[dict]]:
        """Reconcile database rows with the current list of scanned files on disk.

        Returns ``(added_movies, removed_movies, updated_movies)``.
        """
        now = time.time()
        scanned_by_path = {item.file_path: item for item in scanned_files}
        added_ids: list[int] = []
        updated_ids: list[int] = []
        removed_movies: list[dict] = []

        with self._lock:
            existing_rows = self._conn.execute("SELECT * FROM movies").fetchall()
            existing_by_path = {row["file_path"]: row for row in existing_rows}

            # Remove deleted files
            for existing_path, row in existing_by_path.items():
                if existing_path not in scanned_by_path:
                    removed_movies.append(_row_to_dict(row))
                    self._conn.execute("DELETE FROM movies WHERE id = ?", (row["id"],))

            # Insert new files or update changed file attributes
            for file_path, item in scanned_by_path.items():
                existing = existing_by_path.get(file_path)
                if existing is None:
                    cur = self._conn.execute(
                        """
                        INSERT INTO movies (
                            file_path, file_name, file_size, modified_time, added_at,
                            clean_title, display_title, year, metadata_status, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                        """,
                        (
                            item.file_path,
                            item.file_name,
                            item.file_size,
                            item.modified_time,
                            now,
                            item.clean_title,
                            item.clean_title,
                            item.year,
                            now,
                        ),
                    )
                    if cur.lastrowid is not None:
                        added_ids.append(int(cur.lastrowid))
                elif (
                    existing["file_size"] != item.file_size
                    or abs(float(existing["modified_time"]) - item.modified_time) > 1e-3
                ):
                    self._conn.execute(
                        """
                        UPDATE movies
                        SET file_size = ?, modified_time = ?, file_name = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (item.file_size, item.modified_time, item.file_name, now, existing["id"]),
                    )
                    updated_ids.append(int(existing["id"]))

            self._conn.commit()

            added_movies = [m for mid in added_ids if (m := self.get_movie(mid)) is not None]
            updated_movies = [m for mid in updated_ids if (m := self.get_movie(mid)) is not None]

        return added_movies, removed_movies, updated_movies

    def update_metadata(
        self,
        movie_id: int,
        *,
        display_title: str | None = None,
        year: int | None = None,
        genres: list[str] | None = None,
        overview: str | None = None,
        rating: float | None = None,
        runtime_minutes: int | None = None,
        content_rating: str | None = None,
        poster_file: str | None = None,
        backdrop_file: str | None = None,
        metadata_source: str = "",
        metadata_status: str = "matched",
    ) -> dict | None:
        """Persist fetched metadata for a movie and return the updated record."""
        now = time.time()
        with self._lock:
            existing = self.get_movie(movie_id)
            if existing is None:
                return None

            self._conn.execute(
                """
                UPDATE movies
                SET display_title = ?,
                    year = ?,
                    genres = ?,
                    overview = ?,
                    rating = ?,
                    runtime_minutes = ?,
                    content_rating = ?,
                    poster_file = ?,
                    backdrop_file = ?,
                    metadata_source = ?,
                    metadata_status = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    display_title if display_title else existing["display_title"],
                    year if year is not None else existing["year"],
                    json.dumps(genres if genres is not None else existing["genres"]),
                    overview if overview is not None else existing["overview"],
                    rating if rating is not None else existing["rating"],
                    runtime_minutes if runtime_minutes is not None else existing["runtime_minutes"],
                    content_rating if content_rating is not None else existing["content_rating"],
                    poster_file if poster_file is not None else existing["poster_file"],
                    backdrop_file if backdrop_file is not None else existing["backdrop_file"],
                    metadata_source,
                    metadata_status,
                    now,
                    movie_id,
                ),
            )
            self._conn.commit()
            return self.get_movie(movie_id)

    def set_custom_query(self, movie_id: int, title: str, year: int | None) -> dict | None:
        """Override the search query for a movie and mark it pending for re-fetch."""
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                UPDATE movies
                SET clean_title = ?,
                    display_title = ?,
                    year = ?,
                    custom_query = ?,
                    metadata_status = 'pending',
                    updated_at = ?
                WHERE id = ?
                """,
                (title, title, year, title, now, movie_id),
            )
            self._conn.commit()
            return self.get_movie(movie_id)
