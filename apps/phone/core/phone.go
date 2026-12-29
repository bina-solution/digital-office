// Package phone is «הטלפון» — apps/phone — the phone itself as the office's computer (DGO-3686). On every other
// office `computers` gives the herd the machine the office runs on: a command, a file, a terminal. A phone's
// machine is the phone, and what it does is not a shell: it sends a message, places a call, opens an app, shows
// its screen. This is that surface, answered in the office core's own process and reached like every app of the
// office — /a/phone/ behind the edge and the sign-in — so whoever may use the office's apps (its owner, an office
// of the herd the phone gives it to, Azaria through that office) may use the phone, and nobody else.
//
// The core cannot do any of it itself: only the Android app holds the permissions (SMS, calls) and the one
// service Android lets operate the device (its accessibility service, «שליטה בטלפון»). So the app listens on a
// Unix socket in the core's own directory (Phone.java) — the directory is its owner's alone, whatever connects is
// this app — and every route here is one question to it:
//
//	→ {"op": "sms.send", "to": "…", "text": "…"}\n
//	← {"ok": true, …}\n                      or {"ok": false, "code": "permission", "needs": "sms", "error": "…"}\n
//	← … "bytes": N}\n and N bytes after it     (the screenshot's PNG)
//
// The routes, as the console's door hands them over (the request at "/" + the rest of the path):
//
//	GET  /api/status                 the phone: model, Android, battery, network, and what its owner allowed
//	GET  /api/sms?limit=&box=        the last messages (all · inbox · sent)
//	POST /api/sms/send {to, text}    a message — it reaches a person
//	POST /api/sms/show {to}          the conversation with a number, opened in the phone's messages app
//	GET  /api/calls?limit=           the call log
//	POST /api/call {to}              a call — it reaches a person;  POST /api/call/end
//	GET  /api/apps                   the apps a person can open on the phone
//	POST /api/apps/open {package}    one of them, opened
//	GET  /api/use                    the apps that can be asked for something in one act, and what (use.go)
//	POST /api/use {app, act, q}      one of those acts: play a song, go to a place, open an address
//	GET  /api/tiles                  the apps the linked offices show as their own (tiles.go);  POST {package, on}
//	GET  /api/tile                   which app this page stands for, when it was opened as one
//	GET  /api/screen                 the screen now, a PNG (?as=json: the same picture, base64, in the answer)
//	GET  /api/screen/text            what is written on it
//	POST /api/input {action, …}      tap · swipe · type · key (home, back, recents, notifications)
//	POST /api/contacts/find {q}      the owner's contacts whose name holds q: five at most, name · number · label
//	GET  /api/location               where the phone is now: lat, lon, accuracy_m, at
//	POST /api/reminders {at, text}   a reminder that rings on the phone at its time, offline too
//	GET  /api/reminders              the reminders that have not rung yet;  POST /api/reminders/cancel {id}
//	POST /api/navigate {to}          the phone's navigation app, opened on a destination (a place's name, or lat,lon)
//	GET  /api/log?limit=             who asked what, and whether it was done
//	GET  / and the screen's files    <root>/apps/phone/static
//
// Two things are the core's own, whatever the app would do: what is asked is checked here (a number is a number,
// a package a package name, a time a time), and what is asked is counted — ten messages and five calls a minute,
// and a ceiling on whatever else rings, opens a screen or reads what is the owner's own — so nothing that loops can
// spend the owner's phone. Everything asked is written to the log, and the log keeps no name, no place and no text:
// a contact is asked by name in the request's BODY (a URL is written to the edge's log), and its row says only that
// one was asked.
package phone

import (
	"bufio"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
	"unicode/utf8"

	"github.com/bina-solution/digital-office/platform/golib/screen"
)

// Socket is the app's bridge in the core's directory (Phone.java listens there).
const Socket = "phone.sock"

// screenDir is where an office root carries the app's screen.
var screenDir = filepath.Join("apps", "phone", "static")

