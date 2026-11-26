"""Configuration loading, validation, and persistence for Local Movie Browser."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_VIDEO_EXTENSIONS = [
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".mpg",
    ".mpeg",
    ".ts",
]

DEFAULT_VLC_CANDIDATES = [
    r"C:\Program Files\VideoLAN\VLC\vlc.exe",
    r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
]


def _normalize_dir_list(raw_dirs: list[str]) -> list[str]:
    """Normalize and deduplicate directory strings while preserving order."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for entry in raw_dirs:
        text = str(entry or "").strip()
        if not text:
            continue
        key = os.path.normcase(os.path.normpath(os.path.expandvars(os.path.expanduser(text))))
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    return cleaned


@dataclass
class AppConfig:
    """Application runtime configuration loaded from config.json."""

    movies_dirs: list[str] = field(default_factory=lambda: [str(Path.home() / "Videos")])
    vlc_path: str = DEFAULT_VLC_CANDIDATES[0]
    port: int = 8765
    tmdb_api_key: str = ""
    video_extensions: list[str] = field(default_factory=lambda: list(DEFAULT_VIDEO_EXTENSIONS))

    def normalized_extensions(self) -> set[str]:
        """Return lowercase video file extensions prefixed with a dot."""
        result: set[str] = set()
        for ext in self.video_extensions:
            cleaned = str(ext).strip().lower()
            if not cleaned:
                continue
            if not cleaned.startswith("."):
                cleaned = f".{cleaned}"
            result.add(cleaned)
        return result or set(DEFAULT_VIDEO_EXTENSIONS)

    def resolved_movies_dirs(self) -> list[Path]:
        """Return expanded, deduplicated absolute Paths for all configured movie directories."""
        seen: set[str] = set()
        resolved: list[Path] = []
        for raw in self.movies_dirs:
            text = str(raw or "").strip()
            if not text:
                continue
            path = Path(os.path.expandvars(os.path.expanduser(text))).resolve()
            key = os.path.normcase(str(path))
            if key in seen:
                continue
            seen.add(key)
            resolved.append(path)
        return resolved

    def resolved_vlc_path(self) -> str | None:
        """Return the configured VLC path if present, or fall back to standard Windows installs."""
        candidates = [self.vlc_path, *DEFAULT_VLC_CANDIDATES]
        for candidate in candidates:
            if not candidate:
                continue
            expanded = os.path.expandvars(os.path.expanduser(candidate))
            if os.path.isfile(expanded):
                return os.path.abspath(expanded)
        return None

    def to_dict(self) -> dict:
        """Serialize configuration for saving to JSON."""
        return {
            "movies_dirs": list(self.movies_dirs),
            "vlc_path": self.vlc_path,
            "port": self.port,
            "tmdb_api_key": self.tmdb_api_key,
            "video_extensions": list(self.video_extensions),
        }


def load_config(config_path: str | Path) -> AppConfig:
    """Load config.json from disk, migrating legacy single movies_dir if needed."""
    path = Path(config_path)
    if not path.exists():
        cfg = AppConfig()
        save_config(cfg, path)
        return cfg

    with path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    if "movies_dirs" in raw and isinstance(raw["movies_dirs"], list):
        movies_dirs = _normalize_dir_list([str(d) for d in raw["movies_dirs"]])
    elif raw.get("movies_dir"):
        movies_dirs = _normalize_dir_list([str(raw["movies_dir"])])
    else:
        movies_dirs = [str(Path.home() / "Videos")]

    extensions = raw.get("video_extensions", DEFAULT_VIDEO_EXTENSIONS)
    if not isinstance(extensions, list) or not extensions:
        extensions = list(DEFAULT_VIDEO_EXTENSIONS)

    try:
        port = int(raw.get("port", 8765))
    except (TypeError, ValueError):
        port = 8765

    return AppConfig(
        movies_dirs=movies_dirs,
        vlc_path=str(raw.get("vlc_path") or DEFAULT_VLC_CANDIDATES[0]),
        port=port,
        tmdb_api_key=str(raw.get("tmdb_api_key") or "").strip(),
        video_extensions=[str(item) for item in extensions],
    )


def save_config(config: AppConfig, config_path: str | Path) -> None:
    """Persist configuration to config.json atomically."""
    config.movies_dirs = _normalize_dir_list(config.movies_dirs)
    path = Path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(config.to_dict(), handle, indent=2)
        handle.write("\n")
    tmp_path.replace(path)
