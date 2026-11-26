"""Safe Recycle Bin deletion for local movie files."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sys
from pathlib import Path

from backend.config import AppConfig

_FO_DELETE = 0x0003
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400

_SHARING_VIOLATION_ERROR = 0x20


class RecycleBinError(RuntimeError):
    """Raised when a movie file cannot be moved to the Recycle Bin."""


class _SHFILEOPSTRUCTW(ctypes.Structure):
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        _pack_ = 1
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", ctypes.c_uint16),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _strip_extended_prefix(path_str: str) -> str:
    if path_str.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path_str[8:]
    if path_str.startswith("\\\\?\\"):
        return path_str[4:]
    return path_str


def move_to_recycle_bin(movie_file_path: str, config: AppConfig) -> None:
    """Validate path containment inside configured folders and send the file to Recycle Bin."""
    movies_roots = config.resolved_movies_dirs()
    target = Path(movie_file_path).resolve()

    if not any(target.is_relative_to(root) for root in movies_roots):
        raise RecycleBinError("Refusing to delete a file outside the configured movies directories.")

    if not target.is_file():
        raise RecycleBinError(f"Movie file does not exist on disk: {target}")

    if sys.platform != "win32":
        raise RecycleBinError("Recycle Bin deletion is only supported on Windows.")

    clean_path = _strip_extended_prefix(str(target))
    # SHFileOperationW requires a double-NUL-terminated string in pFrom.
    p_from_buf = ctypes.create_unicode_buffer(f"{clean_path}\0")

    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = _FO_DELETE
    op.pFrom = ctypes.cast(p_from_buf, wintypes.LPCWSTR)
    op.pTo = None
    op.fFlags = _FOF_SILENT | _FOF_NOCONFIRMATION | _FOF_ALLOWUNDO | _FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None

    shell32 = ctypes.windll.shell32
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int

    result = shell32.SHFileOperationW(ctypes.byref(op))
    if op.fAnyOperationsAborted:
        raise RecycleBinError("Move to Recycle Bin was aborted.")
    if result != 0:
        if result == _SHARING_VIOLATION_ERROR:
            raise RecycleBinError(
                "Movie file is currently in use by another program (such as VLC). Close it and try again."
            )
        raise RecycleBinError(f"Failed to move file to Recycle Bin (shell error 0x{result:X}).")
    if target.exists():
        raise RecycleBinError("Movie file remained on disk after Recycle Bin operation.")
