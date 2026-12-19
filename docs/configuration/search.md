# Search configuration (`search.*`)

| Key | Built-in default | Description |
|---|---|---|
| `provider` | `forage` | Search backend. `forage` uses Forage's own SERP engines (browser render plus DOM parse per engine, no external service needed). `searxng` delegates to the SearXNG instance at `searxng_url`. |
| `searxng_url` | `http://searxng:8080` | Base URL of your SearXNG instance. Only used when `provider: searxng`. On Docker, use the service name on the shared network; see [SearXNG setup](../integrations/searxng-setup.md). |
| `default_lang` | `pt-BR` | Language used when a request does not specify one. Passed to SearXNG, and used as the `hl`/`lang` parameter on SERP URLs with `provider: forage`. |
| `engines` | `[google, bing, duckduckgo]` | With `provider: forage`: the ordered list of Forage's own SERP engines. Valid: `google`, `bing`, `yahoo`, `duckduckgo` (alias `ddg`), `brave`. Order matters (see below). With `provider: searxng`: the engine filter sent to SearXNG. |
| `timeout` | `15` | Seconds per search request. Only used with `provider: searxng`. |
| `serp_timeout` | `20` | Seconds per SERP render. Only used with `provider: forage`. Must be 1-120. |
| `resolve_urls` | `true` | `provider: forage` only. Recover exact result URLs when the engine only puts an opaque redirect token in the anchor (Google `/goto?url=`). Each token is spent from a cookieless HTTP request first (sequential and paced; IPv6 when the container has a route, which resolves more than IPv4), then through the search browser's own request context, then by navigation. Results left without a URL keep whatever the visible breadcrumb rebuilt, or come back with `url_source: unresolved`, and the engine summary reports `url_fallback`. A `site:` operator does not discard them. Set `false` to never make those extra requests. |
| `resolve_timeout` | `8` | Seconds per redirect resolution request. Must be 1-60. |
| `resolve_budget` | `15` | Seconds for the whole URL resolution pass. Tokens still unresolved when the budget runs out are skipped, so URL recovery can never stall a search. Must be 1-120. |

## Engine order and backfill

With `provider: forage`, engines run **one at a time, in the configured
order**: the first engine runs alone; the next ones are queried only when the
first fails (challenge, timeout, network or parse error) or when the
requested `limit` is not yet met. The search stops as soon as `limit` results
are collected.

Each engine's outcome is classified as `ok`, `no_results` or `error`, so a
CAPTCHA page is never mistaken for an empty answer and vice versa. The
per-engine status is reported in the response (`data.engines`).

`brave` is implemented but kept out of the default list: its anti-bot answers
a rendered SERP with a captcha far more often than the others. Add it by name
if you need it.

The same ordering applies to a per-request `engines` list, and it is part of
the search cache identity: `[google, duckduckgo]` and
`[duckduckgo, google]` are different searches and do not share a cache entry.

How result URLs are recovered (`url_source`, `url_fallback`) is documented in
[How search works](../api/search.md).
