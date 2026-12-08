import json
import unittest

from main import ChatRequest, Movie, chat
from prompts import CHAT_RECOMMENDATION_SYSTEM


class FakeLLM:
    def __init__(self):
        self.call = None

    async def chat(self, messages, max_tokens, temperature, response_format=None):
        self.call = (messages, max_tokens, temperature, response_format)
        return '{"movie_ids":["database-id"]}'


class ChatRecommendationPromptTests(unittest.IsolatedAsyncioTestCase):
    async def test_recommendation_mode_uses_only_catalog_ids_and_ignores_history(self):
        llm = FakeLLM()
        from main import app

        app.state.llm = llm
        response = await chat(
            ChatRequest(
                message="Recomiéndame ciencia ficción de los 90",
                history=[{"role": "assistant", "content": "Película inventada"}],
                catalog=[
                    Movie(
                        movie_id="database-id",
                        title="Película real",
                        year=1995,
                    )
                ],
                recommendation_mode=True,
            )
        )

        messages, max_tokens, temperature, response_format = llm.call
        self.assertEqual(response, {"reply": '{"movie_ids":["database-id"]}'})
        self.assertEqual(messages[0], {"role": "system", "content": CHAT_RECOMMENDATION_SYSTEM})
        catalog = json.loads(messages[1]["content"].split("<<<", 1)[1].split(">>>", 1)[0])
        self.assertEqual(catalog[0]["movie_id"], "database-id")
        self.assertNotIn("Película inventada", str(messages))
        self.assertEqual(max_tokens, 64)
        self.assertEqual(temperature, 0)
        self.assertEqual(response_format, {"type": "json_object"})


if __name__ == "__main__":
    unittest.main()
