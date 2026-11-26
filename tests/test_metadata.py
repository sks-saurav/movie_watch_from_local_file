"""Unit tests for metadata helpers."""

import unittest

from backend.metadata import extract_genres_from_categories


class MetadataHelperTests(unittest.TestCase):
    def test_extract_genres_from_wikipedia_categories(self) -> None:
        cats = [
            "Category:2010 American films",
            "Category:2010 science fiction action films",
            "Category:2010 action thriller films",
        ]
        genres = extract_genres_from_categories(cats)
        self.assertEqual(genres, ["Sci-Fi", "Action", "Thriller"])

    def test_extract_genres_falls_back_to_extract_text(self) -> None:
        genres = extract_genres_from_categories(
            [],
            "The Dark Knight is a 2008 superhero crime drama film directed by Christopher Nolan.",
        )
        self.assertIn("Crime", genres)
        self.assertIn("Drama", genres)
        self.assertIn("Action", genres)


if __name__ == "__main__":
    unittest.main()
