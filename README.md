<div align="center">

# 🐔 Forage

**Search and extraction backend for AI agents.**

[![License: AGPL v3](https://img.shields.io/badge/License-AGPLv3-blue.svg)](LICENSE) [![Docker](https://img.shields.io/badge/Docker-ready-2496ED.svg)](#quick-start) [![Python](https://img.shields.io/badge/Python-3.12-3776AB.svg)](app/)

</div>

Forage gives AI agents and applications two basic web capabilities, search
and page extraction, behind one self-hosted HTTP service. Search returns
ranked results from its built-in engines or from a SearXNG instance you
already run, and extraction returns clean markdown from web pages and
documents. The same port also speaks the Firecrawl and SearXNG client APIs
and serves an MCP endpoint, so existing tooling and agent harnesses can point
at Forage without code changes.

It runs as a single container with no queue, database or broker to operate,
which keeps a local or private deployment small and easy to reason about.

- **Search**: built-in SERP engines (Google, Bing, DuckDuckGo, Yahoo, Brave)
  or your own SearXNG, with no search API keys to manage
- **Extraction**: plain HTTP first for speed, browser fallback when a page
  needs JavaScript or sits behind anti-bot protection; web pages plus PDF,
  DOCX, XLSX, PPTX and RTF documents
- **Agent-ready interfaces**: native REST, MCP over HTTP or stdio, a Hermes
  plugin, and Firecrawl/SearXNG-compatible APIs on the same port
- **Predictable responses**: small JSON envelopes, per-request cache state,
  and documented error behavior for agents to branch on
- **Operable**: TTL cache, request log, Prometheus metrics and optional API
  key auth

| You need | Use | Details |
|---|---|---|
| Call it from any app or agent framework | the native REST API (`POST /search`, `POST /extract`) | [docs/api/native.md](docs/api/native.md) |
| Connect an MCP client | `POST /mcp`, or the `forage-mcp` stdio binary | [docs/integrations/mcp.md](docs/integrations/mcp.md) |
| Search and extract inside Hermes Agent | the bundled plugin | [docs/integrations/hermes.md](docs/integrations/hermes.md) |
| Keep an existing Firecrawl client working | `POST /v1/scrape` and friends (also under `/v2`) | [docs/api/firecrawl.md](docs/api/firecrawl.md) |
| Search from a SearXNG-only client | `GET /search?format=json` | [docs/api/searxng.md](docs/api/searxng.md) |

## Quick start

Requirements: Docker Engine 24+ with Compose v2, and about 3 GB of free disk
for the image (Chromium included). Search works out of the box with the
default `search.provider: forage`; nothing else needs to run.

```bash
git clone https://github.com/aldemaroc/forage.git
cd forage
cp config.example.yaml config.yaml   # behavior: port, cache, search, browser
cp .env.example .env                 # secrets: FORAGE_API_KEYS, TZ
docker compose pull                  # ghcr.io/aldemaroc/forage:latest
docker compose up -d
```

Then verify:

```bash
curl http://localhost:3672/health
# {"status":"ok","service":"forage",...}

curl -s -X POST http://localhost:3672/search -H 'Content-Type: application/json' \
  -d '{"query":"proxmox server","limit":3}'

curl -s -X POST http://localhost:3672/extract -H 'Content-Type: application/json' \
  -d '{"urls":["https://en.wikipedia.org/wiki/Guineafowl"],"formats":["markdown"]}'
```

Create `config.yaml` and `.env` before the first `up` (the compose mounts
`config.yaml` and reads `.env`, and Docker creates a directory where a
missing file should be), and restart the container after editing
`config.yaml`, because there is no hot reload by design. Pin the image to an
exact version (`image: ghcr.io/aldemaroc/forage:<version>`) if you do not
want `docker compose pull` to move you to the newest release on its own.

Just looking, no install? The image carries a factory default config, so a
throwaway container works on its own:

```bash
docker run --rm -p 127.0.0.1:3672:3672 ghcr.io/aldemaroc/forage:latest
curl http://localhost:3672/health
```

## AI agents and harnesses

Any framework that can call HTTP can use the REST API directly. MCP clients
can connect to `POST /mcp` by URL and install nothing locally; harnesses that
launch a local MCP server process can use the `forage-mcp` stdio binary
attached to each GitHub Release (Linux/Windows, amd64/arm64). Both expose the
same three tools (`forage_health`, `forage_search`, `forage_extract`) under
the same API key as the REST API. Setup and tool schemas:
[docs/integrations/mcp.md](docs/integrations/mcp.md).

For Hermes Agent, Forage ships its plugin in this repo. Copy it, enable it,
point Hermes at the service, restart the gateway:

```bash
cp -r plugins/web/forage ~/.hermes/plugins/web/forage
hermes plugins enable web/forage
# in ~/.hermes/.env:  FORAGE_URL=http://localhost:3672
hermes config set web.search_backend forage
hermes config set web.extract_backend forage
```

`web_search` and `web_extract` then run through Forage, including the extra
`forage_full_extract` tool for pages where main-content extraction drops
comments or other blocks. Full steps, the alternative SearXNG-search setup,
auth and troubleshooting: [docs/integrations/hermes.md](docs/integrations/hermes.md).

## Firecrawl compatible clients

Forage implements the Firecrawl client API on the same port, under both
`/v1` and `/v2`:

```bash
curl -s -X POST http://localhost:3672/v1/scrape -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","formats":["markdown"]}'
```

`/v2/search` uses Firecrawl v2's grouped envelope while `/v1/search` keeps
the flat array. Field mappings, error codes and the honest list of what is
not implemented: [docs/api/firecrawl.md](docs/api/firecrawl.md).

## Configuration

All behavior lives in `config.yaml`, bind-mounted read-only into the
container. Secrets never go in the YAML: they live in `.env`
(`FORAGE_API_KEYS` when `auth.enabled` is on). Every key, default and env
var: [docs/configuration/index.md](docs/configuration/index.md). The
commented [config.example.yaml](config.example.yaml) is the file to copy.

## Documentation

Start at [docs/index.md](docs/index.md). In short:

| Area | Pages |
|---|---|
| Run it | [Getting started](docs/getting-started.md), [Configuration](docs/configuration/index.md) |
| Call it | [Native API](docs/api/native.md), [Firecrawl](docs/api/firecrawl.md), [SearXNG](docs/api/searxng.md), [Extraction](docs/api/extraction.md), [Search](docs/api/search.md) |
| Plug it in | [MCP](docs/integrations/mcp.md), [Hermes](docs/integrations/hermes.md), [SearXNG setup](docs/integrations/searxng-setup.md), [LibreChat](docs/integrations/librechat.md) |
| Operate it | [Metrics](docs/operations/metrics.md), [Chrome over CDP](docs/operations/chrome-local.md), [Troubleshooting](docs/operations/troubleshooting.md) |
| Contribute | [Contributing](docs/development/contributing.md), [Releases](docs/development/releases.md), [Changelog](CHANGELOG.md) |

## Releases

Images are published to `ghcr.io/aldemaroc/forage` on every release tag:
`latest`, the moving major and minor tags, and the exact version for
pinning. Pre-releases never become `latest`. The `forage-mcp` binaries
(Linux/Windows, amd64/arm64) and `SHA256SUMS.txt` are attached to the GitHub
Release. Building from source with the published Dockerfile stays supported;
see [docs/development/releases.md](docs/development/releases.md).

## Development

```bash
pip install -r requirements.txt
python -m unittest discover -s tests
ruff check app plugins
```

Contributor setup, local runs and the release process:
[docs/development/contributing.md](docs/development/contributing.md). Agents
working in the repo should read [AGENTS.md](AGENTS.md) first.

## License

[GNU AGPL v3](LICENSE). © 2026 Aldemaro Campos. The container image also
carries this license text and the README at `/srv/forage/`, so a pulled image
is never without its terms.

Developed by **Aldemaro Campos and Chico** 🐔
