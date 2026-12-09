# forage-mcp (stdio proxy)

`forage-mcp` is the local half of Forage's MCP support. MCP clients that
launch a server process (Claude Code, Codex, Cursor and similar) speak
newline-delimited JSON-RPC over stdio; this binary forwards each message to
`POST /mcp` on a running Forage service and prints the JSON response back.
All tool logic lives in the service, so the HTTP endpoint and this binary
always expose the same three tools: `forage_health`, `forage_search` and
`forage_extract`.

If your client can connect to a URL directly, skip this binary and point it
at `http://<your-forage>/mcp` instead. See `docs/integrations/mcp.md` in the
repository root for both setups.

## Configuration

Environment variables only:

| Variable | Default | Purpose |
|---|---|---|
| `FORAGE_URL` | `http://127.0.0.1:3672` | Base URL of the Forage service. |
| `FORAGE_API_KEY` | (empty) | Bearer key, only when the service has `auth.enabled: true`. |
| `FORAGE_MCP_TIMEOUT` | `120` | Seconds to wait for each forwarded call. |

stdout is the JSON-RPC channel. Diagnostics go to stderr and the API key is
never logged.

## Build

```bash
cd mcp
go build -o forage-mcp .
./forage-mcp --version
```

Static cross-builds with no CGO, for every release:

```bash
CGO_ENABLED=0 GOOS=linux   GOARCH=amd64 go build -o forage-mcp-linux-amd64 .
CGO_ENABLED=0 GOOS=linux   GOARCH=arm64 go build -o forage-mcp-linux-arm64 .
CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -o forage-mcp-windows-amd64.exe .
CGO_ENABLED=0 GOOS=windows GOARCH=arm64 go build -o forage-mcp-windows-arm64.exe .
```

## Client configuration (generic shape)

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

Field names differ per harness; verify against each client's current
documentation before copying. The full tool list, schemas and auth behavior
are documented in `docs/integrations/mcp.md`.
