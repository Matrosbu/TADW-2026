import asyncio
import unittest
from unittest.mock import patch

from pymongo.errors import ConnectionFailure

import pipeline


class VoteReadinessCacheTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pipeline.last_known_phase = None
        pipeline._cached_phase = None
        pipeline._cached_phase_at = 0.0
        pipeline._status_lock = asyncio.Lock()

    async def test_concurrent_checks_share_one_status_read(self):
        calls = 0

        async def fake_get_status(_db):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.01)
            pipeline._remember_phase("ready")
            return {"phase": "ready"}

        with patch.object(pipeline, "get_status", fake_get_status):
            results = await asyncio.gather(
                *(pipeline.votes_allowed(object()) for _ in range(20))
            )

        self.assertEqual(calls, 1)
        self.assertTrue(all(results))

    async def test_cached_non_ready_phase_blocks_without_database_read(self):
        pipeline._remember_phase("indexing")

        async def fail_if_called(_db):
            raise AssertionError("fresh status cache should avoid a database read")

        with patch.object(pipeline, "get_status", fail_if_called):
            self.assertFalse(await pipeline.votes_allowed(object()))

    async def test_expired_cache_refreshes_from_database(self):
        pipeline._cached_phase = "ready"
        pipeline._cached_phase_at = 0.0

        async def fake_get_status(_db):
            pipeline._remember_phase("curating")
            return {"phase": "curating"}

        with patch.object(pipeline, "get_status", fake_get_status):
            self.assertFalse(await pipeline.votes_allowed(object()))

    async def test_mongo_failure_preserves_last_known_readiness_fallback(self):
        pipeline.last_known_phase = "ready"
        pipeline._cached_phase = "ready"
        pipeline._cached_phase_at = 0.0

        async def fail_status(_db):
            raise ConnectionFailure("Mongo unavailable")

        with patch.object(pipeline, "get_status", fail_status):
            self.assertTrue(await pipeline.votes_allowed(object()))


if __name__ == "__main__":
    unittest.main()
