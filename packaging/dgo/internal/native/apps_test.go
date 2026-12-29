package native

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/bina-solution/digital-office/platform/golib/compiler"
	"github.com/bina-solution/digital-office/platform/golib/run"
)

// TestAppsThatRunHere: the doors are the manifests' — an app this core has the engine for, at its tile's address, behind
// the office's own switch; one whose engine or folder is not here, or whose door is the core's own, gets none.
func TestAppsThatRunHere(t *testing.T) {
	root := t.TempDir()
	write := func(rel, body string) {
		p := filepath.Join(root, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	app := func(id, alias, runtime string) {
		write("apps/"+id+"/app.json", `{"id":"`+id+`","title":{"he":"`+id+`"},"layer":3,"kind":"service","version":"1.0.0","summary":{"he":"x"},
			"runtime":`+runtime+`,"routing":[{"host":"`+id+`","port":80,"module":{"id":"`+id+`","name":"`+id+`","icon":"grid","group":"g","alias":"`+alias+`","url":"http://x"}}]}`)
	}
	app("sums", "calc", `{"engine":"static","entry":"core/static"}`)
	write("apps/sums/core/static/index.html", "the page")
	app("engineless", "engineless", `{"engine":"js","entry":"core/x.mjs","port":1}`)
	write("apps/engineless/core/x.mjs", "")
	app("hours", "hours", `{"engine":"python","entry":"core/x.py","port":1}`)
	write("apps/hours/core/x.py", "")
	app("folderless", "folderless", `{"engine":"static","entry":"core/static"}`)
	app("phone", "phone", `{"engine":"static","entry":"core/static"}`)
	write("apps/phone/core/static/index.html", "not the core's own")
	state := func(sums string) {
		write("platform.state.yaml", "schema_version: 1\napps:\n  sums: { state: "+sums+", by: owner }\n")
		at := time.Now().Add(time.Duration(len(sums)) * time.Second) // a filesystem's clock may not tell two writes apart
		if err := os.Chtimes(filepath.Join(root, "platform.state.yaml"), at, at); err != nil {
			t.Fatal(err)
		}
	}
	state("disabled")
	for _, c := range []struct {
		o    Options
		want string
	}{
		{Options{}, "apps phone\napps sums\n"},
		{Options{Python: "/on/the/phone/python"}, "apps hours\napps phone\napps sums\n"},
		{Options{JS: "/on/the/phone/node"}, "apps engineless\napps phone\napps sums\n"},
	} {
		var got strings.Builder
		if err := List(root, c.o, &got); err != nil || got.String() != c.want {
			t.Errorf("the apps this core runs itself, with %+v: %q, %v", c.o, got.String(), err)
		}
	}
	var cards strings.Builder
	if err := Cards(root, &cards); err != nil {
		t.Fatal(err)
	}
	for _, l := range strings.Split(strings.TrimSpace(cards.String()), "\n") {
		f := strings.SplitN(l, " ", 3)
		var card map[string]any
		if err := json.Unmarshal([]byte(f[2]), &card); err != nil || f[0] != "apps" && f[0] != "platform-base" || card["id"] != f[1] {
			t.Errorf("a card: %q, %v", l, err)
		}
		if f[1] == "sums" && (strings.Contains(f[2], "alias") || strings.Contains(f[2], "runtime") || !strings.Contains(f[2], `"version"`)) {
			t.Errorf("the card says more than the app's name, use, version and icon: %s", f[2])
		}
	}
	own := t.TempDir()
	r, err := run.New(run.Config{Dir: filepath.Join(own, "run"), Data: filepath.Join(own, "apps")})
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	mine := http.NotFoundHandler()
	doors := map[string]http.Handler{"phone": mine}
	appDoors(root, r, doors, t.Logf)
	if len(doors) != 2 || doors["calc"] == nil {
		t.Fatalf("the doors: %v", doors)
	}
	if _, taken := doors["phone"].(*appDoor); taken {
		t.Error("the core's own door was replaced")
	}
	d := doors["calc"].(*appDoor)
	ask := func() (int, string) {
		w := httptest.NewRecorder()
		d.ServeHTTP(w, httptest.NewRequest("GET", "/", nil))
		return w.Code, w.Body.String()
	}
	if code, _ := ask(); code != http.StatusNotFound || !d.Off() {
		t.Errorf("switched off, it answered %d", code)
	}
	state("enabled")
	if code, body := ask(); code != http.StatusOK || body != "the page" || d.Off() {
		t.Errorf("switched on, it answered %d %q", code, body)
	}
	tiles := d.Tiles()
	if len(tiles) != 1 {
		t.Fatalf("its tiles: %v", tiles)
	}
	id, _ := tiles[0].Get("id")
	if embed, _ := tiles[0].Get("embed"); embed != "/a/calc/" || id != "sums" {
		t.Errorf("its tile: %v at %v", id, embed)
	}
}

// TestDataInTheMachine: an app that ran in the phone's machine and keeps data there stays the machine's when an APK brings
// its engine; one that keeps none, one switched on by the owner, and every app of a phone with no machine run here.
func TestDataInTheMachine(t *testing.T) {
	root := t.TempDir()
	for name, body := range map[string]string{
		"platform.state.yaml": "schema_version: 1\napps:\n  hours: { state: enabled, by: machine }\n  sums: { enabled: true }\n",
		"apps/hours/app.json": `{"id":"hours","title":{"he":"x"},"layer":3,"kind":"service","version":"1.0.0","summary":{"he":"x"},
			"data":{"volumes":[],"paths":["data/hours"],"on_uninstall":"keep"},"runtime":{"engine":"python","entry":"core/x.py","port":1}}`,
		"apps/hours/core/x.py": "",
		"apps/sums/app.json": `{"id":"sums","title":{"he":"x"},"layer":3,"kind":"service","version":"1.0.0","summary":{"he":"x"},
			"runtime":{"engine":"static","entry":"core/static"}}`,
		"apps/sums/core/static/index.html": "x",
	} {
		p := filepath.Join(root, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	cat, err := compiler.LoadCatalog(root)
	if err != nil {
		t.Fatal(err)
	}
	has := func(string) bool { return true }
	for _, c := range []struct {
		app     string
		by      any
		machine string
		here    bool
	}{
		{"hours", "machine", "", false}, {"hours", "machine", "none", true}, {"hours", "owner", "", true}, {"hours", nil, "", true},
		{"sums", "machine", "", true},
	} {
		t.Setenv("DGO_MACHINE", c.machine)
		if got := mine(cat.Apps[c.app], c.by, has) != nil; got != c.here {
			t.Errorf("%s, switched by %v, the machine %q: here %v, want %v", c.app, c.by, c.machine, got, c.here)
		}
	}
	if by := switchedBy(root); by["hours"] != "machine" || by["sums"] != nil {
		t.Errorf("who switched them: %v", by)
	}
}
