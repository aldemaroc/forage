package main

import (
	"bufio"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type recordedRequest struct {
	body          string
	authorization string
	sessionID     string
	accept        string
	contentType   string
}

func startFakeEndpoint(t *testing.T, sessionToAssign string) (*httptest.Server, *[]recordedRequest) {
	t.Helper()
	var recorded []recordedRequest
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		data, _ := io.ReadAll(r.Body)
		recorded = append(recorded, recordedRequest{
			body:          string(data),
			authorization: r.Header.Get("Authorization"),
			sessionID:     r.Header.Get("Mcp-Session-Id"),
			accept:        r.Header.Get("Accept"),
			contentType:   r.Header.Get("Content-Type"),
		})
		var msg struct {
			ID     json.RawMessage `json:"id"`
			Method string          `json:"method"`
		}
		_ = json.Unmarshal(data, &msg)
		if sessionToAssign != "" {
			w.Header().Set("Mcp-Session-Id", sessionToAssign)
		}
		if len(msg.ID) == 0 {
			w.WriteHeader(http.StatusAccepted)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"jsonrpc":"2.0","id":` + string(msg.ID) + `,"result":{"ok":true}}`))
	}))
	t.Cleanup(srv.Close)
	return srv, &recorded
}

func fakeConfig(url string) config {
	return config{
		url:     url + "/mcp",
		apiKey:  "test-key",
		timeout: 5 * time.Second,
		httpClient: &http.Client{
			Timeout: 5 * time.Second,
		},
	}
}

func runProxy(t *testing.T, cfg config, input string) []string {
	t.Helper()
	var out strings.Builder
	code := run(cfg, strings.NewReader(input), &out)
	if code != 0 {
		t.Fatalf("proxy exited %d, want 0", code)
	}
	var lines []string
	scanner := bufio.NewScanner(strings.NewReader(out.String()))
	for scanner.Scan() {
		lines = append(lines, scanner.Text())
	}
	return lines
}

func TestForwardsRequestsAndSession(t *testing.T) {
	srv, recorded := startFakeEndpoint(t, "sess-123")
	cfg := fakeConfig(srv.URL)

	input := strings.Join([]string{
		`{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}`,
		`{"jsonrpc":"2.0","method":"notifications/initialized"}`,
		`{"jsonrpc":"2.0","id":2,"method":"tools/list"}`,
		"",
	}, "\n")
	lines := runProxy(t, cfg, input)

	if len(lines) != 2 {
		t.Fatalf("stdout lines = %d, want 2 (notification produces none): %q", len(lines), lines)
	}
	if !strings.Contains(lines[0], `"id":1`) || !strings.Contains(lines[1], `"id":2`) {
		t.Fatalf("responses out of order or wrong: %v", lines)
	}
	if len(*recorded) != 3 {
		t.Fatalf("endpoint saw %d requests, want 3", len(*recorded))
	}
	first := (*recorded)[0]
	if first.authorization != "Bearer test-key" {
		t.Fatalf("Authorization = %q, want Bearer test-key", first.authorization)
	}
	if !strings.Contains(first.accept, "text/event-stream") {
		t.Fatalf("Accept = %q, want it to mention text/event-stream", first.accept)
	}
	if first.contentType != "application/json" {
		t.Fatalf("Content-Type = %q", first.contentType)
	}
	third := (*recorded)[2]
	if third.sessionID != "sess-123" {
		t.Fatalf("third request Mcp-Session-Id = %q, want sess-123 replayed", third.sessionID)
	}
}

func TestUnreachableEndpointReturnsRPCError(t *testing.T) {
	srv, _ := startFakeEndpoint(t, "")
	url := srv.URL
	srv.Close() // nothing listens any more

	cfg := fakeConfig(url)
	var out strings.Builder
	code := run(cfg, strings.NewReader("{\"jsonrpc\":\"2.0\",\"id\":7,\"method\":\"ping\"}\n"), &out)
	if code != 0 {
		t.Fatalf("exit code = %d, want 0 (per-request error, not a crash)", code)
	}
	var resp struct {
		Error struct {
			Code int `json:"code"`
		} `json:"error"`
	}
	if err := json.Unmarshal([]byte(strings.TrimSpace(out.String())), &resp); err != nil {
		t.Fatalf("stdout is not one JSON error line: %q (%v)", out.String(), err)
	}
	if resp.Error.Code != -32603 {
		t.Fatalf("error code = %d, want -32603", resp.Error.Code)
	}
}

func TestHTTPErrorStatusBecomesRPCError(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusUnauthorized)
		_, _ = w.Write([]byte(`{"detail":"Unauthorized"}`))
	}))
	defer srv.Close()

	cfg := fakeConfig(srv.URL)
	var out strings.Builder
	run(cfg, strings.NewReader("{\"jsonrpc\":\"2.0\",\"id\":3,\"method\":\"tools/list\"}\n"), &out)
	if !strings.Contains(out.String(), "HTTP 401") {
		t.Fatalf("stdout = %q, want an HTTP 401 error line", out.String())
	}
}
