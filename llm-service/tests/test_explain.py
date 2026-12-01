import unittest

from main import parse_explained_reply
from prompts import rating_explain_prompt


class ExplainedRatingTests(unittest.TestCase):
    def test_parses_rating_and_reason(self):
        self.assertEqual(parse_explained_reply("4|El comentario elogia la pelicula."), (4, "El comentario elogia la pelicula."))

    def test_parses_without_pipe(self):
        rating, reason = parse_explained_reply("3 porque es entretenida")
        self.assertEqual(rating, 3)
        self.assertTrue(reason)

    def test_rejects_uninterpretable_reply(self):
        self.assertIsNone(parse_explained_reply("no puedo responder"))

    def test_prompt_requests_explained_format(self):
        prompt = rating_explain_prompt("Me encanto")
        self.assertIn("|", prompt)
        self.assertIn("0|", prompt)


if __name__ == "__main__":
    unittest.main()
