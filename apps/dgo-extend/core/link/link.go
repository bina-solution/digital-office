// Package link is the phone's side of its pairs, once they are made (DGO-3686; S3 and the giving half of
// DGO-2687). The join (core/join) leaves a record per office the phone joined: a slot, the host's key, the
// door. Here each record becomes a tunnel (core/tunnel), and on the tunnel's own address the two things
// every office answers its pair with:
//
//   - the catalog, GET :8983/api/link/catalog — what this office gives the office that asks, in the shape
//     apps/dgo-extend/catalog.py validates (the host's projection pulls it and draws the tiles);
//   - the door, :(9000+slot) — the given apps themselves, routed by the authority a door writes
//     (<alias>.localhost), as apps/dgo-extend/link-proxy.py answers a peer.
//
// What the other side gives THIS office — its tiles in the console here, and its apps opened — is use.go.
//
// WHO ASKS IS THE PAIR'S FACT. A listener here is on the tunnel: WireGuard let through only what the pair's
// other side sent. So the office behind a request is the record's, written into X-Dgo-Office, and everything
// the request itself claims about identity is removed first — the rule of every door.
//
// WHAT IS GIVEN IS THE PHONE'S DECISION, per office (Config.Gives): nothing by default. The Python giver
// (give.py) reads the herd file; a phone has one owner, and the owner says it on the phone.
package link

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/bina-solution/digital-office/apps/dgo-extend/core/tunnel"
)

const (
	// CatalogPort is catalog.CATALOG_PORT: where an office answers its pair's catalog pull.
	CatalogPort = 8983
	// DoorBase is linkproxy.DOOR_BASE: a pair's door is DoorBase + its slot.
	DoorBase = 9000
)

// every is how often the records are read again: a join that just ended brings its tunnel up within this,
// and a record that was dropped takes its tunnel down.
var every = 5 * time.Second

// doors are the schemes of a door that may carry a pair: TLS only (join's DOOR_URL_RE says the same of what
// a host may offer).
var doors = []string{"wss://"}

func carried(door string) bool {
	for _, scheme := range doors {
		if strings.HasPrefix(door, scheme) {
			return true
		}
	}
	return false
}

// App is one app this office gives over a link: its tile as a catalog names it, and the handler that answers.
type App struct {
	Alias   string            // the tile's alias, and <alias>.localhost at the door
	ID      string            // the app id
	Title   map[string]string // he, en
	Icon    string
	Group   string
	Desc    string
	DescEn  string
	Order   int
	Handler http.Handler // answers the app's own paths (/api/…, /), the caller's office in X-Dgo-Office
}

// Config is the office and where its pairs come from.
type Config struct {
	Office  func(peer string) string // this office's id as that office knows it: the invite of each may name it (join.Config.Adopt)
	Label   map[string]string        // he, en
	Version string                   // what the catalog names as this office's commit
	Key     []byte                   // this office's WireGuard private key (join.Joiner.TunnelKey)
	// Records are the paired records and nothing else is read from them but the tunnel (join.Joiner.Records).
	Records func() (map[string]map[string]any, map[string]string, error)
	// Gives is what this office gives that office, now. Asked at every catalog pull and every request, so a
	// decision the owner takes back holds from the next request on.
	Gives func(office string) []App
	// Tiles draws a `remote:` block, as JSON, into the console's tiles (compiler.RemoteTiles). nil: this office only
	// gives, and shows nothing of the offices it is linked to (use.go).
	Tiles func(block []byte) (tiles []byte, refused []string, err error)
	// Sign proves to a linked office that a change asked of its app-management comes from THIS office (use.go signed,
	// DGO-4811; join.Joiner.SignAct). nil: nothing is signed, and such a change is refused there, as any linked one is.
	Sign func(from, to, method, path string, body []byte) string
	Dir  string // where the last catalog of each linked office is kept
	Show string // where the console reads linked offices' tiles and link.json (CONSOLE_PEERS_DIR)
	Logf func(string, ...any)
	Now  func() time.Time
}

// Links are the office's pairs, up.
type Links struct {
	c      Config
	cancel context.CancelFunc
	done   chan struct{}

	mu    sync.Mutex
	pairs map[string]*pair
	bad   map[string]string // office → why its record is no tunnel
	known bool              // the records were read: an office in neither is no longer one of this office's
	first string            // the office this one joined first: whose herd it is of (use.go)
	used  map[string]*kept  // office → what it gives this one (use.go)
	open  map[string]target // a tile's id → where it opens

	pulls sync.WaitGroup // the catalogs being asked for
	seen  atomic.Int64   // when this office was last used (Seen)
	reach http.Handler   // the hop to a linked office's door

	drawing       sync.Mutex // the console's files, written one pass at a time
	drawn, judged string     // …and what they say now
	judgedAt      time.Time
}

type pair struct {
	office  string
	slot    int
	door    string
	key     string // the host's WireGuard key, as the record holds it
	tun     *tunnel.Tunnel
	born    time.Time
	servers []*http.Server
}

