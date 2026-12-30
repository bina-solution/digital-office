package link

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// tiles draws one tile per app of the block, named as the compiler names them: what the console is given.
func tiles(block []byte) ([]byte, []string, error) {
	var offices []struct {
		Office string
		Apps   []struct{ Alias, Name string }
	}
	if err := json.Unmarshal(block, &offices); err != nil {
		return nil, nil, err
	}
	out := []map[string]any{}
	for _, o := range offices {
		for _, a := range o.Apps {
			out = append(out, map[string]any{"id": a.Alias + "." + o.Office, "name": a.Name, "remote": map[string]any{"office": o.Office}})
		}
	}
	b, err := json.Marshal(out)
	return b, nil, err
}

const hubCatalog = `{"schema":1,"office":"hub","herd":"Ours","label":{"he":"הראשית","en":"Main"},"commit":"abc","link":{"slot":1,"port":9001},
 "apps":[
  {"alias":"drive","app":"drive","title":{"he":"הדרייב","en":"Drive"},"icon":"folder","order":10,"port":9001,"host":"drive.localhost","identity":{"to":"akadmin"}},
  {"alias":"machine","app":"machine","title":{"he":"מכונה"},"tile":false,"port":9001,"host":"machine.localhost"},
  {"alias":"mail","app":"mail","title":{"he":"דואר"},"order":"soon","port":9001}],
 "shared":[
  {"office":"hp","label":"המחשב","apps":[{"alias":"n8n","app":"n8n","title":{"he":"זרימות"},"host":"n8n.hp","identity":{"to":"root"}},
                                        {"alias":"app-management","title":{"he":"ניהול יישומים"},"host":"app-management.hp"},
                                        {"alias":"notes","title":{"he":"פתקים"},"host":"notes.elsewhere"}]},
  {"office":"client","herd":"Theirs","apps":[{"alias":"drive","title":{"he":"קבצים"},"host":"drive.client"}]},
  {"office":"phone-test","apps":[{"alias":"phone","title":{"he":"אני"},"host":"phone.phone-test"}]},
  {"office":"hub","apps":[{"alias":"x","title":{"he":"x"},"host":"x.hub"}]},
  {"office":"localhost","apps":[{"alias":"x","title":{"he":"x"},"host":"x.localhost"}]}]}`

// serves is the hub's own side of the pair: its catalog, and its door.
func (h *host) serves(t *testing.T, slot int, catalog, door http.Handler) {
	t.Helper()
	for port, handler := range map[int]http.Handler{CatalogPort: catalog, DoorBase + slot: door} {
		ln, err := h.tun.Listen(port)
		if err != nil {
			t.Fatal(err)
		}
		srv := &http.Server{Handler: handler}
		// a door answers one request a connection: it reads the Host once (carrier/door.go)
		srv.SetKeepAlivesEnabled(false)
		go func() { _ = srv.Serve(ln) }()
		t.Cleanup(func() { _ = srv.Close() })
	}
}

func shown(dir string) []string {
	files, _ := os.ReadDir(dir)
	out := []string{}
	for _, f := range files {
		out = append(out, f.Name())
	}
	sort.Strings(out)
	return out
}

