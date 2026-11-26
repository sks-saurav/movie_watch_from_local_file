"""Generate frontend/cinevault.ico from favicon.svg geometry and create a Windows Desktop shortcut."""

from __future__ import annotations

import argparse
import math
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

# Polygon vertices from frontend/favicon.svg (64x64 viewBox)
_M_POLYGON = [
    (14.0, 15.0),
    (21.2, 15.0),
    (32.0, 42.5),
    (42.8, 15.0),
    (50.0, 15.0),
    (50.0, 49.0),
    (43.2, 49.0),
    (43.2, 27.6),
    (34.7, 49.0),
    (29.3, 49.0),
    (20.8, 27.6),
    (20.8, 49.0),
    (14.0, 49.0),
]

_BG_COLOR = (20, 20, 20)        # #141414
_BORDER_COLOR = (44, 44, 44)    # #2c2c2c
_ACCENT_COLOR = (229, 9, 20)    # #e50914


def _point_in_polygon(x: float, y: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _rounded_rect_sdf(x: float, y: float, half_size: float, radius: float) -> float:
    inner = half_size - radius
    dx = max(abs(x - 32.0) - inner, 0.0)
    dy = max(abs(y - 32.0) - inner, 0.0)
    return math.hypot(dx, dy) - radius


def _sample_favicon(x: float, y: float) -> tuple[int, int, int, int]:
    """Sample RGBA color at 64x64 SVG coordinates (x, y)."""
    outer_d = _rounded_rect_sdf(x, y, half_size=32.0, radius=14.0)
    if outer_d > 0.0:
        return (0, 0, 0, 0)

    if _point_in_polygon(x, y, _M_POLYGON):
        return (*_ACCENT_COLOR, 255)

    # Stroke: x=1.5..62.5 (half_size=30.5), rx=12.5, stroke-width=2 (half_stroke=1.0)
    border_d = _rounded_rect_sdf(x, y, half_size=30.5, radius=12.5)
    if abs(border_d) <= 1.0:
        return (*_BORDER_COLOR, 255)

    return (*_BG_COLOR, 255)


def render_favicon_rgba(size: int) -> bytes:
    """Render the favicon SVG design at ``size x size`` RGBA using supersampling."""
    sub = 4 if size <= 64 else 2
    inv_sub2 = 1.0 / (sub * sub)
    scale = 64.0 / size
    out = bytearray(size * size * 4)

    offsets = [(i + 0.5) / sub for i in range(sub)]
    idx = 0
    for py in range(size):
        for px in range(size):
            r_sum = g_sum = b_sum = a_sum = 0.0
            for oy in offsets:
                sy = (py + oy) * scale
                for ox in offsets:
                    sx = (px + ox) * scale
                    r, g, b, a = _sample_favicon(sx, sy)
                    if a:
                        alpha = a / 255.0
                        r_sum += r * alpha
                        g_sum += g * alpha
                        b_sum += b * alpha
                        a_sum += a
            a_avg = a_sum * inv_sub2
            if a_avg > 0.5:
                alpha_total = (a_avg / 255.0) / inv_sub2
                out[idx] = min(255, int(round(r_sum / alpha_total)))
                out[idx + 1] = min(255, int(round(g_sum / alpha_total)))
                out[idx + 2] = min(255, int(round(b_sum / alpha_total)))
                out[idx + 3] = min(255, int(round(a_avg)))
            idx += 4
    return bytes(out)


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + tag
        + payload
        + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    )


