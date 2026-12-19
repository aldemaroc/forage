# AGENTS.md

Guidance for AI agents and contributors working on this repository. Read this
before changing code.

## What this is

Forage is a self-hosted, single-container web search and extraction service:
a REST API that fetches a URL and returns clean, structured content (markdown)
without running a cloud scraper. It is designed to be lightweight, fast and
easy to operate: plain HTTP fetch first, headless browser only when the page
really needs JavaScript.

The project is developed by the repository owner together with an AI coding
assistant; the repository is public and must stay professional. Everything in
this repo (code, docs, commits) is written in English.

## Architecture

Single Python service (FastAPI + uvicorn), one container. Modules in `app/`:

| Module | Responsibility |
|---|---|
| `main.py` | FastAPI app, native endpoints, service functions (`run_search`/`run_extract`), pool lifespan, auth dependency, `/mcp` mount |
| `config.py` | YAML loader: defaults -> deep merge -> validation; typed dataclasses; unknown keys ignored with a warning; `python -m app.config` prints the effective config |
| `cache.py` | Thread-safe TTL LRU cache (search and extract), `clear()` for purge |
| `searxng.py` | SearXNG client (`/search?format=json`) -> native envelope |
| `serp.py` | Own SERP engines (provider=forage): render + DOM parse per search engine, URL recovery |
| `extract.py` | Hybrid extraction heuristic (static -> browser), SPA/challenge detection |
| `browser.py` | In-process Chromium pool (playwright/patchright) OR single Scrapling session; semaphore, cleanup, page_action; `SearchBrowser` for SERP renders |
| `display.py` | Virtual display (Xvfb) for a headful browser: start on demand, reuse, stale-lock recovery |
| `firecrawl.py` | Firecrawl compatibility layer: `/scrape` and `/search` under every prefix in `API_PREFIXES` (`/v1`, `/v2`) on top of `run_extract`/`run_search` |
| `searxng_compat.py` | SearXNG-compatible read API: `GET /search` and `GET /` in SearXNG's envelope |
| `mcp.py` | MCP endpoint (`POST /mcp`): JSON-RPC `initialize`/`ping`/`tools/list`/`tools/call` over `run_search`/`run_extract` |
| `documents.py` | PDF/docx/xlsx/pptx/rtf extraction from raw bytes (never through the browser) |
| `metrics.py` | Prometheus exposition (multiprocess merge) plus the SearXNG engine series |
| `reqlog.py` | Append-only JSONL request log behind `GET /admin/requests` |
| `netguard.py` | Outbound target policy and capped, checked downloads |
| `proctree.py` | Browser session kill-by-session plus the supervisor janitor |
| `auth.py` | Bearer API keys (env `FORAGE_API_KEYS`), constant-time comparison |

API: `GET /health`, `POST /search`, `POST /extract`, `POST /mcp`,
`GET /metrics`, `GET /admin/metrics`, `POST /admin/cache/purge`,
`GET /admin/requests`, `GET /search` and `GET /` (SearXNG-compatible), plus
the Firecrawl-compatible `/v1/scrape`, `/v1/search`, `/v2/scrape` and
`/v2/search`.

The `mcp/` Go module is a stdio proxy that forwards JSON-RPC lines to
`POST /mcp`. It holds no tool logic: keep it that way.

## Core design decisions (do not reverse without a strong reason)

- **Static first, browser as fallback.** A full browser is expensive (RAM and
  latency). Most pages extract fine with plain HTTP + trafilatura. The browser
  is the exception, not the default.
- **Hybrid decision flow** in `extract.py` (in order):
  1. Domain override `force_render` / request `force_render` / `wait_for` -> browser
  2. Static fetch (httpx)
  3. HTTP 401 -> fail clean (no credentials to present); HTTP 403/429 -> browser
  4. `needs_browser_render(html, text)` -> browser if ANY check fires
  5. Otherwise deliver the static result