// Start brings up a tunnel for every record, and keeps to the records from then on.
func Start(c Config) *Links {
	if c.Logf == nil {
		c.Logf = func(string, ...any) {}
	}
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.Gives == nil {
		c.Gives = func(string) []App { return nil }
	}
	ctx, cancel := context.WithCancel(context.Background())
	l := &Links{c: c, cancel: cancel, done: make(chan struct{}), pairs: map[string]*pair{}, bad: map[string]string{},
		used: map[string]*kept{}, open: map[string]target{}}
	l.reach = l.proxy()
	l.Seen()
	go func() {
		defer close(l.done)
		for {
			l.sync()
			wait := every
			if l.use(ctx) && wait > time.Second { // an office whose apps were never seen: a person waits for them
				wait = time.Second
			}
			select {
			case <-ctx.Done():
				return
			case <-time.After(wait):
			}
		}
	}()
	return l
}

// Close takes every tunnel down.
func (l *Links) Close() {
	l.cancel()
	<-l.done
	l.pulls.Wait()
	l.mu.Lock()
	gone := l.pairs
	l.pairs = map[string]*pair{}
	l.mu.Unlock()
	for _, p := range gone {
		p.down()
	}
}

// Status is every pair as it stands now, by office: the tunnel's own words (tunnel.Status), or why a record
// is no tunnel.
func (l *Links) Status() map[string]any {
	out := map[string]any{}
	l.mu.Lock()
	defer l.mu.Unlock()
	for office, p := range l.pairs {
		out[office] = p.tun.Status()
	}
	for office, why := range l.bad {
		out[office] = map[string]any{"up": false, "error": why}
	}
	return out
}

// Dial opens a connection to that office's side of the pair — its catalog, its door.
func (l *Links) Dial(ctx context.Context, office string, port int) (net.Conn, error) {
	l.mu.Lock()
	p := l.pairs[office]
	l.mu.Unlock()
	if p == nil {
		return nil, fmt.Errorf("this office has no tunnel to %s", office)
	}
	return p.tun.DialContext(ctx, "tcp", net.JoinHostPort(p.tun.Peer().String(), fmt.Sprint(port)))
}

// sync makes the tunnels the records': one per record, none for a record that is gone or changed.
func (l *Links) sync() {
	records, _, err := l.c.Records()
	if err != nil {
		l.c.Logf("link: the paired records were not read: %v", err)
		return
	}
	bad := map[string]string{}
	for office, rec := range records {
		slot, door, key, why := read(rec)
		l.mu.Lock()
		held := l.pairs[office]
		l.mu.Unlock()
		if why != "" {
			// a record that no longer reads as a tunnel holds none: the one that stood on its old words — the
			// old key, the old door — comes down, as it does when the record is gone
			if held != nil {
				l.drop(office)
			}
			bad[office] = why
			continue
		}
		if held != nil && held.slot == slot && held.door == door && held.key == key {
			continue
		}
		if held != nil { // joined again: a new slot, a new key
			l.drop(office)
		}
		p, err := l.up(office, slot, door, key)
		if err != nil {
			bad[office] = err.Error()
			continue
		}
		l.mu.Lock()
		l.pairs[office] = p
		l.mu.Unlock()
		l.c.Logf("link: %s — the tunnel is up on %s, carried by %s", office, p.tun.Self(), door)
	}
	l.mu.Lock()
	l.first = first(records)
	var gone []string
	for office := range l.pairs {
		if _, still := records[office]; !still {
			gone = append(gone, office)
		}
	}
	for office, why := range bad {
		if l.bad[office] != why {
			l.c.Logf("link: %s — no tunnel: %s", office, why)
		}
	}
	l.bad, l.known = bad, true
	l.mu.Unlock()
	for _, office := range gone {
		l.drop(office)
		l.c.Logf("link: %s — its record is gone, and its tunnel with it", office)
	}
}

func (l *Links) drop(office string) {
	l.mu.Lock()
	p := l.pairs[office]
	delete(l.pairs, office)
	l.mu.Unlock()
	if p != nil {
		p.down()
	}
}

// read is the tunnel a record describes, or why it describes none. Only a pair carried by a door is one a
// phone can hold: it has no address to be dialed at and no UDP port of its own.
func read(rec map[string]any) (slot int, door, key, why string) {
	t, _ := rec["tunnel"].(map[string]any)
	id, _ := rec["identity"].(map[string]any)
	n, _ := t["slot"].(float64)
	slot = int(n)
	door, _ = t["door"].(string)
	key, _ = id["wg"].(string)
	side, _ := t["side"].(float64)
	switch {
	case slot < 1 || slot > 254 || float64(slot) != n:
		return 0, "", "", fmt.Sprintf("the record's slot is %v", t["slot"])
	case side != 2:
		return 0, "", "", "the record is not a joiner's (side 2)"
	case !carried(door):
		return 0, "", "", "the record names no door (wss://…/carry) to carry the pair"
	case key == "":
		return 0, "", "", "the record holds no WireGuard key of the host"
	}
	return slot, door, key, ""
}