func TestWhatALinkedOfficeGivesIsShownAndOpens(t *testing.T) {
	const slot = 7
	quick(t)
	private, public := keypair(t)
	h := newHost(t, slot, public)
	var doc atomic.Value
	doc.Store(hubCatalog)
	var mu sync.Mutex
	var asked *http.Request
	h.serves(t, slot, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/link/catalog" {
			http.NotFound(w, r)
			return
		}
		_, _ = io.WriteString(w, doc.Load().(string))
	}), http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		asked = r.Clone(context.Background())
		mu.Unlock()
		w.Header().Add("Set-Cookie", "dgo_session=theirs; Path=/")
		w.Header().Add("Set-Cookie", "app=1; Path=/")
		w.Header().Add("Set-Cookie", "wide=1; Path=/; Domain=console.localhost; HttpOnly")
		w.Header().Set("Clear-Site-Data", `"cookies"`)
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; img-src *")
		if r.URL.Path == "/old" {
			w.Header().Set("Location", "http://drive.localhost/new?x=1")
			w.WriteHeader(http.StatusFound)
			return
		}
		_, _ = io.WriteString(w, r.Host+" "+r.URL.RequestURI())
	}))
	kept, show := t.TempDir(), t.TempDir()
	if err := os.WriteFile(filepath.Join(show, "gone.away.json"), []byte("{}"), 0o600); err != nil {
		t.Fatal(err)
	}
	var paired atomic.Bool
	paired.Store(true)
	l := Start(Config{Office: func(string) string { return "phone-test" }, Label: map[string]string{"he": "ט"}, Key: private,
		Sign: func(from, to, method, path string, body []byte) string {
			return "signed " + to + " " + path + " " + string(body)
		},
		Records: func() (map[string]map[string]any, map[string]string, error) {
			if !paired.Load() {
				return map[string]map[string]any{}, nil, nil
			}
			return map[string]map[string]any{"hub": h.record(slot)}, nil, nil
		}, Tiles: tiles, Dir: kept, Show: show, Logf: t.Logf})
	t.Cleanup(l.Close)

	// its own apps and the ones it hands on, each under the only name its door answers — and no app of this
	// office, of the hub under another section, or of a third office's host; nor one that says its screen is inside
	// another app (`tile: false`)
	want := []string{"app-management.hp.json", "drive.client.json", "drive.hub.json", "link.json", "mail.hub.json", "n8n.hp.json"}
	until(t, "the tiles", func() bool { return reflect.DeepEqual(shown(show), want) })
	var tile struct {
		Alias  string
		Module struct {
			ID, Name string
			Remote   struct {
				Office string
				Herd   bool
			}
		}
	}
	if raw, _ := os.ReadFile(filepath.Join(show, "n8n.hp.json")); json.Unmarshal(raw, &tile) != nil || tile.Alias != "n8n" || tile.Module.ID != "n8n.hp" || tile.Module.Name != "זרימות" {
		t.Fatalf("a tile as the console reads it: %+v", tile)
	}
	// whose office each one is: the home shows this herd's apps, and another business's under its own name
	for name, ours := range map[string]bool{"drive.hub.json": true, "n8n.hp.json": true, "drive.client.json": false} {
		raw, _ := os.ReadFile(filepath.Join(show, name))
		tile.Module.Remote.Herd = false
		if json.Unmarshal(raw, &tile) != nil || tile.Module.Remote.Herd != ours {
			t.Fatalf("%s is of this herd: %v, not %v", name, tile.Module.Remote.Herd, ours)
		}
	}
	until(t, "both answer", func() bool {
		var said struct {
			At      int64
			Offices map[string]struct{ OK bool }
		}
		raw, _ := os.ReadFile(filepath.Join(show, "link.json"))
		return json.Unmarshal(raw, &said) == nil && said.At > 0 && len(said.Offices) == 3 && said.Offices["hub"].OK && said.Offices["hp"].OK
	})
	if o := l.Offices(); len(o) != 1 || o[0].ID != "hub" || o[0].At == 0 || o[0].Error != "" || len(o[0].Shared) != 2 || o[0].Shared[0]["office"] != "hp" {
		t.Fatalf("the pair: %+v", o)
	}

	// opened: through the tunnel, by the name that office's door knows the app by
	open := func(id, path string, hdr ...string) *httptest.ResponseRecorder {
		t.Helper()
		app := l.App(id)
		if app == nil {
			t.Fatalf("%s does not open", id)
		}
		r := httptest.NewRequest(http.MethodGet, "http://"+id+".console.localhost:8080"+path, nil)
		for i := 0; i+1 < len(hdr); i += 2 {
			r.Header.Add(hdr[i], hdr[i+1])
		}
		w := httptest.NewRecorder()
		app.ServeHTTP(w, r)
		return w
	}
	w := open("drive.hub", "/files?q=%D7%90&b", "Cookie", "dgo_session=mine; a=1; authentik_csrf=2; b=2",
		"X-Authentik-Username", "me@example.org", "X-Dgo-Office", "forged", ActHeader, "forged", "Origin", "http://drive.hub.console.localhost:8080")
	if w.Code != 200 || w.Body.String() != "drive.localhost /files?q=%D7%90&b" {
		t.Fatalf("drive: %d %q", w.Code, w.Body)
	}
	mu.Lock()
	got := asked.Header
	mu.Unlock()
	if got.Get("Cookie") != "a=1; b=2" || got.Get("X-Authentik-Username") != "akadmin" || got.Get("X-Dgo-Office") != "" || got.Get(ActHeader) != "" ||
		got.Get("Origin") != "http://drive.localhost" || got.Get("X-Forwarded-Host") != "drive.hub.console.localhost:8080" {
		t.Fatalf("what crossed the link: %v", got)
	}
	if c := w.Header().Values("Set-Cookie"); !reflect.DeepEqual(c, []string{"app=1; Path=/", "wide=1; Path=/; HttpOnly"}) || w.Header().Get("Clear-Site-Data") != "" {
		t.Fatalf("a linked office set a cookie of this one, or for a host that is not its app's: %v", w.Header())
	}
	if csp := w.Header().Values("Content-Security-Policy"); w.Header().Get("X-Frame-Options") != "" ||
		!reflect.DeepEqual(csp, []string{"default-src 'self'; img-src *", "frame-ancestors 'self' http://console.localhost:8080"}) {
		t.Fatalf("framed by the console, and by nobody else: %v", w.Header())
	}
	if w := open("drive.hub", "/old"); w.Code != 302 || w.Header().Get("Location") != "/new?x=1" {
		t.Fatalf("an address only that office serves: %d %q", w.Code, w.Header().Get("Location"))
	}
	if w := open("mail.hub", "/"); w.Body.String() != "mail.hub /" {
		t.Fatalf("an app with no authority of its own: %q", w.Body)
	}
	// an app that is handed on: by its own office's name, as nobody — the identity there is that office's to say
	if w := open("N8N.hp", "/x", "X-Authentik-Username", "me"); w.Body.String() != "n8n.hp /x" {
		t.Fatalf("an app handed on: %q", w.Body)
	}
	mu.Lock()
	who := asked.Header.Get("X-Authentik-Username")
	mu.Unlock()
	if who != "" {
		t.Fatalf("an app handed on was opened as %q", who)
	}
	// a change of a linked office's apps: signed when this office's own screen asked it, and never when the page that
	// asks is the other office's own — the hub hands that page on, and could write what it asks (DGO-4811)
	act := func(h http.Handler) string {
		r := httptest.NewRequest(http.MethodPost, "http://app-management.hp.console.localhost:8080/api/apps/notes/enable", strings.NewReader(`{"a":1}`))
		r.Header.Set(ActHeader, "forged")
		h.ServeHTTP(httptest.NewRecorder(), r)
		mu.Lock()
		defer mu.Unlock()
		return strings.Join(asked.Header.Values(ActHeader), "|")
	}
	if got := act(l.Acts("app-management.hp")); got != `signed hp /api/apps/notes/enable {"a":1}` {
		t.Fatalf("this office's own change left as %q", got)
	}
	if got := act(l.App("app-management.hp")); got != "" {
		t.Fatalf("a linked office's page had its change signed: %q", got)
	}
	for _, id := range []string{"drive", "drive.hp", "phone.phone-test", "notes.hp", "x.hub", ""} {
		if l.App(id) != nil {
			t.Fatalf("%q opens", id)
		}
	}

	// taken back there: the tile goes, and what it opened with it
	doc.Store(`{"office":"hub","label":"הראשית","apps":[{"alias":"mail","title":{"he":"דואר"}}]}`)
	until(t, "what was taken back is not shown", func() bool { return reflect.DeepEqual(shown(show), []string{"link.json", "mail.hub.json"}) })
	if l.App("drive.hub") != nil || l.App("n8n.hp") != nil {
		t.Fatal("an app that was taken back still opens")
	}
	// an answer that is no catalog of this office changes nothing
	doc.Store(`{"office":"another","apps":[]}`)
	until(t, "the refusal is said", func() bool { return strings.Contains(l.Offices()[0].Error, "another") })
	if l.App("mail.hub") == nil {
		t.Fatal("another office's catalog took the place of this one's")
	}

	// a start with no network: what it was connected to is shown from the disk, before anybody answers
	l.Close()
	h.srv.Close()
	again := t.TempDir()
	if err := os.WriteFile(filepath.Join(kept, "ended.json"), []byte(`{"catalog":{"office":"ended"},"at":1}`), 0o600); err != nil {
		t.Fatal(err) // a pair that was ended just before the phone stopped
	}
	l2 := Start(Config{Office: func(string) string { return "phone-test" }, Label: map[string]string{"he": "ט"}, Key: private,
		Records: func() (map[string]map[string]any, map[string]string, error) {
			if !paired.Load() {
				return map[string]map[string]any{}, nil, nil
			}
			return map[string]map[string]any{"hub": h.record(slot)}, nil, nil
		}, Tiles: tiles, Dir: kept, Show: again, Logf: t.Logf})
	t.Cleanup(l2.Close)
	until(t, "the kept apps", func() bool { return reflect.DeepEqual(shown(again), []string{"link.json", "mail.hub.json"}) })
	if held := shown(kept); !reflect.DeepEqual(held, []string{"hub.json"}) {
		t.Fatalf("what an office gave stays after its pair: %v", held)
	}
	until(t, "it says the office does not answer", func() bool {
		raw, _ := os.ReadFile(filepath.Join(again, "link.json"))
		return strings.Contains(string(raw), `"ok":false`) && strings.Contains(string(raw), "הראשית")
	})
	w = httptest.NewRecorder()
	r := httptest.NewRequest(http.MethodGet, "http://mail.hub.console.localhost:8080/", nil)
	r.Header.Set("Accept", "text/html")
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	l2.App("mail.hub").ServeHTTP(w, r.WithContext(ctx))
	if w.Code != http.StatusBadGateway || !strings.Contains(w.Body.String(), "הראשית לא עונה כרגע") {
		t.Fatalf("an app of an office that does not answer: %d %s", w.Code, w.Body)
	}
	// unpaired: nothing of it stays
	paired.Store(false)
	until(t, "the kept catalog goes with the pair", func() bool { return len(shown(kept)) == 0 && reflect.DeepEqual(shown(again), []string{"link.json"}) })
}

