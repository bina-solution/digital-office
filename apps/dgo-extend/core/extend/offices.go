package extend

// offices.go — «הרחבת הלשכה» of a phone that joined (DGO-4040): every office it reaches, what each gives it and what
// it gives them. The answers are the ones app.py and pair_api.py give this same screen on a computer, for the
// routes a phone has something to say on.

import (
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"sort"
	"strings"

	"github.com/bina-solution/digital-office/apps/dgo-extend/core/link"
)

// offices answers the routes of a phone that joined, and what the phone may give at any time; false for the rest.
func (s *server) offices(w http.ResponseWriter, r *http.Request) bool {
	get := r.Method == http.MethodGet || r.Method == http.MethodHead
	p := r.URL.Path
	if p == "/api/pair/giving" && get {
		// asked before the join too: a code from an office that wants something of the phone is answered with the
		// phone's own apps, each to tick or not (connect.js)
		reply(w, http.StatusOK, s.giving())
		return true
	}
	if s.joining() != "joined" {
		return false
	}
	switch {
	case p == "/api/pair" && get:
		reply(w, http.StatusOK, map[string]any{"home": s.home(), "listen": nil, "dial_only": nil, "items": s.pairs(),
			"phone": true, "stands": standing("joined")})
	case p == "/api/link" && get:
		reply(w, http.StatusOK, map[string]any{"home": s.home(), "items": s.links()})
	case p == "/api/link/gives" && get:
		out := map[string]any{}
		for id := range s.records() {
			out[id] = s.givenTo(id)
		}
		reply(w, http.StatusOK, map[string]any{"offices": out})
	case p == "/api/map" && get:
		home := s.home()
		home["apps"], home["machine"], home["commit"], home["domain"] = []map[string]any{}, map[string]any{}, "", ""
		if s.c.Own != nil {
			home["apps"] = s.c.Own()
		}
		reply(w, http.StatusOK, map[string]any{"home": home, "items": s.mapped(), "clients": []any{}, "at": s.now().Unix()})
	case p == "/api/context" && get:
		reply(w, http.StatusOK, map[string]any{"home": map[string]any{"phone": true}, "machines": []any{}, "machines_error": nil,
			"git_accounts": []any{}, "domains": []any{}, "apps": []any{}, "steps": []any{}})
	case p == "/api/pair/terms" && r.Method == http.MethodPost:
		s.terms(w, r)
	case strings.HasPrefix(p, "/api/pair/") && r.Method == http.MethodDelete:
		office := strings.TrimPrefix(p, "/api/pair/")
		code, err := s.c.Joiner.Forget(office)
		if err != nil {
			reply(w, code, map[string]any{"error": err.Error()})
			return true
		}
		// …and what it was given goes with it: paired again one day, it starts with nothing
		for _, a := range s.c.Gives {
			if a.To(office) {
				_ = s.c.Give(office, a.Alias, false)
			}
		}
		reply(w, http.StatusOK, map[string]any{"ok": true, "office": office,
			"note": "הרשומה והאסימון הוסרו כאן. הלשכה השנייה מסירה את הצד שלה באותה פעולה אצלה."})
	default:
		return false
	}
	return true
}

func (s *server) records() map[string]map[string]any {
	recs, _, err := s.c.Joiner.Records()
	if err != nil {
		return nil
	}
	return recs
}

// home is this phone as another office's screens name it.
func (s *server) home() map[string]any {
	st, herd := s.c.Joiner.Status(), ""
	for _, o := range s.linked() {
		if o.First { // a phone is of the herd it joined first (link/use.go block)
			herd = text(o.Catalog["herd"])
		}
	}
	return map[string]any{"id": st["office"], "label": s.label(), "named": true, "fingerprint": st["fingerprint"], "herd": herd}
}

func text(v any) string { t, _ := v.(string); return t }

// names is an office's name in both languages: a catalog's label is an object, a record's and a passed-on one's may
// be text.
func names(v any, id string) (he, en string) {
	switch l := v.(type) {
	case string:
		he = l
	case map[string]any:
		he, en = text(l["he"]), text(l["en"])
	}
	if he == "" {
		he = en
	}
	if he == "" {
		he = id
	}
	return he, en
}

// linked is every pair by its office's id, as the tunnel and the last catalog have it.
func (s *server) linked() map[string]link.Office {
	out := map[string]link.Office{}
	if s.c.Linked != nil {
		for _, o := range s.c.Linked() {
			out[o.ID] = o
		}
	}
	return out
}

