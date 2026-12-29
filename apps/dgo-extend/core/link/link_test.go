package link

import (
	"bytes"
	"context"
	"crypto/ecdh"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/bina-solution/digital-office/apps/dgo-extend/carrier/wire"
	"github.com/bina-solution/digital-office/apps/dgo-extend/core/tunnel"
)

func TestMain(m *testing.M) {
	every = 50 * time.Millisecond  // a test does not wait five seconds for the records to be read again
	doors = append(doors, "ws://") // a test's door has no certificate
	os.Exit(m.Run())
}

// host is the office a phone joined, as far as a pair goes: its door (carrier/door.go — a websocket upgrade,
// the pair proved by its two keys) and its own end of the tunnel, side 1.
type host struct {
	private, public []byte
	srv             *httptest.Server
	accepted        chan net.Conn
	tun             *tunnel.Tunnel
	http            *http.Client
}

func keypair(t *testing.T) (private, public []byte) {
	t.Helper()
	k, err := ecdh.X25519().GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	return k.Bytes(), k.PublicKey().Bytes()
}

func newHost(t *testing.T, slot int, phonePublic []byte) *host {
	t.Helper()
	h := &host{accepted: make(chan net.Conn, 8)}
	h.private, h.public = keypair(t)
	keys, err := wire.NewKeys(h.private)
	if err != nil {
		t.Fatal(err)
	}
	want := wire.PairTag(phonePublic, h.public)
	h.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, err := wire.AcceptWS(w, r, r.RemoteAddr)
		if err != nil {
			return
		}
		if _, err := wire.AcceptHandshake(c, keys, func(tag [wire.TagLen]byte) []byte {
			if tag == want {
				return phonePublic
			}
			return nil
		}); err != nil {
			_ = c.Close()
			return
		}
		h.accepted <- c
	}))
	t.Cleanup(h.srv.Close)
	h.tun, err = tunnel.Up(tunnel.Config{Private: h.private, Peer: phonePublic, Slot: slot, Side: 1, Logf: t.Logf,
		Connect: func(ctx context.Context) (net.Conn, error) {
			select {
			case c := <-h.accepted:
				return c, nil
			case <-ctx.Done():
				return nil, ctx.Err()
			}
		}})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(h.tun.Close)
	h.http = &http.Client{Timeout: 20 * time.Second, Transport: &http.Transport{DialContext: h.tun.DialContext, DisableKeepAlives: true}}
	return h
}

func (h *host) door() string { return "ws" + strings.TrimPrefix(h.srv.URL, "http") + "/carry" }

// record is what the join leaves for this host (join/joiner.go complete), as the store reads it back.
func (h *host) record(slot int) map[string]any {
	return map[string]any{
		"id": "hub", "label": "The hub", "kind": "paired",
		"identity": map[string]any{"wg": base64.StdEncoding.EncodeToString(h.public)},
		"tunnel":   map[string]any{"slot": float64(slot), "side": float64(2), "role": "joiner", "door": h.door()},
	}
}

// ask is one request from the host's side of the pair to the phone's, by the address the tunnel gives it.
func (h *host) ask(t *testing.T, port int, authority, path string, hdr ...string) (int, string) {
	t.Helper()
	r, err := http.NewRequest(http.MethodGet, "http://"+net.JoinHostPort(h.tun.Peer().String(), itoa(port))+path, nil)
	if err != nil {
		t.Fatal(err)
	}
	if authority != "" {
		r.Host = authority
	}
	for i := 0; i+1 < len(hdr); i += 2 {
		r.Header.Set(hdr[i], hdr[i+1])
	}
	resp, err := h.http.Do(r)
	if err != nil {
		t.Fatalf("%s on port %d over the pair: %v", path, port, err)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(body)
}

func itoa(n int) string { b, _ := json.Marshal(n); return string(b) }

// seen is what the given app was asked, as it saw it.
type seen struct {
	mu      sync.Mutex
	path    string
	headers http.Header
}

func (s *seen) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	s.mu.Lock()
	s.path, s.headers = r.URL.Path, r.Header.Clone()
	s.mu.Unlock()
	_, _ = io.WriteString(w, "the phone answered")
}