// Config is what the core gives the door.
type Config struct {
	Root   string // the office root: the screen's files
	Socket string // the app's bridge: a Unix socket in the core's own directory
	Log    string // the file every asked action is written to (JSON lines), or "" for none
	Logf   func(string, ...any)
	// Grants is the file of the offices this phone is given to (give.go), or "" where it is given to none.
	Grants string
	// Paired are the offices this phone joined, and Links how each one's tunnel stands — what «מי שולט בטלפון»
	// shows. Either may be nil: an office with no join.
	Paired func() []Peer
	Links  func() map[string]any
}

// Door is «הטלפון» as the core holds it: the handler, and what the link asks of it (Given).
type Door = server

type server struct {
	c      Config
	now    func() time.Time
	ask    func(ctx context.Context, req map[string]any) (map[string]any, []byte, error)
	mu     sync.Mutex
	spent  map[string][]time.Time // op → when each counted one was let through, the last minute's
	acts   atomic.Uint64          // the acts that reach a person, counted: half of each one's id in the log
	giveMu sync.Mutex             // the grants file, read and written

	tileMu  sync.Mutex // what follows: the phone's apps as tiles (tiles.go)
	shown   shown
	askedAt time.Time
	asking  bool
}

// New answers «הטלפון».
func New(c Config) *Door {
	if c.Logf == nil {
		c.Logf = func(string, ...any) {}
	}
	s := &server{c: c, now: time.Now, spent: map[string][]time.Time{}}
	s.ask = s.bridge
	return s
}

// perMinute is how many of an act one minute may hold: the two that reach a person, and (DGO-4374) the ones that
// read what is the owner's own — his contacts, his place — ring on his phone or open a screen on it.
var perMinute = map[string]int{"sms.send": 10, "call": 5, "contacts.find": 30, "location": 20, "remind": 10, "navigate": 10, "app.ask": 20}

// reaches are the acts that reach a person: each is written to the log BEFORE the phone is asked (do).
var reaches = map[string]bool{"sms.send": true, "call": true}

// The sentences a person reads. Hebrew: the office's language; the code beside each is what a caller switches on.
const (
	sayNoBridge = "הגשר אל הטלפון לא עונה: היישום של הלשכה לא רץ כרגע במכשיר."
	sayTooMany  = "יותר מדי בדקה אחת — הטלפון של הבעלים לא נשרף על לולאה. נסו שוב בעוד דקה."
	sayWhen     = "at הוא מתי התזכורת: בעוד כמה זמן (+10m, +2h, +1d), שעה (18:30), תאריך ושעה (2026-12-28T09:00), " +
		"או זמן מלא עם אזור — לא בעבר, ולא רחוק משנה"
)