- **`needs_browser_render` runs 4 independent checks; any one of them sends the
  page to the browser:**
  1. SPA framework markers in the static HTML (`id="root"`, `id="__next"`,
     `data-reactroot`, `__NEXT_DATA__`, `ng-version`, `__INITIAL_STATE__`,
     `data-svelte`, `id="__gatsby"`, `ytInitialData`, `ytcfg`, ...).
  2. Content density: HTML >= 50 KB with extracted text <= max(500, 1% of
     HTML). A big shell with almost no text means content is mounted by JS.
  3. Empty `<main>`: a `<main>` element exists in the static HTML but holds
     <= 100 chars of visible text (placeholder awaiting client-side render).
  4. Extracted text below `min_content_chars` (default 200).
- **Markdown output via trafilatura** (`output_format="markdown"`): preserves
  headings, bold, lists, code blocks. Tested against html2text/markdownify/
  readability-lxml: trafilatura markdown is the best cost/benefit.
- **Extract engine is pluggable via config** (`extract.engine`, default
  `readability`; per-domain via the `engine` override key; request-level
  `engine` param is absolute). The `readability` engine runs Mozilla
  Readability.js inside the page (`page.evaluate`, no Node runtime) and
  converts the article with markdownify. It exists because trafilatura's
  main-content heuristic drops non-article blocks (Amazon buybox), and
  `full_text` only recovers them as plain text. `.amazon.*` uses it by
  default. `trafilatura` is the lighter option and is always what the static
  path uses: the engine only picks the converter for pages that already need
  a browser render, it never forces one.
- **Stealth built in, no extra dependency**: `browser.stealth: true` (default)
  sets `--disable-blink-features=AutomationControlled` + an init script that
  masks `navigator.webdriver`/`chrome`/`languages`/`plugins`, plus a real
  desktop Chrome UA. Do not add playwright-stealth/curl_cffi unless a real case
  demands it (YAGNI, maintenance cost).
- **Engine is pluggable via config** (`browser.engine`):
  `scrapling` (default since 1.0.0, the strongest anti-bot: fingerprint
  impersonation + Cloudflare Turnstile bypass), `playwright` (vanilla),
  `patchright` (anti-detection fork), `obscura` (experimental Rust/V8 browser
  via CDP).
- **Cache in memory, per operation**: search ON (TTL 300s, protects the search
  engines from bot detection, whether they are Forage's own SERP renders or
  SearXNG), extract OFF by default in the built-in defaults (always fresh; TTL 3600s when enabled in config).
  Master switch `cache.enabled` + per-section toggles.
- **Config reload = container restart only.** The config decides whether
  browser processes start; hot reload would be fragile. 1-2s downtime is fine.
- **`raw_content_markdown: true` (default)**: `raw_content` mirrors the clean
  markdown so consumers that read `raw_content` first (Hermes' web extract
  tool) get clean text. `false` returns raw HTML in `raw_content`.
- **Auth optional (Bearer)**: `auth.enabled: false` default (local use + bind
  127.0.0.1). Keys via env, `hmac.compare_digest`. `/health` always open.

## API contract (critical, tested against the Hermes consumer)

- `POST /search` returns the envelope
  `{"success": true, "data": {"web": [{title, url, description, position}]}}`.
- `POST /extract` returns a LIST of result dicts per URL, one entry per URL
  (not the envelope): `{url, title, content, raw_content, method}`.
- A URL that could not be extracted returns `{url, error}`.
- `method` is one of `static`, `browser`, `browser+solver`, `browser+readability`,
  or a document method (pdf/docx/xlsx/pptx/rtf).

### Firecrawl compatibility layer (`app/firecrawl.py`)

- `POST /v1/scrape` and `POST /v1/search` speak Firecrawl's contract, not the
  Hermes one. They are a *thin adapter*: they call `run_extract`/`run_search`
  from `main.py` (shared caches included) and only translate the envelope.
  Never reimplement extraction there, and never bypass the shared services.
- Success: `{"success": true, "data": {..., "metadata": {...}}}`. Failure:
  `{"success": false, "code": <Firecrawl code>, "error": msg}` with HTTP 400
  (bad request), 408 (`SCRAPE_TIMEOUT`) or 500 (`SCRAPE_ALL_ENGINES_FAILED`).
- Use only codes from Firecrawl's own `ErrorCodes` enum. An invented code is
  worse than a generic one: clients switch on those strings.
- A page no engine could extract is HTTP 500 + `SCRAPE_ALL_ENGINES_FAILED`,
  same as Firecrawl. Clients key on it to fall back to their own renderer.