func start(t *testing.T, key []byte, records func() (map[string]map[string]any, map[string]string, error), gives func(string) []App) *Links {
	t.Helper()
	l := Start(Config{Office: func(string) string { return "phone-test" }, Label: map[string]string{"he": "הטלפון של הבדיקה"}, Version: "0.4.2-test",
		Key: key, Records: records, Gives: gives, Logf: t.Logf})
	t.Cleanup(l.Close)
	return l
}

func until(t *testing.T, what string, ok func() bool) {
	t.Helper()
	for end := time.Now().Add(20 * time.Second); time.Now().Before(end); time.Sleep(20 * time.Millisecond) {
		if ok() {
			return
		}
	}
	t.Fatalf("never: %s", what)
}

func TestAGivenAppIsAnsweredOverThePairAndNothingElseIs(t *testing.T) {
	const slot = 7
	private, public := keypair(t)
	h := newHost(t, slot, public)
	app := &seen{}
	var given atomic.Bool
	l := start(t, private,
		func() (map[string]map[string]any, map[string]string, error) {
			return map[string]map[string]any{"hub": h.record(slot)}, nil, nil
		},
		func(office string) []App {
			if office != "hub" || !given.Load() {
				return nil
			}
			return []App{{Alias: "phone", ID: "phone", Title: map[string]string{"he": "הטלפון", "en": "Phone"}, Icon: "phone",
				Group: "ניהול הלשכה", Desc: "הודעות ושיחות", Order: 11, Handler: app}}
		})
	until(t, "the record becomes a tunnel", func() bool { _, ok := l.Status()["hub"].(tunnel.Status); return ok })

	// not given: the catalog names this office and no app, and the door answers nothing
	code, body := h.ask(t, CatalogPort, "", "/api/link/catalog")
	var cat struct {
		Office string           `json:"office"`
		Apps   []map[string]any `json:"apps"`
		Reads  []string         `json:"reads"`
		Link   map[string]int   `json:"link"`
	}
	if err := json.Unmarshal([]byte(body), &cat); err != nil || code != 200 {
		t.Fatalf("the catalog: %d %v: %s", code, err, body)
	}
	if cat.Office != "phone-test" || len(cat.Apps) != 0 || len(cat.Reads) != 1 || cat.Reads[0] != "one-port" || cat.Link["port"] != DoorBase+slot {
		t.Fatalf("a phone that gives nothing publishes: %s", body)
	}
	if code, body := h.ask(t, DoorBase+slot, "phone.localhost", "/api/status"); code != http.StatusNotFound {
		t.Fatalf("an app that was not given answered: %d %s", code, body)
	}

	// given: one tile, at the pair's door, under the authority the door will write
	given.Store(true)
	_, body = h.ask(t, CatalogPort, "", "/api/link/catalog")
	if err := json.Unmarshal([]byte(body), &cat); err != nil || len(cat.Apps) != 1 {
		t.Fatalf("the catalog once given: %v: %s", err, body)
	}
	a := cat.Apps[0]
	if a["alias"] != "phone" || a["app"] != "phone" || a["host"] != "phone.localhost" || a["port"] != float64(DoorBase+slot) {
		t.Fatalf("the tile: %v", a)
	}
	if m, _ := a["module"].(map[string]any); m["id"] != "phone" {
		t.Fatalf("the tile's module does not name it: %v", a)
	}
	accepted(t, body)

	// …and the app answers there: where a tile opens it, as the office of the pair and as nobody else
	code, body = h.ask(t, DoorBase+slot, "phone.localhost", "/a/phone/api/status",
		"X-Authentik-Username", "akadmin", "X-Dgo-Office", "another-office", "X-Dgo-Identity", "akadmin",
		"X-Forwarded-For", "10.0.0.9", "X-Kept", "yes")
	if code != 200 || body != "the phone answered" {
		t.Fatalf("the given app: %d %s", code, body)
	}
	app.mu.Lock()
	path, got := app.path, app.headers
	app.mu.Unlock()
	if path != "/api/status" {
		t.Fatalf("the app was asked %q, not its own path", path)
	}
	if got.Get("X-Dgo-Office") != "hub" || got.Get("X-Authentik-Username") != "" || got.Get("X-Dgo-Identity") != "" ||
		got.Get("X-Forwarded-For") != "" || got.Get("X-Kept") != "yes" {
		t.Fatalf("what crossed the link: %v", got)
	}
	// its own paths, unprefixed, as `dgo remote` asks them
	if code, _ := h.ask(t, DoorBase+slot, "phone.localhost", "/healthz"); code != 200 {
		t.Fatalf("/healthz at the door: %d", code)
	}
	app.mu.Lock()
	path = app.path
	app.mu.Unlock()
	if path != "/healthz" {
		t.Fatalf("an unprefixed path reached the app as %q", path)
	}
	// the names an office that uses this one writes (link-proxy.py `route`): <alias>.<this office> — its
	// `dgo remote`, measured on vps1 2026-12-18: «GET http://phone.phone-emu:9004/api/status» — and a bare alias
	for _, authority := range []string{"phone.phone-test", "phone.phone-test:9007", "PHONE.Phone-Test.", "phone"} {
		if code, body := h.ask(t, DoorBase+slot, authority, "/api/status"); code != 200 {
			t.Fatalf("%s is this office's app, and it answered %d %s", authority, code, body)
		}
	}
	// an app that was not given, and an app of ANOTHER office under the same alias, are no app of this office
	for _, authority := range []string{"console.localhost", "console.phone-test", "phone.hp-laptop", "phone.vps1"} {
		if code, body := h.ask(t, DoorBase+slot, authority, "/api/status"); code != http.StatusNotFound {
			t.Fatalf("%s answered: %d %s", authority, code, body)
		}
	}
	// taken back: from the next request on
	given.Store(false)
	if code, _ := h.ask(t, DoorBase+slot, "phone.localhost", "/api/status"); code != http.StatusNotFound {
		t.Fatalf("an app that was taken back still answers: %d", code)
	}
}

