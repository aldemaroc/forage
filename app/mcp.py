"""Model Context Protocol endpoint for Forage.

Streamable HTTP transport, stateless JSON mode: ``POST /mcp`` accepts one
JSON-RPC 2.0 request per call and answers with one JSON response (or 202
with no body for notifications). There is no session to create and no
server-initiated stream; a client that needs push notifications is out of
scope for this endpoint.

Three tools are exposed, each a thin formatter over the same service
functions the REST routes use (``run_search`` / ``run_extract`` / health), so
cache keys, auth, timeouts and error behavior match the REST API exactly.
Authentication is not handled here: the route is mounted behind the same
``require_auth`` dependency as every other route, and the API key is never
accepted as a tool argument.

Implemented methods: ``initialize``, ``ping``, ``tools/list`` and
``tools/call``. Notifications (``notifications/*``) are accepted silently.
Everything else answers with the standard JSON-RPC method-not-found error.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable, Dict, List, Tuple

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from . import __version__

logger = logging.getLogger(__name__)

# Protocol versions this endpoint can speak, newest first. ``initialize``
# echoes the client's version when it is in this list and falls back to the
# newest supported one otherwise, which is the negotiation the spec asks for.
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]

# Tool ceiling: an agent loop must not fan out unbounded work in one call.
MAX_SEARCH_LIMIT = 20
DEFAULT_SEARCH_LIMIT = 5
MAX_EXTRACT_URLS = 5

RunSearch = Callable[..., Awaitable[Tuple[Dict[str, Any], str]]]
RunExtract = Callable[..., Awaitable[Tuple[List[Dict[str, Any]], str]]]
HealthPayload = Callable[[], Dict[str, Any]]

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "forage_health",
        "description": (
            "Check that the Forage service is answering and report its "
            "version, search provider, browser engine and cache state."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "forage_search",
        "description": (
            "Search the web and return ranked results as text: one numbered "
            "block per result with title, URL and snippet. Use before "
            "extracting a promising URL."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query."},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_SEARCH_LIMIT,
                    "default": DEFAULT_SEARCH_LIMIT,
                    "description": "Maximum number of results to return.",
                },
                "lang": {
                    "type": "string",
                    "description": "Optional language code (for example pt-BR or en).",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "forage_extract",
        "description": (
            "Extract page content as markdown (or HTML) from one or more URLs. "
            "Each URL returns its own section headed by the source URL; a URL "
            "that fails reports its error inline and does not fail the others."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "urls": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_EXTRACT_URLS,
                    "description": f"URLs to extract (1 to {MAX_EXTRACT_URLS}).",
                },
                "format": {
                    "type": "string",
                    "enum": ["markdown", "html"],
                    "default": "markdown",
                    "description": "Output format.",
                },
                "only_main_content": {
                    "type": "boolean",
                    "default": True,
                    "description": (
                        "True (default): main article content only. False: "
                        "full page text, including comments and side blocks."
                    ),
                },
            },
            "required": ["urls"],
            "additionalProperties": False,
        },
    },
]


def _result(request_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _text_result(text: str, *, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }


def _tool_error(message: str) -> Dict[str, Any]:
    """A tool-level failure: HTTP 200 with ``isError`` set, per the spec."""
    return _text_result(message, is_error=True)


def _clamp_limit(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return DEFAULT_SEARCH_LIMIT
    return max(1, min(MAX_SEARCH_LIMIT, raw))


def _format_search(payload: Dict[str, Any]) -> str:
    data = payload.get("data") or {}
    web = data.get("web") if isinstance(data, dict) else data
    if not isinstance(web, list) or not web:
        return "No results."
    lines: List[str] = []
    for index, item in enumerate(web, 1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        description = " ".join(str(item.get("description") or "").split())
        if title:
            lines.append(f"{index}. {title}")
        if url:
            lines.append(url)
        if description:
            lines.append(description)
        lines.append("")
    return "\n".join(lines).rstrip() or "No results."


def _format_extract(results: List[Dict[str, Any]], fmt: str) -> str:
    sections: List[str] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        heading = f"## {url}" if url else "## "
        if item.get("error"):
            sections.append(f"{heading}\n\nError: {item['error']}")
            continue
        body = item.get("content") or item.get("raw_content") or ""
        body = str(body).strip()
        if fmt == "html":
            body = str(item.get("raw_content") or body).strip()
        sections.append(f"{heading}\n\n{body}" if body else heading)
    return "\n\n".join(sections)


async def _call_search(
    run_search: RunSearch, arguments: Dict[str, Any]
) -> Dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    if not query:
        return _tool_error("forage_search requires a non-empty 'query'.")
    limit = _clamp_limit(arguments.get("limit"))
    language = arguments.get("lang") or arguments.get("language")
    language = str(language) if language else None
    payload, _cache_state = await run_search(
        query, limit, language=language, bypass_cache=False
    )
    if not payload.get("success"):
        return _tool_error(f"Search failed: {payload.get('error') or 'unknown error'}")
    return _text_result(_format_search(payload))


async def _call_extract(
    run_extract: RunExtract, arguments: Dict[str, Any]
) -> Dict[str, Any]:
    raw_urls = arguments.get("urls")
    urls = [str(u).strip() for u in raw_urls if str(u).strip()] if isinstance(raw_urls, list) else []
    if not urls:
        return _tool_error("forage_extract requires at least one URL in 'urls'.")
    if len(urls) > MAX_EXTRACT_URLS:
        return _tool_error(
            f"forage_extract accepts at most {MAX_EXTRACT_URLS} URLs per call; got {len(urls)}."
        )
    fmt = str(arguments.get("format") or "markdown").lower()
    if fmt not in ("markdown", "html"):
        return _tool_error("forage_extract 'format' must be 'markdown' or 'html'.")
    only_main = arguments.get("only_main_content", True)
    only_main_content = not (only_main is False)
    results, _cache_state = await run_extract(
        urls,
        fmt=fmt,
        only_main_content=only_main_content,
        bypass_cache=False,
    )
    return _text_result(_format_extract(results, fmt))


async def handle_rpc(
    body: bytes,
    *,
    run_search: RunSearch,
    run_extract: RunExtract,
    health_payload: HealthPayload,
) -> Response:
    """Handle one JSON-RPC message and build the HTTP response.

    Notifications (no ``id``) get ``202`` with an empty body, as the
    Streamable HTTP transport requires. Everything else gets a JSON body.
    """
    try:
        message = json.loads(body.decode("utf-8")) if body else {}
    except (ValueError, UnicodeDecodeError):
        return JSONResponse(
            status_code=400,
            content=_error(None, -32700, "Parse error: body is not valid JSON."),
        )
    if not isinstance(message, dict):
        return JSONResponse(
            status_code=400,
            content=_error(None, -32600, "Invalid Request: expected a JSON object."),
        )

    method = str(message.get("method") or "")
    raw_params = message.get("params")
    params: Dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    request_id = message.get("id")
    is_notification = "id" not in message

    if is_notification:
        # Accepted and discarded: this stateless endpoint has no session
        # state for a notification to change (``notifications/initialized``
        # is the one clients send right after ``initialize``).
        logger.debug("MCP notification %s (no id)", method or "<empty>")
        return Response(status_code=202)

    if method == "initialize":
        client_version = str(params.get("protocolVersion") or "")
        version = (
            client_version
            if client_version in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        return JSONResponse(
            content=_result(
                request_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "forage", "version": __version__},
                },
            )
        )

    if method == "ping":
        return JSONResponse(content=_result(request_id, {}))

    if method == "tools/list":
        return JSONResponse(content=_result(request_id, {"tools": TOOLS}))

    if method == "tools/call":
        name = str(params.get("name") or "")
        raw_arguments = params.get("arguments")
        arguments: Dict[str, Any] = raw_arguments if isinstance(raw_arguments, dict) else {}
        try:
            if name == "forage_health":
                text = json.dumps(health_payload(), ensure_ascii=False, indent=2)
                return JSONResponse(content=_result(request_id, _text_result(text)))
            if name == "forage_search":
                result = await _call_search(run_search, arguments)
            elif name == "forage_extract":
                result = await _call_extract(run_extract, arguments)
            else:
                return JSONResponse(
                    content=_error(request_id, -32602, f"Unknown tool: {name or '<empty>'}")
                )
        except Exception as exc:  # noqa: BLE001 (one bad call must not kill the endpoint)
            logger.exception("MCP tools/call %s failed", name)
            return JSONResponse(
                content=_error(request_id, -32603, f"Internal error: {exc}")
            )
        return JSONResponse(content=_result(request_id, result))

    return JSONResponse(
        content=_error(request_id, -32601, f"Method not found: {method or '<empty>'}")
    )


async def mcp_endpoint(
    request: Request,
    *,
    run_search: RunSearch,
    run_extract: RunExtract,
    health_payload: HealthPayload,
) -> Response:
    """FastAPI handler for ``POST /mcp`` (auth is the route's dependency)."""
    body = await request.body()
    return await handle_rpc(
        body,
        run_search=run_search,
        run_extract=run_extract,
        health_payload=health_payload,
    )
