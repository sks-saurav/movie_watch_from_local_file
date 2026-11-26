"""Entry point for the Local Movie Browser web application."""

from __future__ import annotations

import argparse
import threading
import webbrowser
from pathlib import Path

from backend.server import AppContext, create_http_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Netflix-Style Movie Browser")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser")
    parser.add_argument("--host", default="127.0.0.1", help="Host address to bind (default: 127.0.0.1)")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent
    context = AppContext(base_dir)
    context.start()

    server = create_http_server(context, host=args.host)
    port = server.server_address[1]
    url = f"http://{args.host}:{port}"

    cfg = context.get_config()
    dirs_display = ", ".join(str(p) for p in cfg.resolved_movies_dirs()) or "(none)"
    print(f"Local Movie Browser running at {url}")
    print(f"Watching folders: {dirs_display}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.shutdown()
        server.server_close()
        context.stop()


if __name__ == "__main__":
    main()
