# Browser configuration (`browser.*`)

Forage has two independent browsers: the **extract browser** (this page's main
table) and the **search browser** (`browser.search.*`, below). Neither is
shared with the other.

## Extract browser

| Key | Built-in default | Description |
|---|---|---|
| `engine` | `scrapling` | `scrapling` (default; fingerprint impersonation plus Cloudflare Turnstile bypass, strongest anti-bot), `playwright` (vanilla), `patchright` (anti-detection fork, same API), `chrome-local` (the host's real desktop Chrome over CDP; see [Chrome over CDP](../operations/chrome-local.md)), or `obscura` (experimental Rust/V8 browser over CDP). |
| `cdp_url` | `""` | CDP endpoint. The loader requires `browser.cdp_url` when `engine` is `chrome-local` or `obscura`; in the shipped setup, the pool falls back to `http://172.20.0.1:9222` for `chrome-local` when no value is set. |
| `min_idle` | `1` | Browsers kept warm (playwright/patchright pools). `0` = launch on demand. Scrapling keeps a session instead and creates it lazily. |
| `max_instances` | `5` | Pool ceiling; also the concurrency bound for parallel browser renders. `0` disables the browser pool. |
| `idle_timeout` | `60` | Seconds an idle pooled instance stays alive before it is closed (down to `min_idle`). |
| `headless` | `true` | Run the extract browser headless. `false` starts Xvfb automatically. |
| `launch_timeout` | `30` | Seconds to launch a new instance or connect to a CDP endpoint. |
| `stealth` | `true` | Hide automation signals: `--disable-blink-features=AutomationControlled`, init scripts masking automation tells, a real Chrome UA aligned to the running build, and matching `sec-ch-ua` headers. Never applied to a real desktop Chrome (`chrome-local`). |
| `network_idle_timeout` | `5` | Cap, in seconds, for the `networkidle` wait after load. Streaming pages never go idle, so this cap bounds render time. |
| `scroll_steps` | `0` | Scroll-to-bottom passes in browser mode, to trigger lazy-loaded content. Off by default; it adds seconds on pages that do not grow. |
| `challenge_timeout` | `15` | Max seconds to wait for a Cloudflare/Turnstile challenge to auto-resolve after load. Used by the `scrapling` engine. |
| `solve_cloudflare` | `false` | `scrapling` only. `false` (default) uses a title poll that resolves non-interactive challenges at no fixed cost. `true` uses Scrapling's built-in solver, which waits about 5 s per page before detecting. Setting it with any other engine is a config error. |
| `fallback_solver` | `true` | On an anti-bot challenge failure (any engine), retry the page with the Scrapling built-in solver as a last resort. The cost is paid only when a challenge is detected. |
| `render_timeout_grace` | `20` | Hard wall-clock cap added on top of the per-URL timeout for a render. A wedged browser fails fast instead of holding a pool slot forever. `0` disables the cap. |
| `session_max_renders` | `200` | Recycle the shared scrapling session after this many renders (a long-lived session degrades silently). `0` disables. |
| `session_max_age` | `21600` | Recycle the scrapling session after this many seconds of uptime (6 h). `0` disables. |
| `close_pages_when_idle` | `true` | Close the scrapling session's warm tabs as soon as no render is in flight. A warm tab holds a renderer and decoded DOM (tens of MB); the response cache already prevents the re-render. |
| `session_idle_timeout` | `120` | Close the whole scrapling session after this many idle seconds; the next render relaunches it. `0` never closes. |
| `search_engine_overrides` | `{}` | `provider: forage` only. Maps a search engine id to a browser engine id or an ordered fallback chain. **Only `playwright` and `patchright` are honored here** (they can be launched per search); other entries are dropped with a warning. For CDP browsers use `browser.search.cdp_url`. Example: `google: [playwright, patchright]`. |

Validation: `min_idle` must not exceed `max_instances` (when the latter is
positive); pool sizes and `scroll_steps` must be at least 0;
`challenge_timeout` at least 0.

## Search browser (`browser.search.*`)

Used only when `search.provider: forage`. It is deliberately separate from
the extract browser:

- **Headful by default.** Headless Chromium is answered with an anti-bot page
  by Google on the first request; a headful browser on a virtual display
  renders normally. Xvfb is started by the app when `headless: false`.
- **Opened per search, closed at the end.** No idle browser sits in memory
  between searches, and all engines of one search share one session, so
  cookies and history accumulate the way they do for a human.
- **Paced.** Renders are serialized process-wide with a minimum interval plus
  jitter. A burst of renders is what search engines flag, even when the
  browser looks fine.

| Key | Built-in default | Description |
|---|---|---|
| `headless` | `false` | Run the search browser headless. `false` needs a display (Xvfb is automatic). |
| `local` | `true` | Allow the browser shipped in the container. `false` requires a CDP endpoint (next row). |
| `cdp_url` | `""` | CDP endpoint to render through (for example `http://172.20.0.1:9222`). Falls back to `browser.cdp_url`. When set, CDP wins over `local`. Pages opened by Forage are closed at the end; the remote browser is never closed. |
| `engine` | `playwright` | Local mode only: `playwright` or `patchright`. Other values are a config error. |
| `humanize` | `true` | Mouse move, a small scroll and a short dwell before navigating to each SERP. |
| `min_interval` | `2.5` | Seconds between SERP renders, process-wide, plus up to 25% jitter. `0` disables pacing. |
| `retries` | `2` | Retries for the **primary** engine when a render is classified as an anti-bot page. Fallback engines are not retried: a failed fallback hands the search to the next engine instead of spending the budget on its own retries. |
| `retry_backoff` | `6.0` | Seconds between those retries. |
| `settle_ms` | `1200` | Extra wait after the results start rendering. |
| `user_agent` | `null` | Override the search browser UA (`null` = built-in desktop Chrome UA). |
