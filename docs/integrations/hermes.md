# Hermes Agent integration

Forage ships with a ready-made plugin for [Hermes Agent](https://hermes-agent.nousresearch.com).
It implements the `WebSearchProvider` interface, so Hermes uses Forage for
both `web_search` and `web_extract`, with no code changes to Hermes itself.

```
Hermes -> plugin web/forage (WebSearchProvider) -> local HTTP -> Forage -> SERPs / pages
```

Forage searches on its own by default (its own SERP engines); SearXNG, if you
use it, sits behind Forage. The plugin talks to the REST API. The MCP
endpoint described in [MCP](mcp.md) is for other harnesses; Hermes does not
need it.

## 1. Install the plugin

The plugin lives in this repo under `plugins/web/forage/`. Copy it into
Hermes' user plugins directory:

```bash
mkdir -p ~/.hermes/plugins/web
cp -r plugins/web/forage ~/.hermes/plugins/web/forage
```

Enable it:

```bash
hermes plugins enable web/forage
hermes plugins list | grep forage   # -> web-forage ... enabled
```

> Developer note: Hermes loads user plugins as `hermes_plugins.web__forage`,
> so the plugin's `__init__.py` uses a relative import
> (`from .provider import ...`). Do not change it to
> `plugins.web.forage.provider`.

## 2. Configure the connection (Hermes `.env`)

```bash
# ~/.hermes/.env
FORAGE_URL=http://localhost:3672
# FORAGE_API_KEY=...          # only if you enable auth on Forage
# FORAGE_BYPASS_CACHE=true    # optional: always bypass Forage's cache
# FORAGE_SEARCH_TIMEOUT=90    # optional: client timeout for a search (seconds)
# FORAGE_EXTRACT_TIMEOUT=60   # optional: client timeout for an extract (seconds)
```

Timeouts are read per call, so changing them needs no restart. Restart the
gateway so the plugin loads:

```bash
systemctl --user restart hermes-gateway   # or however you run the gateway
```

## 3. Point the backends at Forage

```bash
hermes config set web.search_backend forage
hermes config set web.extract_backend forage
```

Restart the gateway again. Then verify by asking Hermes for a search and an
extraction, or by calling the service directly:

```bash
curl -s -X POST http://localhost:3672/search -H 'Content-Type: application/json' \
  -d '{"query":"proxmox server","limit":3}'
curl -s -X POST http://localhost:3672/extract -H 'Content-Type: application/json' \
  -d '{"urls":["https://en.wikipedia.org/wiki/Guineafowl"],"formats":["markdown"]}'
```

### Alternative setup: Forage extract + direct SearXNG search

If you already run Hermes with SearXNG as the search backend (Hermes has a
built-in `searxng` provider) and only want Forage for extraction:

```bash
hermes config set web.search_backend searxng
hermes config set web.extract_backend forage
# SEARXNG_URL=http://localhost:8080  in the Hermes .env
```

Trade-off: search skips Forage (one less hop, no Forage search cache), while
extraction still gets Forage's hybrid static/browser pipeline.

## 4. Full-page extraction tool (`forage_full_extract`)

The plugin also registers a custom Hermes **agent tool** that runs extraction
with `only_main_content: false` at runtime, to grab forum comments, thread
replies, or any content the default main-content extraction would drop,
without changing the service config:

```
forage_full_extract(urls=[...], format="markdown", force_render=false, wait_for=null, timeout=null)
```

- `urls` (required): one or more URLs to extract full text from.
- `format`: `markdown` (default) or `html`.
- `force_render`: force the browser pipeline (JS) instead of static fetch.
- `wait_for`: optional CSS selector to wait for before extracting (browser mode).
- `timeout`: optional per-URL timeout override (also used as the client timeout).

The tool is registered in the `forage` toolset, which Hermes enables by
default for new plugins. If it does not appear after a gateway restart, run
`hermes tools` and make sure the `forage` toolset is enabled for your
platform. The service config (`domain_overrides` rewrites, `full_text`,
stealth, and so on) still applies.

## How the plugin talks to Forage

- **Search**: `POST {FORAGE_URL}/search` with `{"query", "limit"}` (limit
  clamped to 1-50). It expects the envelope
  `{"success": true, "data": {"web": [...]}}`, which it returns unchanged.
- **Extract**: `POST {FORAGE_URL}/extract` with
  `{"urls", "formats": ["markdown"|"html"]}`. It returns the `data` **list**
  of per-URL dicts (`{url, title, content, raw_content, error?}`), which is
  the contract Hermes' extract tool expects.

The service's `raw_content_markdown: true` (default) makes `raw_content`
mirror the clean markdown, the contract Hermes' `web_extract_tool` relies on
(it reads `raw_content` first).

The plugin also screens URLs client-side before handing them to Forage and
re-checks the `final_url` each result landed on after redirects, applying
Hermes' own website policy on top of Forage's target policy.

## 5. Enabling auth

1. Forage side: `auth.enabled: true` in Forage's `config.yaml` plus
   `FORAGE_API_KEYS=key1,key2` in Forage's `.env`, then restart.
2. Hermes side: `FORAGE_API_KEY=<one of the keys>` in Hermes' `.env`, then
   restart the gateway.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `web_extract` shows raw HTML | Set `extract.raw_content_markdown: true` in Forage (default) or pass `format: "markdown"`. |
| Plugin not listed as enabled | Run `hermes plugins enable web/forage`; check the folder is `~/.hermes/plugins/web/forage/`. |
| 401 from Forage | Auth enabled but `FORAGE_API_KEY` missing/mismatched in Hermes `.env`. |
| Search works, first extract is slow | Forage browser cold start on first render; subsequent calls reuse warm browsers/sessions. |
| Search fails right around a round number of seconds (30, 45, 60) | The plugin gave up before the service answered: a challenged SERP plus a retry and a fallback engine can take 70 to 95 s. Raise `FORAGE_SEARCH_TIMEOUT` in Hermes' `.env` (default 90) instead of patching `provider.py`, which the plugin install overwrites. |
| Extract fails right around 60 s | Same on the extract path: raise `FORAGE_EXTRACT_TIMEOUT` (client) and/or `extract.timeout` (Forage's per-URL budget). |
| A URL worked in the browser but extract returns a policy error | Either Forage's target policy (`extract.allow_private_targets`) or Hermes' website policy refused it. The error message names which. |

More failures: [Troubleshooting](../operations/troubleshooting.md).

## Files in this repo

| File | Purpose |
|---|---|
| `plugins/web/forage/plugin.yaml` | Manifest (`kind: backend`, provides `forage`). |
| `plugins/web/forage/__init__.py` | `register(ctx)` registers the provider and the `forage_full_extract` tool. |
| `plugins/web/forage/provider.py` | `WebSearchProvider` subclass; HTTP client for Forage. |
