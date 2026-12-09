# Contributing

## Repository layout

| Path | What it is |
|---|---|
| `app/` | The service (FastAPI). One module per concern: `main.py` (app, routes, `run_search`/`run_extract`), `config.py`, `cache.py`, `extract.py`, `browser.py`, `serp.py`, `searxng.py`, `firecrawl.py`, `searxng_compat.py`, `mcp.py`, `documents.py`, `metrics.py`, `reqlog.py`, `netguard.py`, `proctree.py`, `display.py`, `auth.py`. |
| `plugins/web/forage/` | The Hermes Agent plugin. |
| `mcp/` | The `forage-mcp` stdio proxy (Go, standard library only). |
| `tests/` | Python unit tests. |
| `docs/` | This documentation. |
| `.github/workflows/` | CI and release automation. |

## Development setup

Python 3.12 is the reference version (the Dockerfile uses `python:3.12-slim`;
CI sets up 3.12). Dependencies are pinned in `requirements.txt`; bump them
deliberately, one package at a time, with tests green.

```bash
pip install -r requirements.txt
python -m unittest discover -s tests
ruff check app plugins
```

The lint gate (`ruff.toml`) selects only bug-bearing rule families
(`B`, `A`, `F`, `E9`) with line length 120, so the signal stays actionable.
CI runs the same commands on every push and pull request, plus the Go checks
for `mcp/` (`gofmt -l`, `go vet ./...`, `go test ./...`, and a cross-build of
all four release targets).

Go is only needed for the `mcp/` module:

```bash
cd mcp
go vet ./...
go test ./...
CGO_ENABLED=0 go build -o forage-mcp .
```

## Running locally

```bash
cp config.example.yaml config.yaml
docker compose pull && docker compose up -d
curl http://localhost:3672/health
```

Without Docker, the app runs as `python -m app.main` (it expects its browser
runtimes and, for a headful search browser, a display; the container image
provides both). Tests do not need a browser or a network: they stub the
providers and the HTTP client.

Reference validation set for extraction behavior: Wikipedia/GitHub/docs
extract statically; `x.com` needs the browser; a Cloudflare-protected page
exercises challenge handling.

## Documentation rules

- Everything in the repository (code, docs, commits) is in English.
- No em dashes or en dashes anywhere; use hyphens or commas. (A dash quoted
  inside a sentence that *describes* the rule is the one exception.)
- Write direct and specific; no generic filler prose.
- `config.example.yaml` and the configuration docs must stay in sync: every
  key in the example is documented, and documented defaults match
  `app/config.py`.
- When a route, engine or key changes, update the matching page in `docs/`
  in the same change.

## Commits and releases

Keep commits consolidated: one commit per coherent change. Sign-off identity
follows the repository convention in [Agents](agents.md).

Releases are cut deliberately; shipping a feature does not by itself change
the version. The process is in [Releases](releases.md).
