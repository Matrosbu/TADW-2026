import unittest
from datetime import datetime, timezone

from rules.reviews import (
    choose_duplicate_vote,
    coerce_rating,
    duplicate_vote_key,
    is_anonymous_user,
    is_junk_comment,
    normalize_comment,
    parse_review_date,
)


RUN_STARTED = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


class ReviewRulesTests(unittest.TestCase):
    def test_comment_normalization(self):
        self.assertEqual(normalize_comment("  hello \n world  "), "hello world")
        self.assertEqual(normalize_comment(None), "")

    def test_junk_comments(self):
        self.assertTrue(is_junk_comment("..."))
        self.assertTrue(is_junk_comment("  N/A "))
        self.assertTrue(is_junk_comment("1234"))
        self.assertTrue(is_junk_comment("update: changed my mind after rewatching. nice"))
        self.assertFalse(is_junk_comment("A genuinely good movie."))

    def test_anonymous_users(self):
        self.assertTrue(is_anonymous_user(""))
        self.assertTrue(is_anonymous_user("usr_0000"))
        self.assertFalse(is_anonymous_user("usr_0001"))

    def test_iso_date(self):
        parsed, reason, changed = parse_review_date("2024-03-10", RUN_STARTED)
        self.assertEqual(parsed, datetime(2024, 3, 10, tzinfo=timezone.utc))
        self.assertEqual(reason, "date_parse")
        self.assertTrue(changed)

    def test_day_month_year_date(self):
        parsed, _, _ = parse_review_date("10/03/2024", RUN_STARTED)
        self.assertEqual(parsed, datetime(2024, 3, 10, tzinfo=timezone.utc))

    def test_epoch_milliseconds(self):
        parsed, reason, changed = parse_review_date(1707057516000, RUN_STARTED)
        self.assertEqual(parsed.year, 2024)
        self.assertEqual(reason, "date_epoch")
        self.assertTrue(changed)

    def test_relative_and_circa_dates(self):
        parsed, reason, _ = parse_review_date("yesterday", RUN_STARTED)
        self.assertEqual(parsed, datetime(2026, 11, 29, tzinfo=timezone.utc))
        self.assertEqual(reason, "date_yesterday")

        parsed, reason, _ = parse_review_date("circa 1934", RUN_STARTED)
        self.assertEqual(parsed, datetime(1934, 7, 1, tzinfo=timezone.utc))
        self.assertEqual(reason, "date_circa")

    def test_future_date_is_clamped(self):
        parsed, reason, changed = parse_review_date("2027-01-01", RUN_STARTED)
        self.assertEqual(parsed, RUN_STARTED)
        self.assertEqual(reason, "date_future")
        self.assertTrue(changed)

    def test_invalid_date(self):
        parsed, reason, changed = parse_review_date("not a date", RUN_STARTED)
        self.assertIsNone(parsed)
        self.assertEqual(reason, "date_invalid")
        self.assertTrue(changed)

    def test_rating_coercion(self):
        valid = coerce_rating(4)
        self.assertEqual(valid.value, 4)
        self.assertFalse(valid.needs_llm)

        from_string = coerce_rating("4")
        self.assertEqual(from_string.value, 4)
        self.assertTrue(from_string.changed)

        out_of_range = coerce_rating(6)
        self.assertIsNone(out_of_range.value)
        self.assertTrue(out_of_range.needs_llm)

        missing = coerce_rating(None)
        self.assertIsNone(missing.value)
        self.assertTrue(missing.needs_llm)

    def test_duplicate_vote_key(self):
        review = {"user_id": "usr_0001", "movie_id": "abc"}
        self.assertEqual(duplicate_vote_key(review), ("usr_0001", "abc"))

    def test_duplicate_vote_most_recent_wins(self):
        reviews = [
            {"_id": "a", "date": datetime(2024, 1, 1, tzinfo=timezone.utc), "comment": "older", "rating": 4},
            {"_id": "b", "date": datetime(2025, 1, 1, tzinfo=timezone.utc), "comment": "new", "rating": 3},
        ]
        self.assertEqual(choose_duplicate_vote(reviews)["_id"], "b")

    def test_duplicate_vote_null_date_goes_last(self):
        reviews = [
            {"_id": "a", "date": None, "comment": "a much longer comment", "rating": 5},
            {"_id": "b", "date": datetime(2020, 1, 1, tzinfo=timezone.utc), "comment": "old", "rating": 1},
        ]
        self.assertEqual(choose_duplicate_vote(reviews)["_id"], "b")

    def test_duplicate_vote_tie_breaks(self):
        same_date = datetime(2025, 1, 1, tzinfo=timezone.utc)
        reviews = [
            {"_id": "a", "date": same_date, "comment": "short", "rating": 5},
            {"_id": "b", "date": same_date, "comment": "a longer comment", "rating": 1},
        ]
        self.assertEqual(choose_duplicate_vote(reviews)["_id"], "b")

        reviews = [
            {"_id": "a", "date": same_date, "comment": "same", "rating": 5},
            {"_id": "b", "date": same_date, "comment": "same", "rating": 1},
        ]
        self.assertEqual(choose_duplicate_vote(reviews)["_id"], "a")


if __name__ == "__main__":
    unittest.main()
