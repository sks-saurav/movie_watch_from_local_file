"""Unit tests for safe Recycle Bin deletion."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.config import AppConfig
from backend.trash import RecycleBinError, _strip_extended_prefix, move_to_recycle_bin


class TrashTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.movies_dir = self.root / "movies"
        self.movies_dir.mkdir(parents=True, exist_ok=True)
        self.config = AppConfig(movies_dirs=[str(self.movies_dir)])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_rejects_file_outside_configured_directories(self) -> None:
        outside = self.root / "secret.mkv"
        outside.write_bytes(b"secret")
        with self.assertRaises(RecycleBinError):
            move_to_recycle_bin(str(outside), self.config)
        self.assertTrue(outside.exists())

    def test_rejects_missing_file_and_directory(self) -> None:
        missing = self.movies_dir / "missing.mkv"
        with self.assertRaises(RecycleBinError):
            move_to_recycle_bin(str(missing), self.config)

        subdir = self.movies_dir / "Folder"
        subdir.mkdir()
        with self.assertRaises(RecycleBinError):
            move_to_recycle_bin(str(subdir), self.config)
        self.assertTrue(subdir.exists())

    def test_strip_extended_prefix(self) -> None:
        self.assertEqual(_strip_extended_prefix(r"\\?\D:\Movies\film.mkv"), r"D:\Movies\film.mkv")
        self.assertEqual(
            _strip_extended_prefix(r"\\?\UNC\server\share\film.mkv"),
            r"\\server\share\film.mkv",
        )
        self.assertEqual(_strip_extended_prefix(r"D:\Movies\film.mkv"), r"D:\Movies\film.mkv")

    @mock.patch("backend.trash.sys.platform", "win32")
    def test_shfileoperation_invoked_with_allowundo_and_double_null(self) -> None:
        movie_file = self.movies_dir / "Movie.2024.mkv"
        movie_file.write_bytes(b"video")

        captured: dict = {}

        def fake_shfileop(op_ptr) -> int:
            op = op_ptr._obj
            captured["wFunc"] = op.wFunc
            captured["fFlags"] = op.fFlags
            captured["pFrom"] = op.pFrom
            movie_file.unlink()
            return 0

        fake_shell32 = mock.MagicMock()
        fake_shell32.SHFileOperationW.side_effect = fake_shfileop

        with mock.patch("backend.trash.ctypes.windll", create=True) as mock_windll:
            mock_windll.shell32 = fake_shell32
            move_to_recycle_bin(str(movie_file), self.config)

        self.assertEqual(captured["wFunc"], 0x0003)
        self.assertTrue(captured["fFlags"] & 0x0040)  # FOF_ALLOWUNDO
        self.assertEqual(captured["pFrom"], str(movie_file.resolve()))
        self.assertFalse(movie_file.exists())

    @mock.patch("backend.trash.sys.platform", "win32")
    def test_shfileoperation_sharing_violation_and_abort_raise(self) -> None:
        movie_file = self.movies_dir / "Locked.2024.mkv"
        movie_file.write_bytes(b"video")

        fake_shell32 = mock.MagicMock()
        fake_shell32.SHFileOperationW.return_value = 0x20

        with mock.patch("backend.trash.ctypes.windll", create=True) as mock_windll:
            mock_windll.shell32 = fake_shell32
            with self.assertRaises(RecycleBinError) as ctx:
                move_to_recycle_bin(str(movie_file), self.config)
        self.assertIn("in use", str(ctx.exception))

        def fake_abort(op_ptr) -> int:
            op_ptr._obj.fAnyOperationsAborted = True
            return 0

        fake_shell32.SHFileOperationW.side_effect = fake_abort
        with mock.patch("backend.trash.ctypes.windll", create=True) as mock_windll:
            mock_windll.shell32 = fake_shell32
            with self.assertRaises(RecycleBinError):
                move_to_recycle_bin(str(movie_file), self.config)


if __name__ == "__main__":
    unittest.main()
