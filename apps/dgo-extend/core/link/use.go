package link

// use.go — the other half of a pair (DGO-4040): what the linked offices give THIS one. link.go answers them with
// what this office gives; here this office asks each of them for its catalog, puts the apps in its console as
// tiles, and opens an app through the tunnel. It is what projection.py, the compiler and the edge do together on a
// computer, for an office that has none of the three running:
//
//   - the catalog: GET :8983/api/link/catalog on the peer's side of the tunnel, held to the same contract
//     (catalog.py parse, shared_sections), and the last one kept on disk — a phone that starts with no network
//     still shows what it is connected to;
//   - the tiles: Config.Tiles is the compiler's own drawing of a `remote:` block (compiler.RemoteTiles). Each tile
//     goes to the directory the console reads linked offices' tiles from, with link.json beside them: which
//     office answers now;
//   - the app: a tile opens at <alias>.<office> under the console's host, and App is what answers there — one hop
//     through the tunnel to the pair's door, which picks the app by the Host it is asked for.
//
// THE DOOR IS THE PAIR'S. A catalog names the port its office answers on, and an office that is asked by many
// names the port of its first pair; what a pair opens is DoorBase + its own slot, and that is what is dialed.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/bina-solution/digital-office/apps/dgo-extend/core/tunnel"
)

var (
	// how often a catalog is asked for: while somebody uses the office (Seen), while nobody does — a phone in a
	// pocket does not spend its data on a list nobody reads — and after an ask that failed
	pullUsed, pullIdle, pullFailed = 60 * time.Second, 30 * time.Minute, 20 * time.Second
	usedWithin                     = 3 * time.Minute
	pullTimeout                    = 25 * time.Second
	// a tunnel that has not carried yet is not a fall: it is said only after this
	settle = 30 * time.Second

	officeRE = regexp.MustCompile(`^[a-z][a-z0-9-]{1,30}$`)             // catalog.OFFICE_RE
	tileRE   = regexp.MustCompile(`^[a-z][a-z0-9-]*\.[a-z][a-z0-9-]*$`) // <alias>.<office>, a file's name too
)

const maxCatalog = 8 << 20

// kept is what one linked office gave, as it last answered.
type kept struct {
	Catalog map[string]any `json:"catalog"`
	At      int64          `json:"at"` // when it answered (unix seconds)
	why     string         // why the last ask failed, "" when it did not
	tried   time.Time
	busy    bool
}

// target is one app of a linked office, as a tile opens it.
type target struct {
	id    string // <alias>.<office>: the tile's id
	via   string // the pair it is reached through: the office itself, or the one that hands it on
	slot  int
	host  string // the name the app answers under at the pair's door
	user  string // who a person of this office is there, where the catalog says so
	label string // the office's name
	herd  bool   // the office is of this one's own herd
}

// Office is a linked office as this one holds it now, for «הרחבת הלשכה».
type Office struct {
	ID      string
	Slot    int
	Door    string
	Tunnel  tunnel.Status
	NoLink  string // why its record is no tunnel, or ""
	Catalog map[string]any
	At      int64  // when its catalog arrived, 0 for never
	Error   string // why the last ask for it failed
	Shared  []map[string]any
	First   bool // the one this office joined first, whose herd it is of
}

// Seen says somebody is using this office now: the catalogs are asked for each minute while they do.
func (l *Links) Seen() { l.seen.Store(l.c.Now().Unix()) }