// accepted holds the catalog to the rule the office that pulls it applies (apps/dgo-extend/catalog.py validate),
// by running that rule — where this test runs inside the repo and the machine has a Python.
func accepted(t *testing.T, catalog string) {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	extend := ""
	for d := dir; d != filepath.Dir(d); d = filepath.Dir(d) {
		if _, err := os.Stat(filepath.Join(d, "apps", "dgo-extend", "catalog.py")); err == nil {
			extend = filepath.Join(d, "apps", "dgo-extend")
			break
		}
	}
	python, perr := exec.LookPath("python3")
	if extend == "" || perr != nil {
		t.Logf("the puller's own rule was not run on the catalog (catalog.py: %q, python3: %v)", extend, perr)
		return
	}
	cmd := exec.Command(python, "-c", "import json, sys\nsys.path.insert(0, sys.argv[1])\nimport catalog\n"+
		"errs = catalog.validate(json.load(sys.stdin), 'phone-test')\nprint('\\n'.join(errs))\nsys.exit(1 if errs else 0)", extend)
	cmd.Stdin = strings.NewReader(catalog)
	var out bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &out
	if err := cmd.Run(); err != nil {
		t.Fatalf("the office that pulls this catalog refuses it: %v\n%s", err, out.String())
	}
}

func TestARecordThatIsGoneTakesItsTunnelDown(t *testing.T) {
	const slot = 9
	private, public := keypair(t)
	h := newHost(t, slot, public)
	var gone atomic.Bool
	l := start(t, private, func() (map[string]map[string]any, map[string]string, error) {
		if gone.Load() {
			return map[string]map[string]any{}, nil, nil
		}
		return map[string]map[string]any{"hub": h.record(slot)}, nil, nil
	}, nil)
	until(t, "the record becomes a tunnel", func() bool { _, ok := l.Status()["hub"]; return ok })
	if _, err := l.Dial(context.Background(), "nobody", CatalogPort); err == nil {
		t.Fatal("a tunnel to an office this one never joined was dialed")
	}
	gone.Store(true)
	until(t, "the tunnel goes with its record", func() bool { return len(l.Status()) == 0 })
}

