package main

// A guest: one person, one link, a few hours, with everything one account of the office may do (DGO-4591).
//
// WHY: the owner, 2026-12-28 — «תיצור קישור כניסה חד פעמית עם הרשאות להכל ללשכה שלנו … שיוכל לראות ולפעול בכל השלכה
// שלנו כמו שאני יכול בדיוק ושזה יעבוד לו רק ב6 שעות הקרובות». The office had an invitation (an account for good, by a
// password) and the agent's link (Azaria's own name, a session as long as anybody's). Neither ends by itself.
//
// THE SHAPE: `forward-auth -guest-link` (the hook `dgo forward-auth guest-link`) runs on the office's own machine and
// keeps one line in the guests file: the SHA-256 of a 160-bit code, the guest's name, the account they act as, and the
// second it all ends. The link shows a card that says what it is; only its button (a POST) spends it, so a chat's
// preview never does. The browser that pressed holds an ordinary session cookie under the guest's OWN name,
// `guest-<id>`, and every request looks that name up here:
//
//   - the apps are told the ACCOUNT the guest acts as (users.go: effective), because many of them know the owner by
//     his name and not by his group: «exactly as I can» is not what a second admin would see. This service's own log
//     and its use lines name the guest.
//   - at the hour, or when the line is removed (`--revoke`), the next request on every host is refused. The cookie's
//     own life does not lengthen it (it is the office's ordinary session, which outlasts guestMaxHours).
//   - the guest has no way to the pages that make a sign-in that lasts: /account and /members (account.go: signedIn).
//
// A FILE OF ITS OWN, never a line of the users file: a binary older than this one does not read it, so it refuses the
// guest («unknown-account») instead of keeping an admin whose hour nobody checks.
//
// What it cannot do: a connection an app opened before the hour (a terminal's websocket) is asked about once, when it
// opens, so it lives until it closes; and whoever acts as an admin can copy what they see.

import (
	"bytes"
	"crypto/rand"
	"crypto/subtle"
	"encoding/base32"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"
)

const (
	defaultGuestsFile = "/etc/forward-auth/guests"
	guestPrefix       = "guest-"
	guestPath         = "/guest"
	guestMaxHours     = 72
	guestNameMax      = 40
)

// guest is one line of the guests file. The code itself is never kept.
type guest struct {
	ID     string `json:"id"`
	Hash   string `json:"hash"`             // hex sha256 of the code
	Name   string `json:"name"`             // the person, as the card greets them
	As     string `json:"as"`               // the account of the users file they act as
	Hours  int    `json:"hours"`            // as asked, for the card's words
	Until  int64  `json:"until"`            // unix seconds: the link's end and the session's
	Offset int    `json:"offset"`           // the office's seconds east of UTC, for the hour on the card (this image has no zones)
	Opened int64  `json:"opened,omitempty"` // when the button was pressed; 0: the link still waits
}

func (g guest) live(now time.Time) bool { return g.Until > now.Unix() }

// end is the last hour as the card says it: 29.12.2026, 01:30.
func (g guest) end() (date, hour string) {
	t := time.Unix(g.Until, 0).In(time.FixedZone("", g.Offset))
	return day(t), t.Format("15:04")
}

// guests is the guests file, read again when it changes.
type guests struct {
	path string
	mu   sync.Mutex
	seen os.FileInfo
	list []guest
}

func parseGuests(raw []byte) ([]guest, error) {
	var out []guest
	for i, line := range strings.Split(string(raw), "\n") {
		if strings.TrimSpace(line) == "" {
			continue
		}
		var g guest
		if err := json.Unmarshal([]byte(line), &g); err != nil || g.ID == "" || g.Hash == "" || g.As == "" {
			return nil, fmt.Errorf("line %d is not a guest", i+1)
		}
		out = append(out, g)
	}
	return out, nil
}