// Offices is every pair, by name, with what its office gives.
func (l *Links) Offices() []Office {
	l.mu.Lock()
	defer l.mu.Unlock()
	var out []Office
	for id, p := range l.pairs {
		o := Office{ID: id, Slot: p.slot, Door: p.door, Tunnel: p.tun.Status(), First: id == l.first}
		if k := l.used[id]; k != nil {
			o.Catalog, o.At, o.Error = k.Catalog, k.At, k.why
			o.Shared = l.passedOn(id, k.Catalog)
		}
		out = append(out, o)
	}
	for id, why := range l.bad {
		out = append(out, Office{ID: id, NoLink: why})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out
}

// first is the pair that stands longest: the office a phone joined, which gave it its name (join.Config.Adopt). A pair
// made again keeps the day it was first made (`since`, join.complete): a new code for it moves nobody's place.
func first(records map[string]map[string]any) string {
	office, since := "", 0.0
	for id, rec := range records {
		at, made := rec["since"].(float64)
		if !made {
			at, _ = rec["paired_at"].(float64)
		}
		if office == "" || at < since || at == since && id < office {
			office, since = id, at
		}
	}
	return office
}

// use is one pass, after sync: ask the offices whose catalog is due, draw the tiles when what they give changed,
// and say which of them answers. True while an office's apps were never seen.
func (l *Links) use(ctx context.Context) (waits bool) {
	if l.c.Tiles == nil {
		return false
	}
	now := l.c.Now()
	every := pullIdle
	if now.Unix()-l.seen.Load() < int64(usedWithin/time.Second) {
		every = pullUsed
	}
	l.mu.Lock()
	if l.known { // a record that is gone takes what its office gave with it — also one that went while nothing ran
		held, _ := os.ReadDir(l.c.Dir)
		for _, f := range held {
			office, ok := strings.CutSuffix(f.Name(), ".json")
			if _, bad := l.bad[office]; ok && l.pairs[office] == nil && !bad {
				delete(l.used, office)
				_ = os.Remove(l.keptAt(office))
			}
		}
		for office := range l.used {
			if _, bad := l.bad[office]; l.pairs[office] == nil && !bad {
				delete(l.used, office)
			}
		}
	}
	var due []string
	for office, p := range l.pairs {
		k := l.used[office]
		if k == nil {
			k = l.readKept(office)
			l.used[office] = k
		}
		wait := every
		waits = waits || k.At == 0 && every == pullUsed
		if (k.why != "" || k.At == 0) && every == pullUsed { // nobody waits for it: it is asked as rarely as the rest
			wait = pullFailed
		}
		if !k.busy && now.Sub(k.tried) >= wait && p.tun.Status().Up {
			k.busy, k.tried = true, now
			due = append(due, office)
		}
	}
	l.mu.Unlock()
	for _, office := range due {
		l.pulls.Add(1)
		go func() { defer l.pulls.Done(); l.pull(ctx, office) }()
	}
	l.draw()
	l.judge()
	return waits
}

// pull asks one office for its catalog. An answer that is no catalog of THAT office leaves the last one standing.
func (l *Links) pull(ctx context.Context, office string) {
	ctx, cancel := context.WithTimeout(ctx, pullTimeout)
	defer cancel()
	doc, err := l.ask(ctx, office)
	l.mu.Lock()
	k := l.used[office]
	if k == nil { // unpaired while it was asked
		l.mu.Unlock()
		return
	}
	k.busy = false
	if err != nil {
		if k.why != err.Error() {
			l.c.Logf("link: %s did not give its list of apps: %v", office, err)
		}
		k.why = err.Error()
		l.mu.Unlock()
		return
	}
	k.Catalog, k.At, k.why = doc, l.c.Now().Unix(), ""
	raw, _ := json.Marshal(k)
	l.mu.Unlock()
	if err := write(l.keptAt(office), raw); err != nil {
		l.c.Logf("link: what %s gives was not kept: %v", office, err)
	}
	l.draw()
	l.judge()
}

func (l *Links) ask(ctx context.Context, office string) (map[string]any, error) {
	t := &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return l.Dial(ctx, office, CatalogPort)
	}}
	r, err := http.NewRequestWithContext(ctx, http.MethodGet, fmt.Sprintf("http://%s:%d/api/link/catalog", office, CatalogPort), nil)
	if err != nil {
		return nil, err
	}
	res, err := (&http.Client{Transport: t}).Do(r)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HTTP %d", res.StatusCode)
	}
	return parse(io.LimitReader(res.Body, maxCatalog), office)
}

// parse reads a catalog and refuses what is none, or another office's: drawing it would put that office's apps
// under this one's name. Each app's own shape is the compiler's to check (planRemote).
func parse(r io.Reader, office string) (map[string]any, error) {
	dec := json.NewDecoder(r)
	dec.UseNumber()
	var doc map[string]any
	if err := dec.Decode(&doc); err != nil {
		return nil, fmt.Errorf("the answer is not a catalog: %v", err)
	}
	if said := str(doc["office"]); strings.ToLower(said) != office {
		return nil, fmt.Errorf("the catalog is of %q, and the link is to %s", said, office)
	}
	if _, ok := doc["apps"].([]any); !ok {
		return nil, errors.New("the catalog has no list of apps")
	}
	return doc, nil
}

