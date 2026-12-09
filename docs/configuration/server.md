# Server configuration (`server.*`)

| Key | Built-in default | Description |
|---|---|---|
| `host` | `0.0.0.0` | Bind address inside the container. Bridge networking requires `0.0.0.0`; the real exposure is controlled by the Compose `ports:` mapping, which the shipped compose binds to host loopback. |
| `port` | `3672` | HTTP port. The config is read before uvicorn starts, so this is honored without rebuilding anything. |
| `workers` | `2` | Number of uvicorn worker processes. Caches are per worker; metrics and the request log are merged across workers (see [Metrics](../operations/metrics.md)). |
| `max_inflight` | `64` | Cap on concurrent search/extract work per worker. A request that arrives when the cap is reached fails fast with `503` ("server busy") instead of queueing unbounded work behind the browser pool. `0` disables the cap. |
| `log_level` | `info` | `debug`, `info`, `warning` or `error`. |
| `janitor_interval` | `30` | Seconds between sweeps of the supervisor's browser-session janitor. Every browser driver runs in its own session and its owner kills that session on teardown; the janitor only cleans up what an owner could not (a worker that died first, or a Playwright browser with no live driver above it). |

Validation: `port` must be 1-65535, `workers` at least 1, `max_inflight` at
least 0.

## The display

A headful browser needs an X display. When the configuration asks for one
(`browser.headless: false`, or a headful local search browser), the app
starts Xvfb itself on a free display number (99-109) and sets `DISPLAY`. If
`DISPLAY` is already set in the environment, that display is used and nothing
is started. A stale `/tmp/.X<n>-lock` from a previous run is removed first.
