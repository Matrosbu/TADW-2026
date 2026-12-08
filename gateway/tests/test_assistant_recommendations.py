import json
import unittest

from assistant import (
    RECOMMENDATION_REQUEST,
    _format_recommendations,
    _normalize_search_text,
    _recommendation_query,
    _resolve_recommendation_ids,
    _validated_recommendation_ids,
)


class CatalogRecommendationTests(unittest.TestCase):
    def test_detects_spanish_recommendation_request(self):
        message = _normalize_search_text("Recomiéndame una película de ciencia ficción")
        self.assertIsNotNone(RECOMMENDATION_REQUEST.search(message))

    def test_builds_genre_and_decade_filters_from_request(self):
        query = _recommendation_query(
            "Recomiéndame una película de ciencia ficción de los 90"
        )

        self.assertEqual(
            query,
            {"genres": "Sci-Fi", "year": {"$gte": 1990, "$lte": 1999}},
        )

    def test_only_accepts_movie_ids_from_the_database_candidates(self):
        catalog = [
            {"movie_id": "db-id-1", "title": "Real Catalog Movie", "year": 1995},
            {"movie_id": "db-id-2", "title": "Another Catalog Movie", "year": 1998},
        ]
        reply = json.dumps({"movie_ids": ["invented-id", "db-id-2", "db-id-2"]})

        selected = _validated_recommendation_ids(reply, catalog)

        self.assertEqual(selected, ["db-id-2"])
        self.assertEqual(
            _format_recommendations(selected, catalog),
            "Estas opciones están en el catálogo y coinciden con tu búsqueda:\n"
            "- Another Catalog Movie (1998)",
        )

    def test_rejects_malformed_or_unmatched_model_output(self):
        catalog = [{"movie_id": "db-id-1", "title": "Real Catalog Movie"}]

        self.assertIsNone(_validated_recommendation_ids("not JSON", catalog))
        self.assertIsNone(
            _validated_recommendation_ids('{"movie_ids":[{}]}', catalog)
        )
        self.assertIsNone(
            _validated_recommendation_ids('{"movie_ids":["invented-id"]}', catalog)
        )

    def test_resolves_short_model_selections_to_catalog_ids(self):
        catalog = [
            {"movie_id": "database-id-1", "title": "First Movie"},
            {"movie_id": "database-id-2", "title": "Second Movie"},
        ]

        self.assertEqual(
            _resolve_recommendation_ids('{"movie_ids":["2","1"]}', catalog),
            ["database-id-2", "database-id-1"],
        )
        self.assertIsNone(
            _resolve_recommendation_ids('{"movie_ids":["999"]}', catalog)
        )


if __name__ == "__main__":
    unittest.main()
