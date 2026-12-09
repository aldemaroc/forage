# Metrics and request log

## Endpoints

Forage exposes Prometheus metrics at two paths, both serving the same
payload:

| Path | Why both exist |
|---|---|
| `GET /metrics` | The path SearXNG uses, so a scrape config written for SearXNG works against Forage. |
| `GET /admin/metrics` | The path Firecrawl uses for its admin metrics. Same exposition. |

Both answer `text/plain; version=0.0.4; charset=utf-8`. They are gated by
`metrics.enabled` (default `true`; when `false` both answer `404`) and by the
optional `metrics.open_metrics` Basic password (username ignored). They are
**not** gated by the API auth (`auth.enabled`).

```bash
curl -s http://127.0.0.1:3672/metrics | head
curl -s -u prometheus:yourpassword http://127.0.0.1:3672/metrics | head   # when open_metrics is set
```

## One number per container, not per worker

With `server.workers > 1`, a scrape lands on whichever worker the kernel
picks. Forage runs prometheus_client in multiprocess mode
(`PROMETHEUS_MULTIPROC_DIR`, default `/tmp/forage-prometheus`, set by the app
before the library is imported): each worker writes its own file and the
exposition merges them at scrape time. The supervisor wipes that directory
before uvicorn starts, so counters from a previous run never survive a
restart.

Counters and histograms merge exactly. Averages cannot be merged from
per-worker gauges, so the three SearXNG response-time averages report the
highest worker average (`livemax`) and reliability the lowest (`livemin`): a
slow or failing worker is never hidden behind a healthy one.

## Series

Labels come from closed sets only (method, engine, provider, cache state,
route template). A URL, query or hostname never becomes a label.

### Traffic

| Series | Type | Labels |
|---|---|---|
| `forage_http_requests_total` | counter | `method`, `route`, `status` |
| `forage_http_request_duration_seconds` | histogram | `method`, `route` |

`route` is the route **template** (`/v1/scrape`, `/search`), never the URL.

### Search

| Series | Type | Labels |
|---|---|---|
| `forage_searches_total` | counter | `provider` (`forage`/`searxng`), `cache` (`hit`/`miss`/`bypass`/`disabled`), `status` (`ok`/`error`) |
| `forage_search_duration_seconds` | histogram | `provider`, `cache` |
| `forage_search_results` | histogram | (none) |

### Extraction

| Series | Type | Labels |
|---|---|---|
| `forage_extractions_total` | counter | `method`, `status` (`ok`/`error`/`cached`/`blocked`) |
| `forage_extract_duration_seconds` | histogram | `method` |
| `forage_extract_chars` | histogram | (none) |

`method` values are whitelisted (`static`, `browser`, `browser+solver`,
`browser+readability`, `markdown`, `pdf`, `docx`, `xlsx`, `pptx`, `rtf`,
`document`); anything unforeseen lands in `other` instead of minting a series.

### Browser

| Series | Type | Labels |
|---|---|---|
| `forage_browser_renders_total` | counter | `engine`, `status` (`ok`/`error`) |
| `forage_browser_render_duration_seconds` | histogram | `engine` |
| `forage_browser_launches_total` | counter | `engine`, `status` |
| `forage_browser_launch_duration_seconds` | histogram | `engine` |
| `forage_browser_session_open` | gauge | `engine` |
| `forage_browser_session_closes_total` | counter | `engine`, `reason` (`idle`, `budget`, `shutdown`, `death`) |

`forage_browser_session_open` is the idle-memory tell: 0 on every engine
means no Chromium tree is alive. Launches are the 1-2 s the first render
after an idle period pays. The search browser reports under engine `search`.

### Cache

| Series | Type | Labels |
|---|---|---|
| `forage_cache_events_total` | counter | `op` (`search`/`extract`), `result` (`hit`/`miss`) |
| `forage_cache_entries` | gauge | `op` |

### Session janitor

| Series | Type | Labels |
|---|---|---|
| `forage_janitor_sweeps_total` | counter | (none) |
| `forage_janitor_kills_total` | counter | (none) |

