package serve

import (
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/bina-solution/digital-office/platform/golib/compiler"
)

// TestTheSwitchOfAnAppThatRunsHere: its line in the office's state and nothing else — and an app that arrives with its
// data, or from a linked office, is refused with nothing written.
func TestTheSwitchOfAnAppThatRunsHere(t *testing.T) {
	repo := t.TempDir()
	schema, err := os.ReadFile(filepath.Join("..", "..", "..", "platform", "schema", "app.schema.json"))
	if err != nil {
		t.Skip("not inside a checkout")
	}
	for rel, body := range map[string]string{
		"platform/schema/app.schema.json": string(schema),
		"apps/sums/app.json":              `{"id":"sums","title":{"he":"ס"},"layer":3,"kind":"service","version":"1.0.0","summary":{"he":"x"},"runtime":{"engine":"static","entry":"core"}}`,
		"apps/sums/core/index.html":       "x",
		"platform.state.yaml":             "schema_version: 1\napps:\n  console: { state: enabled, by: cli }\n",
	} {
		p := filepath.Join(repo, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	h, err := NewNative(repo, "http://127.0.0.1:9", log.New(io.Discard, "", 0), nil, "localhost", func(a *compiler.App) bool { return a.ID == "sums" })
	if err != nil {
		t.Fatal(err)
	}
	s := h.(*server)
	owner := [][2]string{{"X-authentik-username", "owner"}}
	peer := append([][2]string{{"X-DGO-Office", "vps1"}}, owner...)
	state := func() string { b, _ := os.ReadFile(filepath.Join(repo, "platform.state.yaml")); return string(b) }
	before := state()
	for _, c := range []struct {
		what, body string
		headers    [][2]string
		want       int
	}{
		{"a linked office's plain switch", `{}`, peer, http.StatusForbidden},
		{"a linked office's move", `{"restore":{}}`, peer, http.StatusConflict},
		{"a move of the owner's", `{"restore":{}}`, owner, http.StatusConflict},
		{"a body nobody reads", `{"restore":`, owner, http.StatusConflict},
	} {
		a := ask(s, exchange{Method: "POST", Path: "/api/apps/sums/enable", Body: []byte(c.body), ContentType: "application/json", Headers: c.headers})
		if a.Status != c.want || state() != before {
			t.Errorf("%s: %d %s, the state changed: %v", c.what, a.Status, a.Body, state() != before)
		}
	}
	for _, c := range [][2]string{{"enable", "enabled"}, {"disable", "disabled"}} {
		a := ask(s, exchange{Method: "POST", Path: "/api/apps/sums/" + c[0], Body: []byte("{}"), ContentType: "application/json", Headers: owner})
		if a.Status != http.StatusOK || !strings.Contains(state(), "state: "+c[1]) {
			t.Errorf("%s: %d %s\n%s", c[0], a.Status, a.Body, state())
		}
	}
}
