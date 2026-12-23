# Changelog

Notable changes per release. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/): releases before 1.0.0 were the
testing phase, and their history lives in the commit log.

## [1.4.5] - 2026-12-23

### Added

- **Fake-IP DNS environments work without disabling SSRF protection.**
  Local transparent proxies (Mihomo/Clash, Surge, sing-box with a TUN/fake-ip
  stack) answer DNS for public names with synthetic addresses such as
  `198.18.0.26`; Python classifies `198.18.0.0/15` as private, so Forage
  refused legitimate sites unless `extract.allow_private_targets` was enabled,
  which also opens real LAN, loopback and link-local targets. New
  `extract.fake_ip_ranges` declares the proxy sentinel CIDRs (for example
  `198.18.0.0/15`); addresses inside them are allowed through while cloud
  metadata, loopback, link-local, multicast, unspecified, real RFC 1918 LAN,
  CGNAT and IPv6 ULA stay blocked. Entries overlapping that floor, and
  catch-all ranges such as `0.0.0.0/0`, are dropped with a warning. The policy
  applies to httpx redirect hops, the robots/static pre-check and the browser
  path, including the final landed URL. Default is an empty list; the
  configuration docs cover the trust model. (#25)

### Fixed

- **Scrapling session restarts no longer fail concurrent renders.**
  `_restart_scrapling_session()` published the new `AsyncStealthySession` on
  the shared pool before `start()` finished, and scrapling sets `_is_alive`
  before its browser context exists, so concurrent renders could fetch a
  half-started session and fail with `'NoneType' object has no attribute
  'new_page'` or `Context manager has been closed`. The old session is now
  detached before teardown and the replacement is published only after
  `start()` returns; idle and budget wake-ups coalesce under the session lock
  and reuse the fresh session instead of closing it. (#26)

## [1.4.4] - 2026-12-23

### Security

- **Cloud metadata guard bypass through IPv4-mapped IPv6 addresses.**
  `_ip_reason()` compared `str(ip)` with the metadata IP set without unwrapping
  an IPv4-mapped IPv6 address (`ip.ipv4_mapped`). On deployments with
  `extract.allow_private_targets: true`, a caller could reach the cloud metadata
  endpoints with `http://[::ffff:169.254.169.254]/latest/meta-data/`, the
  hex form `http://[::ffff:a9fe:a9fe]/`, the fully-expanded form
  (`0:0:0:0:0:ffff:169.254.169.254`), the mapped form of the Alibaba address
  `100.100.100.200`, or a DNS name that resolved to a mapped address, and the
  request was allowed through. The default configuration
  (`allow_private_targets: false`) was unaffected: the generic link-local,
  private and non-global checks still refused these addresses. Mapped addresses
  are now unwrapped to their embedded IPv4 address before the metadata and
  policy checks run, on both the literal-IP and DNS-answer paths. Reported by
  Ugur Celik ([ucsurf](https://github.com/ucsurf), <https://uc.surf>); regression
  tests cover the literal, hex, expanded, Alibaba, DNS-answer and
  still-allowed private forms.

## [1.4.3] - 2026-12-19

### Fixed

- **`site:` queries lost the whole SERP when the engine hid the result URLs.**
  Google stopped printing the destination in the DOM: the `<cite>` inside a
  result block now carries the forum metadata ("Mais de 30 comentários · há 1
  mês") instead of the URL, the anchor is a `/goto?url=<token>`, and the token is
  the only path to the destination. The `site:` filter ran before that token was
  spent, so every result was judged as off-site and dropped: a query whose SERP
  was correct came back with an empty `web` list and `off_site: 10`, and the
  caller was served the next engine's generic results instead. Results are now
  resolved before their host is judged, and a result left without a URL is kept
  and reported as `url_fallback`, never counted as off-site.
- **Results with no URL collapsed into a single one.** The dedupe key for an
  empty URL was `("", "")`, so the first result survived and every other
  URL-less result was silently dropped; the title now carries the key when there
  is no URL.
- **`url_source` now says `unresolved`** when neither the token nor the
  breadcrumb produced a URL, instead of presenting an empty URL as `cite`.

### Changed

- **Redirect tokens are spent without the browser session.** Google rations
  `/goto` per session, and a request that carries no session cookies resolves
  more of them, so the resolver tries that cookieless path first (paced, one at
  a time, over IPv6 when the container has a route: 4/10 resolved against 1/10
  over IPv4 on the same SERP), and keeps the browser request context and a real
  navigation as fallbacks. The engine still caps the endpoint at roughly 4-6
  results per SERP once an address is warm and no retry recovers the rest, so a
  `site:` search can legitimately return fewer URLs than results; the engine
  summary reports the difference as `url_fallback`. Cost: an operator query can
  take up to the resolution budget (~20 s the first time, cached for 300 s
  after).

## [1.4.2] - 2026-12-11

### Fixed

- **`site:` queries came back empty (Google) or from the wrong site (Bing).**
  With an operator in the query, Google's default "Tudo" tab answers with a SERP
  that carries zero organic results ("Aproximadamente 0 resultados") plus an
  images carousel, so `provider: forage` reported an empty result set while the
  same query on the Web tab had thousands of hits. Google requests now carry
  `udm=web`, the tab the parser reads: same query measured at 0 organic results
  before and 10/10 on-site after, and a query without an operator goes from 7 to
  10 results without leaking the "Modo IA" answer block as a result. Bing
  silently ignores the `site:` operator on some queries (2/10 results on-site,
  unrelated hosts mixed in) while still reporting `ok`; results whose host is
  not named by a `site:` operator are now dropped, subdomains count, and
  `site:host/path` keeps the path prefix. The engine summary reports the
  dropped count as `off_site`.

## [1.4.1] - 2026-12-09

### Changed

- **License changed from GPL-3.0 to AGPL-3.0.** GPLv3 only requires sharing
  changes when the software is distributed; the AGPL closes the network gap,
  so an instance hosted as a service for third parties must also offer its
  modified source. Self-hosted personal use is unaffected. This matches the
  surrounding ecosystem (Firecrawl, SearXNG, Immich, Grafana, Nextcloud are
  AGPL-3.0). `LICENSE`, the README badge and footer, the image label and the
  contributor notes were updated. No code changed.

## [1.4.0] - 2026-12-09

### Added

- **MCP support, endpoint and stdio binary.** `POST /mcp` serves the Model
  Context Protocol over Streamable HTTP (stateless JSON) with three tools:
  `forage_health`, `forage_search` and `forage_extract`, dispatched in-process
  to the same search/extract paths as the REST API (same caches, same auth,
  same per-URL error behavior). The `forage-mcp` binary in `mcp/` is a thin
  stdio proxy to that endpoint for harnesses that launch a local server
  process; releases attach static builds for Linux and Windows on amd64 and
  arm64 with `SHA256SUMS.txt`. Both transports share the REST Bearer key
  (`auth.enabled` / `FORAGE_API_KEYS`). See `docs/integrations/mcp.md`.

### Changed

- **Documentation restructured.** The README is now a short
  getting-started page; the full reference lives under `docs/` (configuration
  in detail, native/Firecrawl/SearXNG APIs, integrations including MCP,
  operations, development), indexed from `docs/index.md`. Positioning
  changed: Forage is its own search and extraction backend for AI agents;
  Firecrawl and SearXNG are compatible interfaces, not the product identity.
- The FastAPI app description, package docstring and image label were
  updated to match (no API behavior change).

### Fixed

- **A config file from a newer revision no longer aborts startup (issue
  #22).** Loading merged the YAML over the defaults and passed each section
  straight to its dataclass, so any key the running image did not know
  (`server.max_inflight` and `extract.max_download_bytes` were added after
  1.3.1) killed the process with `TypeError: unexpected keyword argument`.
  Unknown keys and unknown top-level sections are now dropped with a warning
  naming the key, and the built-in default applies; invalid values for known
  keys still fail loudly. `python -m app.config` prints the effective
  configuration (file plus every default) so a mismatched file is easy to
  inspect without editing it.
- **PySocks added to the pinned dependencies.** `trafilatura` imports
  `urllib3.contrib.socks`, which printed a `DependencyWarning` on every
  container start when PySocks was missing. Cosmetic, but it made users read
  the logs as a dependency failure.
- Stale documentation claims corrected during the rewrite: Firecrawl is
  served under `/v1` **and** `/v2` (v2 search uses the grouped envelope);
  version examples no longer pin `1.2.0`; the shipped compose has no
  `build:` section (the old "up -d --build" claim was wrong); extract cache
  defaults are now stated in all three layers (built-in disabled/3600,
  example enabled/60, operator config wins); the Hermes verify snippet no
  longer contains a placeholder `curl ...`; the `chrome-local` search-chain
  example now matches the code (only playwright/patchright are honored
  per-search; CDP is configured whole via `browser.search.cdp_url`);
  `server.max_inflight` and `extract.max_download_bytes` are documented;
  en-dash placeholders in the metrics tables were removed.
- 24 commits since 1.3.1 hardened the service without doc coverage; they
  are now reflected in the configuration and behavior docs:
  - In-flight cap with fast `503` (`server.max_inflight`, default 64/worker).
  - Download cap of 128 MiB (`extract.max_download_bytes`); response bodies
    are streamed and counted, not buffered unbounded.
  - RFC 9309 `robots.txt` handling on every extraction path when
    `extract.respect_robots` is on (most-specific group, longest rule,
    allow-on-tie; 1 h cache, 60 s for failures, 4xx means no restrictions).
  - `Retry-After` honored within the request budget on transient static
    failures; beyond the budget the rate limit is reported instead.
  - HTTP 401 from a target page no longer falls back to the browser.
  - SearXNG provider now uses an async HTTP client.
  - Search/extract cache keys are JSON with field boundaries; search keys
    keep the requested engine order.
  - Stealth guards cover the WebGL renderer and UA-CH brands per page; the
    browser UA claims the Chrome version the engine actually runs.
  - Metrics: per-engine state bounded with LRU eviction; extraction methods
    whitelisted; search observations count web results, not envelope keys.
  - Request log appends and rotation are serialized across workers with a
    file lock.
  - Direct dependencies pinned; CI gates on ruff bug-bearing rules and the
    test suite before release builds.

## [1.3.1] - 2026-11-29

### Fixed

- **Brave returned nothing.** Every result was dropped: the anchor href is a click
  token (`/go/v1#<token>`) with no destination, and Brave now renders the scheme of
  the `<cite>` breadcrumb in its own node, so the joined text arrived as
  `https:// bbc.com › news › world` and failed the domain check. The breadcrumb is
  rebuilt again and the URL comes back with `url_source: cite`.
- **Breadcrumb paths are percent-encoded.** Brave uses the page title as the last
  breadcrumb segment (`› how to set zfs scrub as a cron job`), so the rebuilt URL
  carried raw spaces, which no client accepts as a URL.
- **Bing search URL is bare again.** `setlang` and `count` turned the request into
  an external query that Bing answers with a session-bound `rdr` redirect, and the
  SERP could fall back to unrelated results (a query containing "top" returned
  pages about a transport card). The URL now has the shape Bing's own address bar
  produces, with the query encoded by `quote_plus`.

### Changed

- `tests/test_serp_urls.py`: the Brave parser test covers the current markup (the
  scheme in its own node) and the breadcrumb whitespace encoding.

## [1.3.0] - 2026-11-19

### Added

- **Plugin timeouts come from the environment (issue #16).** The Hermes plugin
  hard-coded its client timeouts (`timeout=30` on search, 60 on extract), so a
  challenged SERP plus a retry and a fallback engine, which the service may
  legitimately spend 70 to 95 s on, ended in a client-side failure. Search and
  extract now read `FORAGE_SEARCH_TIMEOUT` (default 90) and
  `FORAGE_EXTRACT_TIMEOUT` (default 60) per call, so changing them needs no
  restart and no patching of the installed `provider.py`. Both are declared in
  the plugin manifest (`optional_env`);
  `full_extract`'s per-call `timeout` keeps precedence over them.
- **Per-request log (`GET /admin/requests`).** The metrics said how many searches
  failed, never which ones. Every search and every extracted URL now leaves one
  event with status, duration, cache state, result count, the per-engine outcome
  and the error message. It is an append-only JSONL (`FORAGE_REQLOG`, 4 MB with
  one rotation) instead of a deque in memory: with more than one worker, memory
  would only show the requests that landed on the worker answering the call.
  The compose file puts it on a tmpfs, so it lives in RAM and a container restart
  leaves nothing behind.
- **Container log capped.** The shipped compose keeps `docker logs` working but
  bounds it: the `local` driver with `max-size=10m` and `max-file=1`, since the
  default `json-file` grows without limit. Request records stay in RAM (the
  tmpfs), so a restart leaves no log of who searched what.
- **Exact result URLs (issue #17).** Results used to come back as the bare host
  because the parser cut the visible `<cite>` breadcrumb at its first separator,
  which is exactly where the path starts. Every engine is now unwrapped on its own
  terms: Bing's `ck/a?u=a1<base64url>`, DuckDuckGo's `l/?uddg=` and Yahoo's `RU=`
  are decoded inline (no request), and Google's encrypted `/goto?url=` token is
  followed through the search browser's own request context, serially, honoring
  the delay Google announces and capped by `search.resolve_budget`. Each result
  carries `url_source` (`href`, `resolved` or `cite`), and an engine that had to
  fall back to the breadcrumb reports `url_fallback: <count>` in the engine
  summary, so an approximate URL is visible instead of silent.
- Brave results: the parser recovered nothing from `a.l1` hrefs (`/go/v1#<token>`)
  and dropped every result. The URL now comes from the `<cite>` breadcrumb, with
  `url_source: cite` when the anchor carries no destination.

### Fixed

- De-duplication keyed on the URL alone collapsed every result of the same host
  into the first one, so `site:github.com` returned a single row. When the URL
  came from the breadcrumb (approximate), the title is now part of the key.
- A result whose `<cite>` holds no URL (Google prints the date for some cards)
  used to be dropped by the de-duplication step; it is kept and resolved.

### Changed

- New keys `search.resolve_urls` (default `true`), `search.resolve_timeout`
  (`8`) and `search.resolve_budget` (`15`), provider=forage.
- New env vars `FORAGE_REQLOG` (log path, `off` disables it) and
  `FORAGE_REQLOG_MAX_BYTES` (rotation threshold, default 4 MB).
- `tests/test_serp_urls.py`: unit tests for the URL recovery and the redirect
  body parsing (stdlib unittest, no browser, no network).

## [1.2.2] - 2026-11-17

### Added

- **Outbound target policy (`extract.allow_private_targets`, default `false`).**
  Extraction now refuses private, loopback, link-local and cloud metadata
  targets. The check runs before every fetch, again on each redirect hop (httpx
  follows the redirects itself so each `Location` is validated) and on the URL
  the browser actually lands on. A refused URL comes back as
  `Blocked by policy: <host> is a <reason>` with no content, and the message
  names the config key. Cloud metadata endpoints stay blocked even with
  `allow_private_targets: true`.
- Entries carry `final_url` when the fetch landed somewhere else than the
  requested URL, so a caller in front of the service can re-apply its own policy
  to the redirect target.

## [1.2.1] - 2026-11-13

### Changed

- **Browsers are killed by session, and the orphan reaper is gone (issue #14).**
  Every Playwright/Patchright driver now starts as a session leader, and the tree it
  spawns gets its own sessions (Chromium calls `setsid` itself, the crashpad handler
  does it again). The owner collects those sessions while the tree is alive, closes
  the browser gracefully, then kills every collected session, on success, error,
  timeout or cancellation. No process-tree guess decides what dies: the sessions were
  recorded from the driver that started them.
- The case that needs a survivor is a worker that dies before it can close its
  browsers (OOM kill, crash, `kill -9`). The supervisor, the only process that
  outlives every worker, runs a session janitor: it kills the tree of a driver whose
  owner is gone (from a registry that records both pids and start times), and then
  sweeps Playwright browsers with no live driver above them plus crashpad handlers no
  live browser claims. Recovery there takes up to `server.janitor_interval` (30s by
  default), which is the only window where a leaked browser can survive.
- `forage_reaper_sweeps_total` and `forage_reaper_kills_total` are replaced by
  `forage_janitor_sweeps_total` and `forage_janitor_kills_total`. Dashboards that
  query the old names go empty; the new counters count sessions, not processes.
- `server.reap_orphans` and `server.reap_interval` are gone. Config files that
  still set them keep loading: both keys are ignored with a warning. The janitor
  interval is `server.janitor_interval` (default 30).

## [1.2.0] - 2026-11-12

### Added

- **Prometheus metrics (`GET /metrics`, issue #11).** Forage now exposes
  counters, histograms and gauges for traffic, searches, extractions, browser
  renders/launches, cache hit/miss, orphan-reaper kills and container/process
  memory, on top of `forage_info` with the version and engine. The exposition
  also carries SearXNG's six engine series (`searxng_engines_*` with
  `engine_name`) so a dashboard or scrape config written for SearXNG works
  unchanged when it is pointed at Forage, and the same payload is served at
  `/admin/metrics`, the path Firecrawl uses. `metrics.open_metrics` reproduces
  SearXNG's password gate (HTTP Basic, username ignored) and a disabled
  endpoint answers `404 open metrics is disabled`. Labels come from closed sets
  only (route templates, not URLs), and prometheus_client runs in multiprocess
  mode so counters merge across `server.workers` instead of each worker
  reporting only its own. See `docs/operations/metrics.md`.
- **Idle release (`browser.close_pages_when_idle` and
  `browser.session_idle_timeout`).** The scrapling page pool kept up to
  `max_instances` tabs per worker warm between renders, and every warm tab
  holds a Chromium renderer plus the decoded DOM (~70 MB per heavy page): ten
  forced renders left the container 765 MB heavier and it never came back down.
  The pool's tabs now close as soon as no render is in flight, and the whole
  session (Chromium tree plus Playwright driver, ~450 MB) closes after
  `session_idle_timeout` seconds of idleness and is relaunched on the next
  render. The session is also created lazily now instead of at boot, so an idle
  Forage keeps no browser at all: 153 MB and 9 processes, against 683 MB before
  the first request.
- **Cache sweep (`cache.sweep_interval`, 30s).** Expired entries used to sit in
  the dict until someone asked for the key or the LRU pushed them out, keeping
  page contents in memory long after they stopped being useful. A background
  task drops them and calls `malloc_trim` so the freed arenas go back to the
  kernel instead of staying in the process's RSS.
- **Orphan sweep (`server.reap_orphans`, on by default).** A worker that dies
  (OOM kill, crash, restart) leaves its Playwright driver and the Chromium
  trees it started re-parented to the container's PID 1, and `docker-init` only
  reaps *dead* children: the live orphan keeps its task slots and memory
  forever with nobody left to close it. The supervisor process now scans for
  processes whose parent is PID 1 (excluding itself, Chromium's crashpad
  handlers, which double-fork on purpose, and the shared Xvfb) and kills their
  whole subtree with `SIGKILL`, every `server.reap_interval` seconds and once
  at startup. A browser that belongs to a live worker is always a descendant of
  that worker, never a child of PID 1, so the sweep cannot touch a healthy
  search.

### Fixed

- **The search browser is closed even when the request is cancelled or the
  launch fails.** `SearchBrowser.stop()` wrapped each close in
  `except Exception`, so a `CancelledError` (a `BaseException`) escaped before
  `playwright.stop()` and the node driver plus Chromium stayed alive for the
  life of the container. `__aenter__` had the mirror problem: a launch that
  dies at `new_page()` raises before `__aexit__` ever runs, so a failed launch
  (a crashed Chromium, a dead CDP endpoint) leaked a driver tree as well.
  Cleanup now runs in a shielded task with per-step timeouts, closes the
  browser explicitly in local mode, and runs when `start()` fails. Measured in
  a disposable container: 3 failed searches used to leak 3 driver trees (about
  90 container tasks each); 50 failed and 50 successful searches now end at
  the baseline process count.

- **The Xvfb display belongs to the supervisor, not to a worker.** When the
  worker that started it died, the display survived as an orphan that the
  remaining worker was still using: killing it takes headful search down, and
  leaving it alive defeats the point of an orphan sweep. It is now started
  before uvicorn spawns the workers, so it goes away with the container.

## [1.1.0] - 2026-11-09

A SearXNG-compatible read API, plus the container fix that keeps the search
path alive over weeks of uptime.

### Fixed

- **The compose file runs the container with an init process (`init: true`).**
  Every one-shot search browser leaves Chromium helper processes
  (`chrome_crashpad_handler`, `zygote`) that get re-parented to PID 1 when the
  browser closes. With the app as PID 1 nothing called `wait()`, so they piled
  up as zombies at roughly 4-5 per search, each one still holding a task slot
  in the container's cgroup. After ~150 searches the container reached systemd's
  `DefaultTasksMax` (1027 on a host with `threads-max=6847`) and every new
  search failed with `pthread_create: Resource temporarily unavailable`:
  `POST /search` answered 500 while `/extract` kept working, because that
  browser is long-lived. Docker's init reaps the orphans (measured: 0 zombies
  after a run of searches, task count flat).

- **A wedged scrapling session no longer hangs the extract endpoint.** The
  shared session's `fetch()` had no wall-clock cap: once the browser behind it
  stopped answering, the request never returned, the HTTP client gave up first
  (Hermes reported `Could not reach Forage at http://localhost:3672`) and the
  semaphore slot was never released, so further renders queued behind it. Every
  scrapling fetch now runs under `asyncio.wait_for` with a hard cap of
  `effective timeout + browser.render_timeout_grace` (20 s by default) and a
  blown cap raises `RenderTimeout`, which the caller turns into a fast error
  item.

### Added

- **SearXNG-compatible read API (`GET /search` and `GET /`).** A thin adapter
  over the same `run_search` answers SearXNG's request parameters and JSON
  envelope, so a client that only speaks SearXNG as a search provider
  (LibreChat, most self-hosted chat UIs) can point its instance URL at Forage:
  same engines, same browser, same pacer, same cache entries as the native API.
  `format=json` only (403 otherwise, like a SearXNG instance with the format
  disabled), `general` category, page 1, `time_range`/`safesearch` accepted and
  ignored; `engine`, `engines` and `score` are derived from the search and
  documented as approximations. Native `POST /search` is untouched. Contract,
  approximations and the LibreChat recipe: `docs/api/searxng.md`.

- **The shared scrapling session is recycled on a budget**
  (`browser.session_max_renders`, default 200 renders, and
  `browser.session_max_age`, default 6 h) and immediately after a blown hard
  cap, since a wedged session does not recover on its own. Recycling is
  deferred while other renders are in flight so it never breaks them, and it
  costs well under a second.
- `browser.render_timeout_grace`, `browser.session_max_renders` and
  `browser.session_max_age` in `docs/configuration/browser.md` and
  `config.example.yaml`.

## [1.0.1] - 2026-09-24

Search latency and diagnostics follow-up to 1.0.0.

### Changed

- **Fallback engines are queried one at a time, stopping at the limit.** All
  engines of a search share one page and one pacer, so the renders were
  serialized anyway; firing every engine up front only produced renders whose
  results were thrown away once the limit was already met.
- **Only the primary engine retries a challenged render.** A fallback answered
  with an anti-bot page now hands the search to the next engine instead of
  spending the search budget on its own retries (measured: two failed fallback
  attempts cost more than the three successful renders before them).
- **The results-selector wait is capped at 4 s** (was 10 s). A SERP that never
  renders the selector is a challenge or an empty page, and waiting longer only
  delayed the next engine.
- **`browser.search.min_interval` defaults to `2.5`** (was `5.0`). Verified
  against Google: five consecutive searches spaced by 2.5 s, five usable SERPs.
- **`brave` is out of the default `search.engines`** (`[google, bing,
  duckduckgo]`). The engine stays implemented and can be re-added by name; it
  is the one whose anti-bot answers a rendered SERP with a captcha most often.

### Fixed

- **`data.engines` reports every engine that was queried.** Hitting the limit
  stopped the collection loop before the status of engines already consulted
  was recorded, so the diagnostics omitted engines that had actually run (and
  the time they cost).

## [1.0.0] - 2026-09-24

First tagged release: the API, the configuration surface and the container
image are now considered stable.

### Added

- **Firecrawl-compatible API** (`app/firecrawl.py`): `POST /v1/scrape` answers
  in Firecrawl's envelope (document + `metadata` block) and with Firecrawl's
  error codes, so a Firecrawl client only needs its base URL changed.
  `POST /v1/search` speaks the v1 search shape as well. Formats served:
  `markdown` (default), `html`, `rawHtml`; every other Firecrawl option is
  accepted, ignored, and reported in `data.warning`. See
  `docs/api/firecrawl.md`.
- **Published container images**: pushing a `v*` tag builds the image and
  publishes it to `ghcr.io/aldemaroc/forage`, then opens the GitHub Release
  with generated notes (`.github/workflows/release.yml`). Tags follow the
  semver tag: `1.0.0`, `1.0`, `1`, `latest`.
- **Search browser configuration** (`browser.search.*`): the SERP browser is
  configured separately from the extract browser, with its own engine, CDP URL,
  headful/headless mode, humanization, pacing and retries.
- **Automatic virtual display** (`app/display.py`): a headful browser needs an
  X display, and the container now starts its own Xvfb on demand, reusing an
  existing one and clearing a stale `/tmp/.X<n>-lock` left by a restart.

### Changed

- **The SERP browser is opened per search and closed at the end of it**
  (`SearchBrowser`), instead of living in a warm pool. A search no longer keeps
  a browser resident between queries, and every engine of one search shares the
  same session, so cookies and history accumulate as a real user's would.
  Extraction keeps its warm pool unchanged.
- **SERP search is rate limited and retried in place**: a challenged render is
  retried on the same browser (`browser.search.retries`) after a backoff
  instead of immediately spending the next browser engine, and renders are
  paced process-wide (`browser.search.min_interval`, jittered). A burst of
  consecutive renders is what search engines answer with an anti-bot page.
- **`browser.search_engine_overrides` only honors `playwright`/`patchright`**,
  the engines that can be launched per search. `scrapling` keeps a session of
  its own and `obscura`/`chrome-local` are CDP endpoints: point
  `browser.search.cdp_url` at those instead. Unusable entries are dropped with
  a warning instead of failing.
- **Defaults aligned with the shipped example**: `extract.engine` is now
  `readability` (Readability.js + markdownify) and `browser.engine` is now
  `scrapling` (strongest anti-bot). A config that sets neither key behaves like
  `config.example.yaml`. The extract engine only applies to pages that already
  need a render, so nothing gets slower by default.
- **No external network by default**: the compose no longer joins
  `searxng_default`, so the stack runs on its own. SearXNG is opt-in and now
  needs a `docker-compose.override.yml` joining that network, shown in
  `docs/integrations/searxng-setup.md`.
- **`docker-compose.yml` references the published image** with no `build:`
  section, so a local source build can never take over the published tag.

### Removed

- **The engine benchmark** (`benchmark/` and `docs/BENCHMARK.md`). Comparing
  browser engines from scratch is no longer part of the project: `scrapling` is
  the default engine, and the per-domain overrides in `config.example.yaml`
  keep the note of what each override was tested against.

### Upgrading from the testing phase

```bash
cd forage
git pull
# a local build keeps working; drop the old local image name
docker rmi forage:0.9.0 2>/dev/null || true
docker build -t forage:local .
curl http://localhost:3672/health     # → "version":"1.0.0"
```

An existing `config.yaml` keeps working: every key it sets wins over the
defaults. If it does not set `extract.engine`/`browser.engine`, extraction now
runs `readability` + `scrapling`, the same pair `config.example.yaml` ships.

If you search through SearXNG (`search.provider: searxng`), add the override
file from `docs/integrations/searxng-setup.md` **before** recreating the
container: the compose no longer joins the SearXNG network on its own.
`browser.search.headless` defaults to `false` (headful), which is what makes
the own-SERP engines usable against Google; the Xvfb display is started by the
app, no Docker flags needed.