def _encode_png(width: int, height: int, rgba: bytes) -> bytes:
    stride = width * 4
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # Filter type 0 (None)
        start = y * stride
        raw_rows.extend(rgba[start : start + stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _encode_bmp_dib(size: int, rgba: bytes) -> bytes:
    """Encode an RGBA bitmap as a Windows ICO DIB (bottom-up BGRA + 1bpp AND mask)."""
    # BITMAPINFOHEADER (40 bytes); biHeight is 2 * size (XOR + AND masks)
    header = struct.pack(
        "<IIIHHIIIIII",
        40,
        size,
        size * 2,
        1,
        32,
        0,
        size * size * 4,
        0,
        0,
        0,
        0,
    )
    xor_mask = bytearray()
    and_stride = ((size + 31) // 32) * 4
    and_mask = bytearray(and_stride * size)

    for y in range(size - 1, -1, -1):
        row_offset = y * size * 4
        and_row = (size - 1 - y) * and_stride
        for x in range(size):
            px = row_offset + x * 4
            r, g, b, a = rgba[px], rgba[px + 1], rgba[px + 2], rgba[px + 3]
            xor_mask.extend((b, g, r, a))
            if a < 128:
                and_mask[and_row + (x // 8)] |= 1 << (7 - (x % 8))

    return header + bytes(xor_mask) + bytes(and_mask)


def generate_ico(output_path: Path, sizes: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)) -> Path:
    """Generate a multi-resolution Windows .ico file matching frontend/favicon.svg."""
    entries: list[tuple[int, bytes]] = []
    for size in sizes:
        rgba = render_favicon_rgba(size)
        # Use standard DIB for <= 48px for universal Windows Shell compatibility, PNG for larger sizes
        blob = _encode_bmp_dib(size, rgba) if size <= 48 else _encode_png(size, size, rgba)
        entries.append((size, blob))

    header = struct.pack("<HHH", 0, 1, len(entries))
    dir_entries = bytearray()
    offset = 6 + 16 * len(entries)
    payloads = bytearray()

    for size, blob in entries:
        dim_byte = 0 if size >= 256 else size
        dir_entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim_byte,
                dim_byte,
                0,
                0,
                1,
                32,
                len(blob),
                offset,
            )
        )
        payloads.extend(blob)
        offset += len(blob)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".ico.tmp")
    tmp_path.write_bytes(header + bytes(dir_entries) + bytes(payloads))
    tmp_path.replace(output_path)
    return output_path


def _find_pythonw() -> str | None:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.is_file():
        return str(exe)
    sibling = exe.with_name("pythonw.exe")
    if sibling.is_file():
        return str(sibling)
    return None


def create_desktop_shortcut(base_dir: Path, icon_path: Path, shortcut_dir: Path | None = None) -> Path:
    """Create CINEVAULT.lnk on the Windows Desktop pointing to the silent launcher."""
    if sys.platform != "win32":
        raise RuntimeError("Windows desktop shortcuts can only be created on Windows.")

    if not icon_path.is_file():
        generate_ico(icon_path)

    pythonw = _find_pythonw()
    bat_path = base_dir / "MovieCatalouge.bat"
    if pythonw:
        target = pythonw
        arguments = "app.py"
        window_style = 1
    else:
        target = str(bat_path)
        arguments = ""
        window_style = 7  # Minimized fallback if pythonw isn't found

    ps_target_dir = (
        f"'{str(shortcut_dir).replace(chr(39), chr(39)*2)}'"
        if shortcut_dir is not None
        else "[Environment]::GetFolderPath('Desktop')"
    )
    esc = lambda s: str(s).replace("'", "''")

    ps_script = (
        "$WshShell = New-Object -ComObject WScript.Shell; "
        f"$DesktopDir = {ps_target_dir}; "
        "$ShortcutPath = Join-Path $DesktopDir 'CINEVAULT.lnk'; "
        "$Shortcut = $WshShell.CreateShortcut($ShortcutPath); "
        f"$Shortcut.TargetPath = '{esc(target)}'; "
        f"$Shortcut.Arguments = '{esc(arguments)}'; "
        f"$Shortcut.WorkingDirectory = '{esc(base_dir)}'; "
        f"$Shortcut.IconLocation = '{esc(icon_path)},0'; "
        "$Shortcut.Description = 'CINEVAULT - Local Movie Browser'; "
        f"$Shortcut.WindowStyle = {window_style}; "
        "$Shortcut.Save(); "
        "Write-Output $ShortcutPath"
    )

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Failed to create Windows shortcut.")
    return Path(proc.stdout.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description="Build CINEVAULT icon and Windows Desktop shortcut.")
    parser.add_argument("--icon-only", action="store_true", help="Only generate frontend/cinevault.ico")
    parser.add_argument("--force-icon", action="store_true", help="Regenerate frontend/cinevault.ico even if it exists")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent.parent
    icon_path = base_dir / "frontend" / "cinevault.ico"
    if args.icon_only or args.force_icon or not icon_path.is_file():
        generate_ico(icon_path)
        print(f"Generated icon: {icon_path}")

    if not args.icon_only:
        lnk_path = create_desktop_shortcut(base_dir, icon_path)
        print(f"Created shortcut: {lnk_path}")


if __name__ == "__main__":
    main()
