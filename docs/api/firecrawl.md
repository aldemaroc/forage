# Firecrawl compatibility

Forage implements the Firecrawl client API on the same port as its native
API, mounted under every prefix in `API_PREFIXES` (`/v1` and `/v2`). A client
written against Firecrawl works by changing only the base URL.

| Endpoint | Status |
|---|---|
| `POST /v1/scrape`, `POST /v2/scrape` | Implemented. Identical on both prefixes: same request body, same response envelope, same error codes, same `X-Forage-Cache` header. |
| `POST /v1/search` | Implemented, v1 shape: `data` is a flat array of documents. |
| `POST /v2/search` | Implemented, v2 shape: `data` is `{"web": [...]}`. This is Firecrawl's own v1-to-v2 contract change; the search run, limit clamp, cache and error codes are shared. |
| `POST /v1/crawl`, `/v1/map`, `/v1/batch/scrape`, `/v1/extract`, `/v1/parse` (and their `/v2` forms) | Not implemented (404). |

Both endpoints are gated by the same `auth.enabled` / `FORAGE_API_KEYS`
setting as the native API. With `auth.enabled: false` (default) a Bearer token
sent by a Firecrawl client is simply ignored. Search and extract run through
the same service paths and caches as the native API, so a result cached via
`POST /extract` is reused by `/v1/scrape` and vice versa.

## `POST /<prefix>/scrape`

### Request

Firecrawl's own fields, in Firecrawl's casing:

```json
{
  "url": "https://example.com",
  "formats": ["markdown"],
  "onlyMainContent": true,
  "timeout": 30000
}
```

`formats` is accepted in both Firecrawl shapes: a list of strings
(`["markdown"]`), a list of objects (`[{"type": "markdown"}]`), or a bare
string. Every other Firecrawl field (`actions`, `headers`, `proxy`,
`waitFor`, `maxAge`, `includeTags`, `screenshotOptions`, and so on) is
accepted and ignored, and the names are reported back in `data.warning`.
Unknown fields never produce a validation error.

| Field | Mapping |
|---|---|
| `url` | Required. `http`/`https` only. |
| `formats` | `markdown` (default), `html` and `rawHtml` are served. Anything else is ignored with a warning; if only unsupported formats were asked for, the page still comes back as markdown. |
| `onlyMainContent` | `only_main_content` for the extraction (default `true`, same as Firecrawl). |
| `timeout` | Milliseconds in, seconds internally, clamped to 1-120. |
| everything else | Parsed, ignored, listed in `data.warning`. Not an error. |

### Response (success)

```json
{
  "success": true,
  "data": {
    "markdown": "# Title\n\nContent...",
    "metadata": {
      "title": "Example Domain",
      "sourceURL": "https://example.com",
      "url": "https://example.com",
      "statusCode": 200,
      "cacheState": "miss"
    }
  }
}
```

- `markdown` is the same clean markdown `POST /extract` returns.
- `html` (and `rawHtml`, when asked for) come from the same HTML extraction.
  Forage has a single HTML representation per page, so both fields carry the
  page HTML rather than Firecrawl's cleaned-html versus raw-html pair.
- `metadata.sourceURL` is the final URL after any domain rewrite.
- `metadata.cacheState` mirrors the `X-Forage-Cache` response header
  (`hit`/`miss`/`bypass`/`disabled`).
- `data.warning` is present only when something requested was ignored.
- Firecrawl's `metadata.proxyUsed`, `creditsUsed` and similar fields are
  omitted: Forage runs no proxy and bills nothing.

### Response (failure)

```json
{ "success": false, "code": "SCRAPE_ALL_ENGINES_FAILED", "error": "Blocked by anti-bot challenge (Cloudflare or similar)" }
```

| Situation | HTTP | `code` |
|---|---|---|
| Missing or non-http(s) `url` | 400 | `BAD_REQUEST` |
| `query` missing on `/search` | 400 | `BAD_REQUEST` |
| Forage could not extract the page | 500 | `SCRAPE_ALL_ENGINES_FAILED` |
| The page returned no usable text | 500 | `SCRAPE_ALL_ENGINES_FAILED` |
| Extraction hit the timeout | 408 | `SCRAPE_TIMEOUT` |
| `auth.enabled: true` and the key is wrong | 401 | (FastAPI detail, no code) |
| Any other server-side failure | 500 | `UNKNOWN_ERROR` |

Codes come from Firecrawl's own error-code set: a client that keys on
`SCRAPE_ALL_ENGINES_FAILED` to fall back to its own renderer behaves exactly
as it would against Firecrawl.

## `POST /<prefix>/search`

```json
{ "query": "proxmox server", "limit": 5, "lang": "pt-BR" }
```

`/v1/search` answers with `data` as an array; `/v2/search` answers with
`data` as `{"web": [...]}`. Both include a generated `id`.

- `limit` defaults to 5 and is clamped to 1-100.
- `lang` (the v1 name) and `language` are both accepted.
- Search runs through the configured Forage provider, with the same cache as
  `POST /search`; `X-Forage-Cache` is returned.
- Each document carries `url`, `title`, `description` and `position`
  (fields with no value are omitted).
- `scrapeOptions` is not applied: returning page content would mean one
  extra extraction per result. A request carrying it gets a `warning` and
  plain results. Use `/scrape` for content.
- `tbs`, `country`, `location`, `filter`, `sources`, `categories` and
  similar options are ignored with a warning: the underlying providers do
  not support them.

## Using it

```bash
curl -s -X POST http://localhost:3672/v1/scrape \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","formats":["markdown"]}'
```

## Not implemented on purpose

- **`json` / `extract` / `summary` formats**: these need an LLM. Forage is a
  scraper with no model in the loop; returning markdown under a `json` key
  would be a lie a client would happily parse.
- **`screenshot`**: no screenshot pipeline.
- **`links` / `images`**: the extraction pipeline does not keep the link
  list.
- **`actions`** (click, type, wait): Firecrawl runs a browser script before
  extracting. Silently ignoring it would return a different page than the
  client asked for, which is why it is reported in `data.warning` instead.
- **`/crawl`, `/map`, `/batch/scrape`**: crawling is out of scope for this
  service. `POST /extract` already takes up to 20 URLs per call.