func (l *Links) keptAt(office string) string { return filepath.Join(l.c.Dir, office+".json") }

func (l *Links) readKept(office string) *kept {
	k := &kept{}
	f, err := os.Open(l.keptAt(office))
	if err != nil {
		return k
	}
	defer f.Close()
	dec := json.NewDecoder(io.LimitReader(f, maxCatalog))
	dec.UseNumber()
	if err := dec.Decode(k); err != nil || str(k.Catalog["office"]) == "" {
		return &kept{}
	}
	return k
}

// passedOn is catalog.shared_sections: the offices a peer hands on, each held to the only name its door answers
// them under. Not one that is this office, nor one it is linked to itself — that one is always reached directly.
// l.mu is held.
func (l *Links) passedOn(via string, doc map[string]any) []map[string]any {
	me := map[string]bool{via: true, "localhost": true}
	for office := range l.pairs {
		me[office], me[l.c.Office(office)] = true, true
	}
	for office := range l.bad {
		me[office] = true
	}
	list, _ := doc["shared"].([]any)
	var out []map[string]any
	for _, e := range list {
		sec, _ := e.(map[string]any)
		id := str(sec["office"])
		if !officeRE.MatchString(id) || me[id] {
			continue
		}
		apps, ok := sec["apps"].([]any)
		if !ok {
			continue
		}
		var right []any
		for _, a := range apps {
			app, _ := a.(map[string]any)
			if alias := str(app["alias"]); alias != "" && strings.ToLower(str(app["host"])) == strings.ToLower(alias)+"."+id {
				right = append(right, a)
			}
		}
		me[id] = true
		out = append(out, map[string]any{"office": id, "label": sec["label"], "mark": sec["mark"], "language": sec["language"],
			"commit": sec["commit"], "herd": sec["herd"], "apps": right})
	}
	return out
}

// block is projection.state_block: the `remote:` block of what every linked office gives, and where each of its
// tiles opens. An app's own host is left out of it on purpose: with it the tile would also open under this
// console's own origin, which takes the console's rewriting proxy; without it, it opens on its own host.
func (l *Links) block() ([]map[string]any, map[string]target) {
	l.mu.Lock()
	defer l.mu.Unlock()
	open := map[string]target{}
	var out []map[string]any
	// WHOSE OFFICE IT IS. The home shows the apps of this business's own offices, and another business's under its
	// name alone (console, `remote.herd`). A computer reads which are which from the herd's own file; a phone is of
	// the herd it joined first, and an office is of it when it says the same herd of itself (DGO-1003). One handed on
	// that says none comes from an office on older code, which could not say it: it is read as the one it came through.
	own := ""
	if k := l.used[l.first]; k != nil {
		own = str(k.Catalog["herd"])
	}
	// Another business says nothing of whose the offices it hands on are.
	ours := func(via, office string, doc map[string]any) bool {
		through := str(l.used[via].Catalog["herd"])
		if via != l.first && (through == "" || through != own) {
			return false
		}
		herd := str(doc["herd"])
		return office == via || herd == "" || herd == own
	}
	add := func(via string, slot int, office string, doc map[string]any) {
		mine := ours(via, office, doc)
		var rows []map[string]any
		apps, _ := doc["apps"].([]any)
		for _, a := range apps {
			app, _ := a.(map[string]any)
			alias := strings.ToLower(str(app["alias"]))
			if alias == "" {
				continue
			}
			if tile, said := app["tile"].(bool); said && !tile { // its screen is inside another app of that office's
				continue
			}
			id := alias + "." + office
			if _, two := open[id]; two { // the compiler draws the first of two that share a name, and that is what opens
				continue
			}
			title, _ := app["title"].(map[string]any)
			row := map[string]any{"alias": alias, "app": or(str(app["app"]), alias), "port": DoorBase + slot,
				"name": or(str(title["he"]), alias), "name_en": str(title["en"]), "icon": or(str(app["icon"]), "external"),
				"group": or(str(app["group"]), "מרוחק"), "desc": str(app["desc"]), "desc_en": str(app["desc_en"]),
				"order": whole(app["order"], 900)}
			// the words the compiler reads, never the object as it came: one office's nonsense is not every office's
			if m := words(app["module"], "kind", "path", "id"); m != nil {
				row["module"] = m
			}
			rows = append(rows, row)
			t := target{id: id, herd: mine, via: via, slot: slot, host: strings.ToLower(str(app["host"])), label: labelOf(doc, office)["he"]}
			if t.host == "" {
				t.host = t.id // how a linked office names an app that publishes no authority (named)
			}
			if ident, ok := app["identity"].(map[string]any); ok && via == office {
				t.user = str(ident["to"])
			}
			open[t.id] = t
		}
		if len(rows) == 0 {
			return
		}
		e := map[string]any{"office": office, "label": labelOf(doc, office), "link": via, "address": fmt.Sprintf("10.79.%d.1", slot),
			"commit": str(doc["commit"]), "link_port": DoorBase + slot, "apps": rows}
		if m := words(doc["mark"], "color", "animal"); m != nil {
			e["mark"] = m
		}
		if lang := str(doc["language"]); lang != "" {
			e["language"] = lang
		}
		out = append(out, e)
	}
	var ids []string
	for office := range l.pairs {
		if l.used[office] != nil {
			ids = append(ids, office)
		}
	}
	sort.Strings(ids)
	for _, office := range ids {
		add(office, l.pairs[office].slot, office, l.used[office].Catalog)
	}
	// Two offices may hand on one of the same name: it is the one the office this phone joined first hands on, and an
	// office joined later never takes its place.
	sort.SliceStable(ids, func(i, j int) bool { return ids[i] == l.first && ids[j] != l.first })
	taken := map[string]bool{}
	for _, via := range ids {
		for _, sec := range l.passedOn(via, l.used[via].Catalog) {
			if id := str(sec["office"]); !taken[id] {
				taken[id] = true
				add(via, l.pairs[via].slot, id, sec)
			}
		}
	}
	return out, open
}

