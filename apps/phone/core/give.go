package phone

// give.go — which offices of the herd this phone lets control it.
//
// A phone that joined an office is linked to it, and nothing more. «הטלפון» sends messages and places calls in
// its owner's name, so it is given only to an office the owner names — here, on the phone, on the app's own
// page («מי שולט בטלפון»). Every other office gets apps of this weight by the herd file, by name
// (apps/computers/herd.yaml `admin_apps`, read by give.py); a phone has no herd file to read and one person
// who decides, and what that person decided is one small file beside the door's log.
//
// A request that came over a link never changes it and never reads it: an office that was given the phone
// cannot give it to another, and cannot learn which others hold it.

import (
	"encoding/json"
	"errors"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// Peer is an office this phone joined, as the page names it.
type Peer struct {
	Office string // its id
	Label  string // what its own screens call it
}

type given struct {
	Offices map[string]int64 `json:"offices"` // office → since when (unix seconds)
}

// grants reads the file; one that is not there yet gives nothing.
func (s *server) grants() (given, error) {
	g := given{Offices: map[string]int64{}}
	if s.c.Grants == "" {
		return g, nil
	}
	raw, err := os.ReadFile(s.c.Grants)
	if errors.Is(err, fs.ErrNotExist) {
		return g, nil
	}
	if err != nil {
		return g, err
	}
	if err := json.Unmarshal(raw, &g); err != nil || g.Offices == nil {
		// unreadable is not «nothing given yet»: the owner's decision is in there, and it is not guessed
		return given{Offices: map[string]int64{}}, errors.New("the file of what this phone gives does not read as one")
	}
	return g, nil
}

// Given says whether the owner gave this phone to that office. A file that does not read gives nothing.
func (s *server) Given(office string) bool {
	s.giveMu.Lock()
	defer s.giveMu.Unlock()
	g, err := s.grants()
	return err == nil && g.Offices[office] > 0
}

// Give is the owner's word on it given on another screen of this phone — «הרחבת הלשכה», beside what that office gives
// (DGO-4040): the one file, and a line in the same log.
func (s *server) Give(office string, on bool) error {
	what := office + " off"
	if on {
		what = office + " on"
	}
	err := s.give(office, on)
	if err != nil {
		s.note("dgo-extend", "give", what, false, "failed", "")
		return err
	}
	s.note("dgo-extend", "give", what, true, "", "")
	return nil
}

func (s *server) give(office string, on bool) error {
	if s.c.Grants == "" {
		return errors.New("this office keeps no record of what its phone gives")
	}
	s.giveMu.Lock()
	defer s.giveMu.Unlock()
	g, err := s.grants()
	if err != nil {
		// A file that does not read gave nothing (Given), so the owner's decision starts from nothing — and it
		// must be takeable: a phone whose file was cut by a power loss could otherwise never be taken back or
		// given again (the second reader, 2026-12-18). What was there is kept beside it, not written over.
		if _, gone := os.Stat(s.c.Grants); gone != nil {
			return err
		}
		if err := os.Rename(s.c.Grants, s.c.Grants+".unreadable"); err != nil {
			return err
		}
		s.c.Logf("the phone: the file of what it gives did not read; kept as %s.unreadable, and the owner's decision starts a new one", filepath.Base(s.c.Grants))
		g = given{Offices: map[string]int64{}}
	}
	if on {
		if g.Offices[office] == 0 {
			g.Offices[office] = s.now().Unix()
		}
	} else {
		delete(g.Offices, office)
	}
	raw, err := json.Marshal(g)
	if err != nil {
		return err
	}
	return writeWhole(s.c.Grants, raw)
}

// writeWhole puts a file where a power cut leaves the old one or the new one.
func writeWhole(to string, raw []byte) error {
	// written beside, synced, then renamed: a power loss leaves the old decision or the new one, never half of one
	part := to + ".part"
	f, err := os.OpenFile(part, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o600)
	if err != nil {
		return err
	}
	_, err = f.Write(raw)
	if err == nil {
		err = f.Sync()
	}
	if e := f.Close(); err == nil {
		err = e
	}
	if err == nil {
		err = os.Rename(part, to)
	}
	if err != nil {
		os.Remove(part)
		return err
	}
	// The new name is on disk only once its folder is: without this a power cut after «saved» could bring the
	// old file back — a phone still given to an office its owner had just taken it from (the second reader).
	if dir, derr := os.Open(filepath.Dir(to)); derr == nil {
		err = dir.Sync()
		dir.Close()
	}
	return err
}

// overLink is the office a request came from over a link, as the link's door wrote it, or "".
func overLink(r *http.Request) string { return strings.TrimSpace(r.Header.Get("X-Dgo-Office")) }

// giveRoutes answers GET and POST /api/give: the offices this phone joined, which of them hold it, and the
// owner's change of that.
func (s *server) giveRoutes(w http.ResponseWriter, r *http.Request, post bool, office string, on, said bool) {
	if overLink(r) != "" {
		if post {
			reply(w, http.StatusForbidden, map[string]any{"error": "מי שולט בטלפון נקבע רק בטלפון עצמו", "code": "local"})
			return
		}
		reply(w, http.StatusOK, map[string]any{"ok": true, "remote": true, "offices": []any{}})
		return
	}
	var peers []Peer
	if s.c.Paired != nil {
		peers = s.c.Paired()
	}
	if post {
		known := false
		for _, p := range peers {
			known = known || p.Office == office
		}
		switch {
		case !said:
			reply(w, http.StatusBadRequest, map[string]any{"error": "on הוא true או false", "code": "input"})
			return
		case !known && on: // taking it back from an office that is gone is still taking it back
			reply(w, http.StatusBadRequest, map[string]any{"error": "הטלפון לא צומד ללשכה כזו", "code": "input"})
			return
		}
		what := office + " off"
		if on {
			what = office + " on"
		}
		if err := s.give(office, on); err != nil {
			s.note(caller(r), "give", what, false, "failed", "")
			reply(w, http.StatusInternalServerError, map[string]any{"error": "ההחלטה לא נשמרה: " + err.Error(), "code": "failed"})
			return
		}
		s.note(caller(r), "give", what, true, "", "")
	}
	s.giveMu.Lock()
	g, err := s.grants()
	s.giveMu.Unlock()
	links := map[string]any{}
	if s.c.Links != nil {
		links = s.c.Links()
	}
	rows := []map[string]any{}
	for _, p := range peers {
		row := map[string]any{"office": p.Office, "label": p.Label, "given": g.Offices[p.Office] > 0, "since": g.Offices[p.Office]}
		if st, ok := links[p.Office]; ok {
			row["link"] = st
		}
		rows = append(rows, row)
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i]["office"].(string) < rows[j]["office"].(string) })
	out := map[string]any{"ok": true, "offices": rows}
	if err != nil {
		out["error"] = "מה שהטלפון נותן לא נקרא, ולכן הוא לא נתון לאף לשכה: " + err.Error()
	}
	reply(w, http.StatusOK, out)
}

// Tile is the app's tile as its manifest in the office root draws it — what a catalog says of it to an office
// it is given to, read from the one place it is written.
type Tile struct {
	Title  map[string]string
	Icon   string
	Group  string
	Desc   string
	Order  int
	Health string
}

// TileOf reads apps/phone/app.json in the office root.
func TileOf(root string) (Tile, error) {
	var m struct {
		Title   map[string]string `json:"title"`
		Routing []struct {
			Module struct {
				Group string `json:"group"`
				Icon  string `json:"icon"`
				Desc  string `json:"desc"`
				Order int    `json:"order"`
			} `json:"module"`
		} `json:"routing"`
	}
	raw, err := os.ReadFile(filepath.Join(root, "apps", "phone", "app.json"))
	if err != nil {
		return Tile{}, err
	}
	if err := json.Unmarshal(raw, &m); err != nil {
		return Tile{}, err
	}
	if len(m.Routing) == 0 || m.Title["he"] == "" {
		return Tile{}, errors.New("apps/phone/app.json draws no tile")
	}
	mod := m.Routing[0].Module
	return Tile{Title: m.Title, Icon: mod.Icon, Group: mod.Group, Desc: mod.Desc, Order: mod.Order, Health: "/healthz"}, nil
}
