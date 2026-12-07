"""Regression tests for search cache identity (issue #21).

Engine order is priority in serp.py: the first engine runs alone and the
rest only backfill. Sorting the engine list in the cache key made
[google, duckduckgo] and [duckduckgo, google] share one entry. Fields must
also keep boundaries (JSON), so separators inside values cannot shift them.
"""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.cache import TTLCache


class SearchCacheKeyTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)

        with patch.dict(os.environ, {
            "FORAGE_CONFIG": str(Path(tmp.name) / "config.yaml"),
            "PROMETHEUS_MULTIPROC_DIR": tmp.name,
            "FORAGE_API_KEYS": "",
        }):
            from app import main

        cls.main = main

    def setUp(self):
        self.config = SimpleNamespace(
            cache=SimpleNamespace(
                enabled=True,
                search=SimpleNamespace(enabled=True, ttl=300),
            ),
            search=SimpleNamespace(provider="mock"),
            browser=SimpleNamespace(engine="mock"),
        )
        self.cache = TTLCache(max_entries=100)

        async def search(config, query, limit, language, engines):
            return {
                "success": True,
                "data": {"web": [{"title": f"{query}:{engines}", "url": "https://example.test/", "description": "", "position": 1}]},
            }

        self.search = AsyncMock(side_effect=search)

        replacements = {
            "config": self.config,
            "search_cache": self.cache,
            "search_searxng": self.search,
            "metrics": Mock(),
            "reqlog": Mock(),
        }
        for name, value in replacements.items():
            patcher = patch.object(self.main, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def test_reversed_engine_order_is_a_miss(self):
        first, state1 = await self.main.run_search(
            "zfs scrub", 5, None, ["google", "duckduckgo"]
        )
        second, state2 = await self.main.run_search(
            "zfs scrub", 5, None, ["duckduckgo", "google"]
        )
        self.assertEqual(state1, "miss")
        self.assertEqual(state2, "miss")
        self.assertEqual(self.search.await_count, 2)
        self.assertNotEqual(first, second)

    async def test_identical_request_is_a_hit(self):
        await self.main.run_search("zfs scrub", 5, None, ["google", "duckduckgo"])
        _, state = await self.main.run_search(
            "zfs scrub", 5, None, ["google", "duckduckgo"]
        )
        self.assertEqual(state, "hit")
        self.assertEqual(self.search.await_count, 1)

    async def test_field_boundaries_do_not_collide(self):
        await self.main.run_search("a|5||google", 5, None, ["google"])
        _, state = await self.main.run_search("a", 5, "google", ["google"])
        # Different (query, language) splits must not share an entry; the
        # second request is a miss, and repeating it is a hit.
        self.assertEqual(state, "miss")
        _, state2 = await self.main.run_search("a", 5, "google", ["google"])
        self.assertEqual(state2, "hit")

    def test_key_function_directly(self):
        key = self.main._search_cache_key
        self.assertNotEqual(
            key("q", 5, None, ["google", "duckduckgo"]),
            key("q", 5, None, ["duckduckgo", "google"]),
        )
        self.assertEqual(
            key("q", 5, None, ["google", "duckduckgo"]),
            key("q", 5, None, ["google", "duckduckgo"]),
        )
        self.assertNotEqual(
            key("a|5||google", 5, None, ["google"]),
            key("a", 5, "google", ["google"]),
        )


if __name__ == "__main__":
    unittest.main()