// draw writes the tiles of what is given now, and takes away the ones that no longer are. Nothing is written while
// nothing changed.
func (l *Links) draw() {
	l.drawing.Lock()
	defer l.drawing.Unlock()
	block, open := l.block()
	raw, err := json.Marshal(block)
	if err != nil || block == nil {
		raw = []byte("[]")
	}
	own := []string{}
	for id, t := range open {
		if t.herd {
			own = append(own, id)
		}
	}
	sort.Strings(own)
	now := string(raw) + strings.Join(own, " ")
	if now == l.drawn {
		return
	}
	drawn, refused, err := l.c.Tiles(raw)
	if err != nil {
		l.c.Logf("link: the linked offices' apps were not drawn: %v", err)
		return
	}
	for _, why := range refused {
		l.c.Logf("link: not shown: %s", why)
	}
	var tiles []json.RawMessage
	if err := json.Unmarshal(drawn, &tiles); err != nil {
		l.c.Logf("link: the linked offices' apps were not drawn: %v", err)
		return
	}
	files := map[string][]byte{}
	for _, tile := range tiles {
		dec := json.NewDecoder(bytes.NewReader(tile))
		dec.UseNumber()
		var m map[string]any
		if dec.Decode(&m) != nil || !tileRE.MatchString(str(m["id"])) {
			continue
		}
		id := str(m["id"])
		t, ok := open[id]
		if !ok {
			continue
		}
		if r, _ := m["remote"].(map[string]any); r != nil && t.herd {
			r["herd"] = true
		}
		alias, _, _ := strings.Cut(id, ".")
		files[id+".json"], _ = json.Marshal(map[string]any{"alias": alias, "module": m})
	}
	l.mu.Lock()
	l.open = open // before the tiles: a tile that is seen opens
	l.mu.Unlock()
	for name, body := range files {
		if err := write(filepath.Join(l.c.Show, name), body); err != nil {
			l.c.Logf("link: a tile was not written: %v", err)
			return
		}
	}
	held, _ := os.ReadDir(l.c.Show)
	for _, f := range held {
		if name := f.Name(); files[name] == nil && tileRE.MatchString(strings.TrimSuffix(name, ".json")) && strings.HasSuffix(name, ".json") {
			_ = os.Remove(filepath.Join(l.c.Show, name))
		}
	}
	l.drawn = now
	l.c.Logf("link: the console shows %d apps of %d linked offices", len(files), len(block))
}

