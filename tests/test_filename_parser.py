"""Unit tests for movie filename parsing and title cleaning."""

import unittest

from backend.filename_parser import parse_movie_filename


class FilenameParserTests(unittest.TestCase):
    def test_standard_release_filename(self) -> None:
        title, year = parse_movie_filename("D:/Movies/Inception.2010.1080p.BluRay.x264-YIFY.mkv")
        self.assertEqual(title, "Inception")
        self.assertEqual(year, 2010)

    def test_parenthesized_year_and_tags(self) -> None:
        title, year = parse_movie_filename("D:/Movies/The.Dark.Knight.(2008).[1080p].mp4")
        self.assertEqual(title, "The Dark Knight")
        self.assertEqual(year, 2008)

    def test_title_containing_future_year_number(self) -> None:
        title, year = parse_movie_filename("D:/Movies/Blade.Runner.2049.2017.2160p.UHD.BluRay.mkv")
        self.assertEqual(title, "Blade Runner 2049")
        self.assertEqual(year, 2017)

    def test_title_starting_with_year(self) -> None:
        title, year = parse_movie_filename("D:/Movies/1917.2019.1080p.WEB-DL.mkv")
        self.assertEqual(title, "1917")
        self.assertEqual(year, 2019)

        title_only, year_only = parse_movie_filename("D:/Movies/1917.mkv")
        self.assertEqual(title_only, "1917")
        self.assertIsNone(year_only)

    def test_generic_filename_falls_back_to_parent_folder(self) -> None:
        title, year = parse_movie_filename(
            "D:/Movies/Interstellar (2014)/movie.mp4",
            movies_root="D:/Movies",
        )
        self.assertEqual(title, "Interstellar")
        self.assertEqual(year, 2014)

    def test_underscores_and_hyphens(self) -> None:
        title, year = parse_movie_filename("D:/Movies/Spider-Man_Into_the_Spider-Verse_2018_WEBRip.mp4")
        self.assertEqual(title, "Spider-Man Into the Spider-Verse")
        self.assertEqual(year, 2018)


if __name__ == "__main__":
    unittest.main()
