package phone

import (
	"context"
	"encoding/json"
	"maps"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

// tiles.go — the phone's own apps, each an app of the office like any other (DGO-4437): YT Music, Waze, whichever
// its owner adds, a tile in the console of every office he gave the phone to, opened there as that app's screen on
// the phone. A tile is a view of «הטלפון», never a grant of its own: what stands on the phone's screen is one, so
// whoever holds a tile holds the phone, and one switch («מי שולט בטלפון», give.go) decides for all of them.

// AppTile is one app of the phone as an office shows it.
type AppTile struct {
	ID      string `json:"id"` // the tile's alias is «phone-<id>»
	Package string `json:"package"`
	He      string `json:"he"`
	En      string `json:"en"`
	Icon    string `json:"icon"`
	Added   bool   `json:"added"` // the owner's own addition, not one of the table's (use.go)
}

// Alias is the tile's name among the office's apps.
func (t AppTile) Alias() string { return "phone-" + t.ID }

// shown is what is kept: the apps the phone had when it last answered, and the ones its owner added. Kept on the
// disk so a phone that has just started, its app not yet answering, gives the list it gave before: a tile that comes
// and goes makes every linked office compile its console again.
type shown struct {
	Names map[string]string `json:"names"` // package → its name on the phone
	Added []string          `json:"added"`
}

const (
	tilesFresh = time.Minute
	tilesMost  = 24 // added ones: a console is not the phone's whole drawer
)

func (s *server) shownFile() string {
	if s.c.Grants == "" {
		return ""
	}
	return filepath.Join(filepath.Dir(s.c.Grants), "tiles.json")
}

// loadShown reads the file once; tileMu is held.
func (s *server) loadShown() {
	if s.shown.Names != nil {
		return
	}
	s.shown.Names = map[string]string{}
	if f := s.shownFile(); f != "" {
		if raw, err := os.ReadFile(f); err == nil {
			_ = json.Unmarshal(raw, &s.shown)
		}
	}
	if s.shown.Names == nil {
		s.shown.Names = map[string]string{}
	}
}

// saveShown writes it as the grants are written (give.go); tileMu is held.
func (s *server) saveShown() error {
	f := s.shownFile()
	if f == "" {
		return nil
	}
	raw, err := json.Marshal(s.shown)
	if err != nil {
		return err
	}
	return writeWhole(f, raw)
}

// Tiles are the phone's apps an office shows, now: the table's that are installed, and the owner's additions. It
// never waits for the phone — it is asked at every request over a link — but asks it beside, once a minute.
func (s *server) Tiles() []AppTile {
	s.tileMu.Lock()
	defer s.tileMu.Unlock()
	s.loadShown()
	if !s.asking && s.now().Sub(s.askedAt) > tilesFresh {
		s.asking, s.askedAt = true, s.now()
		go s.refreshTiles()
	}
	return s.tiles()
}

func (s *server) refreshTiles() {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	out, _, err := s.ask(ctx, map[string]any{"op": "apps"})
	names := map[string]string{}
	if err == nil {
		rows, _ := out["apps"].([]any)
		for _, r := range rows {
			row, _ := r.(map[string]any)
			pkg, _ := row["package"].(string)
			name, _ := row["name"].(string)
			if packageRe.MatchString(pkg) {
				names[pkg] = clean(name)
			}
		}
	}
	s.tileMu.Lock()
	defer s.tileMu.Unlock()
	s.asking = false
	if len(names) == 0 {
		return // no answer, or none that reads: the last list stands
	}
	s.loadShown()
	if maps.Equal(names, s.shown.Names) {
		return // nothing new to keep: the disk is not written once a minute
	}
	s.shown.Names = names
	if err := s.saveShown(); err != nil {
		s.c.Logf("the phone's tiles: %v", err)
	}
}

// clean is an app's name as a tile writes it: one short line (an office refuses a whole catalog for one long title),
// without the marks of direction some apps put in theirs.
func clean(name string) string {
	name = strings.TrimSpace(strings.Map(func(r rune) rune {
		if r < ' ' || r == 0x200e || r == 0x200f || (r >= 0x202a && r <= 0x202e) || (r >= 0x2066 && r <= 0x2069) {
			return -1
		}
		return r
	}, name))
	if r := []rune(name); len(r) > 60 {
		name = strings.TrimSpace(string(r[:60]))
	}
	return name
}

// tiles is the list from what is kept; tileMu is held.
func (s *server) tiles() []AppTile {
	var out []AppTile
	taken := map[string]bool{}
	for _, u := range uses {
		if _, ok := s.shown.Names[u.Package]; ok {
			out = append(out, AppTile{ID: u.ID, Package: u.Package, He: u.He, En: u.En, Icon: u.Icon})
			taken[u.ID] = true
		}
	}
	for _, pkg := range s.shown.Added {
		name, ok := s.shown.Names[pkg]
		if !ok || inTable(pkg) {
			continue
		}
		if name == "" {
			name = pkg
		}
		if id := tileID(pkg); !taken[id] {
			taken[id] = true
			out = append(out, AppTile{ID: id, Package: pkg, He: name, En: name, Icon: "phone", Added: true})
		}
	}
	return out
}

func inTable(pkg string) bool {
	for _, u := range uses {
		if u.Package == pkg {
			return true
		}
	}
	return false
}

var notID = regexp.MustCompile(`[^a-z0-9]+`)

// tileID is a package as an alias may hold it (31 characters with «phone-», compiler/remote.go), the same one always.
func tileID(pkg string) string {
	id := strings.Trim(notID.ReplaceAllString(strings.ToLower(pkg), "-"), "-")
	if len(id) > 25 {
		id = strings.Trim(id[len(id)-25:], "-")
	}
	return id
}

// add is the owner's word on one app: shown to the offices he gave the phone to, or not.
func (s *server) add(pkg string, on bool) string {
	s.tileMu.Lock()
	defer s.tileMu.Unlock()
	s.loadShown()
	kept := []string{}
	for _, p := range s.shown.Added {
		if p != pkg {
			kept = append(kept, p)
		}
	}
	if on {
		if _, ok := s.shown.Names[pkg]; !ok {
			return "היישום הזה לא מותקן בטלפון"
		}
		if len(kept) >= tilesMost {
			return "אפשר להוסיף עד 24 יישומים"
		}
		kept = append(kept, pkg)
	}
	sort.Strings(kept)
	was := s.shown.Added
	s.shown.Added = kept
	if err := s.saveShown(); err != nil {
		s.shown.Added = was
		s.c.Logf("the phone's tiles: %v", err)
		return "הבחירה לא נשמרה בטלפון"
	}
	return ""
}

func (s *server) knowsApps() bool {
	s.tileMu.Lock()
	defer s.tileMu.Unlock()
	s.loadShown()
	return len(s.shown.Names) > 0
}

type tileKey struct{}

// For is «הטלפון» opened as one of its apps: the same door, and GET /api/tile says which app it stands for.
func (s *server) For(t AppTile) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), tileKey{}, t)))
	})
}

