# Cache configuration (`cache.*`)

Forage keeps two in-memory TTL caches (search and extract). They are LRU,
per worker, and lost on restart by design.

| Key | Built-in default | Description |
|---|---|---|
| `enabled` | `true` | Master switch. `false` disables all caching regardless of the per-section toggles. Per-section toggles can only disable further, never enable over the master. |
| `max_entries` | `500` | Global LRU cap, total across both caches. Entries evict least-recently-used first. |
| `sweep_interval` | `30` | Seconds between expired-entry sweeps. Each sweep drops entries past their TTL and calls `malloc_trim`, so cached page contents stop occupying memory when their TTL ends instead of waiting for eviction. `0` disables the sweep. |
| `search.enabled` | `true` | Cache search results. |
| `search.ttl` | `300` | Search TTL in seconds (5 minutes). Protects search engines from repeated identical queries. Only successful results are stored. |
| `extract.enabled` | `false` (built-in); `true` in `config.example.yaml` | Extract caching. The built-in default keeps extraction always fresh; the shipped example enables it with a short TTL. See the note below. |
| `extract.ttl` | `3600` (built-in); `60` in the example | Extract TTL in seconds. Only stored when every URL in the request extracted without error. |

## Which extract default applies to you?

Three layers, stated plainly so the docs stop contradicting themselves:

- Built-in defaults (no `config.yaml` key): extract cache **disabled**,
  TTL 3600 when enabled.
- `config.example.yaml` (what a fresh install copies): extract cache
  **enabled**, TTL 60.
- Whatever your `config.yaml` sets wins over both.

## Per-request control

Send `Cache-Control: no-cache` to bypass the cache for one request. Every
search and extract response carries `X-Forage-Cache` with one of:

| Value | Meaning |
|---|---|
| `hit` | Served from cache. |
| `miss` | Cache enabled, nothing stored for this request. |
| `bypass` | Request sent `Cache-Control: no-cache`. |
| `disabled` | Caching off (master switch or section toggle). |

`POST /admin/cache/purge` clears both caches and returns `{"cleared": N}`.
See [Native API](../api/native.md).

## Request log settings

The request log (`GET /admin/requests`) is controlled by environment
variables, not YAML keys. Full details: [Auth and metrics](auth-metrics.md)
and [Metrics and request log](../operations/metrics.md).
