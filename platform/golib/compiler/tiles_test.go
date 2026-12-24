package compiler

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// A linked office's tiles on an office with no compiler run (DGO-4040): the compiler's own, each to open on its own
// host — the console asks that host whether the person is signed in — and none under the console's origin.
func TestRemoteTilesOpenOnTheirOwnHosts(t *testing.T) {
	root := t.TempDir()
	for path, body := range map[string]string{
		"platform.state.yaml":      "apps:\n  dgo-extend: enabled\n",
		"apps/dgo-extend/app.json": `{"id":"dgo-extend","layer":3,"kind":"service","title":{"he":"הרחבת לשכה"}}`,
	} {
		full := filepath.Join(root, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(full), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(full, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	raw, refused, err := RemoteTiles(root, []byte(`[{"office":"hub","label":{"he":"הראשית","en":"Main"},"link":"hub","address":"10.79.5.1","link_port":9005,
	  "apps":[{"alias":"drive","app":"drive","port":9005,"name":"הדרייב","name_en":"Drive","icon":"folder","group":"קבצים","desc":"","order":10},
	          {"alias":"NOT ONE","port":9005,"name":"x"}]}]`))
	if err != nil {
		t.Fatal(err)
	}
	var tiles []map[string]any
	if err := json.Unmarshal(raw, &tiles); err != nil || len(tiles) != 1 {
		t.Fatalf("%v: %s", err, raw)
	}
	m := tiles[0]
	if m["id"] != "drive.hub" || m["external"] != true || m["host"] != "drive.hub" || m["signed_in"] != "/.dgo/signed-in" || m["enter"] != "/.dgo/enter" || m["proxy"] != nil {
		t.Fatalf("the tile: %s", raw)
	}
	if len(refused) != 1 || !strings.Contains(refused[0], "(hub).apps[1]") {
		t.Fatalf("an app the compiler refuses is said: %v", refused)
	}
	if raw, refused, err := RemoteTiles(root, []byte("[]")); err != nil || len(refused) != 0 || strings.TrimSpace(string(raw)) != "[]" {
		t.Fatalf("nobody linked: %s %v %v", raw, refused, err)
	}
}