// judge writes link.json, what the console marks a linked office's tiles by: which of them answers now. It is
// written when it changes and once a minute, since the console believes it for five.
func (l *Links) judge() {
	now := l.c.Now()
	said := map[string]any{}
	l.mu.Lock()
	for office, p := range l.pairs {
		k := l.used[office]
		if k == nil || k.Catalog == nil {
			continue
		}
		up := p.tun.Status().Up
		if !up && now.Sub(p.born) < settle {
			continue
		}
		one := map[string]any{"ok": up, "hop": "", "why": ""}
		if !up {
			one["hop"], one["why"] = "tunnel", "אין כרגע חיבור אל "+labelOf(k.Catalog, office)["he"]+": הטלפון לא ברשת, או שהלשכה כבויה. החיבור חוזר מעצמו."
		}
		said[office] = one
	}
	for id, t := range l.open { // an office handed on answers when the one it is reached through does
		if _, office, _ := strings.Cut(id, "."); office != t.via && said[t.via] != nil {
			said[office] = said[t.via]
		}
	}
	l.mu.Unlock()
	raw, _ := json.Marshal(said)
	l.drawing.Lock()
	defer l.drawing.Unlock()
	if string(raw) == l.judged && now.Sub(l.judgedAt) < time.Minute {
		return
	}
	doc, _ := json.Marshal(map[string]any{"at": now.Unix(), "offices": json.RawMessage(raw)})
	if err := write(filepath.Join(l.c.Show, "link.json"), doc); err != nil {
		l.c.Logf("link: which office answers was not written: %v", err)
		return
	}
	l.judged, l.judgedAt = string(raw), now
}

// ── opening an app ──────────────────────────────────────────────────────────────────────────────────

type targetKey struct{}

// App answers the app a tile opens — `<alias>.<office>`, the tile's id — or nil when no linked office gives it.
//
// Nothing asked here is signed: the page of such an app is the other office's own, handed on by whoever stands between,
// so what it asks is their word and never this office's (Acts).
func (l *Links) App(id string) http.Handler { return l.opened(id, false) }

// Acts is App for a request this office's OWN screen made — the console's door /a/<alias>.<office>/api/, which answers
// no other page (platform-base/console/core/plane.go): a change of the linked office's apps leaves signed (signed).
func (l *Links) Acts(id string) http.Handler { return l.opened(id, true) }

func (l *Links) opened(id string, ours bool) http.Handler {
	l.mu.Lock()
	t, ok := l.open[strings.ToLower(id)]
	l.mu.Unlock()
	if !ok {
		return nil
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		r = r.WithContext(context.WithValue(r.Context(), targetKey{}, t))
		if !ours {
			l.reach.ServeHTTP(w, r)
			return
		}
		proof, ok := l.signed(t, r)
		if !ok {
			http.Error(w, "the request is too large for the control plane", http.StatusRequestEntityTooLarge)
			return
		}
		l.reach.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), actKey{}, proof)))
	})
}

// ActHeader carries the proof that this office asked for a change (Config.Sign). Not an `x-dgo-` name: those are what
// a door says of the link, and every hop removes them; this one is the asking office's own word to the office asked,
// carried unread by whoever stands between, and believed only by its signature.
const ActHeader = "X-Herd-Act"

// ControlPlane is the one app whose changes are signed: another office's app-management.
const ControlPlane = "app-management"

// maxAct bounds the body of a signed change: the control plane's own are a few fields of JSON.
const maxAct = 1 << 20

type actKey struct{}

// signed is the proof for a change asked of a linked office's app-management — "" for a read, for any other app, and
// where this office signs nothing. The body is read whole to be signed and put back; false: it is too large to be one.
func (l *Links) signed(t target, r *http.Request) (string, bool) {
	alias, to, _ := strings.Cut(t.id, ".")
	if alias != ControlPlane || to == "" || l.c.Sign == nil || l.c.Office == nil ||
		r.Method == http.MethodGet || r.Method == http.MethodHead || r.Method == http.MethodOptions {
		return "", true
	}
	var body []byte
	if r.Body != nil {
		var err error
		body, err = io.ReadAll(io.LimitReader(r.Body, maxAct+1))
		r.Body.Close()
		if err != nil || len(body) > maxAct {
			return "", false
		}
		r.Body, r.ContentLength, r.TransferEncoding = io.NopCloser(bytes.NewReader(body)), int64(len(body)), nil
	}
	if r.URL.RawQuery != "" { // the control plane's changes take no query: one with it is not vouched for
		return "", true
	}
	return l.c.Sign(l.c.Office(t.via), to, r.Method, r.URL.Path, body), true
}