Every browser driver runs in its own session and its owner kills that session
on teardown. `kills` above zero means the janitor stepped in: a worker died
before it could close (OOM, crash, restart), or a Playwright browser was left
with no live driver. Reaping crashpad handlers of dead browsers counts here
too, so a small non-zero number after a hard kill is normal.

### Process and container

These are read at scrape time (from `/proc` and the cgroup files), so they
cost nothing when nobody scrapes.

| Series | Type | Notes |
|---|---|---|
| `forage_process_rss_bytes` | gauge | RSS of the scraped worker. |
| `forage_process_threads` | gauge | Threads in that worker. |
| `forage_process_open_fds` | gauge | Open file descriptors. |
| `forage_container_memory_bytes` | gauge | Memory charged to the container cgroup, browsers included. |
| `forage_container_tasks` | gauge | PIDs/tasks in the cgroup (the number `pids_limit` caps). |
| `forage_uptime_seconds` | gauge | Seconds since that worker started. |
| `forage_info` | gauge (always 1) | Labels: `version`, `engine`, `provider`, `python`. |

### SearXNG-compatible engine series

Same names, `engine_name` label and meaning as SearXNG's `/metrics`, so
existing SearXNG dashboards and alerts keep working:

| Series | Type | Meaning |
|---|---|---|
| `searxng_engines_request_count_total` | counter | Searches sent to that engine. |
| `searxng_engines_result_count_total` | counter | Results returned by that engine. |
| `searxng_engines_response_time_total_seconds` | gauge | Average time per engine call (retries included). |
| `searxng_engines_response_time_http_seconds` | gauge | Average share spent inside the browser render. |
| `searxng_engines_response_time_processing_seconds` | gauge | Average remainder (parse and classify). |
| `searxng_engines_reliability_total` | gauge | Percentage of calls that returned a usable page. Averages are per-worker maxima and reliability the per-worker minimum; see the merge note above. |

These series exist only when engines actually ran (with
`search.provider: forage`). SearXNG's human-facing `/stats` pages are not
implemented; the data is here, in Prometheus form.

## Scrape config

```yaml
scrape_configs:
  - job_name: forage
    scrape_interval: 30s
    static_configs:
      - targets: ["forage:3672"]
    # only when metrics.open_metrics is set
    # basic_auth:
    #   username: prometheus
    #   password: <same value as metrics.open_metrics>
```

Queries that answer the usual questions:

```promql
# searches per minute, split by outcome
sum by (status) (rate(forage_searches_total[5m])) * 60

# p95 extract latency by method
histogram_quantile(0.95, sum by (le, method) (rate(forage_extract_duration_seconds_bucket[5m])))

# are any browsers alive right now?
sum(forage_browser_session_open)

# is the container near the pids ceiling?
max(forage_container_tasks)

# engine reliability below 90%
searxng_engines_reliability_total < 90
```

## Request log (`GET /admin/requests`)

Every search and every extracted URL leaves one event: `ts`, `kind`
(`search`/`extract`), `status` (`ok`/`error`), `cache`, `ms`, plus
`query`/`limit`/`language`/`engines`/`results` for searches or
`url`/`method`/`chars` for extractions, and `error` when it failed.

The log is an append-only JSONL file (`FORAGE_REQLOG`, default
`/var/lib/forage/requests.jsonl`) rather than an in-memory deque: with more
than one worker, memory would only show the requests that landed on the
worker answering the call. Appends are serialized across workers with an
inter-process file lock, and the file rotates once at
`FORAGE_REQLOG_MAX_BYTES` (default 4 MB) to `<path>.1`. The log never fails a
request: any I/O problem is swallowed.

The shipped compose mounts `/var/lib/forage` as a 16 MB tmpfs, so the log
lives in RAM and a container restart leaves nothing behind. Mount a volume
there instead when the log has to persist.

`GET /admin/requests?limit=100&kind=search|extract&status=ok|error` returns
`{"success": true, "count": N, "log": {"enabled", "path", "max_bytes", "bytes", "mtime"}, "events": [...]}`,
newest first. `limit` defaults to 100 and caps at 1000.

Disable the log with `FORAGE_REQLOG=off` in the service `.env`.
