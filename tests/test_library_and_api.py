"""Integration tests for scanning, dynamic add/delete sync, metadata, VLC launch, and HTTP/SSE."""

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from backend.config import AppConfig, load_config, save_config
from backend.server import AppContext, create_http_server
from backend.trash import RecycleBinError


class LibraryAndApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.movies_dir = self.root / "movies"
        self.movies_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.root / "config.json"

        # Seed one valid movie and one ignored non-video/temp file
        (self.movies_dir / "Inception.2010.1080p.mkv").write_bytes(b"fake video data")
        (self.movies_dir / "notes.txt").write_text("ignore me", encoding="utf-8")
        (self.movies_dir / "downloading.mp4.part").write_bytes(b"partial")

        cfg = AppConfig(
            movies_dirs=[str(self.movies_dir)],
            vlc_path=r"C:\Program Files\VideoLAN\VLC\vlc.exe",
            port=0,
            tmdb_api_key="",
        )
        save_config(cfg, self.config_path)

        self.launched_paths: list[str] = []
        self.deleted_paths: list[str] = []
        self.delete_error: Exception | None = None

        def fake_fetcher(title: str, year: int | None, tmdb_key: str) -> dict | None:
            return {
                "display_title": f"{title} (Matched)",
                "year": year or 2020,
                "genres": ["Sci-Fi", "Action"],
                "overview": f"Overview for {title}",
                "rating": 8.8,
                "runtime_minutes": 148,
                "content_rating": "PG-13",
                "poster_url": "",
                "backdrop_url": "",
                "metadata_source": "mock",
            }

        def fake_vlc(file_path: str, config: AppConfig) -> None:
            self.launched_paths.append(file_path)

        def fake_deleter(file_path: str, config: AppConfig) -> None:
            if self.delete_error is not None:
                raise self.delete_error
            self.deleted_paths.append(file_path)
            Path(file_path).unlink()

        self.picked_folder = str(self.root / "picked_dir")

        self.context = AppContext(
            self.root,
            config_path=self.config_path,
            db_path=self.root / "data" / "library.db",
            posters_dir=self.root / "data" / "posters",
            frontend_dir=Path(__file__).resolve().parent.parent / "frontend",
            metadata_fetcher=fake_fetcher,
            vlc_launcher=fake_vlc,
            file_deleter=fake_deleter,
            folder_picker=lambda: self.picked_folder,
            reconcile_interval=0.5,
        )
        self.context.start()
        self.server = create_http_server(self.context, host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.context.stop()
        self._tmp.cleanup()

    def _get_json(self, path: str) -> dict:
        with urllib.request.urlopen(f"{self.base_url}{path}", timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _send_json(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _post_json(self, path: str, payload: dict | None = None) -> tuple[int, dict]:
        return self._send_json("POST", path, payload)

    def _put_json(self, path: str, payload: dict | None = None) -> tuple[int, dict]:
        return self._send_json("PUT", path, payload)

    def _delete_json(self, path: str) -> tuple[int, dict]:
        return self._send_json("DELETE", path)

    def _wait_for_condition(self, predicate, timeout: float = 4.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.1)
        self.fail("Condition not met within timeout")

    def test_initial_scan_and_metadata_enrichment(self) -> None:
        self._wait_for_condition(
            lambda: len(self._get_json("/api/movies")["movies"]) == 1
            and self._get_json("/api/movies")["movies"][0]["metadata_status"] == "matched"
        )
        payload = self._get_json("/api/movies")
        self.assertEqual(len(payload["movies"]), 1)
        movie = payload["movies"][0]
        self.assertEqual(movie["display_title"], "Inception (Matched)")
        self.assertEqual(movie["year"], 2010)
        self.assertEqual(movie["genres"], ["Sci-Fi", "Action"])

    def test_dynamic_add_and_delete_updates_library_and_sse(self) -> None:
        # Wait for initial movie
        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 1)

        # Subscribe to SSE stream
        sse_lines: list[str] = []
        stop_sse = threading.Event()

        def read_sse() -> None:
            try:
                with urllib.request.urlopen(f"{self.base_url}/api/events", timeout=5) as resp:
                    while not stop_sse.is_set():
                        line = resp.readline().decode("utf-8", errors="replace")
                        if not line:
                            break
                        sse_lines.append(line.strip())
            except (TimeoutError, OSError):
                pass

        sse_thread = threading.Thread(target=read_sse, daemon=True)
        sse_thread.start()

        # Add a new movie in a nested subfolder
        sub = self.movies_dir / "SciFi"
        sub.mkdir()
        added_file = sub / "Arrival.2016.mp4"
        added_file.write_bytes(b"arrival bytes")

        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 2)

        # Delete the added movie
        added_file.unlink()
        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 1)

        stop_sse.set()
        self.assertTrue(any("event: library_sync" in line for line in sse_lines))

    def test_play_in_vlc_and_rematch(self) -> None:
        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 1)
        movie = self._get_json("/api/movies")["movies"][0]
        movie_id = movie["id"]

        status, play_resp = self._post_json(f"/api/movies/{movie_id}/play")
        self.assertEqual(status, 200)
        self.assertEqual(play_resp["status"], "launched")
        self.assertEqual(len(self.launched_paths), 1)
        self.assertTrue(self.launched_paths[0].endswith("Inception.2010.1080p.mkv"))

        status, rematch_resp = self._post_json(
            f"/api/movies/{movie_id}/rematch",
            {"title": "Interstellar", "year": 2014},
        )
        self.assertEqual(status, 200)
        self.assertEqual(rematch_resp["status"], "queued")

        self._wait_for_condition(
            lambda: self._get_json("/api/movies")["movies"][0]["display_title"] == "Interstellar (Matched)"
        )

    def test_delete_movie_moves_to_recycle_bin_cleans_poster_and_emits_sse(self) -> None:
        self._wait_for_condition(
            lambda: len(self._get_json("/api/movies")["movies"]) == 1
            and self._get_json("/api/movies")["movies"][0]["metadata_status"] == "matched"
        )
        movie = self._get_json("/api/movies")["movies"][0]
        movie_id = movie["id"]
        movie_file = Path(movie["file_path"])
        self.assertTrue(movie_file.exists())

        # Create a cached poster file referenced by this movie to verify cleanup
        poster_path = self.context.posters_dir / f"poster_{movie_id}_test.jpg"
        poster_path.write_bytes(b"poster bytes")
        self.context.db.update_metadata(movie_id, poster_file=poster_path.name)

        # Verify invalid ID and missing ID errors
        status, err_resp = self._delete_json("/api/movies/not-a-number")
        self.assertEqual(status, 400)
        self.assertIn("error", err_resp)

        status, err_resp = self._delete_json("/api/movies/999999")
        self.assertEqual(status, 404)
        self.assertIn("error", err_resp)

        # Verify RecycleBinError preserves DB row and returns 400
        self.delete_error = RecycleBinError("Simulated lock error")
        status, err_resp = self._delete_json(f"/api/movies/{movie_id}")
        self.assertEqual(status, 400)
        self.assertIn("Simulated lock error", err_resp["error"])
        self.assertEqual(len(self._get_json("/api/movies")["movies"]), 1)
        self.delete_error = None

        # Subscribe to SSE stream to observe library_sync removal event
        sse_lines: list[str] = []
        stop_sse = threading.Event()

        def read_sse() -> None:
            try:
                with urllib.request.urlopen(f"{self.base_url}/api/events", timeout=5) as resp:
                    while not stop_sse.is_set():
                        line = resp.readline().decode("utf-8", errors="replace")
                        if not line:
                            break
                        sse_lines.append(line.strip())
            except (TimeoutError, OSError):
                pass

        sse_thread = threading.Thread(target=read_sse, daemon=True)
        sse_thread.start()
        self._wait_for_condition(lambda: any("event: connected" in line for line in sse_lines))

        status, del_resp = self._delete_json(f"/api/movies/{movie_id}")
        self.assertEqual(status, 200)
        self.assertEqual(del_resp["status"], "deleted")
        self.assertEqual(del_resp["movie"]["id"], movie_id)
        self.assertEqual(self.deleted_paths, [str(movie_file)])
        self.assertFalse(movie_file.exists())
        self.assertFalse(poster_path.exists())
        self.assertEqual(self._get_json("/api/movies")["movies"], [])

        self._wait_for_condition(
            lambda: any("event: library_sync" in line for line in sse_lines)
            and any(f'"removed_ids": [{movie_id}]' in line for line in sse_lines)
        )
        stop_sse.set()

    def test_frontend_static_assets_served(self) -> None:
        for asset_path, expected_text in (
            ("/", "CINEVAULT"),
            ("/favicon.svg", "#e50914"),
            ("/folders", "Manage Movie Folders"),
            ("/folders.js", "/api/directories"),
            ("/styles.css", "--bg: #141414"),
            ("/app.js", "EventSource"),
        ):
            with urllib.request.urlopen(f"{self.base_url}{asset_path}", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                body = resp.read().decode("utf-8")
                self.assertIn(expected_text, body)

        with urllib.request.urlopen(f"{self.base_url}/", timeout=5) as resp:
            self.assertIn("deleteConfirmModal", resp.read().decode("utf-8"))
        with urllib.request.urlopen(f"{self.base_url}/app.js", timeout=5) as resp:
            self.assertIn("method: 'DELETE'", resp.read().decode("utf-8"))

    def test_multiple_directories_crud_and_persistence(self) -> None:
        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 1)

        second_dir = self.root / "movies_2"
        second_dir.mkdir(parents=True, exist_ok=True)
        (second_dir / "Dune.2021.1080p.mkv").write_bytes(b"dune bytes")

        # Add second folder via PUT /api/directories
        status, resp = self._put_json(
            "/api/directories",
            {"directories": [str(self.movies_dir), str(second_dir)]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(resp["directories"]), 2)

        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 2)
        dir_payload = self._get_json("/api/directories")
        self.assertEqual([d["movie_count"] for d in dir_payload["directories"]], [1, 1])

        # Verify config.json persisted both directories
        reloaded = load_config(self.config_path)
        self.assertEqual(len(reloaded.movies_dirs), 2)

        # Test browse-folder endpoint
        status, browse_resp = self._post_json("/api/browse-folder")
        self.assertEqual(status, 200)
        self.assertEqual(browse_resp["path"], self.picked_folder)

        # Remove first folder, keep second folder
        status, resp = self._put_json(
            "/api/directories",
            {"directories": [str(second_dir)]},
        )
        self.assertEqual(status, 200)
        self._wait_for_condition(lambda: len(self._get_json("/api/movies")["movies"]) == 1)
        remaining = self._get_json("/api/movies")["movies"][0]
        self.assertTrue(remaining["file_name"].startswith("Dune"))

    def test_legacy_single_movies_dir_config_migrates(self) -> None:
        legacy_path = self.root / "legacy_config.json"
        legacy_path.write_text(json.dumps({"movies_dir": "D:\\LegacyMovies"}), encoding="utf-8")
        cfg = load_config(legacy_path)
        self.assertEqual(cfg.movies_dirs, ["D:\\LegacyMovies"])

    def test_idle_shutdown_after_last_sse_client_disconnects(self) -> None:
        shutdown_event = threading.Event()
        idle_ctx = AppContext(
            self.root,
            config_path=self.config_path,
            db_path=self.root / "data" / "idle_test.db",
            posters_dir=self.root / "data" / "posters",
            frontend_dir=Path(__file__).resolve().parent.parent / "frontend",
            metadata_fetcher=lambda *_: None,
            vlc_launcher=lambda *_: None,
            idle_shutdown_seconds=0.35,
            on_idle_shutdown=shutdown_event.set,
        )
        idle_ctx.start()
        idle_srv = create_http_server(idle_ctx, host="127.0.0.1", port=0)
        idle_port = idle_srv.server_address[1]
        threading.Thread(target=idle_srv.serve_forever, daemon=True).start()

        try:
            # Should not shut down before any client connects
            time.sleep(0.45)
            self.assertFalse(shutdown_event.is_set())

            # Connect, disconnect, and reconnect quickly -> cancels shutdown
            resp1 = urllib.request.urlopen(f"http://127.0.0.1:{idle_port}/api/events", timeout=5)
            resp1.readline()
            resp1.close()

            time.sleep(0.1)
            resp2 = urllib.request.urlopen(f"http://127.0.0.1:{idle_port}/api/events", timeout=5)
            resp2.readline()
            time.sleep(0.45)
            self.assertFalse(shutdown_event.is_set())

            # Close final SSE connection -> shutdown triggers after grace window
            resp2.close()
            self.assertTrue(shutdown_event.wait(timeout=3.0))
        finally:
            idle_srv.shutdown()
            idle_srv.server_close()
            idle_ctx.stop()


if __name__ == "__main__":
    unittest.main()