// ours are the cookies of THIS office's sign-in: a linked office never sees them, and never sets them.
func ours(name string) bool {
	return name == "dgo_session" || name == "dgo_state" || name == "__Host-dgo_state" || strings.HasPrefix(name, "authentik_")
}

// proxy is the one hop from this office's edge to a linked office's door.
func (l *Links) proxy() http.Handler {
	return &httputil.ReverseProxy{
		Transport: &http.Transport{DisableCompression: true, IdleConnTimeout: time.Minute, MaxIdleConnsPerHost: 4,
			// the address is the tile's own (never the office's: a door reads a connection's Host once)
			DialContext: func(ctx context.Context, _, addr string) (net.Conn, error) {
				id, _, _ := net.SplitHostPort(addr)
				l.mu.Lock()
				t, ok := l.open[id]
				l.mu.Unlock()
				if !ok {
					return nil, fmt.Errorf("no linked office gives %s now", id)
				}
				ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
				defer cancel()
				return l.Dial(ctx, t.via, DoorBase+t.slot)
			}},
		Rewrite: func(pr *httputil.ProxyRequest) {
			t := pr.In.Context().Value(targetKey{}).(target)
			pr.Out.URL.Scheme, pr.Out.URL.Host = "http", net.JoinHostPort(t.id, strconv.Itoa(DoorBase+t.slot))
			pr.Out.URL.RawQuery = pr.In.URL.RawQuery
			pr.Out.Host = t.host
			// who is asking is the pair's to say there; here it is said only where that office named the user
			strip(pr.Out.Header)
			pr.Out.Header.Del(ActHeader) // never a page's own claim
			if proof, _ := pr.In.Context().Value(actKey{}).(string); proof != "" {
				pr.Out.Header.Set(ActHeader, proof)
			}
			pr.SetXForwarded()
			if t.user != "" {
				pr.Out.Header.Set("X-authentik-username", t.user)
			}
			if o := pr.Out.Header.Get("Origin"); o == "http://"+pr.In.Host || o == "https://"+pr.In.Host {
				pr.Out.Header.Set("Origin", "http://"+t.host) // the app checks an Origin against the name it knows
			}
			withoutOurs(pr.Out.Header)
		},
		ModifyResponse: func(res *http.Response) error {
			t := res.Request.Context().Value(targetKey{}).(target)
			answered(res.Header, t.host, strings.TrimPrefix(strings.ToLower(res.Request.Header.Get("X-Forwarded-Host")), t.id+"."))
			return nil
		},
		ErrorHandler: func(w http.ResponseWriter, r *http.Request, err error) {
			t, _ := r.Context().Value(targetKey{}).(target)
			if !errors.Is(err, context.Canceled) {
				l.c.Logf("link: %s did not open: %v", t.id, err)
			}
			silent(w, r, t.label)
		},
	}
}

func strip(h http.Header) {
	for name := range h {
		low := strings.ReplaceAll(strings.ToLower(name), "_", "-")
		for _, family := range claimed {
			if strings.HasPrefix(low, family) {
				delete(h, name)
				break
			}
		}
	}
}

func withoutOurs(h http.Header) {
	var keep []string
	for _, v := range h.Values("Cookie") {
		for _, part := range strings.Split(v, ";") {
			part = strings.TrimSpace(part)
			if name, _, _ := strings.Cut(part, "="); part != "" && !ours(name) {
				keep = append(keep, part)
			}
		}
	}
	h.Del("Cookie")
	if len(keep) > 0 {
		h.Set("Cookie", strings.Join(keep, "; "))
	}
}

