# Agents

Guidance for AI agents and contributors working on this repository. Read this
before changing code. (This page mirrors the repository root `AGENTS.md`;
keep the two in sync when either changes.)

## What this is

Forage is a self-hosted, single-container web search and extraction service
for AI agents: a REST API, a Firecrawl-compatible API, a SearXNG-compatible
read API, an MCP endpoint (HTTP plus a stdio proxy binary), and a Hermes
plugin. Everything in this repo (code, docs, commits) is written in English.
Do not write anything that reads like generic AI output; be direct and
specific. No em dashes or en dashes anywhere; use hyphens or commas.

## Architecture

Single Python service (FastAPI + uvicorn), one container. Modules in `app/`:

| Module | Responsibility |
|---|---|
| `main.py` | FastAPI app, native endpoints, service functions (`run_search`/`run_extract`), pool lifespan, auth dependency, `/mcp` mount |
| `config.py` | YAML loader: defaults, deep merge, validation; typed dataclasses |
| `cache.py` | Thread-safe TTL LRU cache (search and extract) |
| `searxng.py` | SearXNG client (`/search?format=json`) normalized to the native envelope |
| `serp.py` | Own SERP engines (`provider=forage`): render plus DOM parse per search engine, URL recovery |
| `extract.py` | Hybrid extraction (static first, browser fallback), SPA/challenge detection, robots handling |
| `browser.py` | Chromium pools (scrapling/playwright/patchright/obscura/chrome-local) and the one-shot `SearchBrowser` for SERPs |
| `display.py` | Virtual display (Xvfb) for a headful browser |
| `firecrawl.py` | Firecrawl compatibility: `/scrape` and `/search` under every prefix in `API_PREFIXES` (`/v1`, `/v2`) |
| `searxng_compat.py` | SearXNG-compatible `GET /search` and `GET /` |
| `mcp.py` | MCP endpoint (`POST /mcp`): JSON-RPC `initialize`/`ping`/`tools/list`/`tools/call` over `run_search`/`run_extract` |
| `documents.py` | PDF/DOCX/XLSX/PPTX/RTF extraction from raw bytes |
| `metrics.py` | Prometheus exposition (multiprocess merge) and the SearXNG engine series |
| `reqlog.py` | Append-only JSONL request log behind `GET /admin/requests` |
| `netguard.py` | Outbound target policy and capped, checked downloads |
| `proctree.py` | Browser session kill-by-session plus the supervisor janitor |
| `auth.py` | Bearer API keys (env `FORAGE_API_KEYS`), constant-time comparison |

Routes: `GET /health`, `POST /search`, `POST /extract`, `POST /mcp`,
`POST /admin/cache/purge`, `GET /admin/requests`, `GET /metrics`,
`GET /admin/metrics`, `GET /search` and `GET /` (SearXNG-compatible), plus
`POST /v1/scrape`, `POST /v1/search`, `POST /v2/scrape`, `POST /v2/search`.

The `mcp/` Go module is a stdio proxy: it forwards JSON-RPC lines to
`POST /mcp` and holds no tool logic. Keep it that way.

## Core design decisions (do not reverse without a strong reason)

- **Static first, browser as fallback.** A full browser is expensive (RAM
  and latency). Most pages extract fine with plain HTTP plus trafilatura.
- **Hybrid decision flow** (`extract.py`, in order): domain/request
  `force_render` or `wait_for` goes to the browser; static fetch; HTTP 401
  fails clean, 403/429 goes to the browser; `needs_browser_render` decides
  by four independent checks (SPA markers, content density, empty `<main>`,
  text below `min_content_chars`); otherwise the static result is delivered.
- **Markdown output** is structured (headings, bold, lists, code blocks).
- **Extract engine** (`extract.engine`, default `readability`) only picks
  the converter for pages that already need a render; it never forces one.
  The static path always uses trafilatura.
- **Stealth built in, no extra dependency**: init scripts, aligned UA and
  client hints. Never inject the stealth script into a real desktop Chrome.
