# MCP

Forage serves the Model Context Protocol (MCP) in two transports over one
implementation:

1. **Remote endpoint** (preferred): `POST /mcp` on the service itself,
   Streamable HTTP transport in stateless JSON mode. Any MCP client that can
   connect to a URL uses this and installs nothing locally.
2. **Stdio binary**: `forage-mcp`, a small Go program that forwards
   newline-delimited JSON-RPC from a locally launched process to the same
   endpoint. For harnesses that launch a local MCP server process instead of
   connecting to a URL.

Both transports expose the same three tools, use the same API key, and
dispatch to the same internal search/extract paths as the REST API (same
caches, same timeouts, same per-URL error behavior).

> A third-party MCP server (`dark-penguin/forage-mcp`) also exists for the
> REST API. It is maintained outside this repository; the built-in `/mcp`
> endpoint above supersedes it for new setups.

## Tools

### `forage_health`

No arguments. Returns the service health payload as JSON text: status,
version, config source, browser engine, search provider, Firecrawl prefixes,
search browser mode and cache state (the same payload as `GET /health`).

### `forage_search`

| Argument | Type | Required | Default |
|---|---|---|---|
| `query` | string | yes | non-empty (max-length enforced by the client, not the schema) |
| `limit` | integer | no | `5`, clamped to 1-20 |
| `lang` | string | no | instance default (`search.default_lang`) |

Returns ranked results as text: one numbered block per result with title,
URL and snippet, for example:

```text
1. Proxmox Server Solutions
https://www.proxmox.com/en/
Proxmox Virtual Environment is an open-source ...

2. ...
```

A search that fails returns a tool error (`isError: true`) with the service
error message. An empty result set returns the text `No results.`

### `forage_extract`

| Argument | Type | Required | Default |
|---|---|---|---|
| `urls` | string array | yes | 1 to 5 URLs |
| `format` | `"markdown"` or `"html"` | no | `markdown` |
| `only_main_content` | boolean | no | `true` (main article only); `false` returns full page text |

Returns one section per URL, headed by the source URL:

```text
## https://example.com/a

# Example

Body...

## https://example.com/broken

Error: No content extracted
```

A URL that fails (network error, challenge, blocked by policy, no content)
reports its error inline in its own section and does not fail the other URLs.
More than 5 URLs, an empty list, or an unknown `format` returns a tool error.

Limits are deliberate: `limit` caps at 20 here (the native API allows 50) and
`urls` caps at 5 (the native API allows 20), so an agent loop cannot fan out
unbounded work in one call.

## Endpoint protocol notes

- Transport: Streamable HTTP, stateless. One JSON-RPC 2.0 request per POST,
  one JSON response (no SSE stream, no server-initiated notifications, no
  resumability, no session to create).
- Methods implemented: `initialize`, `ping`, `tools/list`, `tools/call`.
  Notifications (no `id`, for example `notifications/initialized`) get
  `202` with an empty body and are otherwise discarded.
- Protocol versions negotiated: the client's version is echoed when
  supported (`2025-06-18`, `2025-03-26`, `2024-11-05`); otherwise the newest
  supported version is answered.
- Unknown methods return JSON-RPC error `-32601`; unknown tools `-32602`;
  malformed JSON body `400` with `-32700`.
- `GET /mcp` is not the MCP transport here and answers as an unmatched route.

## Authentication

The endpoint uses the same Bearer key as the REST API: `auth.enabled` in
`config.yaml` plus `FORAGE_API_KEYS` on the service. The key is a header
(`Authorization: Bearer <key>`), never a tool argument, and is never logged.
With `auth.enabled: false` no key is needed on either transport.

## Connecting a client by URL (remote endpoint)

Generic MCP client configuration (field names differ per harness; verify
against your client's current documentation):

```json
{
  "mcpServers": {
    "forage": {
      "url": "http://localhost:3672/mcp",
      "headers": { "Authorization": "Bearer your-key-if-auth-is-on" }
    }
  }
}
```

Smoke test with curl:

```bash
curl -s -X POST http://127.0.0.1:3672/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"smoke","version":"0"}}}'

curl -s -X POST http://127.0.0.1:3672/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
```

## Connecting a client by local process (stdio binary)

Download `forage-mcp` for your platform from the GitHub Release (Linux and
Windows, amd64 and arm64, with `SHA256SUMS.txt`), or build it from `mcp/` in
this repository (build steps and a generic client snippet live in
[`mcp/README.md`](../../mcp/README.md)). It is a static Go binary using only
the standard library.

```json
{
  "mcpServers": {
    "forage": {
      "command": "/path/to/forage-mcp",
      "env": {
        "FORAGE_URL": "http://localhost:3672",
        "FORAGE_API_KEY": "your-key-if-auth-is-on"
      }
    }
  }
}
```

Binary configuration (environment only):

| Variable | Default | Purpose |
|---|---|---|
| `FORAGE_URL` | `http://127.0.0.1:3672` | Base URL of the service; the binary posts to `<url>/mcp`. |
| `FORAGE_API_KEY` | (empty) | Bearer key forwarded to the endpoint. |
| `FORAGE_MCP_TIMEOUT` | `120` | Seconds to wait for each forwarded call. |

`forage-mcp --version` prints the binary version. stdout is the JSON-RPC
channel; diagnostics go to stderr, and the API key is never logged. A call
whose forwarding fails (endpoint unreachable, HTTP error) comes back as a
JSON-RPC error for that request instead of killing the process.

## Not in scope

- No admin tools (cache purge, request log) on MCP. Those stay REST-only.
- No MCP resources or prompts.
- No OAuth and no per-tool scopes: one key, the same as REST.
- The binary does not run standalone against the REST API; it proxies the
  endpoint. If your client needs a local process but your Forage is remote,
  point `FORAGE_URL` at the remote service.