// answered is what a linked office's answer may not say here: this office's sign-in cookies, a cookie for any host but
// the app's own (they all stand under the console's: a Domain would reach the console and every other office's apps),
// that this whole site be emptied, an address only that office's edge serves, and who may frame it — the console does,
// and no other office's page. A script there can still write a cookie for the console's name: nothing here takes its
// word for one (forward-auth reads every session cookie, and believes its own).
func answered(h http.Header, host, console string) {
	if set := h.Values("Set-Cookie"); len(set) > 0 {
		h.Del("Set-Cookie")
		for _, c := range set {
			parts := strings.Split(c, ";")
			if name, _, _ := strings.Cut(parts[0], "="); ours(strings.TrimSpace(name)) {
				continue
			}
			keep := parts[:1]
			for _, p := range parts[1:] {
				if name, _, _ := strings.Cut(p, "="); !strings.EqualFold(strings.TrimSpace(name), "domain") {
					keep = append(keep, p)
				}
			}
			h.Add("Set-Cookie", strings.Join(keep, ";"))
		}
	}
	h.Del("Clear-Site-Data")
	if u, err := url.Parse(h.Get("Location")); err == nil && u.Host != "" && strings.EqualFold(u.Hostname(), host) {
		u.Scheme, u.Host, u.User = "", "", nil
		if u.Path == "" {
			u.Path = "/"
		}
		h.Set("Location", u.String())
	}
	h.Del("X-Frame-Options")
	if csp := h.Values("Content-Security-Policy"); len(csp) > 0 {
		h.Del("Content-Security-Policy")
		for _, v := range csp {
			var rules []string
			for _, rule := range strings.Split(v, ";") {
				if f := strings.Fields(rule); len(f) > 0 && !strings.EqualFold(f[0], "frame-ancestors") {
					rules = append(rules, strings.TrimSpace(rule))
				}
			}
			if len(rules) > 0 {
				h.Add("Content-Security-Policy", strings.Join(rules, "; "))
			}
		}
	}
	h.Add("Content-Security-Policy", "frame-ancestors 'self' http://"+console)
}

// silent is what a person sees where the office on the other side does not answer: its name, and that it is asked
// again — the page loads itself until it does.
func silent(w http.ResponseWriter, r *http.Request, label string) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Dgo-Door", "peer")
	why := label + " לא עונה כרגע"
	if r.Method != http.MethodGet || !strings.Contains(r.Header.Get("Accept"), "text/html") {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.WriteHeader(http.StatusBadGateway)
		_ = json.NewEncoder(w).Encode(map[string]any{"error": why})
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusBadGateway)
	_, _ = io.WriteString(w, `<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">`+
		`<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light dark">`+
		`<meta http-equiv="refresh" content="5"><title>`+html.EscapeString(why)+`</title></head>`+
		`<body style="font:16px system-ui;margin:20vh 24px;text-align:center"><h1 style="font-size:20px">`+html.EscapeString(why)+
		`</h1><p>היישום ייפתח כאן מעצמו כשהחיבור יחזור.</p></body></html>`+"\n")
}

// ── small readings ──────────────────────────────────────────────────────────────────────────────────

// words are the named words of an object, nil when it is none.
func words(v any, names ...string) map[string]any {
	m, ok := v.(map[string]any)
	if !ok {
		return nil
	}
	out := map[string]any{}
	for _, name := range names {
		if s := str(m[name]); s != "" {
			out[name] = s
		}
	}
	return out
}

func str(v any) string { s, _ := v.(string); return strings.TrimSpace(s) }

func or(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

// whole is a number a list is sorted by, or def for anything that is none: the console fails a whole rail on one.
func whole(v any, def int64) int64 {
	if n, ok := v.(json.Number); ok {
		if i, err := n.Int64(); err == nil && i > -1000000 && i < 1000000 {
			return i
		}
	}
	return def
}

func labelOf(doc map[string]any, id string) map[string]string {
	switch l := doc["label"].(type) {
	case string:
		return map[string]string{"he": or(strings.TrimSpace(l), id), "en": or(strings.TrimSpace(l), id)}
	case map[string]any:
		he, en := str(l["he"]), str(l["en"])
		return map[string]string{"he": or(or(he, en), id), "en": or(or(en, he), id)}
	}
	return map[string]string{"he": id, "en": id}
}

// write puts a file in place whole: beside it first, then renamed over it. The part's name ends in no .json, so the
// console never reads it.
func write(path string, body []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	part := path + ".part"
	if err := os.WriteFile(part, body, 0o600); err != nil {
		return err
	}
	if err := os.Rename(part, path); err != nil {
		_ = os.Remove(part)
		return err
	}
	return nil
}
