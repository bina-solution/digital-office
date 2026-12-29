package phone

import (
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

// «עזריה במסך» (DGO-4493): a few steps on the phone's screen in one request. The phone does them one after the other by
// what is written on each thing, Azaria is seen doing them, and the answer says how each ended and what is on the screen
// now (Steps.java). What a step may hold is said here, once: a step with anything else in it is refused whole, before
// the first one is done.

// doWait is how long the core waits for a group: the phone stops taking steps after 40 s, and one question to the person
// may be on the screen for 25 s more.
const doWait = 80 * time.Second

const mostSteps = 12

var (
	runRe = regexp.MustCompile(`^[A-Za-z0-9._-]{1,64}$`)

	// each step: the fields it must have, and those it may. A field is words unless it is in stepNumbers or stepFlags.
	stepFields = map[string]struct{ must, may []string }{
		"say":    {[]string{"say"}, nil},
		"open":   {[]string{"app"}, nil},
		"use":    {[]string{"app", "act"}, []string{"q"}},
		"tap":    {[]string{"to"}, []string{"nth", "role", "scroll", "expect", "risk", "slow", "ms"}},
		"hold":   {[]string{"to"}, []string{"nth", "role", "scroll", "expect", "ms"}},
		"type":   {[]string{"text"}, []string{"to", "nth", "enter", "scroll", "ms"}},
		"enter":  {nil, nil},
		"scroll": {nil, []string{"dir"}},
		"key":    {[]string{"key"}, nil},
		"wait":   {[]string{"for"}, []string{"ms"}},
		"ask":    {[]string{"say", "options"}, []string{"words"}},
		"done":   {[]string{"say"}, []string{"at"}},
		"stuck":  {[]string{"say"}, nil},
	}
	stepNumbers = map[string]int{"nth": 50, "ms": 20_000}
	stepFlags   = map[string]bool{"scroll": true, "slow": true, "enter": true}
	stepRoles   = map[string]bool{"edit": true, "button": true, "switch": true, "text": true}
	stepRisks   = map[string]bool{"send": true, "delete": true, "pay": true}
)

// steps reads a group as the bridge takes it, what the log says of it, or what is wrong with it.
func steps(raw any) (out []any, what, wrong string) {
	list, _ := raw.([]any)
	if len(list) == 0 || len(list) > mostSteps {
		return nil, "", "steps הוא רשימה של 1 עד " + strconv.Itoa(mostSteps) + " צעדים"
	}
	kinds := make([]string, 0, len(list))
	for i, one := range list {
		at := "צעד " + strconv.Itoa(i+1) + ": "
		s, _ := one.(map[string]any)
		do, _ := s["do"].(string)
		f, ok := stepFields[do]
		if !ok {
			return nil, "", at + "do הוא אחד מ-say, open, use, tap, hold, type, enter, scroll, key, wait, ask, done, stuck"
		}
		allowed := map[string]bool{"do": true, "say": true, "next": true}
		for _, k := range f.may {
			allowed[k] = true
		}
		for _, k := range f.must {
			allowed[k] = true
			if v, there := s[k]; !there || v == "" {
				return nil, "", at + "חסר " + k
			}
		}
		clean := map[string]any{}
		for k, v := range s {
			if !allowed[k] {
				return nil, "", at + "אין בצעד " + do + " שדה בשם " + k
			}
			if !field(k, v) {
				return nil, "", at + k + " אינו כפי שצריך"
			}
			clean[k] = v
		}
		switch do {
		case "open":
			app := s["app"].(string)
			for _, u := range uses {
				if u.ID == app {
					app = u.Package
				}
			}
			if len(app) > 255 || !packageRe.MatchString(app) {
				return nil, "", at + "app אינו שם של יישום"
			}
			delete(clean, "app")
			clean["package"] = app
			do += " " + app
		case "use":
			q, _ := s["q"].(string)
			ask, ok := askOf(s["app"].(string), s["act"].(string), q)
			if !ok || ask["how"] == "media" {
				return nil, "", at + "app ו-act הם מהרשימה ב-GET /api/use, ו-q הוא מה לבקש"
			}
			ask["do"], ask["say"], ask["next"] = "open", str(s["say"]), str(s["next"])
			clean = ask
			do += " " + s["app"].(string) + " " + s["act"].(string)
		case "key":
			if !keys[s["key"].(string)] {
				return nil, "", at + "key הוא home, back, recents או notifications"
			}
		}
		out = append(out, clean)
		kinds = append(kinds, do)
	}
	// what was pressed and written is the owner's own: the log says the kinds of the steps, never their words
	return out, strings.Join(kinds, ", "), ""
}

func str(v any) string { s, _ := v.(string); return s }

// field says whether one value of a step is of its kind and within its bounds.
func field(k string, v any) bool {
	if most, ok := stepNumbers[k]; ok {
		n, ok := v.(float64)
		return ok && n == float64(int(n)) && n >= 0 && int(n) <= most
	}
	if stepFlags[k] {
		_, ok := v.(bool)
		return ok
	}
	switch k {
	case "options":
		l, _ := v.([]any)
		for _, o := range l {
			if s, ok := o.(string); !ok || s == "" || utf8.RuneCountInString(s) > 30 {
				return false
			}
		}
		return len(l) >= 1 && len(l) <= 4
	case "at":
		l, _ := v.([]any)
		for _, o := range l {
			if n, ok := o.(float64); !ok || n < 0 || n > 10_000 {
				return false
			}
		}
		return len(l) == 4
	}
	s, ok := v.(string)
	if !ok || !utf8.ValidString(s) {
		return false
	}
	switch k {
	case "text", "words":
		return utf8.RuneCountInString(s) <= 1000
	case "say", "next":
		return utf8.RuneCountInString(s) <= 120 // two lines on the phone: more than that nobody reads while it moves
	case "role":
		return stepRoles[s]
	case "risk":
		return stepRisks[s]
	case "dir":
		return s == "up" || s == "down"
	}
	return utf8.RuneCountInString(s) <= 200
}

// doRoutes is POST /api/do {run, steps, new} and POST /api/do/stop.
func (s *server) doRoutes(w http.ResponseWriter, r *http.Request, p string, b map[string]any) {
	if p == "/api/do/stop" {
		s.do(w, r, map[string]any{"op": "do.stop"}, "")
		return
	}
	run := str(b["run"])
	if !runRe.MatchString(run) {
		reply(w, http.StatusBadRequest, map[string]any{"error": "run הוא שם המשימה: אותיות באנגלית, ספרות, נקודה או מקף, עד 64", "code": "input"})
		return
	}
	list, what, wrong := steps(b["steps"])
	if wrong != "" {
		reply(w, http.StatusBadRequest, map[string]any{"error": wrong, "code": "input"})
		return
	}
	fresh, _ := b["new"].(bool)
	s.do(w, r, map[string]any{"op": "do", "run": run, "new": fresh, "steps": list}, what)
}
