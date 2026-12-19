# How search works

## Providers

| Provider | What runs |
|---|---|
| `forage` (default) | Forage renders each engine's SERP in its own search browser (`browser.search.*`) and parses the DOM with a per-engine parser. No external service and no search API key. |
| `searxng` | Forage calls your SearXNG instance (`GET /search?format=json`) and normalizes the results. See [SearXNG setup](../integrations/searxng-setup.md). |

## Built-in SERP engines

| Engine id | Notes |
|---|---|
| `google` | Result anchors carry an encrypted redirect token (`/goto?url=`); exact URLs are recovered by following the token (see URL recovery below), with the visible breadcrumb as fallback. |
| `bing` | Result anchors are `/ck/a` wrappers whose `u=a1<base64url>` parameter decodes inline to the exact destination. |
| `yahoo` | Direct anchors; the `r.search.yahoo.com` redirect wrapper (`/RU=`) is also decoded inline. |
| `duckduckgo` (alias `ddg`) | Uses the `html.duckduckgo.com` endpoint; anchors decode inline from `uddg=`. |
| `brave` | Implemented, but out of the default list: the anchor href is a click token with no destination, so URLs come from the breadcrumb (`url_source: cite`), and Brave's anti-bot answers a rendered SERP with a captcha more often than the others. |

The default order is `[google, bing, duckduckgo]`
(`search.engines`).

## Ordering, retries and backfill

Engines run one at a time, in order:

1. The first engine runs alone.
2. Further engines are queried only while the requested `limit` is not met,
   one at a time, stopping as soon as it is.
3. Every engine is classified `ok`, `no_results` or `error` (challenge,
   timeout, http, network, parse). An empty answer is not a failure, and a
   CAPTCHA is not an empty answer: when no engine produced results but at
   least one answered cleanly, the response is a successful empty page; when
   every engine failed, it is an error with the per-engine reasons.

Per engine, a render classified as an anti-bot page is retried in place on
the same browser (`browser.search.retries`, with `retry_backoff` between
tries) **for the primary engine only**. A fallback engine that is challenged
hands the search to the next engine instead of spending the budget on its
own retries. Renders are serialized by the process-wide pacer
(`browser.search.min_interval`, jittered): a burst of SERP renders from one
IP is what gets a captcha, even when the browser itself looks fine.

`browser.search_engine_overrides` can map a search engine to a browser
fallback chain. Only `playwright`/`patchright` are honored there (they can be
launched per search); for a CDP browser, configure the search browser as a
whole via `browser.search.cdp_url`. See [Browser](../configuration/browser.md).

## Result URL recovery

Search engines do not hand out destination URLs in the DOM. Forage recovers
them in this order of cost, cheapest first:

1. **Inline unwrap** (no request): the anchor carries the URL inside a
   redirect wrapper (Google `/url?q=`, Bing `/ck/a?u=`, DuckDuckGo
   `/l/?uddg=`, Yahoo `/RU=`).
2. **Redirect resolution** (one small HTTP request per result): the anchor
   carries an opaque token only the engine can decode (Google `/goto?url=`).
   The token is first spent from a cookieless HTTP request (engines ration the
   endpoint per session, and a request without the session cookies resolves
   more; IPv6 is used when the container has a route, which measured four times
   better than IPv4 on the same SERP), sequentially and paced, then through the
   search browser's own request context, and finally by navigating the token.
   The whole pass is capped by `search.resolve_budget`, so a slow engine can
   never stall a search.
3. **Breadcrumb rebuild** (lossy): the visible `<cite>` prints the URL
   segmented by a separator; segments are joined back into a path, and a
   segment truncated by the engine is dropped. Recent Google layouts put the
   site metadata in that `<cite>` instead of the URL, so it yields nothing for
   them.

Each result reports `url_source` (`href`, `resolved`, `cite` or `unresolved`,
above), and an engine that has results without an exact URL reports
`url_fallback: <count>`. A `site:` filter is applied **after** resolution:
result URLs are judged only once every source above has been tried, and a
result that ends with no URL at all is kept and counted as `url_fallback`, never
as off-site. No result is returned as a bare domain because of a breadcrumb.

## The SearXNG provider

`GET {searxng_url}/search?format=json&pageno=1`, with `language` and
`engines` when provided, timed by `search.timeout`. Results are ranked by
SearXNG's `score` and capped to the requested `limit`, then normalized to
`{"success": true, "data": {"web": [{title, url, description, position}]}}`
with `description` taken from SearXNG's `content` field.
