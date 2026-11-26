# AGENTS.md — Coding Agent Guide for Local Movie Browser (CINEVAULT)

This document gives AI coding agents the architecture, contracts, conventions, and verification commands needed to safely extend or modify this repository.

## 1. Tech Stack & Core Constraints

- **Zero third-party dependencies**: Backend uses pure Python 3.10+ standard library (`http.server.ThreadingHTTPServer`, `sqlite3`, `urllib.request`, `ctypes`, `subprocess`, `threading`, `tkinter`). Frontend uses pure vanilla HTML, CSS, and ES6+ JavaScript with zero CDN imports or build tools.
- **Preserve zero-dependency simplicity** unless the user explicitly asks to introduce external packages or a frontend framework.
- **Target OS**: Windows 10/11 (primary), using Win32 `ReadDirectoryChangesW` for real-time folder monitoring and `subprocess.Popen` (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`) for VLC playback.

---

## 2. Repository Map

| Path | Responsibility |
| :--- | :--- |
| `app.py` | CLI entrypoint (`--no-browser`, `--host`, `--no-auto-shutdown`), redirects stdout/stderr to `data/app.log` when headless (`pythonw.exe`), opens Chrome/browser, shuts down automatically after last SSE client disconnects (`2.5s` grace). |
| `MovieCatalouge.bat` | Windows launcher that runs `app.py` silently via `pythonw.exe` (no lingering console window). |
| `Create_Desktop_Shortcut.bat` | One-click Windows script that generates `frontend/cinevault.ico` (if missing) and creates `CINEVAULT.lnk` on the Desktop. |
| `scripts/create_shortcut.py` | Pure-Python multi-resolution `.ico` renderer (matching `frontend/favicon.svg`) and Windows `.lnk` shortcut creator. |
| `config.example.json` | Sample config committed to git. (`config.json` is gitignored and auto-created on startup if missing.) |
| `backend/config.py` | `AppConfig` dataclass, `load_config` (migrates legacy `movies_dir` string to `movies_dirs` list), atomic `save_config`. |
| `backend/filename_parser.py` | `parse_movie_filename(file_path, movies_root)` strips release tags/brackets, extracts year, falls back to parent folder for generic filenames. |
| `backend/database.py` | `MovieDatabase` thread-safe SQLite store (`data/library.db`, WAL mode) with `sync_scanned_files`, metadata updates, custom rematch queries, and `referenced_image_files`. |
| `backend/metadata.py` | `MetadataWorker` async background queue + `lookup_movie_metadata`: TMDB (when key present) -> iTunes (`country=US`, `kind == 'feature-movie'`) -> IMDb suggestion + Wikipedia category/intro enrichment. Caches images under `data/posters/`. |
| `backend/watcher.py` | `LibraryWatcher` manages one Win32 `ReadDirectoryChangesW` thread per directory in `movies_dirs`, debounces events (`1.0s`), runs periodic reconcile (`8.0s`), supports hot reload via `reload_directories()`. |
| `backend/vlc_launcher.py` | `launch_in_vlc(movie_file_path, config)` validates path containment inside `config.resolved_movies_dirs()` and spawns `vlc.exe`. |
| `backend/trash.py` | `move_to_recycle_bin(movie_file_path, config)` validates path containment and sends deleted movie files to the Windows Recycle Bin via `SHFileOperationW`. |
| `backend/server.py` | `AppContext`, `SSEBroker`, and `create_http_server` serving static assets, `/posters/<file>`, REST endpoints, and `/api/events` SSE stream. |
| `frontend/index.html` & `frontend/app.js` | Main Netflix-style catalog (`/`) with hero banner, genre rows, grid view, search/sort, detail modal (single-click debounced 220ms), VLC launch (`dblclick`), Fix Match, delete-to-Recycle-Bin confirmation modal (`#deleteConfirmModal`), Settings modal, and SSE listener. |
| `frontend/favicon.svg` & `frontend/cinevault.ico` | Vector browser favicon and matching multi-resolution Windows Desktop shortcut icon. |
| `frontend/folders.html` & `frontend/folders.js` | Dedicated Manage Movie Folders page (`/folders`) with add, inline edit, remove, native `Browse...` folder picker, and live folder status/movie counts. |
| `frontend/styles.css` | Shared dark theme (`#141414` background, `#e50914` accent) for both `/` and `/folders`. |
| `tests/` | `unittest` suite covering filename parsing, Wikipedia genre extraction, SQLite/watcher sync, HTTP endpoints, SSE, multi-directory CRUD, Recycle Bin deletion (`test_trash.py`), and icon/shortcut generation (`test_shortcut.py`). |

---

## 3. HTTP & SSE API Contract

If you modify backend endpoints or payloads, keep `frontend/app.js` and `frontend/folders.js` in sync:

- `GET /` -> `frontend/index.html`
- `GET /folders` or `/folders.html` -> `frontend/folders.html`
- `GET /posters/<filename>` -> serves files strictly within `data/posters/`
- `GET /api/movies` -> `{ "movies": [...], "config": <PublicConfig> }`
- `GET /api/directories` -> `{ "directories": <DirStatus[]>, "config": <PublicConfig> }`
- `PUT /api/directories` (also `POST`) -> body `{ "directories": string[] }` -> saves `config.json`, reloads watchers, rescans, publishes SSE `connected`, returns `{ "status": "saved", "directories": ..., "config": ... }`
- `POST /api/browse-folder` -> runs isolated `tkinter.filedialog` subprocess, returns `{ "path": string, "cancelled": bool }`
- `POST /api/rescan` -> triggers immediate rescan & retries `pending`/`not_found` metadata
- `POST /api/settings` -> body `{ "tmdb_api_key": string }` -> updates key in `config.json` and marks movies pending
- `POST /api/movies/<id>/play` -> launches VLC for movie `<id>`
- `POST /api/movies/<id>/rematch` -> body `{ "title": string, "year": int | null }` -> queues metadata refresh
- `DELETE /api/movies/<id>` -> moves movie file to Windows Recycle Bin, removes DB row, cleans orphaned cached images, and publishes SSE `library_sync`
- `GET /api/events` -> SSE events:
  - `connected`: `<PublicConfig>`
  - `library_sync`: `{ "added": [...], "removed_ids": number[], "updated": [...], "config": <PublicConfig> }`
  - `movie_updated`: `{ "movie": {...} }`
  - `scan_status`: `{ "scanning": bool, "pending_metadata": number }`

---

## 4. Security & Persistence Invariants

1. **Path containment**:
   - `launch_in_vlc` and `move_to_recycle_bin` must verify `target.is_relative_to(root)` for at least one root in `config.resolved_movies_dirs()`.
   - `/posters/<file>` and static asset serving must verify `.resolve().is_relative_to(...)` against `posters_dir` / `frontend_dir`.
2. **XSS safety**:
   - Frontend renders user filenames and internet metadata with `escapeHtml(...)` before assigning `innerHTML`. Do not inject unescaped strings into template HTML.
3. **Persistence & cache retention**:
   - Metadata and downloaded posters in `data/` must persist across restarts.
   - Orphaned files in `data/posters/` should only be deleted when their movie row is removed (and no other row references that filename).
4. **Git hygiene**:
   - Never commit `data/`, `config.json`, or `__pycache__/`. Keep `config.example.json` updated if you add new config keys to `AppConfig`.

---

## 5. Verification

Run the full automated test suite after any change:

```powershell
python -m unittest discover -s tests -v
```

Notes for automated agents:
- On this machine, Python 3.15 may be at `C:\Users\saura\AppData\Local\Python\bin\python.exe` if `python` is not on the default shell `PATH`.
- `tests/test_library_and_api.py` binds a local loopback HTTP server (`127.0.0.1:0`) and connects to it; in restricted sandboxes that block local sockets, run tests with socket/loopback access enabled.
- Tests inject `metadata_fetcher`, `vlc_launcher`, `file_deleter`, and `folder_picker` stubs into `AppContext` so tests remain fast, offline, and never spawn real VLC/GUI windows or move test files to the real Recycle Bin.