- Unknown request fields must NOT produce 422 (`extra="allow"`): Firecrawl's
  body has many optional fields, and a client sending one of them deserves the
  page, not a rejection. List the ignored ones in `data.warning`.
- Formats served: `markdown` (default), `html`, `rawHtml`. Never fake an
  unsupported format (`json`, `summary`, `screenshot`, `links`, `actions`):
  the docs page says what is not implemented and why.
- Firecrawl v1 `/search` returns `data` as an ARRAY; v2 returns an object.
  Forage serves both prefixes from one implementation: the prefix selects the
  envelope, never the behavior. `/scrape` is identical on both.

### MCP endpoint (`app/mcp.py`)

- `POST /mcp` speaks MCP over Streamable HTTP in stateless JSON mode: one
  JSON-RPC request per call, one JSON response, `202` for notifications. No
  session, no SSE stream, no server-initiated messages.
- Methods: `initialize` (protocol negotiation over 2025-06-18 / 2025-03-26 /
  2024-11-05), `ping`, `tools/list`, `tools/call`. Unknown method `-32601`,
  unknown tool `-32602`, malformed body `400` + `-32700`.
- Three tools only: `forage_health`, `forage_search`, `forage_extract`. They
  dispatch in-process to `run_search`/`run_extract`, so cache identity, auth
  and per-URL errors match REST exactly. Never reimplement extraction there.
- Limits are lower than REST on purpose (`limit` max 20, `urls` max 5) so an
  agent loop cannot fan out unbounded work in one call.
- No admin tools, no resources, no prompts. The API key is a header, never a
  tool argument, and is never logged.
- The Go binary in `mcp/` is a dumb proxy to this endpoint; tool logic belongs
  on the server.

## Configuration

All options live in `config.yaml` (instance) / `config.example.yaml` (repo).
Full reference: `docs/configuration/index.md`.

Unknown keys and sections are dropped with a warning at load (a config from a
newer revision must not stop the boot); invalid values for known keys still
fail. `python -m app.config` prints the effective configuration.

### Domain overrides (`extract.domain_overrides`, since 0.8.0)

One structure per URL pattern, replacing the older separate lists
(`force_render_domains`, `url_rewrites`, `full_text_domains`). A domain can now
combine overrides (e.g. Amazon needs `force_render` + `full_text` for the buy
box price; Reddit needs `url_rewrite` + `full_text` for comments; YouTube needs
`force_render` + `scroll`).

Pattern syntax (www-insensitive, case-insensitive):

| Pattern | Matches |
|---|---|
| `x.com` | host or any subdomain (endswith) |
| `.amazon.*` | base domain + subdomains, wildcard anchored per label (never substring: does NOT match `buyamazon.com`) |
| `reddit.com/r/` | EXACT host + path prefix (does NOT match `old.reddit.com/r/`) |

Available overrides: `force_render`, `full_text`, `engine` ("trafilatura" |
"readability"), `wait_for`, `url_rewrite`, `scroll`, `timeout` (1-120s),
`network_idle_timeout` (0-60s), `challenge_timeout` (0-120s).

Precedence: the most specific override wins (longest pattern); request-level
params (`force_render`/`wait_for` in the call) are ABSOLUTE and beat the
override.

## Golden rules (learned the hard way)

- **When a page seems to be missing data, do NOT blame the browser/fingerprint
  first.** Test the browser engine directly against the URL and save the full
  HTML before concluding. The pipeline itself can lose data in two places:
  1. trafilatura `only_main_content=True` discards non-article content (buy
     boxes inside `<form>`, comments) as boilerplate.
  2. `raw_content = html[:max_content_chars]` (default 100k) truncates large
     pages (a 1.6MB Amazon page keeps the price at position ~272k, cut off).
  Fix with `engine: readability` in the domain override (Readability.js keeps
  the buybox and returns markdown) or by raising `max_content_chars`.
- **`challenge-platform` must NEVER be a challenge marker**: Cloudflare injects
  `/cdn-cgi/challenge-platform/...` into every page it serves, even without an
  active challenge. It caused false "Blocked by anti-bot challenge" on
  openai/discord/fandom/canva/dailymail. Title is the primary signal; markers
  are secondary.
