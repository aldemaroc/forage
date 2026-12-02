"""Regression tests for extraction cache identity."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from app.cache import TTLCache


A = "https://example.test/a"
B = "https://example.test/b"


class ExtractCacheTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # Import the service with isolated configuration and metrics.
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
                extract=SimpleNamespace(enabled=True, ttl=60),
            ),
            browser=SimpleNamespace(engine="mock"),
        )
        self.cache = TTLCache(max_entries=100)

        async def extract(config, pool, url, **kwargs):
            return {
                "url": url,
                "content": json.dumps(kwargs, sort_keys=True),
                "method": "static",
            }

        self.extract = AsyncMock(side_effect=extract)

        replacements = {
            "config": self.config,
            "extract_cache": self.cache,
            "extract_url": self.extract,
            "browser_pools": {"mock": object()},
            "metrics": Mock(),
            "reqlog": Mock(),
        }

        for name, value in replacements.items():
            patcher = patch.object(self.main, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    async def check_requests(
        self, urls1, opts1, urls2, opts2,
        expected_state="miss",
    ):
        first, state1 = await self.main.run_extract(urls1, **opts1)
        second, state2 = await self.main.run_extract(urls2, **opts2)

        self.assertEqual(state2, expected_state)
        self.assertEqual([item["url"] for item in first], urls1)
        self.assertEqual([item["url"] for item in second], urls2)

        expected_calls = len(urls1)
        if expected_state != "hit":
            expected_calls += len(urls2)

        self.assertEqual(self.extract.await_count, expected_calls)

        expected_options = {
            "output_format": opts2.get("fmt", "markdown"),
            "only_main_content": opts2.get("only_main_content", True),
            "force_render": opts2.get("force_render", False),
            "wait_for": opts2.get("wait_for"),
            "timeout": opts2.get("timeout"),
            "engine": opts2.get("engine"),
        }

        for item in second:
            self.assertEqual(
                json.loads(item["content"]),
                expected_options,
            )

    async def test_main_then_full(self):
        await self.check_requests(
            [A], {"only_main_content": True},
            [A], {"only_main_content": False},
        )

    async def test_full_then_main(self):
        await self.check_requests(
            [A], {"only_main_content": False},
            [A], {"only_main_content": True},
        )

    async def test_different_timeouts(self):
        await self.check_requests(
            [A], {"timeout": 5},
            [A], {"timeout": 30},
        )

    async def test_url_batch_boundaries(self):
        await self.check_requests(
            [f"{A},{B}"], {},
            [A, B], {},
        )

    async def test_url_order(self):
        await self.check_requests(
            [A, B], {},
            [B, A], {},
        )

    async def test_identical_request(self):
        await self.check_requests(
            [A], {},
            [A], {},
            expected_state="hit",
        )

    async def test_other_extraction_options(self):
        for option, value in (
            ("fmt", "html"),
            ("engine", "readability"),
            ("force_render", True),
            ("wait_for", "main"),
        ):
            with self.subTest(option=option):
                self.cache.clear()
                self.extract.reset_mock()

                await self.check_requests(
                    [A], {},
                    [A], {option: value},
                )

    async def test_cache_bypass(self):
        await self.check_requests(
            [A], {},
            [A], {"bypass_cache": True},
            expected_state="bypass",
        )

    async def test_cache_disabled(self):
        self.config.cache.enabled = False

        await self.check_requests(
            [A], {},
            [A], {},
            expected_state="disabled",
        )

    async def test_extract_cache_disabled(self):
        self.config.cache.extract.enabled = False

        await self.check_requests(
            [A], {},
            [A], {},
            expected_state="disabled",
        )


if __name__ == "__main__":
    unittest.main()