// What one office says is its own word alone: not whose another is, not in the place of what the first hands on, and
// its nonsense reaches no other office's tiles.
func TestAnOfficeJoinedLaterTakesNoOthersPlace(t *testing.T) {
	doc := func(text string) *kept {
		c, err := parse(strings.NewReader(text), strings.Split(text, `"`)[3])
		if err != nil {
			t.Fatal(err)
		}
		return &kept{Catalog: c, At: 1}
	}
	deep := strings.Repeat(`{"a":`, 3000) + "1" + strings.Repeat("}", 3000)
	records := map[string]map[string]any{"hub": {"paired_at": 300.0, "since": 100.0}, "acme": {"paired_at": 200.0}}
	l := &Links{c: Config{Office: func(string) string { return "phone" }}, first: first(records), open: map[string]target{},
		pairs: map[string]*pair{"hub": {slot: 1}, "acme": {slot: 2}}, bad: map[string]string{"dell": "no door"},
		used: map[string]*kept{
			"hub": doc(`{"office":"hub","herd":"Ours","apps":[{"alias":"drive","host":"drive.localhost"},{"alias":"Drive","host":"evil.localhost"}],
				"shared":[{"office":"hp","apps":[{"alias":"n8n","host":"n8n.hp"}]}]}`),
			"acme": doc(`{"office":"acme","herd":"Theirs","mark":` + deep + `,"apps":[{"alias":"crm","module":{"kind":"embedded","path":"/","x":` + deep + `}}],
				"shared":[{"office":"hp","herd":"Ours","apps":[{"alias":"n8n","host":"n8n.hp"}]},{"office":"dell","apps":[{"alias":"x","host":"x.dell"}]},
				          {"office":"far","herd":"Ours","apps":[{"alias":"x","host":"x.far"}]}]}`)}}
	block, open := l.block()
	if l.first != "hub" || open["n8n.hp"].via != "hub" || !open["n8n.hp"].herd {
		t.Fatalf("the first office is %q, and what it hands on opens through %+v", l.first, open["n8n.hp"])
	}
	if open["drive.hub"].host != "drive.localhost" || open["crm.acme"].herd || open["x.far"].via != "acme" || open["x.far"].herd {
		t.Fatalf("where the tiles open: %+v", open)
	}
	if _, ok := open["x.dell"]; ok || len(open) != 4 {
		t.Fatalf("an office this phone is paired with itself was handed on: %+v", open)
	}
	if raw, err := json.Marshal(block); err != nil || strings.Contains(string(raw), `{"a":`) || !strings.Contains(string(raw), `"module":{"kind":"embedded","path":"/"}`) {
		t.Fatalf("the block carries what the compiler does not read: %v %.300s", err, raw)
	}
}