func (s *server) pairs() []map[string]any {
	links, out := s.linked(), []map[string]any{}
	for id, rec := range s.records() {
		t, _ := rec["tunnel"].(map[string]any)
		ident, _ := rec["identity"].(map[string]any)
		he, en := s.nameOf(id, rec, links[id])
		at := ""
		if u, err := url.Parse(text(t["door"])); err == nil {
			at = u.Hostname()
		}
		direction := "use"
		if len(s.givenTo(id)) > 0 {
			direction = "both"
		}
		out = append(out, map[string]any{"office": id, "label": he, "label_en": en, "pair_id": rec["pair_id"], "fingerprint": ident["fingerprint"],
			"direction": direction, "slot": t["slot"], "side": 2, "role": "joiner", "dial": "joiner", "endpoint": at, "port": 443,
			"paired_at": rec["paired_at"]})
	}
	sort.Slice(out, func(i, j int) bool { return text(out[i]["office"]) < text(out[j]["office"]) })
	return out
}

// nameOf is what a linked office calls itself now, or what it was called when the phone joined it.
func (s *server) nameOf(id string, rec map[string]any, o link.Office) (he, en string) {
	if o.Catalog != nil && o.Catalog["label"] != nil {
		return names(o.Catalog["label"], id)
	}
	return names(rec["label"], id)
}

// links is app.py api_link's items for a phone: whether each office answers, by which hop it does not, and its apps.
func (s *server) links() []map[string]any {
	held, out := s.linked(), []map[string]any{}
	for id, rec := range s.records() {
		o := held[id]
		he, en := s.nameOf(id, rec, o)
		state, hop, why := "unknown", "", ""
		tun := map[string]any{"handshake_age_s": nil, "alive": o.Tunnel.Up, "endpoint": ""}
		if o.Tunnel.Handshake > 0 {
			tun["handshake_age_s"] = max(0, s.now().Unix()-o.Tunnel.Handshake)
		}
		var ok any
		switch {
		case o.NoLink != "":
			state, hop, why, ok = "down", "tunnel", "הקישור הזה לא נקרא: "+o.NoLink, false
		case o.Tunnel.Up && o.At == 0 && o.Error != "":
			state, hop, why, ok = "down", "office", "המנהרה אליה חיה, אבל רשימת היישומים שלה עוד לא הגיעה. הטלפון מבקש שוב מעצמו.", false
		case o.Tunnel.Up:
			state, ok = "up", true
		case o.Tunnel.Handshake > 0 || o.At > 0:
			state, hop, why, ok = "down", "tunnel", "אין כרגע חיבור: הטלפון לא ברשת, או שהלשכה כבויה. החיבור חוזר מעצמו.", false
		}
		// a link's direction is the FAR office's role, as a record holds it (declaration.py): it serves this one
		direction := "serve"
		if len(s.givenTo(id)) > 0 {
			direction = "both"
		}
		row := map[string]any{"office": id, "declared": true, "device": "office", "kind": "paired", "side": 2, "direction": direction,
			"label": he, "label_en": en, "herd": text(o.Catalog["herd"]), "state": state, "state_at": o.At, "state_error": o.Error,
			"verdict": map[string]any{"ok": ok, "hop": hop, "why": why}, "tunnel": tun, "transport": "tcp", "commit": text(o.Catalog["commit"]),
			"mark": o.Catalog["mark"], "peer_slot": o.Slot, "endpoint": o.Door, "apps": apps(o.Catalog["apps"], o.Tunnel.Up)}
		via := []map[string]any{}
		for _, sec := range o.Shared {
			sid := text(sec["office"])
			sh, se := names(sec["label"], sid)
			via = append(via, map[string]any{"office": sid, "label": sh, "label_en": se, "herd": text(sec["herd"]), "mark": sec["mark"], "commit": text(sec["commit"]),
				"apps": apps(sec["apps"], o.Tunnel.Up)})
		}
		row["shared"] = via
		out = append(out, row)
	}
	sort.Slice(out, func(i, j int) bool { return text(out[i]["office"]) < text(out[j]["office"]) })
	return out
}

func apps(v any, up bool) []map[string]any {
	list, _ := v.([]any)
	out := []map[string]any{}
	for _, e := range list {
		a, _ := e.(map[string]any)
		if tile, said := a["tile"].(bool); a == nil || said && !tile { // no tile of its own: its screen is inside another app
			continue
		}
		out = append(out, map[string]any{"alias": a["alias"], "app": a["app"], "title": a["title"], "icon": a["icon"], "desc": a["desc"],
			"hidden": false, "ok": up})
	}
	return out
}

