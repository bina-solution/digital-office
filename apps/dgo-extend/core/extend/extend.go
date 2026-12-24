// Package extend is «הרחבת הלשכה» — apps/dgo-extend — where the office has no container to run it: the phone's
// core (DGO-1328). dgo-extend links offices into a herd: it pairs them (an identity and a tunnel), declares new
// ones, approves those that ask to join. A phone joins by an invite (core/join), and once it has, it is linked as
// any office is: this screen lists every office it reaches and what each gives, opens the map, lets its owner say
// what the phone gives, ends a pair — and connects one more (offices.go, DGO-4040). It installs no office and
// mints no invite: nobody can dial a phone.
//
// Its routes before it joined, as the screen reads them on load (static/app.js boot):
//
//	GET  /api/pair               409 {"error": <the sentence>, "stands": [<verb>…]} — the screen draws a
//	                             refusal as a STATE: the sentence where the office's card stands, and the
//	                             verbs that would be refused the same way put away — all but those in
//	                             "stands" (loadSelf): «connect», while the phone waits for an invite
//	GET  /api/context            the new-office form's facts, all empty, home.error the sentence: the «add»
//	                             button is drawn disabled (loadContext)
//	GET  /api/office · /api/link · /api/invite      empty lists
//	GET  /api/join               the door, no requests, no invites, nothing joined
//	GET  /api/map                this office alone: its name and its door, no links
//	any other method on /api/*   409, the same sentence: nothing is half done
//	GET  / and the screen's files    <root>/apps/dgo-extend/static
//
// What it is NOT: a second dgo-extend. Nothing here pairs, dials, writes a declaration or holds a key.
// Joined, /api/pair, /api/link, /api/map and the giving are offices.go's, in the shapes app.py and pair_api.py
// answer: the screen is one, and does not know which of the two it asked.
//
// The phone's core has a Joiner (core/join, DGO-2687) beside it: GET /api/join answers that joiner's
// state — the request waiting on the hub's screen, its fingerprint, the office it joined — and the invite a
// person gives on «צימוד לשכה» joins the phone (POST /api/join/accept), as dgo-extend's own routes do.
// Every verb a phone has no way to do is still the sentence.
package extend

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/bina-solution/digital-office/apps/dgo-extend/core/link"
	"github.com/bina-solution/digital-office/platform/golib/screen"
)

// screenDir is where an office root carries dgo-extend's screen, as the container's image has it.
var screenDir = filepath.Join("apps", "dgo-extend", "static")

// Config is what the core knows that the screen shows.
type Config struct {
	Root  string // the office root: the screen's files
	Label string // this office's name, as the console shows it ("" — not named)
	Door  string // the business's door this phone opens its apps through (DGO_PHONE_DOOR), or ""
	// Joiner is this phone's join of the herd (core/join), or nil where the app declares none
	Joiner Joiner
	// Linked is every pair as it stands now, with what its office gives (link.Links.Offices); nil before the links run
	Linked func() []link.Office
	// Own are this phone's own apps, for the map: alias, app, title, desc, icon
	Own func() []map[string]any
	// Gives are the apps the phone's owner may give an office, and Give the owner's word on one of them. An app that
	// is not given reaches nobody: there is no «everyone» on a phone.
	Gives []Given
	Give  func(office, alias string, on bool) error
}

// Given is an app of this phone that may be given to an office, by name.
type Given struct {
	Alias, Name, NameEn string
	To                  func(office string) bool
}

// Joiner is what the screen reads and asks of the phone's join (join.Joiner).
type Joiner interface {
	Status() map[string]any
	Again() map[string]any
	Take(ctx context.Context, text, direction string) (map[string]any, int, error)
	Drop() map[string]any
	Records() (map[string]map[string]any, map[string]string, error)
	Forget(office string) (int, error)
}

type server struct {
	c   Config
	now func() time.Time
}

// New answers «הרחבת הלשכה» on a phone.
func New(c Config) http.Handler { return &server{c: c, now: time.Now} }

// joining is where this phone's join of the herd stands, read once: "joined", "asking" (its request waits on the
// host's screen), "open" (a joiner that waits for the screen's invite), "declared" (a join the Android app or .env
// declares, not landed yet) or "" (the app declares no joiner). A declared join refuses every code the screen
// takes (Take: 409), so its phone keeps the home and a sentence of its own, never a scan that cannot work
// (DGO-3799).
func (s *server) joining() string {
	if s.c.Joiner == nil {
		return ""
	}
	st := s.c.Joiner.Status()
	if joined, _ := st["joined"].(map[string]any); len(joined) > 0 {
		return "joined"
	}
	if st["state"] == "waiting" || st["state"] == "asking" {
		return "asking"
	}
	if by, _ := st["declared_by"].(string); by != "" && by != "screen" {
		return "declared"
	}
	return "open"
}

