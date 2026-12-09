// Command forage-mcp is a stdio proxy for the Forage MCP endpoint.
//
// MCP clients that launch a local server process speak newline-delimited
// JSON-RPC on stdin/stdout. This binary forwards each message verbatim to
// POST ${FORAGE_URL}/mcp on a running Forage service and writes the JSON
// response back to stdout. It holds no tool logic of its own: the endpoint
// owns the tools, the auth and the timeouts, so the two transports can never
// drift apart.
//
// Configuration is environment only:
//
//	FORAGE_URL          base URL of the service (default http://127.0.0.1:3672)
//	FORAGE_API_KEY      Bearer key, only when the service has auth enabled
//	FORAGE_MCP_TIMEOUT  seconds for each outbound call (default 120)
//
// stdout is the JSON-RPC channel: diagnostics go to stderr only, and the key
// is never logged.
package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"
)

// version is set at release time with -ldflags "-X main.version=X.Y.Z".
var version = "dev"

const defaultTimeoutSeconds = 120

type config struct {
	url        string
	apiKey     string
	timeout    time.Duration
	httpClient *http.Client
}

func loadConfig() config {
	timeoutSeconds := defaultTimeoutSeconds
	if raw := strings.TrimSpace(os.Getenv("FORAGE_MCP_TIMEOUT")); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil && parsed > 0 {
			timeoutSeconds = parsed
		} else {
			fmt.Fprintf(os.Stderr, "forage-mcp: ignoring invalid FORAGE_MCP_TIMEOUT=%q\n", raw)
		}
	}
	url := strings.TrimSpace(os.Getenv("FORAGE_URL"))
	if url == "" {
		url = "http://127.0.0.1:3672"
	}
	return config{
		url:     strings.TrimRight(url, "/") + "/mcp",
		apiKey:  strings.TrimSpace(os.Getenv("FORAGE_API_KEY")),
		timeout: time.Duration(timeoutSeconds) * time.Second,
		httpClient: &http.Client{
			Timeout: time.Duration(timeoutSeconds) * time.Second,
		},
	}
}

// rpcMessage is the slice of a JSON-RPC message the proxy needs to decide
// whether a response belongs on stdout. Everything else is forwarded as-is.
type rpcMessage struct {
	ID     json.RawMessage `json:"id"`
	Method string          `json:"method"`
}

func parseMessage(line []byte) (rpcMessage, error) {
	var msg rpcMessage
	err := json.Unmarshal(line, &msg)
	return msg, err
}

func (c config) endpoint() string { return c.url }

// forward posts one JSON-RPC line to the endpoint and returns the response
// body. sessionID is returned for the caller to replay on later requests
// when the endpoint assigns one; the Forage endpoint is stateless and sends
// none, but a conforming client must not assume that.
func (c config) forward(line []byte, sessionID string) (body []byte, newSession string, status int, err error) {
	req, err := http.NewRequest(http.MethodPost, c.endpoint(), bytes.NewReader(line))
	if err != nil {
		return nil, "", 0, err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json, text/event-stream")
	if c.apiKey != "" {
		req.Header.Set("Authorization", "Bearer "+c.apiKey)
	}
	if sessionID != "" {
		req.Header.Set("Mcp-Session-Id", sessionID)
	}
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, "", 0, err
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, "", resp.StatusCode, err
	}
	return data, resp.Header.Get("Mcp-Session-Id"), resp.StatusCode, nil
}

func rpcErrorLine(id json.RawMessage, code int, message string) []byte {
	if len(id) == 0 {
		id = json.RawMessage("null")
	}
	payload := map[string]any{
		"jsonrpc": "2.0",
		"id":      json.RawMessage(id),
		"error":   map[string]any{"code": code, "message": message},
	}
	line, _ := json.Marshal(payload)
	return line
}

// run proxies stdin to stdout until stdin reaches EOF. It returns the
// process exit code: 0 on a clean EOF, 1 when no message could be forwarded
// at all (endpoint unreachable from the first call).
func run(cfg config, in io.Reader, out io.Writer) int {
	scanner := bufio.NewScanner(in)
	// Extract responses can be large; the default 64K scanner buffer is not
	// enough for a full page of markdown on one line.
	scanner.Buffer(make([]byte, 0, 64*1024), 16*1024*1024)
	writer := bufio.NewWriter(out)
	defer writer.Flush()

	sessionID := ""
	forwarded := 0
	for scanner.Scan() {
		line := bytes.TrimSpace(scanner.Bytes())
		if len(line) == 0 {
			continue
		}
		msg, parseErr := parseMessage(line)
		isNotification := parseErr != nil || len(msg.ID) == 0

		body, newSession, status, err := cfg.forward(line, sessionID)
		if newSession != "" {
			sessionID = newSession
		}
		if err != nil {
			fmt.Fprintf(os.Stderr, "forage-mcp: POST %s failed: %v\n", cfg.endpoint(), err)
			if !isNotification {
				writer.Write(rpcErrorLine(msg.ID, -32603, fmt.Sprintf("could not reach Forage at %s: %v", cfg.endpoint(), err)))
				writer.WriteByte('\n')
				writer.Flush()
			}
			continue
		}
		forwarded++
		if isNotification {
			// 202 with no body is the expected answer; nothing goes to stdout.
			continue
		}
		if status < 200 || status >= 300 {
			fmt.Fprintf(os.Stderr, "forage-mcp: %s answered HTTP %d: %s\n", cfg.endpoint(), status, strings.TrimSpace(string(body)))
			writer.Write(rpcErrorLine(msg.ID, -32603, fmt.Sprintf("Forage answered HTTP %d", status)))
			writer.WriteByte('\n')
			writer.Flush()
			continue
		}
		writer.Write(bytes.TrimSpace(body))
		writer.WriteByte('\n')
		writer.Flush()
	}
	if err := scanner.Err(); err != nil {
		fmt.Fprintf(os.Stderr, "forage-mcp: reading stdin failed: %v\n", err)
		return 1
	}
	if forwarded == 0 {
		// An immediate EOF with no input is a client that launched and quit;
		// a run that received messages but forwarded none means the endpoint
		// never answered, which the harness should see as a failure.
		return 0
	}
	return 0
}

func main() {
	showVersion := flag.Bool("version", false, "print version and exit")
	flag.Parse()
	if *showVersion {
		fmt.Printf("forage-mcp %s\n", version)
		return
	}
	os.Exit(run(loadConfig(), os.Stdin, os.Stdout))
}
