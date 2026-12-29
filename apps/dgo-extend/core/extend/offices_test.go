package extend

import (
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/bina-solution/digital-office/apps/dgo-extend/core/link"
	"github.com/bina-solution/digital-office/apps/dgo-extend/core/tunnel"
)

// A phone that joined shows the offices it reaches, what each gives and what it gives them, in the shapes the
// screen reads from an office on a computer (DGO-4040).
func TestAJoinedPhoneShowsItsOffices(t *testing.T) {
	s := newExtend(t, "")
	f := &fakeJoiner{status: map[string]any{"state": "joined", "office": "phone-dana", "fingerprint": "AAAA-BBBB", "joined": map[string]any{"hub": map[string]any{}}},
		records: map[string]map[string]any{"hub": {"label": "Hub", "pair_id": "p1", "paired_at": "2026-12-23T10:00:00Z",
			"identity": map[string]any{"fingerprint": "CCCC-DDDD"}, "tunnel": map[string]any{"slot": 5.0, "door": "wss://link.example.org/carry"}}}}
	s.c.Joiner = f
	given := map[string]bool{}
	s.c.Gives = []Given{{Alias: "phone", Name: "הטלפון", NameEn: "Phone", To: func(o string) bool { return given[o] }}}
	s.c.Give = func(office, alias string, on bool) error { given[office] = on; return nil }
	s.c.Own = func() []map[string]any { return []map[string]any{{"alias": "calc", "title": "מחשבון"}} }
	var catalog map[string]any
	_ = json.Unmarshal([]byte(`{"office":"hub","label":{"he":"הראשית","en":"Main"},"commit":"abc","herd":"Ours","apps":[{"alias":"drive","app":"drive","title":{"he":"הדרייב"},"icon":"folder"},
		{"alias":"machine","app":"machine","title":{"he":"מכונה"},"tile":false}]}`), &catalog) // no tile of its own: not listed, not counted
	hub := link.Office{ID: "hub", First: true, Slot: 5, Door: "wss://link.example.org/carry"}
	s.c.Linked = func() []link.Office { return []link.Office{hub} }

	item := func(path string) map[string]any {
		t.Helper()
		code, out, _ := do(t, s, "GET", path)
		items, _ := out["items"].([]any)
		if code != 200 || len(items) != 1 {
			t.Fatalf("%s: %d %v", path, code, out)
		}
		return items[0].(map[string]any)
	}
	// nothing was measured yet: neither up nor down
	if l := item("/api/link"); l["state"] != "unknown" || l["verdict"].(map[string]any)["ok"] != nil || l["label"] != "Hub" {
		t.Fatalf("a link nobody measured: %v", l)
	}
	hub.Tunnel, hub.Catalog, hub.At = tunnel.Status{Up: true, Handshake: s.now().Unix() - 3}, catalog, s.now().Unix()
	hub.Shared = []map[string]any{{"office": "hp", "label": "המחשב", "apps": []any{map[string]any{"alias": "n8n", "title": map[string]any{"he": "זרימות"}}}}}
	l := item("/api/link")
	apps, shared := l["apps"].([]any), l["shared"].([]any)
	if l["state"] != "up" || l["direction"] != "serve" || l["label"] != "הראשית" || l["label_en"] != "Main" || len(apps) != 1 || apps[0].(map[string]any)["ok"] != true ||
		len(shared) != 1 || shared[0].(map[string]any)["label"] != "המחשב" || len(shared[0].(map[string]any)["apps"].([]any)) != 1 {
		t.Fatalf("a link that is up: %v", l)
	}
	_, out, _ := do(t, s, "GET", "/api/map")
	reached := out["items"].([]any)
	if len(reached) != 2 || reached[1].(map[string]any)["office"] != "hp" || reached[1].(map[string]any)["herd"] != "Ours" || reached[1].(map[string]any)["state"] != "up" {
		t.Fatalf("an office reached through another is on the map: %v", reached)
	}
	m := reached[0].(map[string]any)
	if m["apps"].([]any)[0].(map[string]any)["title"] != "הדרייב" || m["handshake_age_s"] != 3.0 {
		t.Fatalf("the map: %v", m)
	}
	if _, out, _ := do(t, s, "GET", "/api/map"); len(out["home"].(map[string]any)["apps"].([]any)) != 1 || out["home"].(map[string]any)["herd"] != "Ours" {
		t.Fatalf("the phone itself on the map: %v", out["home"])
	}
	p := item("/api/pair")
	if p["office"] != "hub" || p["label"] != "הראשית" || p["direction"] != "use" || p["endpoint"] != "link.example.org" || p["fingerprint"] != "CCCC-DDDD" {
		t.Fatalf("the pair: %v", p)
	}
	hub.Tunnel.Up = false
	if l := item("/api/link"); l["state"] != "down" || l["verdict"].(map[string]any)["why"] == "" {
		t.Fatalf("a link that fell: %v", l)
	}

	// what it gives is its owner's word, one office at a time
	terms := func(body string) (int, string) {
		rec := httptest.NewRecorder()
		s.ServeHTTP(rec, httptest.NewRequest("POST", "/api/pair/terms", strings.NewReader(body)))
		return rec.Code, rec.Body.String()
	}
	if _, out, _ := do(t, s, "GET", "/api/pair/giving"); len(out["apps"].([]any)) != 1 || len(out["only"].(map[string]any)["hub"].([]any)) != 0 {
		t.Fatalf("a phone gives nothing until it is told: %v", out)
	}
	if code, body := terms(`{"office":"hub","give":"some","apps":["phone","drive"]}`); code != 200 || !given["hub"] || len(given) != 1 {
		t.Fatalf("given: %d %s %v", code, body, given)
	}
	if p := item("/api/pair"); p["direction"] != "both" {
		t.Fatalf("the pair of an office that is given something: %v", p)
	}
	if _, out, _ := do(t, s, "GET", "/api/link/gives"); len(out["offices"].(map[string]any)["hub"].([]any)) != 1 {
		t.Fatalf("/api/link/gives: %v", out)
	}
	if code, _ := terms(`{"office":"hub","give":"same"}`); code != 200 || given["hub"] {
		t.Fatalf("«like everyone» is nothing on a phone: %d %v", code, given)
	}
	if code, _ := terms(`{"office":"nobody","give":"all"}`); code != 404 || given["nobody"] {
		t.Fatalf("an office that is not paired: %d", code)
	}
	if code, _ := terms(`{"office":"hub","take":false}`); code != 409 {
		t.Fatalf("a verb a phone does not have: %d", code)
	}

	// the pair ends here, and what that office was given with it
	given["hub"] = true
	if code, _, _ := do(t, s, "DELETE", "/api/pair/hub"); code != 200 || len(f.records) != 0 || given["hub"] {
		t.Fatalf("DELETE /api/pair/hub: %d %v %v", code, f.records, given)
	}
	if code, _, _ := do(t, s, "DELETE", "/api/pair/hub"); code != 404 {
		t.Fatalf("an office that is gone: %d", code)
	}
}