// stands names the verbs of linking this phone DOES answer, by the names the screen's buttons carry. A phone with
// a joiner takes a host's invite on the pairing screen («צימוד לשכה», /connect) — before it joined, where its own
// sentence sends the person, and after, for one more office (DGO-4040). The screen puts away every verb not named
// here, so without this the sentence pointed at a button that was not there (seen on the phone, DGO-3686).
func standing(joining string) []string {
	if joining == "open" || joining == "joined" {
		return []string{"connect"}
	}
	return []string{}
}

// Refusal is the one sentence every verb of linking answers on a phone, and the office's card shows.
func (s *server) refusal() string { return s.said(s.joining()) }

// said is that sentence for one reading of the phone's place. An answer that carries the sentence AND the
// verbs that stand reads the place once and says both of it: two readings could fall on either side of the
// moment the phone asks, and the sentence would point at a button the same answer had put away.
func (s *server) said(joining string) string {
	switch joining {
	case "joined":
		return "הטלפון מחובר בקישור יוצא בלבד. לשכה נוספת מחברים בקוד שהיא מראה, ב«צימוד לשכה»; התקנת לשכה והזמנה נעשות מלשכה על מחשב."
	case "asking":
		return "הטלפון מבקש להצטרף לעדר — כרטיס ההצטרפות מראה את הבקשה ואת טביעת האצבע שלה, " +
			"ומאשרים אותה במסך «הרחבת הלשכה» של הלשכה המארחת. עד אז אין כאן מה לצמד."
	case "open":
		return "הטלפון הזה עוד אינו לשכה בעדר. מצרפים אותו בהזמנה: יוצרים אותה במסך «הרחבת הלשכה» של הלשכה המארחת, " +
			"וסורקים או מדביקים אותה כאן, ב«צימוד לשכה». צימוד בהצעה ובקוד תשובה אינו אפשרי מהטלפון."
	case "declared":
		return "הטלפון הזה עוד אינו לשכה בעדר. ההצטרפות שלו נקבעה מחוץ למסך הזה, וכרטיס ההצטרפות מראה מי קבע אותה " +
			"ואיפה היא עומדת. קוד שנסרק כאן לא ישנה אותה, ולכן אין כאן מה לצמד."
	}
	if s.c.Door != "" {
		return "הטלפון הזה עוד אינו לשכה בעדר: הוא מגיע לעסק דרך הדלת שלו (`" + s.c.Door + "`), ושם כל הלשכות מחוברות. " +
			"חיבור הטלפון כלשכה בפני עצמה — זהות ומנהרה משלו — הוא שלב נפרד, ועד אז אין כאן מה לצמד."
	}
	return "הטלפון הזה עוד אינו לשכה בעדר, ואין לו דלת לעסק: הוא עובד לבד. " +
		"חיבור הטלפון כלשכה בפני עצמה — זהות ומנהרה משלו — הוא שלב נפרד, ועד אז אין כאן מה לצמד."
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	get := r.Method == http.MethodGet || r.Method == http.MethodHead
	if strings.HasPrefix(p, "/api/") {
		if s.c.Joiner != nil && (s.join(w, r) || s.offices(w, r)) {
			return
		}
		if !get {
			reply(w, http.StatusConflict, map[string]any{"error": s.refusal()})
			return
		}
		s.api(w, p)
		return
	}
	if p == "/healthz" {
		reply(w, http.StatusOK, map[string]any{"ok": true, "linked": s.joining() == "joined"})
		return
	}
	dir := filepath.Join(s.c.Root, screenDir)
	if !get {
		http.NotFound(w, r)
		return
	}
	file := r.Clone(r.Context())
	switch {
	case strings.HasPrefix(p, "/static/"): // app.py: app.mount("/static", static/) — the page loads its code there
		file.URL.Path = strings.TrimPrefix(p, "/static")
	case p == "/connect": // app.py's /connect: the pairing screen
		file.URL.Path = "/connect.html"
	case p == "/" && s.joining() == "open":
		// A phone that waits for an invite opens «הרחבת הלשכה» on joining: the home's one verb that stands is
		// «connect», so the screen IS that one — the scan of the console's QR is the next tap, not two screens
		// and a tab away (DGO-3799, the owner: «בכמה לחיצות», like WhatsApp Web). Asked or joined, it is the home.
		// By a redirect, never by serving connect.html as "/": the two pages share one Last-Modified (the app
		// unpacks them in the same second), so a WebView revalidating "/" was answered 304 and kept whichever page
		// it had — the pairing screen on a joined phone (the second reader). "/" is the home's alone.
		to := "/connect"
		if r.URL.RawQuery != "" {
			to += "?" + r.URL.RawQuery
		}
		w.Header().Set("Cache-Control", "no-store")
		http.Redirect(w, r, to, http.StatusFound)
		return
	}
	if screen.Serve(w, file, dir) {
		return
	}
	// the console container's history fallback: a page whose last segment has no extension (the map's
	// `map/<office>/<app>`, an office's declaration) is the screen's index.html — with the <base> the console
	// writes into every app's page (console/app.py), so the page's relative static/ and api/ resolve under the
	// app, not under the deep path. Never for an /api/ path: an API's answer is JSON, never a page.
	if last := p[strings.LastIndex(p, "/")+1:]; last != "" && !strings.Contains(last, ".") && !strings.Contains(p, "/api/") {
		if s.page(w, r, dir) {
			return
		}
	}
	http.NotFound(w, r)
}