- **Marker `ng-app` needs the attribute form (`ng-app=`)**: bare `ng-app`
  false-positives on "shopping-app" in prose.
- **Cloudflare managed challenge can answer 200 on static fetch**: after the
  static fetch, if `looks_like_challenge` -> force browser instead of
  delivering an error.
- **`network_idle=True` on the Scrapling session hangs streaming pages**
  (x.com never idles). Keep `network_idle=False` on the session and replicate
  network-idle-with-cap inside the `page_action`.
- **`browser.solve_cloudflare: false` is the default**: the native solver waits
  ~5s of networkidle on EVERY page before detecting a challenge (even without
  one). Title polling in `page_action` resolves non-interactive challenges with
  no fixed cost. Turn the solver on only for interactive challenges (rare).
- **`disable_resources=True` (Scrapling) must NOT be used**: it blocks
  stylesheets/fonts and breaks pages (fandom returned 1KB, x.com incomplete).
- **Scrapling's `start()`/`close()` are coroutines**: always `await` them.
- **`host.docker.internal` does not resolve in a custom compose network**:
  when searching through SearXNG, put both containers on a shared docker
  network and reach it by service name (`searxng:8080`). This only applies to
  the SearXNG setup: with the default `search.provider: forage` nothing
  external is called.
- **File bind mounts do not follow renames**: editing `config.yaml` in place
  swaps the inode, and a file bind mount keeps pointing at the old inode. After
  editing the config, recreate the container (`docker compose up -d --build`).
- **Smooth scrolling is required to trigger lazy load** on some sites
  (IntersectionObserver): `scrollBy`/viewport jumps do not fire it. Use
  `browser.scroll_steps` or the `scroll` override.
- **Sites vary between runs**: anti-bot is intermittent (stackoverflow, tiktok,
  ebay). A failure in a single run is not a regression; re-test isolated
  before concluding.
- **Headless Chromium is flagged by Google on the first request**: playwright,
  patchright and scrapling headless all land on `/sorry/` immediately, while
  the same builds headful (on an Xvfb display) render the SERP. The search
  browser is headful by default for that reason; the extract browser stays
  headless (it is a fallback path, and headful costs ~2.5x the memory).
- **A SERP burst is flagged even when the browser looks fine**: 10 renders back
  to back returned 0 usable pages, while the same renders spaced out returned
  10 of 10. Hence the process-wide pacer (`browser.search.min_interval`) plus
  in-place retries, instead of spending another browser engine on the first
  challenge.
- **A challenged SERP usually succeeds on the next attempt**: retrying the same
  browser after a backoff recovers, while switching browser engines costs a
  full launch. Retry first, switch later. This holds for the **primary** engine
  only: a fallback engine is called with `retries=0`, because a fallback that
  fails must hand the search to the next engine instead of spending the budget
  on its own retries (two failed fallback attempts cost more than the three
  successful renders before them).
- **Fallback engines are queried one at a time, stopping at the limit.** They
  share one page and one pacer, so the renders are serialized regardless; the
  parallel `asyncio.gather` that used to fire them all only produced renders
  whose results were discarded once the limit was met.
- **The results-selector wait is capped at 4 s, not the request timeout.** A
  SERP that never renders the selector is a challenge or an empty page, and
  waiting longer only delays the next engine. Server-rendered engines
  (google/bing/yahoo/ddg) carry the selector in the initial DOM; only SPAs need
  longer, and those are not in the default chain.
- **A SERP never spells out the result URL.** Each engine hides it and each one
  needs its own recovery, in this order of cost: inline unwrap (Google
  `/url?q=`, Bing `/ck/a?u=a1<base64url>`, DuckDuckGo `/l/?uddg=`, Yahoo
  `/RU=`), then a redirect resolve for the opaque token (Google
  `/goto?url=`) and only then the `<cite>` breadcrumb, which is lossy. The old
  parser cut the breadcrumb at the first `\u203a` and kept the host: that is how a
  Google result came back as `https://github.com`. Breadcrumb segments are
  joined back with `/`, and a segment truncated with `\u2026` is dropped.
