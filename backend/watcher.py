"""Filesystem scanner and real-time multi-directory Windows watcher."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from backend.config import AppConfig
from backend.database import MovieDatabase, ScannedFile
from backend.filename_parser import parse_movie_filename

_IGNORED_TEMP_SUFFIXES = (".part", ".tmp", ".crdownload", ".!qb", ".download")

# Win32 constants for ReadDirectoryChangesW
_FILE_LIST_DIRECTORY = 0x0001
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_FILE_SHARE_DELETE = 0x00000004
_OPEN_EXISTING = 3
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
_FILE_NOTIFY_CHANGE_DIR_NAME = 0x00000002
_FILE_NOTIFY_CHANGE_SIZE = 0x00000008
_FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010


def scan_movie_directory(movies_dir: Path, extensions: set[str]) -> list[ScannedFile]:
    """Recursively scan a single ``movies_dir`` for video files matching ``extensions``."""
    if not movies_dir.exists() or not movies_dir.is_dir():
        return []

    results: list[ScannedFile] = []
    for root, dirs, files in os.walk(movies_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.startswith("$")]
        for file_name in files:
            lowered = file_name.lower()
            if lowered.startswith(".") or lowered.endswith(_IGNORED_TEMP_SUFFIXES):
                continue
            ext = Path(file_name).suffix.lower()
            if ext not in extensions:
                continue

            full_path = (Path(root) / file_name).resolve()
            try:
                stat = full_path.stat()
            except OSError:
                continue

            clean_title, year = parse_movie_filename(full_path, movies_root=movies_dir)
            results.append(
                ScannedFile(
                    file_path=str(full_path),
                    file_name=file_name,
                    file_size=int(stat.st_size),
                    modified_time=float(stat.st_mtime),
                    clean_title=clean_title,
                    year=year,
                )
            )
    return results


def scan_movie_directories(movies_dirs: list[Path], extensions: set[str]) -> list[ScannedFile]:
    """Recursively scan all configured directories and deduplicate overlapping files."""
    seen_paths: set[str] = set()
    combined: list[ScannedFile] = []
    for movies_dir in movies_dirs:
        for item in scan_movie_directory(movies_dir, extensions):
            key = os.path.normcase(item.file_path)
            if key in seen_paths:
                continue
            seen_paths.add(key)
            combined.append(item)
    return combined


@dataclass
class _DirWatchEntry:
    path: Path
    stop_event: threading.Event
    thread: threading.Thread | None = None
    handle: int | None = None
    watching: bool = False


class LibraryWatcher:
    """Watches all configured movie directories and keeps SQLite + UI synchronized."""

    def __init__(
        self,
        get_config: Callable[[], AppConfig],
        db: MovieDatabase,
        on_sync: Callable[[list[dict], list[dict], list[dict]], None] | None = None,
        on_scan_status: Callable[[bool], None] | None = None,
        on_watch_change: Callable[[bool], None] | None = None,
        reconcile_interval: float = 8.0,
        debounce_seconds: float = 1.0,
    ) -> None:
        self._get_config = get_config
        self._db = db
        self._on_sync = on_sync
        self._on_scan_status = on_scan_status
        self._on_watch_change = on_watch_change
        self._reconcile_interval = reconcile_interval
        self._debounce_seconds = debounce_seconds

        self._stop_event = threading.Event()
        self._dirty_event = threading.Event()
        self._sync_lock = threading.Lock()
        self._watches_lock = threading.RLock()
        self._watches: dict[str, _DirWatchEntry] = {}
        self._last_fs_event_at = 0.0
        self._last_any_watching = False

        self._coord_thread: threading.Thread | None = None

    @property
    def is_watching(self) -> bool:
        with self._watches_lock:
            return any(entry.watching for entry in self._watches.values())

    def is_watching_path(self, dir_path: Path) -> bool:
        key = os.path.normcase(str(dir_path.resolve()))
        with self._watches_lock:
            entry = self._watches.get(key)
            return bool(entry and entry.watching)

    def start(self) -> None:
        if self._coord_thread and self._coord_thread.is_alive():
            return
        self._stop_event.clear()
        self.sync_now()
        self._coord_thread = threading.Thread(
            target=self._coordinator_loop, name="WatcherCoordinator", daemon=True
        )
        self._coord_thread.start()
        self.reload_directories()

    def stop(self) -> None:
        self._stop_event.set()
        self._dirty_event.set()
        with self._watches_lock:
            entries = list(self._watches.values())
            self._watches.clear()
        for entry in entries:
            self._stop_watch_entry(entry)
        if self._coord_thread and self._coord_thread.is_alive():
            self._coord_thread.join(timeout=2.0)

    def reload_directories(self) -> None:
        """Align active Win32 directory watchers with the current configured directories."""
        if sys.platform != "win32" or self._stop_event.is_set():
            return

        desired: dict[str, Path] = {}
        for d in self._get_config().resolved_movies_dirs():
            desired[os.path.normcase(str(d))] = d

        to_stop: list[_DirWatchEntry] = []
        with self._watches_lock:
            for key in list(self._watches.keys()):
                if key not in desired:
                    to_stop.append(self._watches.pop(key))

            for key, path in desired.items():
                if key not in self._watches:
                    stop_evt = threading.Event()
                    entry = _DirWatchEntry(path=path, stop_event=stop_evt)
                    thread = threading.Thread(
                        target=self._win32_watch_dir_loop,
                        args=(entry,),
                        name=f"Win32Watch-{path.name or key}",
                        daemon=True,
                    )
                    entry.thread = thread
                    self._watches[key] = entry
                    thread.start()

        for entry in to_stop:
            self._stop_watch_entry(entry)
        self._notify_watch_if_changed()

    def trigger_rescan(self) -> tuple[list[dict], list[dict], list[dict]]:
        """Force an immediate scan of all configured directories and sync database."""
        return self.sync_now()

    def sync_now(self) -> tuple[list[dict], list[dict], list[dict]]:
        """Scan all configured directories and emit added/removed/updated movies."""
        with self._sync_lock:
            if self._on_scan_status:
                self._on_scan_status(True)
            try:
                cfg = self._get_config()
                movies_dirs = cfg.resolved_movies_dirs()
                scanned = scan_movie_directories(movies_dirs, cfg.normalized_extensions())
                added, removed, updated = self._db.sync_scanned_files(scanned)
                if (added or removed or updated) and self._on_sync:
                    self._on_sync(added, removed, updated)
                return added, removed, updated
            finally:
                if self._on_scan_status:
                    self._on_scan_status(False)

    def _mark_dirty(self) -> None:
        self._last_fs_event_at = time.monotonic()
        self._dirty_event.set()

    def _coordinator_loop(self) -> None:
        last_reconcile = time.monotonic()
        while not self._stop_event.is_set():
            triggered = self._dirty_event.wait(timeout=1.0)
            if self._stop_event.is_set():
                break

            now = time.monotonic()
            if triggered:
                remaining = self._debounce_seconds - (now - self._last_fs_event_at)
                if remaining > 0:
                    time.sleep(min(remaining, 0.5))
                    continue
                self._dirty_event.clear()
                self.sync_now()
                last_reconcile = time.monotonic()
            elif now - last_reconcile >= self._reconcile_interval:
                self.sync_now()
                last_reconcile = time.monotonic()

    def _close_entry_handle(self, entry: _DirWatchEntry) -> None:
        handle = entry.handle
        if handle is not None and sys.platform == "win32":
            entry.handle = None
            try:
                kernel32 = ctypes.windll.kernel32
                kernel32.CancelIoEx(wintypes.HANDLE(handle), None)
                kernel32.CloseHandle(wintypes.HANDLE(handle))
            except Exception:
                pass

    def _stop_watch_entry(self, entry: _DirWatchEntry) -> None:
        entry.stop_event.set()
        entry.watching = False
        self._close_entry_handle(entry)
        if entry.thread and entry.thread.is_alive():
            entry.thread.join(timeout=1.5)

    def _notify_watch_if_changed(self) -> None:
        current = self.is_watching
        if current != self._last_any_watching:
            self._last_any_watching = current
            if self._on_watch_change:
                self._on_watch_change(current)

    def _set_entry_watching(self, entry: _DirWatchEntry, active: bool) -> None:
        if entry.watching != active:
            entry.watching = active
            self._notify_watch_if_changed()

    def _win32_watch_dir_loop(self, entry: _DirWatchEntry) -> None:
        kernel32 = ctypes.windll.kernel32
        notify_flags = (
            _FILE_NOTIFY_CHANGE_FILE_NAME
            | _FILE_NOTIFY_CHANGE_DIR_NAME
            | _FILE_NOTIFY_CHANGE_SIZE
            | _FILE_NOTIFY_CHANGE_LAST_WRITE
        )

        while not self._stop_event.is_set() and not entry.stop_event.is_set():
            movies_dir = entry.path
            if not movies_dir.exists() or not movies_dir.is_dir():
                self._set_entry_watching(entry, False)
                entry.stop_event.wait(3.0)
                continue

            handle = kernel32.CreateFileW(
                str(movies_dir),
                _FILE_LIST_DIRECTORY,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE | _FILE_SHARE_DELETE,
                None,
                _OPEN_EXISTING,
                _FILE_FLAG_BACKUP_SEMANTICS,
                None,
            )
            if handle == _INVALID_HANDLE_VALUE or not handle:
                self._set_entry_watching(entry, False)
                entry.stop_event.wait(3.0)
                continue

            entry.handle = handle
            self._set_entry_watching(entry, True)
            buf = ctypes.create_string_buffer(65536)
            bytes_returned = wintypes.DWORD(0)

            try:
                while not self._stop_event.is_set() and not entry.stop_event.is_set():
                    ok = kernel32.ReadDirectoryChangesW(
                        wintypes.HANDLE(handle),
                        buf,
                        len(buf),
                        True,
                        notify_flags,
                        ctypes.byref(bytes_returned),
                        None,
                        None,
                    )
                    if not ok or self._stop_event.is_set() or entry.stop_event.is_set():
                        break
                    if bytes_returned.value > 0:
                        self._mark_dirty()
            finally:
                self._set_entry_watching(entry, False)
                self._close_entry_handle(entry)
                if not self._stop_event.is_set() and not entry.stop_event.is_set():
                    entry.stop_event.wait(1.0)
