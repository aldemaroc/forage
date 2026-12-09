"""Tests for the MCP endpoint (app/mcp.py).

The endpoint is exercised through handle_rpc with stubbed run_search /
run_extract callables, plus one pass through the real FastAPI app to prove
the route and its auth dependency are mounted.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.mcp import handle_rpc


def _rpc(**overrides):
    message = {"jsonrpc": "2.0", "id": 1}
    message.update(overrides)
    return json.dumps(message).encode()


def _body(response):
    return json.loads(response.body.decode())


class McpHandlerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.health_calls = 0

        async def run_search(query, limit, language=None, engines=None, bypass_cache=False):
            if query == "fail":
                return {"success": False, "error": "boom"}, "miss"
            return {
                "success": True,
                "data": {
                    "web": [
                        {"title": f"Title for {query}", "url": "https://example.com/a",
                         "description": "first result", "position": 1},
                        {"title": "Second", "url": "https://example.com/b",
                         "description": "", "position": 2},
                    ]
                },
            }, "miss"

        async def run_extract(urls, fmt="markdown", only_main_content=True, bypass_cache=False, **_kw):
            results = []
            for url in urls:
                if "broken" in url:
                    results.append({"url": url, "error": "No content extracted"})
                else:
                    results.append({
                        "url": url,
                        "title": "Example",
                        "content": "# Example\n\nBody.\n",
                        "raw_content": "# Example\n\nBody.\n",
                        "method": "static",
                    })
            return results, "miss"

        self.run_search = run_search
        self.run_extract = run_extract

    def health_payload(self):
        self.health_calls += 1
        return {"status": "ok", "service": "forage", "version": "9.9.9"}

    async def call(self, raw):
        response = await handle_rpc(
            raw,
            run_search=self.run_search,
            run_extract=self.run_extract,
            health_payload=self.health_payload,
        )
        return response.status_code, _body(response) if response.body else {}

    async def test_initialize_echoes_supported_version(self):
        status, body = await self.call(_rpc(
            method="initialize",
            params={"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
        ))
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(body["result"]["serverInfo"]["name"], "forage")

    async def test_initialize_falls_back_to_newest(self):
        _, body = await self.call(_rpc(method="initialize", params={"protocolVersion": "1900-01-01"}))
        self.assertEqual(body["result"]["protocolVersion"], "2025-06-18")

    async def test_notification_gets_202_without_body(self):
        status, body = await self.call(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode()
        )
        self.assertEqual(status, 202)
        self.assertEqual(body, {})

    async def test_tools_list(self):
        _, body = await self.call(_rpc(method="tools/list"))
        names = [tool["name"] for tool in body["result"]["tools"]]
        self.assertEqual(names, ["forage_health", "forage_search", "forage_extract"])
        search = body["result"]["tools"][1]
        self.assertEqual(search["inputSchema"]["required"], ["query"])
        self.assertEqual(search["inputSchema"]["properties"]["limit"]["maximum"], 20)

    async def test_search_call_formats_results(self):
        _, body = await self.call(_rpc(
            method="tools/call",
            params={"name": "forage_search", "arguments": {"query": "proxmox"}},
        ))
        result = body["result"]
        self.assertFalse(result["isError"])
        text = result["content"][0]["text"]
        self.assertIn("1. Title for proxmox", text)
        self.assertIn("https://example.com/a", text)
        self.assertIn("first result", text)

    async def test_search_failure_is_tool_error(self):
        _, body = await self.call(_rpc(
            method="tools/call",
            params={"name": "forage_search", "arguments": {"query": "fail"}},
        ))
        self.assertTrue(body["result"]["isError"])
        self.assertIn("boom", body["result"]["content"][0]["text"])

    async def test_extract_call_keeps_per_url_errors_inline(self):
        _, body = await self.call(_rpc(
            method="tools/call",
            params={
                "name": "forage_extract",
                "arguments": {"urls": ["https://example.com/ok", "https://example.com/broken"]},
            },
        ))
        text = body["result"]["content"][0]["text"]
        self.assertIn("## https://example.com/ok", text)
        self.assertIn("# Example", text)
        self.assertIn("## https://example.com/broken", text)
        self.assertIn("No content extracted", text)
        self.assertFalse(body["result"]["isError"])

    async def test_extract_rejects_more_than_five_urls(self):
        _, body = await self.call(_rpc(
            method="tools/call",
            params={
                "name": "forage_extract",
                "arguments": {"urls": [f"https://example.com/{i}" for i in range(6)]},
            },
        ))
        self.assertTrue(body["result"]["isError"])

    async def test_health_call(self):
        _, body = await self.call(_rpc(method="tools/call", params={"name": "forage_health", "arguments": {}}))
        self.assertIn('"version": "9.9.9"', body["result"]["content"][0]["text"])

    async def test_unknown_tool_and_method(self):
        _, body = await self.call(_rpc(method="tools/call", params={"name": "nope", "arguments": {}}))
        self.assertEqual(body["error"]["code"], -32602)
        _, body = await self.call(_rpc(method="resources/list"))
        self.assertEqual(body["error"]["code"], -32601)

    async def test_parse_error(self):
        status, body = await self.call(b"not json")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], -32700)


class McpRouteTest(unittest.IsolatedAsyncioTestCase):
    """The route is mounted on the real app and auth gates it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        env = {
            "FORAGE_CONFIG": str(Path(cls.tmp.name) / "config.yaml"),
            "PROMETHEUS_MULTIPROC_DIR": cls.tmp.name,
            "FORAGE_API_KEYS": "route-key",
        }
        with patch.dict(os.environ, env):
            from app import main

        cls.main = main
        # app.main loaded its keys at import time; make sure the module
        # under test sees the key this class advertises.
        cls.main.api_keys = ["route-key"]

    def setUp(self):
        from fastapi.testclient import TestClient

        self.search = AsyncMock(return_value=(
            {"success": True, "data": {"web": []}}, "miss",
        ))
        patcher = patch.object(self.main, "run_search", self.search)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(self.main.app, raise_server_exceptions=False)

    def _payload(self):
        return {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "forage_search", "arguments": {"query": "x"}},
        }

    def test_route_requires_key_when_auth_enabled(self):
        # Flip auth on the module config the way a config file with
        # auth.enabled would (dataclasses.replace keeps the rest intact).
        from dataclasses import replace

        original = self.main.config
        self.main.config = replace(
            original, auth=replace(original.auth, enabled=True)
        )
        try:
            denied = self.client.post("/mcp", json=self._payload())
            self.assertEqual(denied.status_code, 401)
            allowed = self.client.post(
                "/mcp", json=self._payload(), headers={"Authorization": "Bearer route-key"}
            )
            self.assertEqual(allowed.status_code, 200)
        finally:
            self.main.config = original


if __name__ == "__main__":
    unittest.main()
