import unittest

from rules.movies import (
    choose_canonical,
    merge_movie_documents,
    movie_key,
    normalize_movie,
    normalize_title,
    parse_genres,
    parse_imdb_rating,
    parse_imdb_votes,
    parse_runtime,
    parse_year,
)


class MovieRulesTests(unittest.TestCase):
    def test_movie_key_groups_by_imdb_id(self):
        first = {"_id": "a", "title": "  Inception", "year": "2010", "imdb": {"id": 113}}
        second = {"_id": "b", "title": "Inception", "year": 2010, "imdb": {"id": 113}}
        third = {"_id": "c", "title": "Inception", "year": 2010, "imdb": {"id": 999}}
        self.assertEqual(movie_key(first), movie_key(second))
        self.assertNotEqual(movie_key(second), movie_key(third))

    def test_movie_key_fallback_uses_normalized_year_and_fullplot(self):
        first = {"_id": "a", "title": "  Inception ", "year": "2010", "fullplot": "A thief steals secrets."}
        second = {"_id": "b", "title": "Inception", "year": 2010, "fullplot": "A thief steals secrets."}
        third = {"_id": "c", "title": "Inception", "year": 2010, "fullplot": "A different plot."}
        self.assertEqual(movie_key(first), movie_key(second))
        self.assertNotEqual(movie_key(second), movie_key(third))

    def test_title_normalization(self):
        self.assertEqual(normalize_title("  The   Matrix  "), "The Matrix")

    def test_year_normalization(self):
        self.assertEqual(parse_year("1999")[0], 1999)
        self.assertEqual(parse_year(-1999)[0], 1999)
        self.assertEqual(parse_year("circa 1934")[0], 1934)
        self.assertEqual(parse_year("no year", "released 1981")[0], 1981)
        self.assertEqual(parse_year(None, "released 1981")[0], 1981)
        self.assertIsNone(parse_year(1700)[0])

    def test_runtime_normalization(self):
        self.assertEqual(parse_runtime("1h 30m")[0], 90)
        self.assertEqual(parse_runtime("-94")[0], 94)
        self.assertIsNone(parse_runtime(700)[0])
        self.assertEqual(parse_runtime(700, "series")[0], 700)
        self.assertEqual(parse_runtime(120.0)[0], 120)

    def test_imdb_rating_normalization(self):
        self.assertEqual(parse_imdb_rating(6)[0], 6)
        self.assertEqual(parse_imdb_rating(14)[0], 7.0)
        self.assertEqual(parse_imdb_rating(60)[0], 6.0)
        self.assertEqual(parse_imdb_rating("7.5")[0], 7.5)
        self.assertIsNone(parse_imdb_rating(-1)[0])
        self.assertIsNone(parse_imdb_rating(250)[0])

    def test_imdb_votes_normalization(self):
        self.assertEqual(parse_imdb_votes("2,819")[0], 2819)
        self.assertEqual(parse_imdb_votes(120.0)[0], 120)
        self.assertIsNone(parse_imdb_votes("n/a")[0])

    def test_genres_normalization(self):
        self.assertEqual(parse_genres("Drama, Sci-Fi")[0], ["Drama", "Sci-Fi"])
        self.assertEqual(parse_genres(["Drama", "drama", "Comedy"])[0], ["Drama", "Comedy"])
        self.assertEqual(parse_genres(None)[0], [])

    def test_normalize_movie(self):
        document = {
            "_id": "a",
            "title": "  The   Matrix ",
            "year": "1999",
            "runtime": "136 min",
            "genres": "Action, Sci-Fi",
            "imdb": {"rating": 60, "votes": "2,819"},
        }
        updates, changes = normalize_movie(document)
        self.assertEqual(updates["title"], "The Matrix")
        self.assertEqual(updates["year"], 1999)
        self.assertEqual(updates["runtime"], 136)
        self.assertEqual(updates["genres"], ["Action", "Sci-Fi"])
        self.assertEqual(updates["imdb.rating"], 6.0)
        self.assertEqual(updates["imdb.votes"], 2819)
        self.assertEqual(len(changes), 6)

    def test_normalize_movie_fills_missing_year_from_released(self):
        document = {"_id": "a", "title": "Movie", "released": "1981-06-01T00:00:00Z"}
        updates, changes = normalize_movie(document)
        self.assertEqual(updates["year"], 1981)
        self.assertEqual(changes[0].field, "year")

    def test_merge_prefers_clean_imdb_rating_and_keeps_canonical_id(self):
        canonical = {"_id": "a", "title": "Movie", "year": "1999", "imdb": {"id": 1, "rating": 14.5}}
        other = {"_id": "b", "title": "Movie ", "year": 1999, "imdb": {"id": 1, "rating": 7.4}}
        merged, fields = merge_movie_documents([canonical, other], canonical)
        self.assertEqual(merged["_id"], "a")
        self.assertEqual(merged["imdb"]["rating"], 7.4)
        self.assertIn("imdb.rating", fields)
        self.assertIn("year", fields)

    def test_choose_canonical_prefers_quality_then_review_count(self):
        clean = {"_id": "a", "title": "Movie", "year": 1999, "runtime": 100, "genres": ["Drama"], "imdb": {"id": 1, "rating": 7, "votes": 10}}
        dirty = {"_id": "b", "title": " Movie ", "year": "1999x", "runtime": "-100", "genres": "Drama", "imdb": {"id": 1, "rating": 70, "votes": "10"}}
        self.assertEqual(choose_canonical([dirty, clean], {"a": 1, "b": 100})["_id"], "a")


if __name__ == "__main__":
    unittest.main()