// join answers the three verbs of the phone's own join, as dgo-extend's admin routes do (join_api.py
// build_admin_router): «one code» given on «צימוד לשכה» (POST /api/join/accept {text, direction}), stopping it
// (DELETE), and asking again (POST /api/join/again). Reports false for anything else.
func (s *server) join(w http.ResponseWriter, r *http.Request) bool {
	switch {
	case r.URL.Path == "/api/join/again" && r.Method == http.MethodPost:
		reply(w, http.StatusOK, s.c.Joiner.Again())
	case r.URL.Path == "/api/join/accept" && r.Method == http.MethodDelete:
		reply(w, http.StatusOK, s.c.Joiner.Drop())
	case r.URL.Path == "/api/join/accept" && r.Method == http.MethodPost:
		var b struct{ Text, Direction string }
		if err := json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&b); err != nil {
			reply(w, http.StatusBadRequest, map[string]any{"error": "לא הודבק קוד"})
			return true
		}
		// not the page's request: a person who closes the page after the host granted a single-use invite must
		// not lose its reply — the pass finishes, and the loop carries the rest
		ctx, cancel := context.WithTimeout(context.WithoutCancel(r.Context()), 90*time.Second)
		defer cancel()
		out, code, err := s.c.Joiner.Take(ctx, b.Text, b.Direction)
		if err != nil {
			reply(w, code, map[string]any{"error": err.Error()})
			return true
		}
		reply(w, code, out)
	default:
		return false
	}
	return true
}

// page writes the screen's index.html with a <base> of the app's prefix, or reports false: a regular file only.
func (s *server) page(w http.ResponseWriter, r *http.Request, dir string) bool {
	index := filepath.Join(dir, "index.html")
	if fi, err := os.Lstat(index); err != nil || !fi.Mode().IsRegular() {
		return false
	}
	html, err := os.ReadFile(index)
	if err != nil {
		return false
	}
	prefix := strings.TrimSuffix(r.Header.Get("X-Forwarded-Prefix"), "/")
	if !strings.HasPrefix(prefix, "/a/") || strings.ContainsAny(prefix, "\"<>'") {
		prefix = "/a/dgo-extend"
	}
	if i := bytes.Index(html, []byte("<head>")); i >= 0 && !bytes.Contains(html, []byte("<base ")) {
		html = append(html[:i+len("<head>")], append([]byte(`<base href="`+prefix+`/">`), html[i+len("<head>"):]...)...)
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache")
	w.WriteHeader(http.StatusOK)
	if r.Method != http.MethodHead {
		_, _ = w.Write(html)
	}
	return true
}

func (s *server) api(w http.ResponseWriter, p string) {
	empty := map[string]any{"items": []any{}, "count": 0}
	switch p {
	case "/api/pair":
		at := s.joining()
		reply(w, http.StatusConflict, map[string]any{"error": s.said(at), "stands": standing(at)})
	case "/api/pair/giving":
		reply(w, http.StatusNotFound, map[string]any{"error": "not_found"})
	case "/api/context":
		reply(w, http.StatusOK, map[string]any{
			// refused: the screen draws this sentence, not its own «no access to its machine» (loadContext)
			"home":     map[string]any{"error": s.refusal(), "refused": true},
			"machines": []any{}, "machines_error": nil, "git_accounts": []any{}, "domains": []any{},
			"apps": []any{}, "steps": []any{},
		})
	case "/api/office", "/api/link", "/api/invite":
		reply(w, http.StatusOK, empty)
	case "/api/join":
		// the join hub's door is the one OTHER offices join this one through, with an invitation or an approval
		// here — a phone is no hub: no host, and the screen keeps the join card and «invite» away (loadJoin)
		joiner := map[string]any{"state": "off", "joined": map[string]any{}}
		if s.c.Joiner != nil {
			joiner = s.c.Joiner.Status()
		}
		reply(w, http.StatusOK, map[string]any{"phone": true, "door": map[string]any{"host": "", "url": ""}, "requests": []any{},
			"invites": []any{}, "joined": map[string]any{}, "joiner": joiner})
	case "/api/map":
		reply(w, http.StatusOK, map[string]any{
			"home":  map[string]any{"id": "", "label": s.label(), "herd": "", "commit": "", "domain": "", "apps": []any{}, "machine": map[string]any{}},
			"items": []any{}, "at": s.now().Unix(),
		})
	default:
		reply(w, http.StatusNotFound, map[string]any{"error": "not_found"})
	}
}

func (s *server) label() string {
	if s.c.Label != "" {
		return s.c.Label
	}
	return "הטלפון הזה"
}

func reply(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
}
