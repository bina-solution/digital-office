package serve

import (
	"encoding/json"
	"fmt"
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
		"apps/other/app.json":             `{"id":"other","title":{"he":"א"},"layer":3,"kind":"service","version":"1.0.0","summary":{"he":"x"}}`,
		"platform.state.yaml":             "schema_version: 1\napps:\n  console: { state: enabled, by: cli }\n  other: { state: enabled, by: cli }\n",
	} {
		p := filepath.Join(repo, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	fell := ""
	h, err := NewNative(repo, "http://127.0.0.1:9", log.New(io.Discard, "", 0), nil, "localhost", func(a *compiler.App) bool { return a.ID == "sums" },
		func(id string) (bool, string) { return id == "console", map[string]string{"sums": fell}[id] })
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
	// what the screen counts as running: an app switched on that this core answers — and its card says 1 of 1, which the
	// screen waits for after «התקן»
	running := func() (n float64, sums, other string) {
		var d struct {
			Counts map[string]float64
			Apps   []struct {
				ID, State      string
				Running, Total int
			}
		}
		if err := json.Unmarshal(ask(s, exchange{Method: "GET", Path: "/api/apps", Headers: owner}).Body, &d); err != nil {
			t.Fatal(err)
		}
		say := map[string]string{}
		for _, a := range d.Apps {
			say[a.ID] = fmt.Sprintf("%s %d/%d", a.State, a.Running, a.Total)
		}
		return d.Counts["running"], say["sums"], say["other"]
	}
	for _, c := range []struct {
		verb, to string
		counts   float64
		sums     string
	}{{"enable", "enabled", 1, "running 1/1"}, {"disable", "disabled", 0, "unknown 0/0"}} {
		a := ask(s, exchange{Method: "POST", Path: "/api/apps/sums/" + c.verb, Body: []byte("{}"), ContentType: "application/json", Headers: owner})
		if a.Status != http.StatusOK || !strings.Contains(state(), "state: "+c.to) {
			t.Errorf("%s: %d %s\n%s", c.verb, a.Status, a.Body, state())
		}
		if n, sums, other := running(); n != c.counts || sums != c.sums || other != "unknown 0/0" {
			t.Errorf("after %s: %v running, sums %q, other %q", c.verb, n, sums, other)
		}
		if c.to != "enabled" {
			continue
		}
		fell = "it did not start: no module named x"
		if n, sums, _ := running(); n != 0 || sums != "stopped 0/1" {
			t.Errorf("fallen: %v running, sums %q", n, sums)
		}
		fell = ""
	}
}

type noneMachine struct{ absentMachine }

func (noneMachine) None() bool { return true }

// TestAnAppWithNothingToRunItSaysSo: where no machine is or will be, an app this core does not run is listed with what
// it lacks — and one it runs lacks nothing, switched off too.
func TestAnAppWithNothingToRunItSaysSo(t *testing.T) {
	repo := t.TempDir()
	schema, err := os.ReadFile(filepath.Join("..", "..", "..", "platform", "schema", "app.schema.json"))
	if err != nil {
		t.Skip("not inside a checkout")
	}
	app := func(id, more string) string {
		return `{"id":"` + id + `","title":{"he":"א"},"layer":3,"kind":"service","version":"1.0.0","summary":{"he":"x"}` + more + `}`
	}
	for rel, body := range map[string]string{
		"platform/schema/app.schema.json": string(schema),
		"apps/sums/app.json":              app("sums", `,"runtime":{"engine":"static","entry":"core"}`),
		"apps/link/app.json":              app("link", `,"compose":"docker-compose.yml"`),
		"apps/boxes/app.json":             app("boxes", `,"compose":"docker-compose.yml"`),
		"platform-base/edge/app.json":     strings.Replace(app("edge", `,"compose":"docker-compose.yml"`), `"layer":3`, `"layer":1`, 1),
		"platform.state.yaml":             "schema_version: 1\napps:\n  link: { state: disabled, by: owner }\n",
	} {
		p := filepath.Join(repo, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	for _, c := range []struct {
		what    string
		machine Machine
		boxes   string
		on      int
	}{{"no machine, and none to come", noneMachine{}, "container-runtime", http.StatusServiceUnavailable},
		{"a machine that may yet come", absentMachine{}, "", http.StatusAccepted}} {
		h, err := NewNative(repo, "http://127.0.0.1:9", log.New(io.Discard, "", 0), c.machine, "localhost",
			func(a *compiler.App) bool { return a.ID == "sums" }, func(id string) (bool, string) { return id == "link", "" })
		if err != nil {
			t.Fatal(err)
		}
		var d struct{ Apps []struct{ ID, Lacks string } }
		if err := json.Unmarshal(ask(h.(*server), exchange{Method: "GET", Path: "/api/apps", Headers: [][2]string{{"X-authentik-username", "owner"}}}).Body, &d); err != nil {
			t.Fatal(err)
		}
		got := map[string]string{}
		for _, a := range d.Apps {
			got[a.ID] = a.Lacks
		}
		if len(got) != 4 || got["boxes"] != c.boxes || got["sums"]+got["link"]+got["edge"] != "" {
			t.Errorf("%s: %v", c.what, got)
		}
		on := ask(h.(*server), exchange{Method: "POST", Path: "/api/apps/boxes/enable", Body: []byte("{}"), ContentType: "application/json",
			Headers: [][2]string{{"X-authentik-username", "owner"}}})
		if state, _ := os.ReadFile(filepath.Join(repo, "platform.state.yaml")); on.Status != c.on || strings.Contains(string(state), "boxes") {
			t.Errorf("%s, switched on anyway: %d %s", c.what, on.Status, on.Body)
		}
	}
}