func (gs *guests) read() ([]guest, error) {
	raw, err := os.ReadFile(gs.path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return parseGuests(raw)
}

func (gs *guests) write(list []guest) error {
	var b bytes.Buffer
	for _, g := range list {
		j, err := json.Marshal(g)
		if err != nil {
			return err
		}
		b.Write(j)
		b.WriteByte('\n')
	}
	return replaceFile(gs.path, b.Bytes())
}

// change rewrites the file under its lock, the ended guests left out.
func (gs *guests) change(now time.Time, fn func([]guest) ([]guest, error)) error {
	return flocked(gs.path+".lock", func() error {
		all, err := gs.read()
		if err != nil {
			return err
		}
		var list []guest
		for _, g := range all {
			if g.live(now) {
				list = append(list, g)
			}
		}
		if list, err = fn(list); err != nil {
			return err
		}
		return gs.write(list)
	})
}

// now is the file's guests, parsed once per change. One stat a request, so a guest removed is refused at the next one.
// A file that cannot be read holds nobody: a guest is refused, everybody else signs in as ever.
func (gs *guests) now() []guest {
	gs.mu.Lock()
	defer gs.mu.Unlock()
	fi, err := os.Stat(gs.path)
	if err != nil {
		gs.seen, gs.list = nil, nil
		return nil
	}
	if changed(gs.seen, fi) {
		list, err := gs.read()
		if err != nil {
			log.Printf("forward-auth: the guests file does not load (%v): no guest is let in", err)
			gs.seen, gs.list = nil, nil // asked again at the next request: a file made readable again keeps its time and size
			return nil
		}
		gs.seen, gs.list = fi, list
	}
	return gs.list
}

// over is the users with the guests who pressed their link and whose hour has not come, each beside the people and
// never among them (userStore.guests). With no such guest it is the very store it was given.
func (gs *guests) over(st *userStore, now time.Time) *userStore {
	if gs == nil || st == nil {
		return st
	}
	var in map[string]*user
	for _, g := range gs.now() {
		as, ok := st.byName[g.As]
		if !ok || g.Opened == 0 || !g.live(now) {
			continue
		}
		if in == nil {
			in = map[string]*user{}
		}
		in[guestPrefix+g.ID] = &user{Name: guestPrefix + g.ID, Display: g.Name, unusable: true, as: as}
	}
	if in == nil {
		return st
	}
	c := *st
	c.guests = in
	return &c
}

// find is the guest whose link this code is, still waiting to be pressed.
func (gs *guests) find(code string, now time.Time) (guest, bool) {
	want := []byte(codeHash(strings.ToUpper(strings.TrimSpace(code))))
	var got guest
	found := false
	for _, g := range gs.now() {
		if g.Opened == 0 && g.live(now) && subtle.ConstantTimeCompare([]byte(g.Hash), want) == 1 {
			got, found = g, true
		}
	}
	return got, found
}

var errGuestGone = errors.New("the link is not there any more")

// open spends the link: true for one press only.
func (gs *guests) open(code string, now time.Time) (guest, error) {
	want := []byte(codeHash(strings.ToUpper(strings.TrimSpace(code))))
	var got guest
	err := gs.change(now, func(list []guest) ([]guest, error) {
		for i := range list {
			if list[i].Opened == 0 && subtle.ConstantTimeCompare([]byte(list[i].Hash), want) == 1 {
				list[i].Opened = now.Unix()
				got = list[i]
				return list, nil
			}
		}
		return nil, errGuestGone
	})
	return got, err
}

// ── the commands: `forward-auth -guest-link`, `-guests`, `-guest-revoke` ───────────────────────────────

// mintGuest is `forward-auth -guest-link`: one guest kept, and the link printed on one line.
func mintGuest(gs *guests, usersFile, external, name, as string, hours, offset int, out io.Writer, now time.Time) int {
	fail := func(why string) int {
		fmt.Fprintln(os.Stderr, "forward-auth: -guest-link:", why)
		return 2
	}
	name = strings.Join(strings.Fields(name), " ")
	switch {
	case name == "" || len([]rune(name)) > guestNameMax || strings.IndexFunc(strings.ReplaceAll(name, " ", ""), badRune) >= 0:
		return fail(fmt.Sprintf("who is it for? a name of up to %d characters", guestNameMax))
	case hours < 1 || hours > guestMaxHours:
		return fail(fmt.Sprintf("the hours: 1 to %d", guestMaxHours))
	}
	st, err := loadUsers(usersFile)
	if err != nil {
		return fail("the users file does not load")
	}
	if u, ok := st.byName[as]; !ok || u.unusable {
		return fail(fmt.Sprintf("%q is not a person of this office: name the account the guest acts as", as))
	}
	raw := make([]byte, 20)
	if _, err := rand.Read(raw); err != nil {
		return fail(err.Error())
	}
	code := base32.StdEncoding.EncodeToString(raw)
	g := guest{ID: strings.ToLower(base32.StdEncoding.EncodeToString(raw32(5))), Hash: codeHash(code), Name: name, As: as,
		Hours: hours, Until: now.Add(time.Duration(hours) * time.Hour).Unix(), Offset: offset}
	if err := gs.change(now, func(list []guest) ([]guest, error) { return append(list, g), nil }); err != nil {
		return fail(err.Error())
	}
	fmt.Fprintf(out, "%s%s?code=%s %s%s\n", strings.TrimRight(external, "/"), guestPath, code, guestPrefix, g.ID)
	return 0
}

func raw32(n int) []byte {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic("forward-auth: no entropy: " + err.Error())
	}
	return b
}