var (
	// digits, and a leading plus. Never * or #: «**21*…#» dialled as a call is the network's own command — it
	// forwards every call of the owner's elsewhere — and it would read in the log as one more call
	numberRe  = regexp.MustCompile(`^\+?[0-9]{2,20}$`)
	packageRe = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$`)
	keys      = map[string]bool{"home": true, "back": true, "recents": true, "notifications": true}
	boxes     = map[string]bool{"all": true, "inbox": true, "sent": true}
	// a reminder's time, as a person or an agent writes it (remindAt)
	aheadRe = regexp.MustCompile(`^\+([0-9]{1,5})([mhd])$`)
	clockRe = regexp.MustCompile(`^([01]?[0-9]|2[0-3]):[0-5][0-9]$`)
	localRe = regexp.MustCompile(`^([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([01]?[0-9]|2[0-3])(:[0-5][0-9](:[0-5][0-9])?)$`)
	// a place as two numbers: latitude, longitude (navigate)
	placeRe = regexp.MustCompile(`^(-?[0-9]{1,2}(?:\.[0-9]{1,8})?)\s*,\s*(-?[0-9]{1,3}(?:\.[0-9]{1,8})?)$`)
)

// remindAhead is how far ahead a reminder may be set.
const remindAhead = 366 * 24 * time.Hour

// remindAt is a reminder's time as the bridge takes it, or false for what is not a time. A time that names its
// moment — «in ten minutes», a full time with its zone — is that moment here (`at`, milliseconds). A time of day
// with no zone («18:30», «2026-12-28T09:00») is the OWNER's clock, and only the app knows it: the core is Go with
// no zone file under it on Android (it would read every such time as UTC), so it goes as written (`local`) and
// the app resolves it in the phone's own zone.
func remindAt(raw string, now time.Time) (map[string]any, bool) {
	if m := aheadRe.FindStringSubmatch(raw); m != nil {
		n, _ := strconv.Atoi(m[1])
		d := time.Duration(n) * map[string]time.Duration{"m": time.Minute, "h": time.Hour, "d": 24 * time.Hour}[m[2]]
		if n < 1 || d > remindAhead {
			return nil, false
		}
		return map[string]any{"at": now.Add(d).UnixMilli()}, true
	}
	if t, err := time.Parse(time.RFC3339, raw); err == nil {
		if t.Before(now.Add(-time.Minute)) || t.After(now.Add(remindAhead)) {
			return nil, false
		}
		return map[string]any{"at": t.UnixMilli()}, true
	}
	if clockRe.MatchString(raw) {
		if len(raw) == 4 {
			raw = "0" + raw
		}
		return map[string]any{"local": raw}, true
	}
	if m := localRe.FindStringSubmatch(raw); m != nil {
		if len(m[2]) == 1 { // «9:00» is nine o'clock: the phone reads two digits
			m[2] = "0" + m[2]
		}
		return map[string]any{"local": m[1] + "T" + m[2] + m[3]}, true
	}
	return nil, false
}

// place is where a navigation goes, as the bridge takes it: two numbers that are a point on the earth as `lat`
// and `lon`, anything else as the words a person said (`to`) — or false for neither.
func place(raw string) (map[string]any, bool) {
	if m := placeRe.FindStringSubmatch(raw); m != nil {
		lat, _ := strconv.ParseFloat(m[1], 64)
		lon, _ := strconv.ParseFloat(m[2], 64)
		if lat < -90 || lat > 90 || lon < -180 || lon > 180 {
			return nil, false
		}
		return map[string]any{"lat": lat, "lon": lon}, true
	}
	if raw == "" || !utf8.ValidString(raw) || utf8.RuneCountInString(raw) > 200 || strings.ContainsAny(raw, "\r\n\x00") {
		return nil, false
	}
	return map[string]any{"to": raw}, true
}

// number is a phone number as a person writes it — spaces, dashes and brackets dropped — or "".
func number(raw string) string {
	n := strings.Map(func(r rune) rune {
		if r == ' ' || r == '-' || r == '(' || r == ')' || r == '\u00a0' {
			return -1
		}
		return r
	}, strings.TrimSpace(raw))
	if !numberRe.MatchString(n) {
		return ""
	}
	return n
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	get := r.Method == http.MethodGet || r.Method == http.MethodHead
	if p == "/healthz" {
		reply(w, http.StatusOK, map[string]any{"ok": true})
		return
	}
	if strings.HasPrefix(p, "/api/") {
		s.api(w, r, p, get)
		return
	}
	if !get {
		http.NotFound(w, r)
		return
	}
	file := r.Clone(r.Context())
	if strings.HasPrefix(p, "/static/") {
		file.URL.Path = strings.TrimPrefix(p, "/static")
	}
	if !screen.Serve(w, file, filepath.Join(s.c.Root, screenDir)) {
		http.NotFound(w, r)
	}
}

func (s *server) api(w http.ResponseWriter, r *http.Request, p string, get bool) {
	post := r.Method == http.MethodPost
	var b map[string]any
	if post {
		if err := json.NewDecoder(io.LimitReader(r.Body, 64<<10)).Decode(&b); err != nil && !errors.Is(err, io.EOF) {
			reply(w, http.StatusBadRequest, map[string]any{"error": "הבקשה אינה JSON", "code": "input"})
			return
		}
	}
	str := func(k string) string { v, _ := b[k].(string); return v }
	num := func(k string) (int, bool) {
		f, ok := b[k].(float64)
		if !ok || f != float64(int(f)) || f < 0 || f > 10000 {
			return 0, false
		}
		return int(f), true
	}
	limit := func() int {
		n, err := strconv.Atoi(r.URL.Query().Get("limit"))
		if err != nil || n < 1 {
			return 20
		}
		return min(n, 200)
	}
	bad := func(say string) { reply(w, http.StatusBadRequest, map[string]any{"error": say, "code": "input"}) }

	switch {
	case p == "/api/status" && get:
		s.do(w, r, map[string]any{"op": "status"}, "")
	case p == "/api/sms" && get:
		box := r.URL.Query().Get("box")
		if box == "" {
			box = "all"
		}
		if !boxes[box] {
			bad("box הוא all, inbox או sent")
			return
		}
		s.do(w, r, map[string]any{"op": "sms.list", "limit": limit(), "box": box}, "")
	case p == "/api/sms/send" && post:
		to, text := number(str("to")), strings.TrimSpace(str("text"))
		switch {
		case to == "":
			bad("המספר אינו מספר טלפון")
		case text == "" || !utf8.ValidString(text) || utf8.RuneCountInString(text) > 1000:
			bad("ההודעה ריקה, או ארוכה מ-1000 תווים")
		default:
			s.do(w, r, map[string]any{"op": "sms.send", "to": to, "text": text}, to)
		}
	case p == "/api/sms/show" && post:
		to := number(str("to"))
		if to == "" {
			bad("המספר אינו מספר טלפון")
			return
		}
		s.do(w, r, map[string]any{"op": "sms.show", "to": to}, to)
	case p == "/api/calls" && get:
		s.do(w, r, map[string]any{"op": "calls", "limit": limit()}, "")
	case p == "/api/call" && post:
		to := number(str("to"))
		if to == "" {
			bad("המספר אינו מספר טלפון")
			return
		}
		s.do(w, r, map[string]any{"op": "call", "to": to}, to)
	case p == "/api/call/end" && post:
		s.do(w, r, map[string]any{"op": "call.end"}, "")
	case p == "/api/apps" && get:
		s.do(w, r, map[string]any{"op": "apps"}, "")
	case p == "/api/apps/open" && post:
		pkg := str("package")
		if len(pkg) > 255 || !packageRe.MatchString(pkg) {
			bad("package אינו שם של יישום (למשל com.android.settings)")
			return
		}
		s.do(w, r, map[string]any{"op": "app.open", "package": pkg}, pkg)
	case p == "/api/use" && get:
		reply(w, http.StatusOK, map[string]any{"ok": true, "apps": uses})
	case p == "/api/use" && post:
		req, ok := askOf(str("app"), str("act"), str("q"))
		if !ok {
			bad("app ו-act הם מהרשימה ב-GET /api/use, ו-q הוא מה לבקש (עד 500 תווים; לסרטון — הכתובת או המזהה שלו)")
			return
		}
		s.do(w, r, req, str("app")+" "+str("act")) // what was asked for is the owner's own: not in the log
	case p == "/api/screen" && get:
		s.do(w, r, map[string]any{"op": "screen"}, "")
	case p == "/api/screen/text" && get:
		s.do(w, r, map[string]any{"op": "screen.read"}, "")
	case p == "/api/input" && post:
		req, what, ok := input(str, num)
		if !ok {
			bad("action הוא tap {x,y}, swipe {x1,y1,x2,y2,ms}, type {text} או key {key: home|back|recents|notifications}")
			return
		}
		s.do(w, r, req, what)
	case (p == "/api/do" || p == "/api/do/stop") && post:
		s.doRoutes(w, r, p, b)
	case p == "/api/contacts/find" && post:
		q := strings.TrimSpace(str("q"))
		if q == "" || !utf8.ValidString(q) || utf8.RuneCountInString(q) > 80 {
			bad("q הוא שם של איש קשר או חלק ממנו, עד 80 תווים")
			return
		}
		// the name is the owner's own: asked of the phone, and the log's row says only that a contact was asked
		s.do(w, r, map[string]any{"op": "contacts.find", "q": q}, "")
	case p == "/api/location" && get:
		s.do(w, r, map[string]any{"op": "location"}, "")
	case p == "/api/reminders" && get:
		s.do(w, r, map[string]any{"op": "reminders"}, "")
	case p == "/api/reminders" && post:
		text := strings.TrimSpace(str("text"))
		req, ok := remindAt(strings.TrimSpace(str("at")), s.now())
		switch {
		case !ok:
			bad(sayWhen)
		case text == "" || !utf8.ValidString(text) || utf8.RuneCountInString(text) > 500:
			bad("התזכורת ריקה, או ארוכה מ-500 תווים")
		default:
			req["op"], req["text"] = "remind", text
			s.do(w, r, req, "") // its words are never in the log, as a message's are not
		}
	case p == "/api/reminders/cancel" && post:
		id, ok := b["id"].(float64)
		if !ok || id != float64(int64(id)) || id < 1 || id > 1e9 {
			bad("id הוא מספר התזכורת, כפי ש-reminders מראה אותו")
			return
		}
		s.do(w, r, map[string]any{"op": "reminder.cancel", "id": int64(id)}, strconv.FormatInt(int64(id), 10))
	case p == "/api/navigate" && post:
		req, ok := place(strings.TrimSpace(str("to")))
		if !ok {
			bad("to הוא היעד: שם של מקום או כתובת (עד 200 תווים), או שני מספרים — רוחב,אורך")
			return
		}
		req["op"] = "navigate"
		s.do(w, r, req, "") // where the owner goes is his own: not in the log
	case p == "/api/give" && (get || post):
		on, said := b["on"].(bool)
		s.giveRoutes(w, r, post, strings.TrimSpace(str("office")), on, said)
	case (p == "/api/tile" && get) || (p == "/api/tiles" && (get || post)):
		on, said := b["on"].(bool)
		s.tileRoutes(w, r, p, post, str("package"), on, said)
	case p == "/api/log" && get:
		reply(w, http.StatusOK, map[string]any{"log": s.tail(limit(), overLink(r))})
	default:
		reply(w, http.StatusNotFound, map[string]any{"error": "אין כזה", "code": "none"})
	}
}

// input is one act on the screen as the bridge takes it, what the log says of it, and whether it reads as one.
func input(str func(string) string, num func(string) (int, bool)) (map[string]any, string, bool) {
	switch str("action") {
	case "tap":
		x, okx := num("x")
		y, oky := num("y")
		return map[string]any{"op": "tap", "x": x, "y": y}, fmt.Sprintf("%d,%d", x, y), okx && oky
	case "swipe":
		x1, a := num("x1")
		y1, b := num("y1")
		x2, c := num("x2")
		y2, d := num("y2")
		ms, e := num("ms")
		if !e {
			ms, e = 300, true
		}
		return map[string]any{"op": "swipe", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "ms": max(50, min(ms, 5000))},
			fmt.Sprintf("%d,%d→%d,%d", x1, y1, x2, y2), a && b && c && d && e
	case "type":
		t := str("text")
		return map[string]any{"op": "type", "text": t}, fmt.Sprintf("%d תווים", utf8.RuneCountInString(t)),
			t != "" && utf8.ValidString(t) && utf8.RuneCountInString(t) <= 1000
	case "key":
		k := str("key")
		return map[string]any{"op": "key", "key": k}, k, keys[k]
	}
	return nil, "", false
}

// do asks the app one thing and answers what it said: its fields as JSON (a screenshot as its PNG), a refusal
// with its code — 403 what the owner has not allowed, 501 what this Android cannot do, 502 what failed, 503 no
// app to ask — and writes the act to the log. An act that reaches a person is counted first.
func (s *server) do(w http.ResponseWriter, r *http.Request, req map[string]any, what string) {
	op, _ := req["op"].(string)
	who := caller(r)
	if overLink(r) != "" {
		// The app is told the act comes from afar: an office that holds the phone drives the phone, never the
		// office that lives in it (PhoneControl refuses its own screens to such an act).
		req["far"] = true
	}
	id := ""
	if n := perMinute[op]; n > 0 {
		if !s.spend(op, n) {
			s.note(who, op, what, false, "rate", "")
			reply(w, http.StatusTooManyRequests, map[string]any{"error": sayTooMany, "code": "rate"})
			return
		}
		if reaches[op] {
			// An act that reaches a person is written BEFORE the phone is asked: a core that dies while the radio
			// still holds the message leaves a row that says it was asked, not a sent message nobody recorded.
			id = strconv.FormatInt(s.now().Unix(), 36) + "." + strconv.FormatUint(s.acts.Add(1), 36)
			s.note(who, op, what, false, "asked", id)
		}
	}
	wait := 45 * time.Second
	if op == "do" {
		wait = doWait
	}
	ctx, cancel := context.WithTimeout(r.Context(), wait)
	defer cancel()
	out, body, err := s.ask(ctx, req)
	if err != nil {
		s.note(who, op, what, false, "bridge", id)
		s.c.Logf("the phone's bridge: %s: %v", op, err)
		reply(w, http.StatusServiceUnavailable, map[string]any{"error": sayNoBridge, "code": "bridge"})
		return
	}
	if ok, _ := out["ok"].(bool); !ok {
		code, _ := out["code"].(string)
		// pending: the phone took the message and the network has not confirmed it — not a failure, so never
		// answered as one. busy: the phone did nothing, and says so. declined: the owner, asked on the phone's own
		// screen (the press sheet's confirm, DGO-4374), said no or did not answer — nothing was done.
		status := map[string]int{"permission": http.StatusForbidden, "unsupported": http.StatusNotImplemented,
			"input": http.StatusBadRequest, "pending": http.StatusGatewayTimeout,
			"busy": http.StatusTooManyRequests, "declined": http.StatusForbidden, "locked": http.StatusConflict}[code]
		if status == 0 {
			status, code = http.StatusBadGateway, "failed"
		}
		out["code"] = code
		s.note(who, op, what, false, code, id)
		reply(w, status, out)
		return
	}
	s.note(who, op, what, true, "", id)
	if body != nil && r.URL.Query().Get("as") == "json" {
		// A caller whose channel carries text only (`dgo remote` prints a body as text; an agent reads JSON) asks
		// for the picture inside the answer: the same PNG, base64, with its size.
		out["type"], out["bytes"], out["png"] = "image/png", len(body), base64.StdEncoding.EncodeToString(body)
		reply(w, http.StatusOK, out)
		return
	}
	if body != nil {
		w.Header().Set("Content-Type", "image/png")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Length", strconv.Itoa(len(body)))
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(body)
		return
	}
	delete(out, "bytes")
	reply(w, http.StatusOK, out)
}

// spend lets one more of op through when the last minute holds fewer than n, and counts it.
func (s *server) spend(op string, n int) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.now()
	kept := s.spent[op][:0]
	for _, t := range s.spent[op] {
		if now.Sub(t) < time.Minute {
			kept = append(kept, t)
		}
	}
	if len(kept) >= n {
		s.spent[op] = kept
		return false
	}
	s.spent[op] = append(kept, now)
	return true
}

// caller is who asked, as the edge wrote it: the person signed in, or the office of the herd that came through
// the link; "local" for the core's own hop.
func caller(r *http.Request) string {
	v := strings.TrimSpace(r.Header.Get("X-authentik-username"))
	if v == "" {
		v = strings.TrimSpace(r.Header.Get("X-Dgo-Office"))
	}
	if v == "" {
		return "local"
	}
	if len(v) > 80 {
		v = v[:80]
	}
	return v
}

// maxAnswer bounds what the app may send back: a line of JSON (a long message list), and a screenshot.
const (
	maxLine = 4 << 20
	maxBody = 32 << 20
)

// bridge asks the app, on this door's socket.
func (s *server) bridge(ctx context.Context, req map[string]any) (map[string]any, []byte, error) {
	return askApp(ctx, s.c.Socket, req)
}

// askApp is one question to the app: a connection, the question a line of JSON, its answer one line of JSON
// and, when it says so, bytes after.
func askApp(ctx context.Context, socket string, req map[string]any) (map[string]any, []byte, error) {
	var d net.Dialer
	dial, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	conn, err := d.DialContext(dial, "unix", socket)
	if err != nil {
		return nil, nil, err
	}
	defer conn.Close()
	if dl, ok := ctx.Deadline(); ok {
		_ = conn.SetDeadline(dl)
	}
	line, err := json.Marshal(req)
	if err != nil {
		return nil, nil, err
	}
	if _, err := conn.Write(append(line, '\n')); err != nil {
		return nil, nil, err
	}
	br := bufio.NewReaderSize(conn, 64<<10)
	raw, err := readLine(br, maxLine)
	if err != nil {
		return nil, nil, err
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		return nil, nil, fmt.Errorf("the app's answer is not JSON: %v", err)
	}
	if out == nil { // the line was `null`: valid JSON, and no answer
		return nil, nil, errors.New("the app's answer is not a JSON object")
	}
	n, _ := out["bytes"].(float64)
	if n <= 0 {
		return out, nil, nil
	}
	if n > maxBody {
		return nil, nil, fmt.Errorf("the app's answer carries %d bytes, more than %d", int64(n), maxBody)
	}
	body := make([]byte, int(n))
	if _, err := io.ReadFull(br, body); err != nil {
		return nil, nil, fmt.Errorf("the app's answer ended before its %d bytes: %v", int(n), err)
	}
	return out, body, nil
}

// readLine is the next line of r without its end, refused once it is longer than limit.
func readLine(r *bufio.Reader, limit int) ([]byte, error) {
	var line []byte
	for {
		part, err := r.ReadSlice('\n')
		line = append(line, part...)
		if len(line) > limit {
			return nil, fmt.Errorf("the app's answer is longer than %d bytes", limit)
		}
		if err == nil {
			return line[:len(line)-1], nil
		}
		if !errors.Is(err, bufio.ErrBufferFull) {
			return nil, err
		}
	}
}

// ── the log ─────────────────────────────────────────────────────────────────────────────────────────

// logKeep is the size the log is cut at: the file becomes its .1, and a new one starts.
const logKeep = 512 << 10

// note writes one asked act: when, who, what, on what (a number, a package — never a message's text), and how it
// ended. An act that reaches a person has two rows under one id — «asked», then how it ended — and the log shows
// the second in place of the first (tail). A log that cannot be written is said in the core's log and stops nothing.
func (s *server) note(who, op, what string, ok bool, code, id string) {
	if s.c.Log == "" || op == "status" {
		return // the screen asks the status every few seconds: not an act
	}
	row := map[string]any{"at": s.now().UTC().Format(time.RFC3339), "who": who, "op": op, "ok": ok}
	if what != "" {
		row["what"] = what
	}
	if code != "" {
		row["code"] = code
	}
	if id != "" {
		row["id"] = id
	}
	line, _ := json.Marshal(row)
	s.mu.Lock()
	defer s.mu.Unlock()
	if fi, err := os.Stat(s.c.Log); err == nil && fi.Size() > logKeep {
		_ = os.Rename(s.c.Log, s.c.Log+".1")
	}
	f, err := os.OpenFile(s.c.Log, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		s.c.Logf("the phone's log: %v", err)
		return
	}
	defer f.Close()
	if _, err := f.Write(append(line, '\n')); err != nil {
		s.c.Logf("the phone's log: %v", err)
	}
}

// tail is the log's last n acts, the newest first: the file, and the one before it when the file is young (it was
// just cut). An «asked» row whose act ended is left out — its end is the act's row; one with no end stays, and is
// the record of an act whose answer never came. An office that asks over its link (far) reads its own acts only:
// the others' rows name whom they wrote and called, and a «give» row names who else holds the phone.
func (s *server) tail(n int, far string) []map[string]any {
	rows := []map[string]any{}
	if s.c.Log == "" {
		return rows
	}
	ended := map[string]bool{}
	for _, name := range []string{s.c.Log, s.c.Log + ".1"} {
		s.mu.Lock()
		raw, err := os.ReadFile(name)
		s.mu.Unlock()
		if err != nil {
			continue
		}
		lines := strings.Split(strings.TrimRight(string(raw), "\n"), "\n")
		for i := len(lines) - 1; i >= 0 && len(rows) < n; i-- {
			var row map[string]any
			if json.Unmarshal([]byte(lines[i]), &row) != nil {
				continue
			}
			if far != "" && (row["who"] != far || row["op"] == "give") {
				continue
			}
			id, _ := row["id"].(string)
			if row["code"] == "asked" {
				if id != "" && ended[id] {
					continue
				}
			} else if id != "" {
				ended[id] = true
			}
			rows = append(rows, row)
		}
		if len(rows) >= n {
			break
		}
	}
	return rows
}

func reply(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	enc := json.NewEncoder(w)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
}
