# Native API

All routes are served from one port (default 3672). Unless noted, routes
require the Bearer key when `auth.enabled: true` (see
[Auth and metrics](../configuration/auth-metrics.md)). Search and extract
responses carry `X-Forage-Cache: hit|miss|bypass|disabled`. Send
`Cache-Control: no-cache` to bypass the cache for one request.

FastAPI also serves interactive API docs at `/docs` and the OpenAPI schema at
`/openapi.json` by default.

## `GET /health`

Liveness probe. Always open (the container healthcheck uses it), no I/O.

```json
{
  "status": "ok",
  "service": "forage",
  "version": "1.4.0",
  "config_source": "/etc/forage/config.yaml",
  "browser_engine": "scrapling",
  "search_provider": "forage",
  "firecrawl_prefixes": ["/v1", "/v2"],
  "search_browser": { "mode": "local", "engine": "playwright", "headless": false },
  "cache": {
    "enabled": true,
    "max_entries": 500,
    "search": { "enabled": true, "ttl": 300 },
    "extract": { "enabled": true, "ttl": 60 }
  }
}
```

`search_browser.mode` is `cdp`, `local` or `disabled`.

## `POST /search`

Request:

```json
{ "query": "proxmox server", "limit": 5, "language": "pt-BR", "engines": ["google", "bing"] }
```

| Field | Required | Default / limits |
|---|---|---|
| `query` | yes | 1-500 characters. |
| `limit` | no | Default 5, allowed 1-50. |
| `language` | no | Falls back to `search.default_lang`. |
| `engines` | no | Per-request engine list; order matters (first runs alone, the rest backfill). |

Success envelope (the shape the Hermes `web_search` tool expects):

```json
{
  "success": true,
  "data": {
    "web": [
      {
        "title": "...",
        "url": "https://example.com/blog/article-foo",
        "description": "...",
        "position": 1,
        "url_source": "resolved"
      }
    ],
    "engines": { "google": { "status": "ok" } }
  }
}
```

With `provider: forage`, each result also carries `url_source`:

- `href`: the engine wrapper decoded inline to the exact URL (Bing,
  DuckDuckGo, Yahoo).
- `resolved`: the engine's redirect token was followed over HTTP (Google).
- `cite`: only the visible breadcrumb was available. That URL is real but
  may miss a truncated tail.
- `unresolved`: neither the token nor a breadcrumb produced a URL. The result
  is still returned (title and description only, empty `url`) so the ranking is
  not lost; it counts in `url_fallback`.

With `provider: searxng`, `data` is `{"web": [...]}` without per-engine
status. When every engine fails, the response is
`{"success": false, "error": "...", "engines": {...}}` with HTTP 200 at the
native layer. Details: [How search works](search.md).

Errors: `401` when auth is on and the key is missing/wrong; `503` when the
in-flight cap (`server.max_inflight`) is reached.

## `POST /extract`

Request:

```json
{
  "urls": ["https://example.com/a"],
  "formats": ["markdown"],
  "only_main_content": true,
  "force_render": false,
  "wait_for": null,
  "timeout": 30,
  "engine": null
}
```

| Field | Required | Default / limits |
|---|---|---|
| `urls` | yes | 1-20 URLs. Results come back in input order. |
| `formats` | no | `markdown` (default) or `html`/`raw_html`, at most 5 entries. If both markdown and html are requested, html wins. |
| `only_main_content` | no | Default `true`. |
| `force_render` | no | Default `false`. Forces the browser. |
| `wait_for` | no | CSS selector to wait for (browser mode), max 200 characters. |
| `timeout` | no | Per-URL seconds, 1-120. Overrides config and domain overrides. |
| `engine` | no | `trafilatura` or `readability`. Only affects browser renders. |

Response:

```json
{
  "success": true,
  "data": [
    {
      "url": "https://example.com/a",
      "title": "Example",
      "content": "clean markdown...",
      "raw_content": "clean markdown (or raw HTML; see raw_content_markdown)",
      "method": "static"
    }
  ]
}
```

One entry per URL. A URL that could not be extracted returns
`{"url": "...", "error": "..."}` instead, and does not fail the others.

Result fields:

- `content`: the extracted body (markdown, or HTML when `formats` asked for
  html).
- `raw_content`: mirrors the clean markdown when
  `extract.raw_content_markdown` is `true` (the default), otherwise the raw
  HTML.
- `method`: `static`, `browser`, `browser+readability`, `browser+solver`,
  `markdown` (server-negotiated markdown), or a document method (`pdf`,
  `docx`, `xlsx`, `pptx`, `rtf`, `document`).
- `rewritten_url`: present when a domain override rewrote the URL.
- `final_url`: present when a redirect landed elsewhere than requested, so a
  caller in front of the service can re-apply its own policy.
- `blocked: true`: present when the outbound target policy refused the URL.

A page behind an anti-bot challenge returns a clear error instead of
challenge-page garbage:

```json
{ "url": "...", "title": "...", "method": "browser", "error": "Blocked by anti-bot challenge (Cloudflare or similar)" }
```

HTTP 401 from the target page fails cleanly (`HTTP 401: authentication
required`) instead of burning a browser render on a login page.

Errors: `401` when auth is on and the key is missing/wrong; `503` when the
in-flight cap is reached.

## Admin endpoints

| Endpoint | Auth | Description |
|---|---|---|
| `POST /admin/cache/purge` | Bearer when auth is on | Clears both in-memory caches. Returns `{"cleared": N}`. |
| `GET /admin/requests?limit=&kind=&status=` | Bearer when auth is on | Recent searches and extractions, newest first. `limit` defaults to 100 (max 1000); `kind` is `search` or `extract`; `status` is `ok` or `error`. Returns `{"success": true, "count": N, "log": {...}, "events": [...]}`. |

Request log events carry `ts`, `kind`, `status`, `cache` and `ms`, plus
`query`/`results`/`engines` for searches or `url`/`method`/`chars` for
extractions, and `error` when the request failed. Details and persistence:
[Metrics and request log](../operations/metrics.md).

## Metrics endpoints

`GET /metrics` and `GET /admin/metrics` serve the same Prometheus payload.
They are gated by `metrics.enabled` / `metrics.open_metrics`, not by the API
auth. See [Metrics and request log](../operations/metrics.md).

## MCP endpoint

`POST /mcp` is documented in [MCP](../integrations/mcp.md).
