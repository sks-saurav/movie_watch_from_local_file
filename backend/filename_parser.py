"""Clean movie title and release year extraction from local video filenames."""

from __future__ import annotations

import re
from pathlib import Path

_RELEASE_TAGS = {
    "2160p", "1080p", "720p", "480p", "360p", "4k", "8k", "uhd", "hd", "sd",
    "hdr", "hdr10", "hdr10plus", "dv", "dolby", "vision", "remux", "imax",
    "bluray", "blu-ray", "bdrip", "brrip", "web-dl", "webdl", "webrip", "web",
    "hdrip", "dvdrip", "dvdscr", "hdtv", "pdtv", "cam", "hdcam", "ts", "telesync",
    "x264", "x265", "h264", "h265", "hevc", "avc", "av1", "xvid", "divx",
    "10bit", "8bit", "aac", "ac3", "eac3", "dd5", "ddp5", "ddp", "dts", "dts-hd",
    "truehd", "atmos", "flac", "mp3", "5.1", "7.1", "2.0",
    "yify", "yts", "rarbg", "etrg", "sparks", "geckos", "evolve", "tigole",
    "qxr", "psa", "pahe", "amzn", "nf", "netflix", "dsnp", "hmax", "atvp",
    "proper", "repack", "internal", "extended", "unrated", "theatrical",
    "directors", "director", "cut", "edition", "remastered", "special",
    "dual", "audio", "multi", "hindi", "english", "eng", "sub", "subs",
    "esub", "esubs", "hc", "dubbed", "subbed", "sample",
}

_GENERIC_STEMS = {
    "movie", "film", "video", "feature", "main", "play",
    "cd1", "cd2", "disc1", "disc2", "disk1", "disk2", "part1", "part2",
}

_BRACKET_GROUP_RE = re.compile(r"\[[^\]]*\]|\{[^}]*\}")
_PAREN_YEAR_RE = re.compile(r"\(((?:19|20)\d{2})\)")
_PAREN_GROUP_RE = re.compile(r"\([^)]*\)")
_YEAR_TOKEN_RE = re.compile(r"^(19\d{2}|20\d{2})$")
_SPLIT_CHARS_RE = re.compile(r"[._]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def _extract_from_text(raw_name: str) -> tuple[str, int | None]:
    """Extract cleaned title and optional release year from a single filename/folder string."""
    text = raw_name.strip()
    if not text:
        return "", None

    # Capture explicit parenthesized year like "(2014)" before stripping bracketed junk.
    explicit_years = _PAREN_YEAR_RE.findall(text)
    explicit_year = int(explicit_years[-1]) if explicit_years else None

    text = _BRACKET_GROUP_RE.sub(" ", text)
    text = _PAREN_GROUP_RE.sub(" ", text)
    text = _SPLIT_CHARS_RE.sub(" ", text)
    text = text.replace(" - ", " ").strip()

    tokens = [tok for tok in _MULTI_SPACE_RE.split(text) if tok]
    kept_tokens: list[str] = []
    detected_year: int | None = explicit_year

    for idx, token in enumerate(tokens):
        cleaned = token.strip("-:,; ")
        if not cleaned:
            continue

        lowered = cleaned.lower()
        # Handle hyphenated group suffixes like "x264-YIFY"
        subparts = [part for part in lowered.split("-") if part]
        if lowered in _RELEASE_TAGS or (len(subparts) > 1 and any(p in _RELEASE_TAGS for p in subparts)):
            if kept_tokens:
                break
            continue

        # Treat plausible release years after the first token as year delimiter.
        year_match = _YEAR_TOKEN_RE.match(cleaned)
        if year_match:
            candidate_year = int(year_match.group(1))
            if idx > 0 and 1920 <= candidate_year <= 2035:
                detected_year = candidate_year
                break

        kept_tokens.append(cleaned)

    title = " ".join(kept_tokens).strip(" -_")
    title = _MULTI_SPACE_RE.sub(" ", title).strip()
    return title, detected_year


def parse_movie_filename(file_path: str | Path, movies_root: str | Path | None = None) -> tuple[str, int | None]:
    """Parse a movie file path into a clean search title and optional release year.

    Falls back to the parent folder name when the file stem itself is generic
    (e.g., ``Interstellar (2014)/movie.mp4``).
    """
    path = Path(file_path)
    title, year = _extract_from_text(path.stem)

    if (not title or title.lower() in _GENERIC_STEMS) and path.parent:
        parent = path.parent
        root_resolved = Path(movies_root).resolve() if movies_root else None
        if root_resolved is None or parent.resolve() != root_resolved:
            parent_title, parent_year = _extract_from_text(parent.name)
            if parent_title:
                title = parent_title
                if year is None:
                    year = parent_year

    if not title:
        title = path.stem.replace(".", " ").replace("_", " ").strip() or path.name

    return title, year
