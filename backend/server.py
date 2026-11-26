"""HTTP REST API, static asset server, and SSE event broker."""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import select
import socket
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse

from backend.config import AppConfig, _normalize_dir_list, load_config, save_config
from backend.database import MovieDatabase
from backend.metadata import MetadataWorker
from backend.trash import RecycleBinError, move_to_recycle_bin
from backend.vlc_launcher import VLCLaunchError, launch_in_vlc
from backend.watcher import LibraryWatcher


def _pick_folder_native() -> str:
    """Open a native OS folder chooser dialog in an isolated subprocess."""
    script = (
        "import tkinter as tk; from tkinter import filedialog; "
        "root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True); "
        "path = filedialog.askdirectory(title='Select Movies Folder'); "
        "root.destroy(); print(path or '', end='')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Folder picker failed")
    return proc.stdout.strip()


class SSEBroker:
    """Manages active Server-Sent Events client queues."""

    def __init__(self, on_clients_change: Callable[[int], None] | None = None) -> None:
        self._clients: set[queue.Queue[str]] = set()
        self._lock = threading.Lock()
        self._on_clients_change = on_clients_change

    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=128)
        with self._lock:
            self._clients.add(q)
            count = len(self._clients)
        if self._on_clients_change:
            self._on_clients_change(count)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        removed = False
        with self._lock:
            if q in self._clients:
                self._clients.discard(q)
                removed = True
            count = len(self._clients)
        if removed and self._on_clients_change:
            self._on_clients_change(count)

    def publish(self, event_name: str, payload: dict) -> None:
        frame = f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            try:
                q.put_nowait(frame)
            except queue.Full:
                self.unsubscribe(q)