func (l *Links) up(office string, slot int, door, key string) (*pair, error) {
	peer, err := base64.StdEncoding.DecodeString(key)
	if err != nil {
		return nil, fmt.Errorf("the host's WireGuard key is not base64: %v", err)
	}
	tun, err := tunnel.Up(tunnel.Config{Private: l.c.Key, Peer: peer, Slot: slot, Side: 2, Door: door, Logf: l.c.Logf})
	if err != nil {
		return nil, err
	}
	p := &pair{office: office, slot: slot, door: door, key: key, tun: tun, born: l.c.Now()}
	for port, h := range map[int]http.Handler{CatalogPort: l.catalog(office), DoorBase + slot: l.door(office)} {
		ln, err := tun.Listen(port)
		if err != nil {
			p.down()
			return nil, fmt.Errorf("port %d on the tunnel: %v", port, err)
		}
		srv := &http.Server{Handler: h, ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 2 * time.Minute}
		p.servers = append(p.servers, srv)
		go func() { _ = srv.Serve(ln) }()
	}
	return p, nil
}

func (p *pair) down() {
	for _, s := range p.servers {
		_ = s.Close()
	}
	p.tun.Close()
}

// catalog answers the pair's catalog pull: this office, and what it gives the office on the other side.
func (l *Links) catalog(office string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/link/catalog" || (r.Method != http.MethodGet && r.Method != http.MethodHead) {
			http.NotFound(w, r)
			return
		}
		apps := []map[string]any{}
		for _, a := range l.c.Gives(office) {
			apps = append(apps, map[string]any{
				"alias": a.Alias, "app": a.ID, "title": a.Title, "icon": a.Icon, "group": a.Group,
				"desc": a.Desc, "desc_en": a.DescEn, "order": a.Order, "port": DoorBase + l.slotOf(office),
				"module": map[string]string{"kind": "embedded", "path": "/a/" + a.Alias + "/", "id": a.Alias},
				"health": "/healthz", "host": a.Alias + ".localhost",
			})
		}
		sort.Slice(apps, func(i, j int) bool { return fmt.Sprint(apps[i]["alias"]) < fmt.Sprint(apps[j]["alias"]) })
		self := l.c.Office(office)
		label := map[string]string{"he": l.c.Label["he"], "en": l.c.Label["en"]}
		if label["he"] == "" {
			label["he"] = self
		}
		if label["en"] == "" {
			label["en"] = label["he"]
		}
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"office": self, "label": label, "commit": l.c.Version, "generated_at": l.c.Now().Unix(),
			"apps": apps, "link": map[string]int{"port": DoorBase + l.slotOf(office)}, "reads": []string{"one-port"},
		})
	})
}

func (l *Links) slotOf(office string) int {
	l.mu.Lock()
	defer l.mu.Unlock()
	if p := l.pairs[office]; p != nil {
		return p.slot
	}
	return 0
}

// claimed are the header families a request may not bring across a link: who it is, which office it is from,
// and where it came from. The door writes the one fact it knows.
var claimed = []string{"x-authentik-", "x-dgo-", "x-forwarded-", "x-real-ip", "forwarded", "remote-", "x-remote-", "x-auth-request-", "x-webauth-"}

// named is the alias an authority asks for at this office's door, or "" — link-proxy.py's `route`, which every
// office that uses another's apps was written against. `<alias>.<this office>` is how a linked office names
// this one's app (its `dgo remote`, its tiles' alias on its network); `<alias>.localhost` is the authority a
// door writes (the catalog's `host`), and a bare `<alias>` the same. `<alias>.<another office>` is answered
// exactly or not at all: it names an app this office does not have.
func named(authority, self string) string {
	host := strings.TrimSuffix(strings.ToLower(authority), ".")
	if h, _, err := net.SplitHostPort(host); err == nil {
		host = strings.TrimSuffix(h, ".")
	}
	first, rest, _ := strings.Cut(host, ".")
	if rest != "" && rest != self && rest != "localhost" && !strings.Contains(rest, ".") {
		return ""
	}
	return first
}

// door answers the given apps, by the authority the request names (named).
func (l *Links) door(office string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		alias := named(r.Host, l.c.Office(office))
		var app *App
		for _, a := range l.c.Gives(office) {
			if alias != "" && a.Alias == alias {
				app = &a
				break
			}
		}
		if app == nil {
			http.Error(w, "this office gives "+office+" no app under the name "+strings.ToLower(r.Host), http.StatusNotFound)
			return
		}
		in := r.Clone(r.Context())
		strip(in.Header)
		in.Header.Set("X-Dgo-Office", office)
		// a tile opens the app where the console has it (/a/<alias>/…); the app's own paths start after that
		if rest, ok := strings.CutPrefix(in.URL.Path, "/a/"+alias); ok && (rest == "" || strings.HasPrefix(rest, "/")) {
			if rest == "" {
				rest = "/"
			}
			in.URL.Path, in.URL.RawPath = rest, ""
		}
		app.Handler.ServeHTTP(w, in)
	})
}
