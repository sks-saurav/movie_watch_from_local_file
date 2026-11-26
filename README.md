# CINEVAULT — Local Netflix-Style Movie Browser

> Turn your local movie folders into a sleek, live-updating Netflix-style catalog — powered by **zero external dependencies** and native **VLC Media Player** playback.

Stop digging through plain Windows File Explorer folders to pick a movie for tonight. **CINEVAULT** scans one or more folders on your hard drive, cleans messy filenames (`Inception.2010.1080p.BluRay.x264-YIFY.mkv` -> `Inception (2010)`), downloads posters, genres, and synopses automatically from the internet, and lets you **double-click any movie to launch it straight in VLC**.

---

## Screenshots

### Browse Rows & Featured Hero Banner
![CINEVAULT Browse Rows and Featured Hero](ss/webapp_ss2.png)

### All Movies Grid & Genre Filters
![CINEVAULT All Movies Grid View](ss/webapp_ss1.png)

---

## Key Features

- **Netflix-Inspired Cinematic UI**
  - Featured **Hero Banner**, **Recently Added**, and **Genre Carousel Rows** (`Action`, `Sci-Fi`, `Drama`, `Thriller`, etc.) plus a filterable **All Movies Grid** view.
  - Instant live search by title, genre, release year, or raw filename, with sorting by *Recently Added*, *Title A-Z*, *Year*, or *Rating*.
- **Double-Click to Play in VLC**
  - Double-click any movie card to launch the file directly in your locally installed **VLC Media Player**.
  - Single-click any card for a rich detail modal showing synopsis, runtime, file size, full path, and quick genre filters.
- **Real-Time Dynamic Folder Sync**
  - Watches all configured folders recursively using native Windows directory monitoring (`ReadDirectoryChangesW`) + Server-Sent Events (SSE).
  - Add, rename, or delete a movie file on disk and watch it appear or disappear in your browser immediately without a manual refresh.
- **Multi-Folder Manager Page (`/folders`)**
  - Add, edit, or remove multiple movie folders directly from a dedicated **Manage Folders** page in the UI, complete with a native Windows **Browse...** folder picker.
- **Zero-Config Poster & Genre Matching + Offline Cache**
  - Works out of the box with no API keys required (combines public iTunes Search + IMDb suggestions + Wikipedia genre/overview enrichment).
  - Optionally add a free **TMDB API key** in Settings for widescreen backdrops, ratings, and multi-genre tagging.
  - **Persistent local cache**: Downloaded posters and metadata are saved in `data/library.db` and `data/posters/`, so restarts are instant and thumbnails stay cached until you delete the movie from disk.
- **Built-In "Fix Match"**
  - Have a file with an obscure name? Click a movie -> **Fix Match**, type the clean title/year, and re-fetch its poster and details in one click.
- **Delete Movies to Windows Recycle Bin**
  - Delete movies directly from a card's hover trash button or from the movie detail modal with a confirmation dialog.
  - Safely sends the local video file to the Windows Recycle Bin (`SHFileOperationW`), removes the library entry, cleans up orphaned cached posters, and syncs open tabs via SSE.
- **Desktop Launcher Shortcut with Custom Icon**
  - Run `Create_Desktop_Shortcut.bat` to create a `CINEVAULT` Windows Desktop shortcut featuring the custom multi-resolution `.ico` matching `favicon.svg`.
- **Pure Python Standard Library Backend**
  - Zero `pip install` requirements and zero Node.js required. Runs on Python 3.10+ out of the box.

---

## Prerequisites

- **Windows 10 / 11** (also works on macOS/Linux with periodic scan fallback)
- **Python 3.10+** (tested on Python 3.15)
- **VLC Media Player** installed locally (auto-detected at `C:\Program Files\VideoLAN\VLC\vlc.exe`)

---

## Quick Start

1. **Clone the repository**
   ```bash
   git clone <your-repo-url>
   cd local_movie_app
   ```

2. **Launch the app**
   - Double-click **`MovieCatalouge.bat`** (runs silently with no Command Prompt window and opens Google Chrome to **`http://127.0.0.1:8765`**; closing the browser tab automatically stops the background app).
   - *(Optional)* Double-click **`Create_Desktop_Shortcut.bat`** to place a **`CINEVAULT`** shortcut with the app's icon directly on your Windows Desktop.
   - Or run from a terminal if you prefer console logs:
     ```powershell
     python app.py --no-auto-shutdown
     ```
   - On first run, `config.json` is automatically created (or you can copy `config.example.json` to `config.json` beforehand).