// mapped is app.py api_map's items: the links, with each app named as the map draws it — and every office the phone
// reaches through one of them, as an office of its own: the map is of all it reaches, by whichever way.
func (s *server) mapped() []map[string]any {
	named := func(rows []map[string]any) []map[string]any {
		for _, a := range rows {
			he, _ := names(a["title"], text(a["alias"]))
			a["title"], a["api"] = he, false
		}
		return rows
	}
	links, seen := s.links(), map[string]bool{}
	for _, i := range links {
		seen[text(i["office"])] = true
	}
	out := links
	for _, i := range links {
		tun, _ := i["tunnel"].(map[string]any)
		i["handshake_age_s"], i["machine"] = tun["handshake_age_s"], map[string]any{}
		i["apps"] = named(i["apps"].([]map[string]any))
		for _, sec := range i["shared"].([]map[string]any) {
			sec["apps"] = named(sec["apps"].([]map[string]any))
			if id := text(sec["office"]); !seen[id] {
				seen[id] = true
				herd := text(sec["herd"])
				if herd == "" {
					herd = text(i["herd"])
				}
				out = append(out, map[string]any{"office": id, "label": sec["label"], "label_en": sec["label_en"], "herd": herd, "kind": "paired",
					"device": "office", "direction": "serve", "state": i["state"], "state_error": "", "transport": "", "endpoint": "", "commit": sec["commit"],
					"mark": sec["mark"], "handshake_age_s": i["handshake_age_s"], "apps": sec["apps"], "shared": []any{}, "machine": map[string]any{}})
			}
		}
	}
	return out
}

// givenTo is what that office is given now.
func (s *server) givenTo(office string) []map[string]any {
	out := []map[string]any{}
	for _, a := range s.c.Gives {
		if a.To(office) {
			out = append(out, map[string]any{"alias": a.Alias, "name": a.Name, "name_en": a.NameEn})
		}
	}
	return out
}

// giving is pair_api.giving for a phone: nothing for everyone, and by name for each office that was given something.
func (s *server) giving() map[string]any {
	rows := []map[string]any{}
	for _, a := range s.c.Gives {
		rows = append(rows, map[string]any{"alias": a.Alias, "app": a.Alias, "name": a.Name, "name_en": a.NameEn, "given": false, "by_name": true})
	}
	only := map[string]any{}
	for id := range s.records() {
		list := []string{}
		for _, g := range s.givenTo(id) {
			list = append(list, text(g["alias"]))
		}
		only[id] = list
	}
	return map[string]any{"mode": "none", "count": 0, "total": len(rows), "apps": rows, "only": only, "doors": []any{}, "chosen": false}
}

// terms is the owner's word on what ONE office gets from this phone (pair_api.terms). «like everyone» is nothing:
// a phone gives by name only.
func (s *server) terms(w http.ResponseWriter, r *http.Request) {
	var b struct {
		Office, Give string
		Apps         []string
		Take         *bool
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&b); err != nil {
		reply(w, http.StatusBadRequest, map[string]any{"error": "הבקשה לא נקראה"})
		return
	}
	b.Office = strings.ToLower(strings.TrimSpace(b.Office))
	if s.records()[b.Office] == nil {
		reply(w, http.StatusNotFound, map[string]any{"error": "אין כאן לשכה מצומדת בשם הזה"})
		return
	}
	switch b.Give {
	case "same", "none", "some", "all":
	default: // `take` alone: a phone shows what it is given, and the way to stop is to end the pair
		reply(w, http.StatusConflict, map[string]any{"error": s.refusal()})
		return
	}
	for _, a := range s.c.Gives {
		on := b.Give == "all"
		for _, alias := range b.Apps {
			on = on || b.Give == "some" && alias == a.Alias
		}
		if on != a.To(b.Office) {
			if err := s.c.Give(b.Office, a.Alias, on); err != nil {
				reply(w, http.StatusInternalServerError, map[string]any{"error": "הבחירה לא נשמרה: " + err.Error()})
				return
			}
		}
	}
	direction := "use"
	if len(s.givenTo(b.Office)) > 0 {
		direction = "both"
	}
	reply(w, http.StatusOK, map[string]any{"ok": true, "office": b.Office, "direction": direction, "giving": s.giving()})
}
