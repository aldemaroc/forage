"""Regression tests for robots.txt failure caching.

A failed or 5xx robots fetch must not pin an origin as blocked for the
full cache TTL: the refusal is cached only briefly, then retried.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from app import extract as ex


def _config():
    return SimpleNamespace(
        extract=SimpleNamespace(
            respect_robots=True,
            user_agent="ForageBot/0.1",
            allow_private_targets=True,
        )
    )


def _client_side_effects():
    fail = Mock(status_code=503, text="server error")
    ok = Mock(status_code=200, text="User-agent: *\nDisallow: /private/\n")
    return [fail, ok]


class RobotsFailureCacheTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ex._ROBOTS_CACHE.clear()
        self.addCleanup(ex._ROBOTS_CACHE.clear)
        self.config = _config()
        self.url = "http://example.test/page"

    async def test_transient_failure_is_not_pinned_for_full_ttl(self):
        client = AsyncMock()
        client.get = AsyncMock(side_effect=_client_side_effects())

        first = await ex._check_robots(client, self.config, self.url)
        self.assertIsNotNone(first)
        self.assertIn("unavailable or server error", first)

        # Age the cached refusal past the failure TTL (but far inside the
        # normal one): the next check must refetch and succeed.
        origin = "http://example.test"
        stored_at, (rules, blocked) = ex._ROBOTS_CACHE[origin]
        self.assertTrue(blocked)
        ex._ROBOTS_CACHE[origin] = (
            stored_at - ex.ROBOTS_FAILURE_TTL_SECONDS - 1,
            (rules, blocked),
        )

        second = await ex._check_robots(client, self.config, self.url)
        self.assertIsNone(second)
        self.assertEqual(client.get.await_count, 2)

    async def test_successful_parse_uses_full_ttl(self):
        client = AsyncMock()
        client.get = AsyncMock(side_effect=_client_side_effects())

        first = await ex._check_robots(client, self.config, self.url)
        self.assertIsNotNone(first)

        # Still inside the failure window: no refetch.
        again = await ex._check_robots(client, self.config, self.url)
        self.assertEqual(again, first)
        self.assertEqual(client.get.await_count, 1)


if __name__ == "__main__":
    unittest.main()
