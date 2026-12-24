package phone

import (
	"context"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func giving(t *testing.T, peers ...Peer) (*Door, string) {
	t.Helper()
	file := filepath.Join(t.TempDir(), "given.json")
	d := New(Config{Socket: filepath.Join(t.TempDir(), "none.sock"), Grants: file,
		Log:    filepath.Join(t.TempDir(), "log.jsonl"),
		Paired: func() []Peer { return peers },
		Links:  func() map[string]any { return map[string]any{"vps1": map[string]any{"up": true}} }})
	return d, file
}

func TestAPhoneIsGivenOnlyToAnOfficeItsOwnerNames(t *testing.T) {
	d, file := giving(t, Peer{Office: "vps1", Label: "The hub"}, Peer{Office: "hp-laptop", Label: "HP"})
	if d.Given("vps1") || d.Given("hp-laptop") {
		t.Fatal("a phone that was given to nobody is given")
	}
	w := call(d, http.MethodGet, "/api/give", "")
	rows, _ := fields(t, w)["offices"].([]any)
	if w.Code != 200 || len(rows) != 2 {
		t.Fatalf("the offices this phone joined: %d %s", w.Code, w.Body.String())
	}
	first, _ := rows[0].(map[string]any)
	second, _ := rows[1].(map[string]any)
	if first["office"] != "hp-laptop" || first["given"] != false || second["office"] != "vps1" || second["link"] == nil {
		t.Fatalf("the rows: %v", rows)
	}

	w = call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":true}`)
	if w.Code != 200 || !d.Given("vps1") || d.Given("hp-laptop") {
		t.Fatalf("giving the phone to vps1: %d %s", w.Code, w.Body.String())
	}
	if raw, err := os.ReadFile(file); err != nil || !strings.Contains(string(raw), `"vps1"`) {
		t.Fatalf("the decision is not on disk: %v %s", err, raw)
	}
	if st, err := os.Stat(file); err != nil || st.Mode().Perm() != 0o600 {
		t.Fatalf("the file of what the phone gives is readable by more than its owner: %v %v", st.Mode(), err)
	}
	// a second door on the same file reads the same decision: the phone restarted
	again := New(Config{Grants: file})
	if !again.Given("vps1") {
		t.Fatal("the decision did not outlive the door")
	}
	// the act is in the log, with who took it
	w = call(d, http.MethodGet, "/api/log?limit=5", "")
	if !strings.Contains(w.Body.String(), `"op":"give"`) || !strings.Contains(w.Body.String(), "vps1 on") {
		t.Fatalf("the log does not say the phone was given: %s", w.Body.String())
	}

	w = call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":false}`)
	if w.Code != 200 || d.Given("vps1") {
		t.Fatalf("taking the phone back: %d %s", w.Code, w.Body.String())
	}
}

func TestWhatIsNotADecisionIsRefused(t *testing.T) {
	d, _ := giving(t, Peer{Office: "vps1"})
	for _, body := range []string{`{"office":"vps1"}`, `{"office":"vps1","on":"yes"}`, `{"office":"elsewhere","on":true}`, `{"on":true}`} {
		if w := call(d, http.MethodPost, "/api/give", body); w.Code != http.StatusBadRequest {
			t.Errorf("%s: %d %s", body, w.Code, w.Body.String())
		}
	}
	if d.Given("vps1") || d.Given("elsewhere") {
		t.Fatal("a refused request gave the phone")
	}
	// an office that is gone can still be taken out of the file
	if w := call(d, http.MethodPost, "/api/give", `{"office":"elsewhere","on":false}`); w.Code != 200 {
		t.Fatalf("taking back from an office that is gone: %d %s", w.Code, w.Body.String())
	}
}

func TestAnOfficeThatHoldsThePhoneCannotGiveItOn(t *testing.T) {
	d, _ := giving(t, Peer{Office: "vps1"}, Peer{Office: "hp-laptop"})
	if w := call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":true}`); w.Code != 200 {
		t.Fatal(w.Body.String())
	}
	w := call(d, http.MethodPost, "/api/give", `{"office":"hp-laptop","on":true}`, "X-Dgo-Office", "vps1")
	if w.Code != http.StatusForbidden || d.Given("hp-laptop") {
		t.Fatalf("over a link the phone was given on: %d %s", w.Code, w.Body.String())
	}
	w = call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":false}`, "X-Dgo-Office", "vps1")
	if w.Code != http.StatusForbidden || !d.Given("vps1") {
		t.Fatalf("over a link a decision was changed: %d %s", w.Code, w.Body.String())
	}
	// …and it does not learn who else holds it
	w = call(d, http.MethodGet, "/api/give", "", "X-Dgo-Office", "vps1")
	if rows, _ := fields(t, w)["offices"].([]any); w.Code != 200 || len(rows) != 0 || strings.Contains(w.Body.String(), "hp-laptop") {
		t.Fatalf("over a link the list was read: %s", w.Body.String())
	}
}