class AppContext:
    """Coordinates configuration, database, watcher, metadata worker, and SSE broker."""

    def __init__(
        self,
        base_dir: Path,
        *,
        config_path: Path | None = None,
        db_path: Path | None = None,
        posters_dir: Path | None = None,
        frontend_dir: Path | None = None,
        metadata_fetcher: Callable[[str, int | None, str], dict | None] | None = None,
        vlc_launcher: Callable[[str, AppConfig], None] | None = None,
        file_deleter: Callable[[str, AppConfig], None] | None = None,
        folder_picker: Callable[[], str] | None = None,
        reconcile_interval: float = 8.0,
        idle_shutdown_seconds: float | None = None,
        on_idle_shutdown: Callable[[], None] | None = None,
    ) -> None:
        self.base_dir = base_dir
        self.config_path = config_path or (base_dir / "config.json")
        self.db_path = db_path or (base_dir / "data" / "library.db")
        self.posters_dir = posters_dir or (base_dir / "data" / "posters")
        self.frontend_dir = frontend_dir or (base_dir / "frontend")

        self._config_lock = threading.RLock()
        self._config = load_config(self.config_path)
        self.db = MovieDatabase(self.db_path)

        self._idle_lock = threading.Lock()
        self._idle_shutdown_seconds = idle_shutdown_seconds
        self._on_idle_shutdown = on_idle_shutdown
        self._has_seen_sse_client = False
        self._idle_timer: threading.Timer | None = None
        self._stopped = False

        self.sse = SSEBroker(on_clients_change=self._handle_sse_clients_change)
        self._vlc_launcher = vlc_launcher or launch_in_vlc
        self._file_deleter = file_deleter or move_to_recycle_bin
        self._folder_picker = folder_picker or _pick_folder_native

        self.metadata_worker = MetadataWorker(
            db=self.db,
            posters_dir=self.posters_dir,
            get_tmdb_key=lambda: self.get_config().tmdb_api_key,
            on_movie_updated=self._handle_movie_updated,
            on_queue_change=self._handle_queue_change,
            fetcher=metadata_fetcher,
        )

        self.watcher = LibraryWatcher(
            get_config=self.get_config,
            db=self.db,
            on_sync=self._handle_library_sync,
            on_scan_status=self._handle_scan_status,
            on_watch_change=lambda _active: self.sse.publish("connected", self.get_public_config()),
            reconcile_interval=reconcile_interval,
        )

    def get_config(self) -> AppConfig:
        with self._config_lock:
            return self._config

    def get_directory_statuses(self) -> list[dict]:
        """Return status and movie count for every configured directory."""
        cfg = self.get_config()
        movies = self.db.list_movies()
        movie_paths = [Path(m["file_path"]).resolve() for m in movies]

        statuses: list[dict] = []
        for raw_dir in cfg.movies_dirs:
            resolved = Path(os.path.expandvars(os.path.expanduser(raw_dir))).resolve()
            exists = resolved.exists() and resolved.is_dir()
            count = sum(1 for mp in movie_paths if mp.is_relative_to(resolved))
            statuses.append(
                {
                    "path": raw_dir,
                    "resolved_path": str(resolved),
                    "exists": exists,
                    "watching": self.watcher.is_watching_path(resolved) if exists else False,
                    "movie_count": count,
                }
            )
        return statuses

    def get_public_config(self) -> dict:
        cfg = self.get_config()
        dir_statuses = self.get_directory_statuses()
        missing_dirs = [s["path"] for s in dir_statuses if not s["exists"]]
        return {
            "movies_dirs": list(cfg.movies_dirs),
            "movies_dir": dir_statuses[0]["resolved_path"] if dir_statuses else "",
            "dir_exists": len(dir_statuses) > 0 and len(missing_dirs) == 0,
            "any_dir_exists": any(s["exists"] for s in dir_statuses),
            "missing_dirs": missing_dirs,
            "dir_statuses": dir_statuses,
            "vlc_found": cfg.resolved_vlc_path() is not None,
            "has_tmdb_key": bool(cfg.tmdb_api_key),
            "watching": self.watcher.is_watching,
        }

    def update_directories(self, directories: list[str]) -> dict:
        """Persist updated movie directories, reload watchers, and rescan immediately."""
        cleaned = _normalize_dir_list([str(d) for d in directories])
        with self._config_lock:
            self._config.movies_dirs = cleaned
            save_config(self._config, self.config_path)

        self.watcher.reload_directories()
        self.watcher.trigger_rescan()
        public_cfg = self.get_public_config()
        self.sse.publish("connected", public_cfg)
        return public_cfg

    def update_tmdb_key(self, tmdb_api_key: str) -> dict:
        with self._config_lock:
            self._config.tmdb_api_key = tmdb_api_key.strip()
            save_config(self._config, self.config_path)
        pending = self.db.mark_all_pending()
        for movie in pending:
            self.metadata_worker.enqueue(int(movie["id"]))
        return self.get_public_config()

    def delete_movie(self, movie_id: int) -> dict | None:
        """Move a movie's file to Recycle Bin, remove its DB row, and notify SSE clients."""
        movie = self.db.get_movie(movie_id)
        if not movie:
            return None

        self._file_deleter(movie["file_path"], self.get_config())

        removed = self.db.delete_movie(movie_id)
        if removed is None:
            return None

        self._cleanup_orphaned_images([removed])
        self.sse.publish(
            "library_sync",
            {
                "added": [],
                "removed_ids": [int(removed["id"])],
                "updated": [],
                "config": self.get_public_config(),
            },
        )
        return removed

    def start(self) -> None:
        self.posters_dir.mkdir(parents=True, exist_ok=True)
        self.metadata_worker.start()
        self.watcher.start()

    def stop(self) -> None:
        with self._idle_lock:
            self._stopped = True
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
        self.watcher.stop()
        self.metadata_worker.stop()
        self.db.close()

    def _handle_sse_clients_change(self, count: int) -> None:
        if self._idle_shutdown_seconds is None or self._on_idle_shutdown is None:
            return
        with self._idle_lock:
            if self._stopped:
                return
            if count > 0:
                self._has_seen_sse_client = True
                if self._idle_timer is not None:
                    self._idle_timer.cancel()
                    self._idle_timer = None
                return
            if not self._has_seen_sse_client:
                return
            if self._idle_timer is not None:
                self._idle_timer.cancel()
            timer = threading.Timer(self._idle_shutdown_seconds, self._trigger_idle_shutdown)
            timer.daemon = True
            self._idle_timer = timer
            timer.start()

    def _trigger_idle_shutdown(self) -> None:
        with self._idle_lock:
            self._idle_timer = None
            if self._stopped or self.sse.client_count() > 0:
                return
        if self._on_idle_shutdown:
            self._on_idle_shutdown()

    def _cleanup_orphaned_images(self, removed: list[dict]) -> None:
        if not removed or not self.posters_dir.exists():
            return
        still_used = self.db.referenced_image_files()
        for movie in removed:
            for key in ("poster_file", "backdrop_file"):
                fname = movie.get(key) or ""
                if fname and fname not in still_used:
                    target = (self.posters_dir / fname).resolve()
                    if target.is_relative_to(self.posters_dir.resolve()) and target.is_file():
                        try:
                            target.unlink()
                        except OSError:
                            pass

    def _handle_library_sync(self, added: list[dict], removed: list[dict], updated: list[dict]) -> None:
        self._cleanup_orphaned_images(removed)
        for movie in added:
            self.metadata_worker.enqueue(int(movie["id"]))
        self.sse.publish(
            "library_sync",
            {
                "added": added,
                "removed_ids": [int(m["id"]) for m in removed],
                "updated": updated,
                "config": self.get_public_config(),
            },
        )

    def _handle_movie_updated(self, movie: dict) -> None:
        self.sse.publish("movie_updated", {"movie": movie})

    def _handle_scan_status(self, scanning: bool) -> None:
        self.sse.publish(
            "scan_status",
            {
                "scanning": scanning,
                "pending_metadata": self.metadata_worker.pending_count(),
            },
        )

    def _handle_queue_change(self, pending_count: int) -> None:
        self.sse.publish(
            "scan_status",
            {
                "scanning": False,
                "pending_metadata": pending_count,
            },
        )


