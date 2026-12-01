import unittest
from types import SimpleNamespace

from stages.ratings import _insufficient_information, _record_failure


class FakeReviews:
    def __init__(self):
        self.updates = []

    async def update_many(self, filt, update):
        self.updates.append((filt, update))


class FakeAudit:
    def __init__(self):
        self.events = []

    async def event(self, *args, **kwargs):
        self.events.append((args, kwargs))


class RatingStageTests(unittest.IsolatedAsyncioTestCase):
    def test_insufficient_information_is_not_retried(self):
        self.assertTrue(_insufficient_information({"rating": 0}))
        self.assertTrue(_insufficient_information({"rating": None, "error": "sin informacion suficiente"}))
        self.assertTrue(_insufficient_information({"rating": None, "reason": "sin información suficiente"}))

    def test_parse_failure_can_be_retried(self):
        self.assertFalse(_insufficient_information({"rating": None, "error": "respuesta del modelo no interpretable"}))

    async def test_failed_ratings_are_nulled_and_audited(self):
        ctx = SimpleNamespace(
            db=SimpleNamespace(reviews=FakeReviews()),
            audit=FakeAudit(),
            state=SimpleNamespace(llm={"failed": 0}, stats={"ratings_llm_failed": 0}),
        )
        entries = [("a", 999), ("b", None)]

        await _record_failure(ctx, entries, "sin informacion suficiente")

        self.assertEqual(
            ctx.db.reviews.updates,
            [({"_id": {"$in": ["a"]}}, {"$set": {"rating": None}})],
        )
        self.assertEqual(ctx.state.llm["failed"], 1)
        self.assertEqual(ctx.state.stats["ratings_llm_failed"], 2)
        self.assertEqual(len(ctx.audit.events), 2)
        self.assertEqual(ctx.audit.events[0][1]["before"], 999)
        self.assertIsNone(ctx.audit.events[0][1]["after"])
        self.assertEqual(ctx.audit.events[1][1]["before"], None)
