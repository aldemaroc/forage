# LibreChat

LibreChat's search providers include `searxng`, and its scraper provider
accepts Firecrawl. Forage serves both shapes on one port, so LibreChat can
use Forage for search (SearXNG envelope, see
[SearXNG compatibility](../api/searxng.md)) and for scraping (Firecrawl
envelope, see [Firecrawl compatibility](../api/firecrawl.md)) at the same
base URL.

## Configuration

`librechat.yaml`:

```yaml
webSearch:
  searchProvider: searxng
  searxngInstanceUrl: "${SEARXNG_INSTANCE_URL}"
  searxngApiKey: "${SEARXNG_API_KEY}"      # only when auth.enabled is true
  scraperProvider: firecrawl
  firecrawlApiUrl: "${FIRECRAWL_API_URL}"
  rerankerType: none
  allowedAddresses:
    - "forage:3672"
    - "firecrawl:3002"
```

`.env`:

```bash
SEARXNG_INSTANCE_URL=http://forage:3672
SEARXNG_API_KEY=local-placeholder-key
FIRECRAWL_API_URL=http://forage:3672
FIRECRAWL_API_KEY=local-placeholder-key
```

Two details that cost time when missed:

- `searxngInstanceUrl` is a **base URL**: LibreChat appends `/search`
  itself. Do not add a trailing slash (`http://forage:3672/` becomes
  `http://forage:3672//search`) and do not include `/search` in the value.
- `allowedAddresses` must list the exact `host:port` pair of a private
  address. LibreChat blocks loopback and private destinations at connect
  time, so a self-hosted Forage fails silently without that entry. The same
  block also covers the scraper: one container serves `/search` (SearXNG
  shape) and `/v2/scrape` (Firecrawl shape) at the same URL.

When Forage has `auth.enabled: true`, the API keys above must be real keys
from `FORAGE_API_KEYS`; otherwise any placeholder works because auth is off.

## Verify

```bash
curl -s "http://forage:3672/search?q=proxmox&format=json&language=pt-BR" | head -c 400
curl -s -X POST http://forage:3672/v2/scrape -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","formats":["markdown"]}' | head -c 400
```