// tileRoutes answers /api/tile (which app this page stands for, {} for the phone itself) and /api/tiles.
func (s *server) tileRoutes(w http.ResponseWriter, r *http.Request, p string, post bool, pkg string, on, said bool) {
	if p == "/api/tile" {
		out := map[string]any{"ok": true}
		if t, ok := r.Context().Value(tileKey{}).(AppTile); ok {
			out["tile"] = t
		}
		reply(w, http.StatusOK, out)
		return
	}
	if post {
		if overLink(r) != "" {
			reply(w, http.StatusForbidden, map[string]any{"error": "אילו יישומים הטלפון נותן נקבע רק בטלפון עצמו.", "code": "permission"})
			return
		}
		if !said || len(pkg) > 255 || !packageRe.MatchString(pkg) || inTable(pkg) {
			reply(w, http.StatusBadRequest, map[string]any{"error": "package הוא יישום של הטלפון, ו-on הוא true או false", "code": "input"})
			return
		}
		if why := s.add(pkg, on); why != "" {
			reply(w, http.StatusBadGateway, map[string]any{"error": why, "code": "failed"})
			return
		}
		s.note(caller(r), "tile", pkg, true, "", "")
	}
	if overLink(r) == "" && !s.knowsApps() {
		s.refreshTiles() // the owner's first look: the apps are asked for before the list is shown, not beside it
	}
	reply(w, http.StatusOK, map[string]any{"ok": true, "tiles": s.Tiles(), "remote": overLink(r) != ""})
}