3. **Add your movie folders**
   - Click **Folders** in the top navigation bar (or visit `http://127.0.0.1:8765/folders`).
   - Type a path or click **Browse...** to pick any folder on your drives (e.g., `D:\Movies`, `E:\Films`), then click **Add Folder**.
   - CINEVAULT immediately scans all folders, starts live watchers, and populates posters and genres in the background.

---

## How to Use

| Action | Result |
| :--- | :--- |
| **Double-click** any movie card | Opens and plays the movie in **VLC Media Player** |
| **Single-click** any movie card | Opens the **Movie Detail Modal** (synopsis, file size/path, Fix Match, Delete) |
| **Click Delete** (card trash icon or modal **Delete**) | Prompts for confirmation, then removes the movie and moves the file to the Windows Recycle Bin |
| Click **Folders** (top bar) | Opens `/folders` to add, edit, or remove watched movie folders |
| Press **`/`** anywhere | Focuses the live search bar |
| Toggle **Browse Rows / All Movies Grid** | Switch between Netflix-style genre carousels and a full filterable grid |
| Click **Settings** (gear icon) | View folder/VLC status or add an optional **TMDB API key** |

---

## Configuration (`config.json`)

You can manage folders directly on the `/folders` page and your TMDB key in **Settings**, or edit `config.json` manually (see [`config.example.json`](config.example.json)):

```json
{
  "movies_dirs": [
    "D:\\Movies",
    "E:\\Media\\Films"
  ],
  "vlc_path": "C:\\Program Files\\VideoLAN\\VLC\\vlc.exe",
  "port": 8765,
  "tmdb_api_key": "",
  "video_extensions": [
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg", ".ts"
  ]
}
```

- `movies_dirs`: List of local folders scanned recursively for movie files.
- `vlc_path`: Path to `vlc.exe` (falls back automatically to standard 64-bit / 32-bit Program Files paths).
- `port`: Local HTTP server port (default `8765`).
- `tmdb_api_key`: *(Optional)* Free [TMDB v3 API key](https://www.themoviedb.org/settings/api) for enhanced backdrops and ratings.
- `video_extensions`: File extensions included during scans.

---

## Project Structure

```text
local_movie_app/
├── app.py                        # Application entry point & browser auto-launch
├── MovieCatalouge.bat             # One-click silent Windows launcher
├── Create_Desktop_Shortcut.bat   # Creates Desktop shortcut with custom CINEVAULT icon
├── config.example.json           # Sample configuration template
├── AGENTS.md                     # Architecture & conventions guide for AI coding agents
├── backend/
│   ├── config.py                 # Config loading, migration, and atomic saving
│   ├── database.py               # Thread-safe SQLite movie library store
│   ├── filename_parser.py        # Cleans movie titles & release years from filenames
│   ├── metadata.py               # iTunes / IMDb+Wiki / optional TMDB fetcher & image cache
│   ├── watcher.py                # Multi-directory Win32 ReadDirectoryChangesW watcher
│   ├── vlc_launcher.py           # Safe detached VLC Media Player launcher
│   ├── trash.py                  # Safe Windows Recycle Bin deletion via SHFileOperationW
│   └── server.py                 # HTTP REST API, static server, and SSE broker
├── frontend/
│   ├── index.html                # Main Netflix-style movie library page
│   ├── folders.html              # Dedicated Manage Movie Folders page (/folders)
│   ├── styles.css                # Dark cinematic theme & responsive layout
│   ├── app.js                    # Library UI, modals, VLC triggers, delete flow, SSE live updates
│   ├── folders.js                # Folder CRUD UI & native folder picker integration
│   ├── favicon.svg               # Vector browser favicon
│   └── cinevault.ico             # Multi-resolution Windows Desktop shortcut icon
├── scripts/
│   └── create_shortcut.py        # Pure-Python .ico generator & Windows .lnk creator
├── ss/                           # Application screenshots used in README.md
└── tests/
    ├── test_filename_parser.py
    ├── test_metadata.py
    ├── test_library_and_api.py
    ├── test_trash.py
    └── test_shortcut.py
```

---

## Running Tests

Run the automated unit and integration test suite using Python's built-in test runner:

```powershell
python -m unittest discover -s tests -v
```
