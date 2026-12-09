# Forage documentation

Forage is a self-hosted web search and extraction backend for AI agents. One
container serves: a native REST API, a Firecrawl-compatible API under `/v1`
and `/v2`, a SearXNG-compatible search, a Model Context Protocol (MCP)
endpoint, and a Hermes plugin in this repository.

This index is the map. The main `README.md` at the repository root is the
short getting-started page; everything detailed lives here.

## Start here

| Page | What it covers |
|---|---|
| [Getting started](getting-started.md) | Install with Docker Compose or a throwaway container, first checks, pinning versions, building from source |
| [Configuration](configuration/index.md) | Every `config.yaml` key and every environment variable, in detail |

## Configuration

| Page | What it covers |
|---|---|
| [Configuration index](configuration/index.md) | How configuration is resolved, where secrets go, how to apply changes |
| [Server](configuration/server.md) | `server.*`: host, port, workers, in-flight cap, logging, janitor |
| [Cache](configuration/cache.md) | `cache.*`: TTL caches, sweep, request log settings |
| [Search](configuration/search.md) | `search.*`: providers, SERP engines, URL resolution |
| [Extract](configuration/extract.md) | `extract.*`: hybrid strategy keys, engines, domain overrides, target policy |
| [Browser](configuration/browser.md) | `browser.*` and `browser.search.*`: engines, pools, pacing, stealth |
| [Auth and metrics](configuration/auth-metrics.md) | `auth.*`, `metrics.*`, and the environment variable table |

## API

| Page | What it covers |
|---|---|
| [Native API](api/native.md) | `GET /health`, `POST /search`, `POST /extract`, admin endpoints, cache headers, errors |
| [Firecrawl compatibility](api/firecrawl.md) | `POST /v1/scrape`, `POST /v2/scrape`, `POST /v1/search`, `POST /v2/search`, field mappings, error codes, non-goals |
| [SearXNG compatibility](api/searxng.md) | `GET /search` and `GET /` in SearXNG's envelope, its parameters and approximations |
| [How extraction decides](api/extraction.md) | Static first, browser fallback triggers, extract engines, documents, challenge handling |
| [How search works](api/search.md) | SERP engines, ordering, retries, result URL recovery, the SearXNG provider |

## Integrations

| Page | What it covers |
|---|---|
| [MCP](integrations/mcp.md) | The `/mcp` endpoint and the `forage-mcp` stdio binary: tools, schemas, auth, client wiring |
| [Hermes Agent](integrations/hermes.md) | The bundled plugin: install, backends, `forage_full_extract`, troubleshooting |
| [SearXNG setup](integrations/searxng-setup.md) | Run SearXNG behind Forage (`search.provider: searxng`) |
| [LibreChat](integrations/librechat.md) | Point LibreChat's search and scraper providers at Forage |

## Operations

| Page | What it covers |
|---|---|
| [Metrics and request log](operations/metrics.md) | Prometheus series on `/metrics` and `/admin/metrics`, scrape config, `GET /admin/requests` |
| [Chrome over CDP](operations/chrome-local.md) | The `chrome-local` browser engine: host Chrome relay setup and pitfalls |
| [Troubleshooting](operations/troubleshooting.md) | Symptom-first fixes for the common failures |

## Development

| Page | What it covers |
|---|---|
| [Contributing](development/contributing.md) | Dev setup, tests, lint, local runs |
| [Releases](development/releases.md) | Cutting a release: version bump, tag, image and binary publishing |
| [Agents](development/agents.md) | Notes for AI agents and contributors working in this repo |
| [Changelog](../CHANGELOG.md) | Notable changes per release |

## Repository layout

| Path | What it is |
|---|---|
| `app/` | The service: FastAPI app, config loader, extract/search engines, browser pools, compat routers, MCP endpoint |
| `plugins/web/forage/` | The Hermes Agent plugin |
| `mcp/` | The `forage-mcp` stdio proxy (Go, standard library only) |
| `tests/` | Python unit tests (`python -m unittest discover -s tests`) |
| `config.example.yaml` | The commented example configuration to copy to `config.yaml` |
| `docker-compose.yml` | The shipped Compose stack (published image, host-only port) |
| `.github/workflows/` | CI (Python + Go) and the tag-driven release |