def create_http_server(context: AppContext, host: str = "127.0.0.1", port: int | None = None) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer bound to ``host:port``."""
    target_port = context.get_config().port if port is None else port

    class MovieRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                return {}

        def _serve_file(self, file_path: Path, cache_control: str = "no-cache") -> None:
            if not file_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            data = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache_control)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/movies":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "movies": context.db.list_movies(),
                        "config": context.get_public_config(),
                    },
                )
                return

            if path == "/api/directories":
                cfg = context.get_public_config()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "directories": cfg["dir_statuses"],
                        "config": cfg,
                    },
                )
                return

            if path == "/api/events":
                self._handle_sse()
                return

            if path.startswith("/posters/"):
                rel = unquote(path[len("/posters/"):]).lstrip("/\\")
                target = (context.posters_dir / rel).resolve()
                if not target.is_relative_to(context.posters_dir.resolve()):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                self._serve_file(target, cache_control="public, max-age=86400")
                return

            if path in ("/", "/index.html"):
                self._serve_file(context.frontend_dir / "index.html")
                return

            if path in ("/folders", "/folders.html"):
                self._serve_file(context.frontend_dir / "folders.html")
                return

            rel_static = unquote(path.lstrip("/"))
            static_target = (context.frontend_dir / rel_static).resolve()
            if static_target.is_relative_to(context.frontend_dir.resolve()) and static_target.is_file():
                self._serve_file(static_target)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_PUT(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/directories":
                self._handle_save_directories()
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/directories":
                self._handle_save_directories()
                return

            if path == "/api/browse-folder":
                try:
                    selected = context._folder_picker()
                    self._send_json(
                        HTTPStatus.OK,
                        {"path": selected, "cancelled": not bool(selected)},
                    )
                except Exception as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"Could not open folder picker: {exc}"},
                    )
                return

            if path == "/api/rescan":
                added, removed, updated = context.watcher.trigger_rescan()
                for movie in context.db.list_movies():
                    if movie["metadata_status"] in ("pending", "not_found"):
                        context.metadata_worker.enqueue(int(movie["id"]))
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "added_count": len(added),
                        "removed_count": len(removed),
                        "updated_count": len(updated),
                        "movies_count": len(context.db.list_movies()),
                    },
                )
                return

            if path == "/api/settings":
                body = self._read_json_body()
                tmdb_key = str(body.get("tmdb_api_key", "")).strip()
                public_cfg = context.update_tmdb_key(tmdb_key)
                self._send_json(HTTPStatus.OK, {"status": "saved", "config": public_cfg})
                return

            if path.startswith("/api/movies/"):
                parts = [p for p in path.split("/") if p]
                if len(parts) == 4 and parts[3] in ("play", "rematch"):
                    try:
                        movie_id = int(parts[2])
                    except ValueError:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid movie ID"})
                        return

                    movie = context.db.get_movie(movie_id)
                    if not movie:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Movie not found"})
                        return

                    if parts[3] == "play":
                        try:
                            context._vlc_launcher(movie["file_path"], context.get_config())
                        except VLCLaunchError as exc:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                            return
                        except OSError as exc:
                            self._send_json(
                                HTTPStatus.INTERNAL_SERVER_ERROR,
                                {"error": f"Failed to launch VLC: {exc}"},
                            )
                            return
                        self._send_json(HTTPStatus.OK, {"status": "launched", "movie": movie})
                        return

                    if parts[3] == "rematch":
                        body = self._read_json_body()
                        new_title = str(body.get("title") or "").strip()
                        raw_year = body.get("year")
                        new_year = None
                        if raw_year not in (None, ""):
                            try:
                                new_year = int(raw_year)
                            except (TypeError, ValueError):
                                new_year = None
                        if not new_title:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Title is required"})
                            return
                        updated_movie = context.db.set_custom_query(movie_id, new_title, new_year)
                        context.metadata_worker.enqueue(movie_id)
                        self._send_json(HTTPStatus.OK, {"status": "queued", "movie": updated_movie})
                        return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found"})

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "movies":
                try:
                    movie_id = int(parts[2])
                except ValueError:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid movie ID"})
                    return

                try:
                    removed = context.delete_movie(movie_id)
                except RecycleBinError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                except OSError as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"Failed to move movie file to Recycle Bin: {exc}"},
                    )
                    return
                except Exception as exc:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"Failed to delete movie: {exc}"},
                    )
                    return

                if not removed:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Movie not found"})
                    return

                self._send_json(HTTPStatus.OK, {"status": "deleted", "movie": removed})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found"})

        def _handle_save_directories(self) -> None:
            body = self._read_json_body()
            raw_dirs = body.get("directories")
            if not isinstance(raw_dirs, list):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'directories' must be a list"})
                return
            public_cfg = context.update_directories([str(item) for item in raw_dirs])
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "saved",
                    "directories": public_cfg["dir_statuses"],
                    "config": public_cfg,
                },
            )

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            q = context.sse.subscribe()
            try:
                welcome = json.dumps(context.get_public_config())
                self.wfile.write(f"event: connected\ndata: {welcome}\n\n".encode("utf-8"))
                self.wfile.flush()

                last_ping = time.monotonic()
                while True:
                    try:
                        frame = q.get(timeout=0.5)
                        self.wfile.write(frame.encode("utf-8"))
                        self.wfile.flush()
                        last_ping = time.monotonic()
                    except queue.Empty:
                        if self._is_client_disconnected():
                            break
                        if time.monotonic() - last_ping >= 5.0:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            last_ping = time.monotonic()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                context.sse.unsubscribe(q)

        def _is_client_disconnected(self) -> bool:
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                if readable:
                    peeked = self.connection.recv(1, socket.MSG_PEEK)
                    if not peeked:
                        return True
            except (OSError, ValueError):
                return True
            return False

    class ReusableThreadingHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    return ReusableThreadingHTTPServer((host, target_port), MovieRequestHandler)