func TestAFileThatDoesNotReadGivesNothing(t *testing.T) {
	d, file := giving(t, Peer{Office: "vps1"})
	if err := os.WriteFile(file, []byte(`{"offices": ["vps1"]`), 0o600); err != nil {
		t.Fatal(err)
	}
	if d.Given("vps1") {
		t.Fatal("a file that does not read gave the phone")
	}
	w := call(d, http.MethodGet, "/api/give", "")
	if say, _ := fields(t, w)["error"].(string); say == "" {
		t.Fatalf("the page is not told the file does not read: %s", w.Body.String())
	}
	// The owner's decision is always takeable — a phone whose file a power loss cut must not stay undecidable —
	// and what was in the file is kept beside it, never written over.
	if w := call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":false}`); w.Code != 200 || d.Given("vps1") {
		t.Fatalf("the owner could not take the phone back from a file that does not read: %d %s", w.Code, w.Body.String())
	}
	if kept, err := os.ReadFile(file + ".unreadable"); err != nil || string(kept) != `{"offices": ["vps1"]` {
		t.Fatalf("what the file held was not kept: %q %v", kept, err)
	}
	if w := call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":true}`); w.Code != 200 || !d.Given("vps1") {
		t.Fatalf("the owner's decision was not saved: %d %s", w.Code, w.Body.String())
	}
	if _, err := os.Stat(file + ".part"); err == nil {
		t.Fatal("the half-written file was left")
	}
}

// An office that holds the phone acts from afar: the app is told so (it refuses its own screens to such an act),
// and that office reads its own acts only — not whom the others wrote to, nor who else holds the phone. Found by
// the second reader, 2026-12-18: two taps from afar on the phone's own «לתת שליטה» gave it to a third office.
func TestAnOfficeThatHoldsThePhoneActsFromAfarAndReadsItsOwnActsOnly(t *testing.T) {
	d, _ := giving(t, Peer{Office: "vps1"}, Peer{Office: "hp-laptop"})
	var asked []map[string]any
	d.ask = func(_ context.Context, req map[string]any) (map[string]any, []byte, error) {
		asked = append(asked, req)
		return map[string]any{"ok": true}, nil, nil
	}
	call(d, http.MethodPost, "/api/give", `{"office":"vps1","on":true}`, "X-authentik-username", "owner")
	call(d, http.MethodPost, "/api/input", `{"action":"tap","x":1,"y":2}`, "X-authentik-username", "owner")
	call(d, http.MethodPost, "/api/input", `{"action":"tap","x":3,"y":4}`, "X-Dgo-Office", "vps1")
	call(d, http.MethodPost, "/api/input", `{"action":"tap","x":5,"y":6}`, "X-Dgo-Office", "hp-laptop")
	if len(asked) != 3 || asked[0]["far"] != nil || asked[1]["far"] != true || asked[2]["far"] != true {
		t.Fatalf("the app was not told which acts come from afar: %v", asked)
	}
	rows := func(hdr ...string) []any {
		w := call(d, http.MethodGet, "/api/log?limit=50", "", hdr...)
		out, _ := fields(t, w)["log"].([]any)
		return out
	}
	if all := rows("X-authentik-username", "owner"); len(all) != 4 {
		t.Fatalf("the owner reads every act, and read %d: %v", len(all), all)
	}
	mine := rows("X-Dgo-Office", "vps1")
	if len(mine) != 1 {
		t.Fatalf("an office reads its own acts only, and read %v", mine)
	}
	if row, _ := mine[0].(map[string]any); row["who"] != "vps1" || row["what"] != "3,4" {
		t.Fatalf("the row is not that office's own: %v", mine[0])
	}
}

func TestTheTileIsTheManifests(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "apps", "phone"), 0o755); err != nil {
		t.Fatal(err)
	}
	manifest := `{"id":"phone","title":{"he":"הטלפון","en":"Phone"},"routing":[{"host":"phone","module":{"group":"ניהול הלשכה","icon":"phone","desc":"הודעות","order":11}}]}`
	if err := os.WriteFile(filepath.Join(root, "apps", "phone", "app.json"), []byte(manifest), 0o644); err != nil {
		t.Fatal(err)
	}
	tile, err := TileOf(root)
	if err != nil || tile.Title["en"] != "Phone" || tile.Icon != "phone" || tile.Order != 11 || tile.Group != "ניהול הלשכה" {
		t.Fatalf("the tile: %+v %v", tile, err)
	}
	if _, err := TileOf(t.TempDir()); err == nil {
		t.Fatal("a root with no phone app drew a tile")
	}
}