- **Google's redirect token is encrypted, not encoded.** base64-decoding
  `/goto?url=CAES...` yields ciphertext; the only way through is to follow it.
  Priority order (measured 19/12/2026): a **cookieless** HTTP request first,
  sequentially and ~0.6 s apart, forced over IPv6 when the container has a
  route (4/10 resolved against 1/10 over IPv4 on the same SERP), then the
  search browser's own request context, then a real navigation of the token.
  Parallel requests and a `Referer` header both resolve fewer, not more.
- **Google rations redirect resolves, and no retry recovers the rest.** A warm
  address resolves ~4-6 of the 10 tokens per SERP; the others answer 200 with a
  loading page (spinner, no `Location`, no meta refresh, no destination) and
  four spaced retry rounds add zero. Recent layouts also moved the forum
  metadata into the `<cite>`, so the breadcrumb fallback yields nothing for
  them and there is no URL to be found anywhere in the DOM (`ping` carries the
  token too). Consequence to keep in mind: a `site:` search can return fewer
  URLs than results, so the `site:` filter runs **after** resolution and a
  result with no URL is kept as `url_source: unresolved` and counted in
  `url_fallback`, never as off-site.
- **Xvfb leaves `/tmp/.X<n>-lock` behind when it dies** (container restart).
  The next start fails with "Server is already active for display n"; a stale
  lock (no Xvfb process behind it) has to be removed first. `app/display.py`
  does that, and reuses an Xvfb that is already running (one display serves
  every uvicorn worker).

## Testing

```bash
# Health
curl -s http://localhost:3672/health

# Search
curl -s -X POST http://localhost:3672/search -H 'Content-Type: application/json' \
  -d '{"query":"test","limit":3}'

# Static extract
curl -s -X POST http://localhost:3672/extract -H 'Content-Type: application/json' \
  -d '{"urls":["https://en.wikipedia.org/wiki/Web_scraping"],"formats":["markdown"]}'

# Force browser (x.com)
curl -s -X POST http://localhost:3672/extract -H 'Content-Type: application/json' \
  -d '{"urls":["https://x.com/OpenAI"]}'

# Firecrawl compatibility (same request shape a Firecrawl client sends)
curl -s -X POST http://localhost:3672/v1/scrape -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","formats":["markdown"]}'
```

Reference validation set (regression baseline): Wikipedia/GitHub/docs = static;
x.com = browser; a Cloudflare-protected page = browser + challenge handling.

## Conventions

- All code, docs, commit messages and PR text in **English**.
- No em dashes (—) or en dashes (–) anywhere; use hyphens or commas.
- Do not write anything that reads like generic AI output; be direct and
  specific.
- License: AGPL v3. Credits in the README: "Aldemaro Campos and Chico". The
  image carries `LICENSE` and `README.md` at `/srv/forage/`; keep the
  re-include rules in `.dockerignore` when you touch it.
- Credits in the README follow the project convention.
- Semantic versioning. Shipping a feature does not by itself change the
  version: releases are cut deliberately. Releasing = bump `app/__init__.py`,
  add the CHANGELOG entry, commit, then `git tag -a vX.Y.Z` and push the tag;
  `.github/workflows/release.yml` builds the image, pushes it to
  `ghcr.io/<owner>/forage` and opens the GitHub Release. The workflow refuses
  to run when the tag does not match `app/__init__.py`.
- Keep commits consolidated: one commit per coherent change, not one per edit.
- `docker-compose.yml` references the published image only (no `build:`), so a
  local build can never take over the published tag; pull the image instead.

## Docs map

- `README.md` - what it is, quickstart, entry-point table, docs index
- `CHANGELOG.md` - notable changes per release (Keep a Changelog)
- `docs/index.md` - documentation map (start here)
- `docs/getting-started.md` - install paths, pinning, first checks
- `docs/configuration/` - every config key, one page per section, plus env vars
- `docs/api/` - native API, Firecrawl, SearXNG compatibility, extraction flow, search internals
- `docs/integrations/` - MCP, Hermes plugin, SearXNG setup, LibreChat
- `docs/operations/` - metrics, chrome-local, troubleshooting
- `docs/development/` - contributing, releases, agent notes
- `config.example.yaml` - default configuration (keep in sync with `docs/configuration/`)
- `mcp/README.md` - the stdio proxy (build, env vars, generic client config)
- `.github/workflows/release.yml` - tag -> GHCR image, release assets, MCP binaries
