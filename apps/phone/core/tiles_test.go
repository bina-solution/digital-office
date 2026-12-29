package phone

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func tiled(t *testing.T, dir string, answers bool) *server {
	s := New(Config{Grants: filepath.Join(dir, "given.json"), Logf: t.Logf})
	s.ask = func(context.Context, map[string]any) (map[string]any, []byte, error) {
		if !answers {
			return nil, nil, context.DeadlineExceeded
		}
		return map[string]any{"ok": true, "apps": []any{
			map[string]any{"name": "YT Music", "package": "com.google.android.apps.youtube.music"},
			map[string]any{"name": "\u200fmax\u200f", "package": "com.ideomobile.leumicard"}}}, nil, nil
	}
	return s
}

func settled(t *testing.T, s *server, want string) {
	t.Helper()
	got := ""
	for end := time.Now().Add(3 * time.Second); time.Now().Before(end); time.Sleep(5 * time.Millisecond) {
		var ids []string
		for _, x := range s.Tiles() {
			ids = append(ids, x.Alias()+"="+x.He)
		}
		if got = strings.Join(ids, " "); got == want {
			return
		}
	}
	t.Fatalf("the tiles are %q, want %q", got, want)
}

func said(t *testing.T, h http.Handler, method, path, body, office string) (int, map[string]any) {
	t.Helper()
	r := httptest.NewRequest(method, path, strings.NewReader(body))
	if office != "" {
		r.Header.Set("X-Dgo-Office", office)
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	var out map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &out)
	return w.Code, out
}

func TestTilesAreWhatIsInstalledAndWhatTheOwnerAdded(t *testing.T) {
	dir := t.TempDir()
	s := tiled(t, dir, true)
	settled(t, s, "phone-music=מיוזיק")
	if code, _ := said(t, s, "POST", "/api/tiles", `{"package":"com.ideomobile.leumicard","on":true}`, "vps1"); code != 403 {
		t.Fatalf("an office over the link added a tile: %d", code)
	}
	if code, out := said(t, s, "POST", "/api/tiles", `{"package":"com.ideomobile.leumicard","on":true}`, ""); code != 200 {
		t.Fatalf("the owner's addition: %d %v", code, out)
	}
	both := "phone-music=מיוזיק phone-com-ideomobile-leumicard=max"
	settled(t, s, both)
	if code, _ := said(t, s, "POST", "/api/tiles", `{"package":"com.not.here","on":true}`, ""); code == 200 {
		t.Fatal("an app the phone has not was added")
	}
	// started again, and the phone's app does not answer yet: the same list, not an empty one
	again := tiled(t, dir, false)
	settled(t, again, both)
	if code, _ := said(t, again, "POST", "/api/tiles", `{"package":"com.ideomobile.leumicard","on":false}`, ""); code != 200 {
		t.Fatal("not taken back")
	}
	settled(t, again, "phone-music=מיוזיק")
}

func TestATileIsThePhoneOpenedAsOneApp(t *testing.T) {
	s := tiled(t, t.TempDir(), true)
	settled(t, s, "phone-music=מיוזיק")
	_, out := said(t, s.For(s.Tiles()[0]), "GET", "/api/tile", "", "vps1")
	if got, _ := out["tile"].(map[string]any); got["package"] != "com.google.android.apps.youtube.music" {
		t.Fatalf("the tile says %v", out)
	}
	if _, out := said(t, s, "GET", "/api/tile", "", "vps1"); out["tile"] != nil {
		t.Fatalf("the phone itself says it is a tile: %v", out)
	}
}

func TestATilesNameFitsAnAlias(t *testing.T) {
	for _, pkg := range []string{"com.google.android.apps.docs.editors.sheets", "com.keshet.mako.VOD", "a.b"} {
		if a := (AppTile{ID: tileID(pkg)}).Alias(); len(a) > 31 || strings.HasSuffix(a, "-") || strings.ToLower(a) != a {
			t.Errorf("%s → %s", pkg, a)
		}
	}
}
