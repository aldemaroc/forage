# Extract configuration (`extract.*`)

These keys configure extraction. The decision flow they feed (static first,
browser fallback) is described in [How extraction decides](../api/extraction.md).

| Key | Built-in default | Description |
|---|---|---|
| `timeout` | `30` | Total seconds budget per URL, covering static fetch and browser render. Per-request and per-domain values override it (1-120). |
| `max_content_chars` | `100000` | Cap on extracted content length. |
| `only_main_content` | `true` | Strip navigation, ads and footer (main-content extraction). `false` returns the whole page text. |
| `engine` | `readability` | Extract engine: `readability` (Mozilla Readability.js in the browser plus markdownify) or `trafilatura`. The engine only applies to pages that already need a browser render; it never forces one. The static path always uses `httpx` plus trafilatura. Can be set per request or per domain override. |
| `user_agent` | `ForageBot/0.1 (+https://github.com/aldemaroc/forage)` | User-Agent for the static fetch. |
| `browser_user_agent` | `null` | User-Agent for the browser. When unset, a real Chrome desktop UA is used, aligned to the Chromium build that will actually run. |
| `respect_robots` | `false` | Honor `robots.txt` (RFC 9309) when `true`. Default is to **not** respect it. Applies to every path (document, static, browser). |
| `force_render` | `false` | Always use the browser (skip the static attempt). Also settable per request. |
| `wait_for` | `null` | CSS selector to wait for before extracting (browser mode). Also settable per request. |
| `min_content_chars` | `200` | If static extraction yields less text than this, fall back to the browser. |
| `raw_content_markdown` | `true` | `true`: `raw_content` mirrors the clean markdown, which is the contract consumers that read `raw_content` first expect. `false`: `raw_content` keeps the raw HTML. |
| `prefer_markdown` | `true` | Negotiate `Accept: text/markdown` on the static fetch. When a server serves native markdown, the body is used directly (`method: "markdown"`). Servers without negotiation ignore the header and return HTML. |
| `allow_private_targets` | `false` | Refuse private, loopback, link-local, multicast and reserved targets, checked before every fetch, on each redirect hop, and on the URL the browser lands on. A refused URL returns `Blocked by policy: <host> is a <reason>` with no content. Cloud metadata endpoints (`169.254.169.254`, `fd00:ec2::254`, `100.100.100.200`, `metadata.google.internal`) stay blocked even when this is `true`. |
| `max_download_bytes` | `134217728` | Hard cap (128 MiB) on any single download, static or document. A larger body is refused, not buffered. Must be at least 1. |
| `domain_overrides` | `{}` (built-in); a tuned set in `config.example.yaml` | Per-pattern overrides. See below. |

## Domain overrides

`extract.domain_overrides` maps a URL pattern to per-domain extraction
settings, matched on the original URL before any rewrite. Patterns are
case-insensitive and ignore a `www.` prefix:

| Pattern | Matches |
|---|---|
| `x.com` | That host or any subdomain. |
| `.amazon.*` | The base domain and subdomains, wildcard anchored per label (never substring: it does not match `buyamazon.com`). |
| `reddit.com/r/` | Exact host plus a path prefix. A pattern with a path requires an exact host match, so `reddit.com/r/` does not match `old.reddit.com/r/`. |

Supported keys per override:

| Key | Meaning |
|---|---|
| `force_render` | Always use the browser for this pattern. |
| `full_text` | Extract the whole page text instead of main content (forums, comment threads). |
| `engine` | `trafilatura` or `readability` for this pattern. |
| `wait_for` | Default CSS selector to wait for before extracting. |
| `url_rewrite` | Rewrite matching URLs before fetching, format `host[/path-prefix]` (for example `old.reddit.com/r/`). Scheme, remaining path, query and fragment are preserved. The loader requires a `/` in the value; see the note below. |
| `scroll` | Scroll to the bottom (at least one round) to mount lazy content. |
| `timeout` | Per-URL budget in seconds (1-120). |
| `network_idle_timeout` | Cap for the `networkidle` wait after load (0-60). |
| `challenge_timeout` | Seconds to wait for an anti-bot challenge to auto-resolve (0-120). |

Precedence: the most specific override wins (longest pattern; ties break by
declaration order). Request-level `force_render`, `wait_for`, `timeout` and
`engine` are absolute and beat the override.

Example (the shape shipped in `config.example.yaml`):

```yaml
extract:
  domain_overrides:
    ".amazon.*":
      force_render: true        # price arrives via JS after load
      engine: readability       # keeps the buybox, returns markdown
      timeout: 60
    reddit.com/r/:
      url_rewrite: "old.reddit.com/r/"
    reddit.com:
      full_text: true           # after rewrite, keep comments
    youtube.com:
      force_render: true
      scroll: true              # comments mount on scroll
      timeout: 60
```

`https://www.reddit.com/r/selfhosted/comments/abc` is then fetched as
`https://old.reddit.com/r/selfhosted/comments/abc`; the result reports `url`
as the original and `rewritten_url` as the fetched one.

Note on `url_rewrite` validation: the loader requires the value to contain a
`/` (for example `old.reddit.com/r/`), because a bare host with no path
rewrite is almost always a mistake in this table.

## Robots handling

When `respect_robots: true`, Forage parses `robots.txt` per RFC 9309: the
most specific matching group wins, the longest matching rule wins, and
`Allow` beats `Disallow` on a tie. Results are cached per origin for one hour;
a failed or 5xx `robots.txt` fetch is cached as blocked for 60 seconds only,
then retried. A 4xx `robots.txt` means no restrictions.
