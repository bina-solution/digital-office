package native

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"

	"github.com/bina-solution/digital-office/apps/dgo-extend/core/extend"
	console "github.com/bina-solution/digital-office/platform-base/console/core"
)

// The phone's own «הרחבת הלשכה» (apps/dgo-extend/core/extend) behind the core's console, opened as the Android app
// opens it: its tile's path, the page (DGO-4042). It is here and not in the console's own tests because only the core
// joins the two: a base app imports no app of layer 3 (G9).
func TestTheExtensionOpensOnPairingInsideTheConsole(t *testing.T) {
	root := t.TempDir()
	files(t, root, map[string]string{
		"static/index.html": "<!doctype html><title>shell</title>", "static/install.html": "", "modules.yaml": "",
		"generated/.keep": "", "peers.d/.keep": "",
		"apps/dgo-extend/static/index.html":   "<!doctype html><html><head><title>הרחבת הלשכה</title></head></html>",
		"apps/dgo-extend/static/connect.html": "<!doctype html><title>צימוד</title>",
	})
	vars := map[string]string{"GENERATED_REGISTRY": filepath.Join(root, "generated"),
		"CONSOLE_PEERS_DIR": filepath.Join(root, "peers.d"), "APP_MANAGEMENT_URL": "http://127.0.0.1:9"}
	toTheContainer := 0
	ext := extend.New(extend.Config{Root: root, Label: "הטלפון", Joiner: waitingForAnInvite{}})
	s, err := console.New(console.Config{Static: filepath.Join(root, "static"), Upstream: "http://127.0.0.1:9", Logf: t.Logf,
		Lookup:   func(k string) (string, bool) { v, ok := vars[k]; return v, ok },
		Fallback: http.HandlerFunc(func(http.ResponseWriter, *http.Request) { toTheContainer++ }),
		Doors:    map[string]http.Handler{"dgo-extend": ext}})
	if err != nil {
		t.Fatal(err)
	}
	open := func(path string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", path, nil)
		r.Host = "console.localhost:8080"
		r.Header.Set("Sec-Fetch-Site", "none")
		w := httptest.NewRecorder()
		s.ServeHTTP(w, r)
		return w
	}
	w := open("/a/dgo-extend/")
	loc := w.Header().Get("Location")
	if w.Code != http.StatusFound || loc != "/a/dgo-extend/connect" {
		t.Fatalf("«הרחבת הלשכה» on a phone that waits for an invite = %d → %q, want the pairing screen /a/dgo-extend/connect", w.Code, loc)
	}
	if w = open(loc); w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "צימוד") || toTheContainer != 0 {
		t.Fatalf("following it = %d %q (to the container: %d)", w.Code, w.Body.String(), toTheContainer)
	}
}

// waitingForAnInvite is a phone's join that has neither asked nor joined: «הרחבת הלשכה» opens on pairing.
type waitingForAnInvite struct{}

func (waitingForAnInvite) Status() map[string]any {
	return map[string]any{"state": "off", "joined": map[string]any{}}
}
func (waitingForAnInvite) Again() map[string]any { return map[string]any{} }
func (waitingForAnInvite) Take(context.Context, string, string) (map[string]any, int, error) {
	return nil, http.StatusConflict, errors.New("not in this test")
}
func (waitingForAnInvite) Drop() map[string]any { return map[string]any{} }
func (waitingForAnInvite) Records() (map[string]map[string]any, map[string]string, error) {
	return nil, nil, nil
}
func (waitingForAnInvite) Forget(string) (int, error) { return http.StatusNotFound, nil }