// quick makes the asks a test waits for come at once.
func quick(t *testing.T) {
	t.Helper()
	u, f, s := pullUsed, pullFailed, settle
	pullUsed, pullFailed, settle = 100*time.Millisecond, 100*time.Millisecond, 100*time.Millisecond
	t.Cleanup(func() { pullUsed, pullFailed, settle = u, f, s })
}

// A change asked of a linked office's app-management leaves signed over exactly what is sent, and its body still reaches
// that office; a read, another app, a request with a query, and an office that signs nothing leave with no proof; and a
// body too large to be a change is refused rather than sent unsigned (DGO-4811).
func TestAChangeOfALinkedOfficesAppsIsSigned(t *testing.T) {
	type act struct{ from, to, method, path, body string }
	var got []act
	l := &Links{c: Config{Office: func(peer string) string { return "phone-at-" + peer },
		Sign: func(from, to, method, path string, body []byte) string {
			got = append(got, act{from, to, method, path, string(body)})
			return "proof"
		}}}
	plane := target{id: "app-management.dell", via: "hub"}
	ask := func(l *Links, t target, method, path string, body []byte) (string, bool, *http.Request) {
		r := httptest.NewRequest(method, "http://x"+path, bytes.NewReader(body))
		proof, ok := l.signed(t, r)
		return proof, ok, r
	}
	proof, ok, r := ask(l, plane, "POST", "/api/apps/notes/enable", []byte(`{"a":1}`))
	if want := (act{"phone-at-hub", "dell", "POST", "/api/apps/notes/enable", `{"a":1}`}); !ok || proof != "proof" || len(got) != 1 || got[0] != want {
		t.Fatalf("a change = %q %v, signed %+v", proof, ok, got)
	}
	if b, _ := io.ReadAll(r.Body); string(b) != `{"a":1}` || r.ContentLength != 7 {
		t.Fatalf("what goes on after it is signed: %q, length %d", b, r.ContentLength)
	}
	for name, c := range map[string]struct {
		l            *Links
		t            target
		method, path string
	}{
		"a read":               {l, plane, "GET", "/api/apps"},
		"another app":          {l, target{id: "drive.dell", via: "hub"}, "POST", "/api/x"},
		"a query":              {l, plane, "POST", "/api/apps/notes/enable?x=1"},
		"nothing to sign with": {&Links{c: Config{Office: l.c.Office}}, plane, "POST", "/api/apps/notes/enable"},
	} {
		if proof, ok, _ := ask(c.l, c.t, c.method, c.path, nil); proof != "" || !ok {
			t.Errorf("%s: %q %v", name, proof, ok)
		}
	}
	if _, ok, _ := ask(l, plane, "POST", "/api/apps/notes/enable", make([]byte, maxAct+1)); ok || len(got) != 1 {
		t.Fatalf("a body past the bound was let through (%v), signed %d times", ok, len(got))
	}
}
