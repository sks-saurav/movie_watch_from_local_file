"""Safe VLC Media Player launcher for local movie files."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from backend.config import AppConfig


class VLCLaunchError(RuntimeError):
    """Raised when a movie cannot be launched in VLC."""


def launch_in_vlc(movie_file_path: str, config: AppConfig) -> None:
    """Validate the movie path against configured directories and open it in VLC."""
    movies_roots = config.resolved_movies_dirs()
    target = Path(movie_file_path).resolve()

    if not any(target.is_relative_to(root) for root in movies_roots):
        raise VLCLaunchError("Refusing to launch a file outside the configured movies directories.")

    if not target.is_file():
        raise VLCLaunchError(f"Movie file does not exist on disk: {target}")

    vlc_exe = config.resolved_vlc_path()
    if not vlc_exe:
        raise VLCLaunchError(
            f"VLC Media Player was not found at '{config.vlc_path}'. Update vlc_path in config.json."
        )

    popen_kwargs: dict = {"close_fds": True}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )

    subprocess.Popen([vlc_exe, os.fspath(target)], **popen_kwargs)
