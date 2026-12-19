# Troubleshooting

Symptom-first. Configuration keys referenced here are documented in
[Configuration](../configuration/index.md).

| Symptom | Likely cause / fix |
|---|---|
| `TypeError: ServerConfig.__init__() got an unexpected keyword argument 'x'` at boot | The `config.yaml` came from a newer revision of the repo than the image. Fixed in 1.4.0 (unknown keys are now ignored with a warning). On 1.3.1 and older: delete the reported key from `config.yaml`, or pull the image that matches your checkout. |
| Container starts but `config.yaml` edits have no effect | File bind mounts do not follow in-place edits reliably (inode swap). Recreate the container (`docker compose up -d`) and confirm the mounted file is the one you edited. |
| `/health` works but search returns errors | Check `GET /admin/requests?kind=search` for the per-engine outcome. A `challenge` on every engine usually means the source IP/browser is flagged: space renders out (`browser.search.min_interval`), or render through a real Chrome (`browser.search.cdp_url`, see [Chrome over CDP](chrome-local.md)). |
| Google returns only a handful of results, a `site:` query comes back nearly empty, or bare-domain/empty URLs | Result URLs come from inline unwrap, redirect resolution (cookieless first, then the browser, then navigation), then the breadcrumb. Bare hosts with no path mean only the breadcrumb was available; `url_source: unresolved` means no source produced one. Check `url_fallback` in `data.engines` and keep `search.resolve_urls: true`. Google rations the token endpoint (~4-6 per SERP on a warm address) and no retry recovers the rest, so a URL-less result there is expected, not a bug. |
| Search is slow (tens of seconds) | Normal when the primary engine is challenged: retries (`browser.search.retries`, default 2, backoff 6 s) and fallback engines serialize. Client timeouts must cover it (Hermes plugin: `FORAGE_SEARCH_TIMEOUT`, default 90; MCP binary: `FORAGE_MCP_TIMEOUT`, default 120). |
| `503` "server busy" | The in-flight cap (`server.max_inflight`, default 64 per worker) is reached. Raise it, add workers, or let clients retry. |
| Extract returns `Blocked by policy: ...` | The outbound target policy refused the URL (private/loopback/link-local/metadata). Set `extract.allow_private_targets: true` to allow private targets on your own network; metadata endpoints stay blocked. |
| Extract returns "Blocked by anti-bot challenge" | The page served a Cloudflare-class challenge to every engine tried. `browser.fallback_solver` already retries with the Scrapling solver; beyond that, try a different `browser.engine`, a per-domain override, or a CDP browser. |
| Extract returns empty content for a page that works in a browser | The static result fell below `extract.min_content_chars` or hit another fallback trigger but the render also produced nothing usable. Force the browser per request (`force_render: true`) or per domain, and check the page is not paywalled behind a login (HTTP 401 fails clean by design). |
| A site's comments/buybox are missing from extraction | Main-content extraction drops non-article blocks. Use `engine: readability` (keeps the buybox as markdown) or a domain override with `full_text: true` / `scroll: true`. |
| First extract after idle is slow | Browser cold start (1-2 s launch) after the idle close (`browser.session_idle_timeout`). Expected; tune only if latency matters more than idle memory. |
| `401` from Forage | `auth.enabled: true` but the Bearer key is missing or wrong. Keys come from `FORAGE_API_KEYS`; the key is compared in constant time, so a trailing space matters. |
| Metrics scrape answers 404 | `metrics.enabled: false`. Set it to `true` and restart. |
| Metrics scrape answers 401 | `metrics.open_metrics` is set: send HTTP Basic auth with that password (username ignored). This is independent of the API auth. |
| Container dies with thread/PID errors after many searches | Chromium helper processes orphaned to PID 1 must be reaped. The shipped compose sets `init: true` (docker-init); keep it. If you wrote your own compose, add `init: true`. |
| MCP client connects but tools fail with 401 | The endpoint uses the same key as REST. Pass `Authorization: Bearer <key>` (URL clients) or set `FORAGE_API_KEY` (stdio binary). |
| `forage-mcp` prints nothing on stdout | stdout is the JSON-RPC channel; diagnostics go to stderr. Check `FORAGE_URL` reaches `<url>/mcp` (the binary posts there) and that the response is JSON. |
| SearXNG provider returns HTTP 403 errors in the log | JSON output is not enabled on that SearXNG instance. Enable `json` in its `search.formats` and restart it. See [SearXNG setup](../integrations/searxng-setup.md). |
| Forage cannot reach SearXNG by service name | Both containers must share a Docker network; the shipped compose does not join one by default. Add the override file from [SearXNG setup](../integrations/searxng-setup.md). |
