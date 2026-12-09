# SearXNG compatibility (Forage answering SearXNG's API)

Forage answers SearXNG's read API on the same port as its native one, so a
client whose only search provider is SearXNG can point its instance URL at
Forage. This is the counterpart of the Firecrawl shim. (The opposite
direction, Forage calling a real SearXNG, is
[SearXNG setup](../integrations/searxng-setup.md).)

| Endpoint | Status |
|---|---|
| `GET /search?q=...&format=json` | Implemented: SearXNG's parameters and JSON envelope. |
| `GET /?q=...&format=json` | Implemented. SearXNG serves the same search on both paths. |
| `POST /search` | **Forage's native contract**, not SearXNG's (JSON body, native envelope). |
| `POST /search` (form-encoded, as in SearXNG's docs) | Not implemented. The route already has a different meaning here. |
| `format=html` / `csv` / `rss` | 403. SearXNG answers 403 for a format its settings do not enable. |
| `/config`, `/preferences`, `/autocompleter`, `/stats` | Not implemented (404). |

Everything is served from the same search path as the native API: same
engines, same browser, same pacer, same caches (an entry cached through
`POST /search` is reused here, and vice versa).

## Request

```
GET /search?q=<query>&format=json
```

| Parameter | Behaviour |
|---|---|
| `q` | Required. Empty or missing is `400`. |
| `format` | Only `json` (the default when omitted). Anything else is `403`. |
| `language` | Forwarded to the search backend. `all` and empty mean the instance default (`search.default_lang`). |
| `engines` | Comma-separated. Forage has `google`, `bing`, `yahoo`, `duckduckgo` (alias `ddg`) and `brave`. Unknown names are reported in `unresponsive_engines` instead of being silently swapped; if **every** requested engine is unknown, the answer is an empty result set. |
| `categories` | `general` only. Asking for another category (`images`, `videos`, `news`, ...) returns an empty result set with the reason in `unresponsive_engines`: an honest empty page beats unrelated web results. |
| `pageno` | Page 1 only. A higher page returns an empty `results` array, which reads as "no more pages". |
| `time_range`, `safesearch` | Accepted and ignored. The SERP engines expose no such filter. |
| `limit` | Non-standard extension (`1`-`50`, default `10`). Clients that speak SearXNG never send it. |

## Response

```bash
curl -s "http://localhost:3672/search?q=proxmox&format=json&language=pt-BR"
```

```json
{
  "query": "proxmox",
  "number_of_results": 10,
  "results": [
    {
      "url": "https://www.proxmox.com/en/",
      "title": "Proxmox Server Solutions",
      "content": "Proxmox Virtual Environment is an open-source ...",
      "engine": "google",
      "template": "default.html",
      "parsed_url": ["https", "www.proxmox.com", "/en/", "", "", ""],
      "img_src": "",
      "thumbnail": "",
      "priority": "",
      "engines": ["google", "bing"],
      "positions": [1],
      "score": 1.0,
      "category": "general",
      "publishedDate": null
    }
  ],
  "answers": [],
  "corrections": [],
  "infoboxes": [],
  "suggestions": [],
  "unresponsive_engines": [["brave", "CAPTCHA"]]
}
```

The response carries the same `X-Forage-Cache: hit|miss|bypass|disabled`
header as the rest of the API.

A search where every engine failed answers `200` with `results: []` and the
failures listed in `unresponsive_engines`, which is what SearXNG does. The
native `POST /search` keeps returning its own error payload for the same
condition.

## What is approximate, on purpose

These fields exist because clients read them, but Forage does not compute
them the way SearXNG does:

- `engine` / `engines`: the engines that answered **this** search, from the
  per-engine status the native API reports. Forage deduplicates by URL before
  returning, so it cannot attribute a given hit to one engine after the fact.
- `score`: derived from the result rank (`1.0` downwards). Forage does not
  compute SearXNG's relevance score.
- `answers`, `infoboxes`, `corrections`, `suggestions`: always empty.
- `number_of_results`: the size of `results` on this page, not an estimate
  of the corpus.

## Authentication

The same gate as the rest of the API: `auth.enabled` plus `FORAGE_API_KEYS`.
Both carriers are accepted:

```bash
curl -s -H "Authorization: Bearer $FORAGE_API_KEY" "http://localhost:3672/search?q=teste&format=json"
curl -s "http://localhost:3672/search?q=teste&format=json&api_key=$FORAGE_API_KEY"
```

The query parameter exists because SearXNG itself has no API key, so clients
that support one (LibreChat's `searxngApiKey`) send it that way. With
`auth.enabled: false` nothing is checked.

## Not implemented (and why)

- **Form-encoded `POST /search`.** SearXNG accepts both GET and POST; here
  `POST /search` is the native JSON endpoint with a different envelope.
- **HTML / RSS / CSV output.** Forage is an API; other formats answer `403`.
- **`/config`, `/preferences`, `/autocompleter`, `/stats`.** Not part of
  "use Forage as a search backend". `/config` in particular drives SearXNG's
  engine picker UI, which has no Forage equivalent.
- **Engine names beyond the five Forage has.** No silent aliasing: an engine
  that does not exist is reported, not substituted.