// listGuests is `forward-auth -guests`: id, account, end (UTC), whether the link was used, name. Never a code.
func listGuests(gs *guests, out io.Writer, now time.Time) int {
	list, err := gs.read()
	if err != nil {
		fmt.Fprintln(os.Stderr, "forward-auth: -guests:", err)
		return 2
	}
	for _, g := range list {
		if g.live(now) {
			state := "waiting"
			if g.Opened > 0 {
				state = "in"
			}
			fmt.Fprintf(out, "%s%s %s %s %s %s\n", guestPrefix, g.ID, g.As, time.Unix(g.Until, 0).UTC().Format(time.RFC3339), state, g.Name)
		}
	}
	return 0
}

// revokeGuest is `forward-auth -guest-revoke <id>`: the line goes, and with it the link and every session it made.
func revokeGuest(gs *guests, id string, out io.Writer, now time.Time) int {
	id = strings.TrimPrefix(strings.ToLower(strings.TrimSpace(id)), guestPrefix)
	word := "none"
	err := gs.change(now, func(list []guest) ([]guest, error) {
		kept := []guest{}
		for _, g := range list {
			if g.ID == id {
				word = "revoked"
				continue
			}
			kept = append(kept, g)
		}
		return kept, nil
	})
	if err != nil {
		fmt.Fprintln(os.Stderr, "forward-auth: -guest-revoke:", err)
		return 2
	}
	fmt.Fprintln(out, word)
	return 0
}

// ── the page ───────────────────────────────────────────────────────────────────────────────────────────

// guestCard is ui/pages.html `guest`; with no Code it is the card of a link that is over.
type guestCard struct {
	Code, Name, Date, Hour string
	Hours                  int
}

func cardOf(code string, g guest) guestCard {
	c := guestCard{Code: code, Name: g.Name, Hours: g.Hours}
	c.Date, c.Hour = g.end()
	return c
}

func renderGuest(w http.ResponseWriter, status int, c guestCard) {
	w.Header().Set("Referrer-Policy", "no-referrer") // the code is in this page's address
	renderPage(w, status, "guest", c)
}

func (s *server) guest(w http.ResponseWriter, r *http.Request) {
	if s.guests == nil {
		notFound(w, r)
		return
	}
	now := time.Now()
	switch r.Method {
	case http.MethodGet, http.MethodHead:
		code := r.URL.Query().Get("code")
		if g, ok := s.guests.find(code, now); ok { // a live code passes the address gate: it is the approval (invite.go)
			renderGuest(w, http.StatusOK, cardOf(code, g))
			return
		}
		// the guest pressing the link in the chat again, in the browser it already signed in: on to the office
		if sess, err := s.session(r); err == nil && sess.User.as != nil {
			w.Header().Set("Cache-Control", "no-store")
			http.Redirect(w, r, s.homeURL(), http.StatusSeeOther)
			return
		}
		if s.accessOK(w, r) {
			renderGuest(w, http.StatusOK, guestCard{})
		}
	case http.MethodPost:
		keys := []string{"guest-ip:" + clientKey(clientIP(r))}
		g, err := s.guests.open(r.PostFormValue("code"), now)
		if err != nil {
			// wrong codes are what is limited, per address; a right one always goes through (invite.go's rule)
			status := http.StatusGone
			if left := s.limit.begin(now, keys...); left > 0 {
				w.Header().Set("Retry-After", fmt.Sprint(int(left/time.Second)+1))
				status = http.StatusTooManyRequests
			} else {
				s.limit.end(now, false, keys...)
			}
			log.Printf("forward-auth: guest link refused: ip=%q (%v)", clientIP(r), err)
			renderGuest(w, status, guestCard{})
			return
		}
		name := guestPrefix + g.ID
		log.Printf("forward-auth: guest signed in: user=%q name=%q as=%q until=%s ip=%q", name, g.Name, g.As,
			time.Unix(g.Until, 0).UTC().Format(time.RFC3339), clientIP(r))
		s.sign.set(w, name, s.secureCookie, s.cookieDomain) // and no device mark (device.go): it would outlive the hours by a year
		w.Header().Set("Cache-Control", "no-store")
		http.Redirect(w, r, s.homeURL(), http.StatusSeeOther)
	default:
		w.Header().Set("Allow", "GET, HEAD, POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
	}
}
