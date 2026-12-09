# Getting started

Forage runs as one Docker container. Nothing else is required for search:
with the default `search.provider: forage`, Forage renders the search engine
result pages inside its own browser.

## Requirements

- Docker Engine 24 or newer, with Docker Compose v2.
- About 3 GB of free disk for the image (Chromium included).

## Install (persistent)

Clone the repo and create the two files Compose expects. Both are required
before the first `up`: Compose bind-mounts `config.yaml` (if the file is
missing, Docker creates a directory in its place) and reads `.env`.

```bash
git clone https://github.com/aldemaroc/forage.git
cd forage
cp config.example.yaml config.yaml   # behavior: port, cache, search, browser
cp .env.example .env                 # secrets: FORAGE_API_KEYS, TZ
docker compose pull                  # ghcr.io/aldemaroc/forage:latest
docker compose up -d
```

The shipped `docker-compose.yml` references `ghcr.io/aldemaroc/forage:latest`
on purpose, with no `build:` section, so a local source build can never
silently replace the published image under that tag. The port binds to
`127.0.0.1` on the host only.

Check that it answers, then call it:

```bash
curl http://localhost:3672/health
# {"status":"ok","service":"forage",...}

curl -s -X POST http://localhost:3672/search -H 'Content-Type: application/json' \
  -d '{"query":"proxmox server","limit":3}'

curl -s -X POST http://localhost:3672/extract -H 'Content-Type: application/json' \
  -d '{"urls":["https://en.wikipedia.org/wiki/Guineafowl"],"formats":["markdown"]}'
```

Two details that matter in practice:

- Create `config.yaml` and `.env` **before** the first `up` (reasons above).
- Restart the container after editing `config.yaml`
  (`docker compose restart`). There is no hot reload by design: the config
  decides which processes start.

Pin the exact version if you do not want upgrades to be implicit: set
`FORAGE_VERSION=<version>` in `.env` (the shipped compose reads it), or the
moving minor tag (`1.4`) if patch releases should follow automatically. The
same `.env` variable is the only thing to change to roll back. The
[Releases](development/releases.md) page describes the published tags.

## Try it without installing

The image carries a factory default config (`config.example.yaml` copied to
`/etc/forage/config.yaml` at build time), so a throwaway container works on
its own:

```bash
docker run --rm -p 127.0.0.1:3672:3672 ghcr.io/aldemaroc/forage:latest
curl http://localhost:3672/health
```

That container is removed on stop, uses the baked-in defaults, and keeps
nothing. Good for a look or a smoke test. To run it with your own config in
this mode, mount one: `-v ./config.yaml:/etc/forage/config.yaml:ro`.

## Build from source

```bash
docker build -t forage:local .
docker run --rm -p 127.0.0.1:3672:3672 forage:local
```

The `Dockerfile` installs the pinned `requirements.txt`, Playwright,
Patchright and Scrapling browser runtimes, copies `app/` and `tests/`, and
bakes `config.example.yaml` as the default config. Note that the shipped
`docker-compose.yml` has no `build:` section; if you want Compose to build,
add one yourself or use the published image as above.

## Search backend choice

Search works out of the box with `search.provider: forage` (the default):
no SearXNG container, no shared network. To delegate search to your own
SearXNG instead, set `search.provider: searxng` and follow
[SearXNG setup](integrations/searxng-setup.md).

## Next steps

| Goal | Page |
|---|---|
| Tune every option | [Configuration](configuration/index.md) |
| Call the REST API | [Native API](api/native.md) |
| Use it from Hermes Agent | [Hermes Agent](integrations/hermes.md) |
| Use it from any MCP client | [MCP](integrations/mcp.md) |
