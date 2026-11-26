"""Unit tests for the ICO generator and Windows Desktop shortcut script."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.create_shortcut import create_desktop_shortcut, generate_ico


class ShortcutAndIconTests(unittest.TestCase):
    def test_generate_ico_writes_valid_multiresolution_icon(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ico_path = Path(td) / "cinevault.ico"
            sizes = (16, 32, 48, 64, 256)
            generate_ico(ico_path, sizes=sizes)
            data = ico_path.read_bytes()

            reserved, ico_type, count = struct.unpack_from("<HHH", data, 0)
            self.assertEqual(reserved, 0)
            self.assertEqual(ico_type, 1)
            self.assertEqual(count, len(sizes))

            # Verify PNG signature on the 256x256 entry
            last_entry_offset = 6 + 16 * (len(sizes) - 1)
            w, h, _, _, _, bpp, byte_len, img_offset = struct.unpack_from(
                "<BBBBHHII", data, last_entry_offset
            )
            self.assertEqual(w, 0)  # 0 represents 256 in ICO directory
            self.assertEqual(h, 0)
            self.assertEqual(bpp, 32)
            self.assertEqual(data[img_offset : img_offset + 8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(img_offset + byte_len, len(data))

    @unittest.skipUnless(sys.platform == "win32", "Windows-only shortcut test")
    def test_create_desktop_shortcut_in_temp_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            icon_path = root / "cinevault.ico"
            generate_ico(icon_path, sizes=(16, 32))
            lnk_path = create_desktop_shortcut(
                base_dir=Path(__file__).resolve().parent.parent,
                icon_path=icon_path,
                shortcut_dir=root,
            )
            self.assertTrue(lnk_path.is_file())
            self.assertEqual(lnk_path.name, "CINEVAULT.lnk")
            self.assertGreater(lnk_path.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main()