- **Cache in memory, per operation**, master switch plus per-section
  toggles. Built-in extract default is off (example config enables 60 s).
- **Config reload = container restart only.**
- **`raw_content_markdown: true` (default)**: `raw_content` mirrors the
  clean markdown.
- **Auth optional (Bearer)**, `/health` always open.
- **Compat layers are thin adapters.** Firecrawl, SearXNG-compatible and MCP
  routes call `run_search`/`run_extract` and only translate envelopes. Never
  reimplement extraction or search there, and never bypass shared caches.

## Firecrawl compatibility rules

- Use only error codes from Firecrawl's own set; an invented code is worse
  than a generic one, because clients switch on those strings.
- Unknown request fields must not produce 422 (`extra="allow"`); list the
  ignored ones in `data.warning`.
- Never fake an unsupported format (`json`, `summary`, `screenshot`,
  `links`, `actions`). Document what is not implemented and why.
- `/v1/search` returns `data` as an array; `/v2/search` as `{"web": [...]}`.
  The prefix selects the envelope, never the behavior.

## Golden rules (learned the hard way)

- When a page seems to be missing data, do not blame the browser first. The
  pipeline loses data in two known places: trafilatura main-content drops
  non-article blocks (buyboxes, comments), and `max_content_chars`
  truncates large pages. Fix with `engine: readability`, `full_text`, or a
  raised cap.
- `challenge-platform` must never be a challenge marker: Cloudflare injects
  it into every page it serves. Page title is the primary signal.
- The `ng-app` SPA marker needs the attribute form (`ng-app=`); bare
  `ng-app` false-positives on "shopping-app" in prose.
- A Cloudflare managed challenge can answer 200 on the static fetch: check
  `looks_like_challenge` after the static fetch and force the browser.
- Keep `network_idle=False` on the Scrapling session and replicate
  network-idle-with-cap inside the `page_action`; streaming pages never
  idle. `browser.solve_cloudflare: false` is the default for the same
  reason (the built-in solver waits about 5 s on every page).
- Never use `disable_resources=True` (Scrapling): it breaks pages. Always
  `await` Scrapling `start()`/`close()`.
- `host.docker.internal` does not resolve in a custom Compose network. For
  the SearXNG provider, share a docker network and use the service name.
- File bind mounts do not follow renames reliably: after editing
  `config.yaml`, recreate the container if a restart does not pick it up.
- Some sites need smooth scrolling to mount lazy content
  (IntersectionObserver); use `browser.scroll_steps` or the `scroll`
  override.
- Sites vary between runs: anti-bot is intermittent. A single failure is
  not a regression; re-test isolated before concluding.
- Headless Chromium is flagged by Google on the first request; the search
  browser is headful by default (Xvfb). A SERP burst is flagged even with a
  good browser: keep the process-wide pacer, retry the primary engine in
  place, and query fallback engines one at a time, stopping at the limit.
- The results-selector wait is capped at 4 s, not the request timeout.
- A SERP never spells out the result URL. Recovery order: inline unwrap,
  redirect resolve, breadcrumb rebuild. Google's token is encrypted (follow
  it, serially, with the SERP referer, through the browser's own context)
  and rationed (honor the announced delay within the budget).
- Xvfb leaves stale locks behind; `app/display.py` clears them and reuses a
  running display.
- Browser trees are killed by session (owner first, janitor as backstop).
  The shipped compose needs `init: true` so PID 1 reaps orphans.

## Conventions

- License: AGPL v3. Credits in the README: "Aldemaro Campos and Chico". The
  image carries `LICENSE` and `README.md` at `/srv/forage/`; keep the
  re-include rules in `.dockerignore` when you touch it.
- Semantic versioning; releases are deliberate (see [Releases](releases.md)).
  The workflow refuses a tag that does not match `app/__init__.py`.
- Keep commits consolidated: one commit per coherent change.
- `docker-compose.yml` references the published image only (no `build:`), so
  a local build can never take over the published tag.
- Keep `config.example.yaml`, `docs/configuration/` and code defaults in
  sync; keep this page and root `AGENTS.md` in sync.
