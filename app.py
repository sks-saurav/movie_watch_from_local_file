"""Entry point for the Local Movie Browser web application."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from backend.config import load_config
from backend.server import AppContext, create_http_server


def _configure_headless_logging(base_dir: Path) -> None:
    """Redirect stdout/stderr to a local log file when launched via pythonw.exe."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = base_dir / "data"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_dir / "app.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


def _open_in_chrome(url: str) -> None:
    """Open the app URL in Google Chrome if installed, falling back to default browser."""
    chrome_candidates = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for chrome_exe in chrome_candidates:
        if chrome_exe and os.path.isfile(chrome_exe):
            try:
                subprocess.Popen([chrome_exe, url], close_fds=True)
                return
            except OSError:
                break
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Netflix-Style Movie Browser")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser")
    parser.add_argument("--host", default="127.0.0.1", help="Host address to bind (default: 127.0.0.1)")
    parser.add_argument(
        "--no-auto-shutdown",
        action="store_true",
        help="Keep server running after all browser tabs close",
    )
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    _configure_headless_logging(base_dir)

    cfg = load_config(base_dir / "config.json")
    server_holder: dict[str, object] = {}

    def request_shutdown() -> None:
        srv = server_holder.get("server")
        if srv is not None:
            threading.Thread(target=srv.shutdown, name="IdleShutdown", daemon=True).start()

    idle_seconds = None if args.no_auto_shutdown else 2.5
    context = AppContext(
        base_dir,
        idle_shutdown_seconds=idle_seconds,
        on_idle_shutdown=request_shutdown,
    )

    try:
        server = create_http_server(context, host=args.host)
    except OSError:
        # Another instance is likely already serving on the configured port; focus/open it and exit.
        url = f"http://{args.host}:{cfg.port}"
        if not args.no_browser:
            _open_in_chrome(url)
        context.db.close()
        return

    server_holder["server"] = server
    context.start()

    port = server.server_address[1]
    url = f"http://{args.host}:{port}"

    dirs_display = ", ".join(str(p) for p in context.get_config().resolved_movies_dirs()) or "(none)"
    print(f"Local Movie Browser running at {url}")
    print(f"Watching folders: {dirs_display}")

    if not args.no_browser:
        threading.Timer(0.4, lambda: _open_in_chrome(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
        context.stop()


if __name__ == "__main__":
    main()