// A record that stops reading as a tunnel — joined again, and its new words name no door — holds none: the
// tunnel that stood on the old words comes down with them (the second reader, 2026-12-18: it stayed up, on the
// old key and the old door, while the status said «no tunnel»).
func TestARecordThatStopsReadingTakesItsTunnelDown(t *testing.T) {
	const slot = 10
	private, public := keypair(t)
	h := newHost(t, slot, public)
	var cut atomic.Bool
	l := start(t, private, func() (map[string]map[string]any, map[string]string, error) {
		rec := h.record(slot)
		if cut.Load() {
			delete(rec["tunnel"].(map[string]any), "door")
		}
		return map[string]map[string]any{"hub": rec}, nil, nil
	}, nil)
	until(t, "the record becomes a tunnel", func() bool { st, ok := l.Status()["hub"].(tunnel.Status); return ok && st.Self != "" })
	cut.Store(true)
	until(t, "the tunnel goes when its record stops reading", func() bool {
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		c, err := l.Dial(ctx, "hub", CatalogPort)
		if c != nil {
			c.Close()
		}
		st, _ := l.Status()["hub"].(map[string]any)
		why, _ := st["error"].(string)
		return err != nil && strings.Contains(err.Error(), "has no tunnel") && strings.Contains(why, "names no door")
	})
}

func TestARecordThatIsNoTunnelSaysWhy(t *testing.T) {
	private, _ := keypair(t)
	_, hostPublic := keypair(t)
	wg := base64.StdEncoding.EncodeToString(hostPublic)
	records := map[string]map[string]any{
		"lan":     {"identity": map[string]any{"wg": wg}, "tunnel": map[string]any{"slot": float64(3), "side": float64(2), "endpoint": "192.168.1.5"}},
		"hosting": {"identity": map[string]any{"wg": wg}, "tunnel": map[string]any{"slot": float64(4), "side": float64(1), "door": "wss://x.example/carry"}},
		"keyless": {"identity": map[string]any{}, "tunnel": map[string]any{"slot": float64(5), "side": float64(2), "door": "wss://x.example/carry"}},
		"slot":    {"identity": map[string]any{"wg": wg}, "tunnel": map[string]any{"slot": float64(300), "side": float64(2), "door": "wss://x.example/carry"}},
		"badkey":  {"identity": map[string]any{"wg": "not base64!"}, "tunnel": map[string]any{"slot": float64(6), "side": float64(2), "door": "wss://x.example/carry"}},
	}
	l := start(t, private, func() (map[string]map[string]any, map[string]string, error) { return records, nil, nil }, nil)
	until(t, "every record is read", func() bool { return len(l.Status()) == len(records) })
	for office, want := range map[string]string{"lan": "names no door", "hosting": "not a joiner's", "keyless": "no WireGuard key",
		"slot": "slot is 300", "badkey": "not base64"} {
		st, _ := l.Status()[office].(map[string]any)
		why, _ := st["error"].(string)
		if st["up"] != false || !strings.Contains(why, want) {
			t.Errorf("%s: %v — want a sentence with %q", office, l.Status()[office], want)
		}
	}
}
