# Auth, metrics and environment variables

## Auth (`auth.*`)

| Key | Built-in default | Description |
|---|---|---|
| `enabled` | `false` | Require `Authorization: Bearer <key>` on the native API (`POST /search`, `POST /extract`, `POST /mcp`, `/admin/*`) and on the Firecrawl-compatible routes. `/health` stays open (the container healthcheck uses it). The SearXNG-compatible `GET /search` also accepts `?api_key=` (see [SearXNG compatibility](../api/searxng.md)). |

Keys come from the `FORAGE_API_KEYS` environment variable (comma-separated)
and are compared in constant time. With `auth.enabled: false`, any Bearer
token a client sends is simply ignored.

Enabling auth:

1. Forage side: set `auth.enabled: true` in `config.yaml` and
   `FORAGE_API_KEYS=key1,key2` in the service `.env`, then restart.
2. Client side: send one of those keys as the Bearer token (Hermes plugin:
   `FORAGE_API_KEY`; MCP binary: `FORAGE_API_KEY`; MCP endpoint clients: an
   `Authorization` header).

## Metrics (`metrics.*`)

| Key | Built-in default | Description |
|---|---|---|
| `enabled` | `true` | Serve the Prometheus exposition at `GET /metrics` and `GET /admin/metrics`. `false` answers `404` with "open metrics is disabled" on both paths. |
| `open_metrics` | `""` | When non-empty, a scrape needs HTTP Basic auth whose **password** equals this value (the username is ignored). Empty means the endpoint is open. This is independent of `auth.enabled`. |

Series, merge behavior and scrape config: [Metrics and request log](../operations/metrics.md).

## Environment variables

### Service (the Forage container)

| Variable | Default | Purpose |
|---|---|---|
| `FORAGE_CONFIG` | `/etc/forage/config.yaml` | Config file path inside the container. |
| `FORAGE_API_KEYS` | (empty) | Comma-separated Bearer API keys, used only when `auth.enabled: true`. Secrets live here, never in `config.yaml`. |
| `TZ` | (from the example: `America/Recife`) | Container timezone. |
| `FORAGE_REQLOG` | `/var/lib/forage/requests.jsonl` | Request log path. Set to `off` (or `0`, `false`, `no`, empty) to disable the log. |
| `FORAGE_REQLOG_MAX_BYTES` | `4194304` | Size that triggers one rotation to `<path>.1` (4 MB). |
| `FORAGE_REQLOG_FIELD` | `800` | Per-field character cap kept in each log record (long values are cut, never the whole line). |
| `PROMETHEUS_MULTIPROC_DIR` | `/tmp/forage-prometheus` | Set by the app before importing the metrics library, so counters merge across workers. Operators normally leave this alone. |
| `DISPLAY` | (unset) | Existing X display to reuse for a headful browser. When set, Forage does not start its own Xvfb. |

### Hermes plugin (`~/.hermes/.env`)

| Variable | Default | Purpose |
|---|---|---|
| `FORAGE_URL` | `http://localhost:3672` | Base URL of the Forage service. |
| `FORAGE_API_KEY` | (empty) | Bearer key sent when the service has auth enabled. |
| `FORAGE_BYPASS_CACHE` | (empty) | `true` (or `1`, `yes`) makes the plugin always send `Cache-Control: no-cache`. |
| `FORAGE_SEARCH_TIMEOUT` | `90` | Client-side seconds to wait for a search. A challenged SERP plus a retry and a fallback engine can legitimately take 70-95 s; raise this instead of patching the plugin. |
| `FORAGE_EXTRACT_TIMEOUT` | `60` | Client-side seconds to wait for an extract. |

Timeouts are read per call, so changing them needs no restart.

### MCP stdio binary (`forage-mcp`)

| Variable | Default | Purpose |
|---|---|---|
| `FORAGE_URL` | `http://127.0.0.1:3672` | Base URL of the Forage service (the binary posts to `<url>/mcp`). |
| `FORAGE_API_KEY` | (empty) | Bearer key forwarded to the endpoint, only needed when the service has auth enabled. |
| `FORAGE_MCP_TIMEOUT` | `120` | Seconds to wait for each forwarded call. An invalid value is ignored with a warning on stderr. |

See [MCP](../integrations/mcp.md).
