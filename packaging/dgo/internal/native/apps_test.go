package native

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"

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
