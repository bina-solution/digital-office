package main

import (
	"crypto/subtle"
	"errors"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"
)

// THE ACCOUNT AND THE OFFICE'S PEOPLE (DGO-2843). A person signed in to the office could not change their own
// password, see how they sign in, or sign out their other browsers; and the owner could bring people in only from a
// terminal (`dgo forward-auth invite`), with no list of who is in the office and no way to change anyone's role.
// The owner, 2026-12-04: «הגדרות חשבון, ארגון … שיהיה תוכנה רשמית». So two pages, on the sign-in host itself:
//
//   - /account — the person's own: name and email, a new password (the current one asked first), signing out
//     every other browser, and the keys of the desktop apps that enter as them (DGO-2793).
//   - /members — the office's admins only: everyone in the office with their role, the live invitations, a new
//     invitation (the link shown once, here), and a role changed or a person removed.
//
// WHY HERE, and still one writer: the users file has exactly one writer process — this service (setup.go,
// invite.go), and the `-invite` run of its own image beside it — under ONE lock (invites.locked). Every change on
// these pages goes through the same lock, edits only the line it is about (every other byte of the file, comments
// included, stays as it was), and puts the new file in place only after it LOADS with the change in it (the rule
// setup and invite already keep: a file the reader refuses leaves nobody able to sign in).
//
// GUARDS on every change: a POST only; from the sign-in host's own page (its Origin, or its Referer, is this
// service's external origin); a form token bound to the person and their session (formToken); the person's session
// re-read against the same snapshot that decides who is an admin. A wrong current password counts against the same
// limiter as the sign-in (per name and per address). Nobody can remove themself, take their own admin role, touch the
// office's agent, or leave the office without an admin. Every change is one line of the log: who, what, about whom —
// never a password, a code or a hash.

const (
	accountPath = "/account"
	membersPath = "/members"
)

// formToken binds a page's forms to the person AND to their session: a token from another session, or another
// person's, is refused. HMAC under the session key, so it cannot be made outside this service.
func (s *server) formToken(sess *session) string {
	return s.sign.mac("form\n" + sess.User.Name + "\n" + strconv.FormatInt(sess.Exp.Unix(), 10))
}

// sameOrigin reports whether a POST came from a page of this service: its Origin, or (a browser that sends none)
// its Referer, is the external origin exactly.
func (s *server) sameOrigin(r *http.Request) bool {
	want, err := url.Parse(s.external)
	if err != nil {
		return false
	}
	origin := want.Scheme + "://" + want.Host
	if o := r.Header.Get("Origin"); o != "" {
		return o == origin
	}
	ref, err := url.Parse(r.Header.Get("Referer"))
	return err == nil && ref.Scheme+"://"+ref.Host == origin
}

// signedIn is the caller's session and the snapshot it was read against, or a redirect to the sign-in that comes
// back here.
func (s *server) signedIn(w http.ResponseWriter, r *http.Request, back string) (*session, *userStore, bool) {
	users := s.store()
	sess, err := s.sessionIn(r, users)
	if err != nil {
		http.Redirect(w, r, "/login?rd="+url.QueryEscape(s.external+back), http.StatusSeeOther)
		return nil, nil, false
	}
	if sess.User.as != nil { // a guest's hours are not a way to a sign-in that lasts (guest.go)
		renderProblem(w, http.StatusForbidden, problem{Title: "הדף הזה לא נפתח לאורחים", Sub: "כניסה חד־פעמית",
			Text: "חשבונות וסיסמאות מנהלים רק מחשבון קבוע בלשכה.", Action: s.consoleURL(), ActionText: "חזרה ללשכה"})
		return nil, nil, false
	}
	return sess, users, true
}

// checkForm is the guard every change passes: POST, same origin, the token of THIS session.
func (s *server) checkForm(r *http.Request, sess *session) bool {
	if r.Method != http.MethodPost || !s.sameOrigin(r) {
		return false
	}
	got := r.PostFormValue("token")
	return got != "" && subtle.ConstantTimeCompare([]byte(got), []byte(s.formToken(sess))) == 1
}

// ── the users file, one line at a time ─────────────────────────────────────────────────────────────────────────

func (u *user) line() string {
	groups := "-"
	if len(u.Groups) > 0 {
		groups = strings.Join(u.Groups, ",")
	}
	return strings.Join([]string{u.Name, u.Email, u.Display, u.UID, groups, u.hash}, " ")
}

// usersLock is the lock the users file's writers share: the invitations' (invite.go), or one beside the users file
// on an office that serves no invitations.
func (s *server) usersLock(fn func() error) error {
	if s.invites != nil {
		return s.invites.locked(fn)
	}
	return (&invites{path: s.usersFile()}).locked(fn)
}

func (s *server) usersFile() string {
	if s.invites != nil {
		return s.invites.usersFile
	}
	if s.live != nil {
		return s.live.path
	}
	return ""
}

var (
	errNoUser   = errors.New("there is no such person in this office")
	errNotAdmin = errors.New("the caller is not an admin of the office any more")
	errNoAdmin  = errors.New("the office would have no admin")
)

// editUsers rewrites the users file under the writers' lock: change gets the store as the file holds it now and
// answers, per name, the line that replaces that person's ("" removes it). Every other line stays byte for byte.
// The new file must load before it is put in place; check may refuse it (the office would be left with no admin).
// The store this service answers from is read again at once, before the caller says anything more (the second
// reader: for a second after a password change the old one still signed in, and the page showed the old lines).
func (s *server) editUsers(change func(st *userStore) (map[string]string, error), check func(st *userStore) error) error {
	path := s.usersFile()
	if path == "" {
		return errors.New("this office keeps no users file")
	}
	err := s.usersLock(func() error {
		cur, err := loadUsers(path)
		if err != nil {
			return errors.New("the users file does not load")
		}
		lines, err := change(cur)
		if err != nil {
			return err
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		text, err := replaceLines(string(raw), lines)
		if err != nil {
			return err
		}
		tmp, err := os.CreateTemp(filepath.Dir(path), ".users-*")
		if err != nil {
			return err
		}
		tmpName := tmp.Name()
		defer os.Remove(tmpName)
		_, werr := tmp.WriteString(text)
		if werr == nil {
			werr = tmp.Chmod(0o600)
		}
		if werr == nil {
			werr = tmp.Sync()
		}
		if cerr := tmp.Close(); werr == nil {
			werr = cerr
		}
		if werr != nil {
			return werr
		}
		st, err := loadUsers(tmpName)
		if err != nil {
			return errors.New("the users file with the change does not load")
		}
		if check != nil {
			if err := check(st); err != nil {
				return err
			}
		}
		return os.Rename(tmpName, path)
	})
	if err == nil && s.live != nil {
		s.live.reload()
	}
	return err
}

// replaceLines is the users file's text with the line of each name in lines put in its place ("" takes the line
// out); every other byte — comments, blank lines, the lines nobody named — stays as it was. errNoUser when a name has
// no line. editUsers and an admin invitation's acceptance (invite.go) both write through it.
func replaceLines(raw string, lines map[string]string) (string, error) {
	var out []string
	done := map[string]bool{}
	for _, l := range strings.Split(raw, "\n") {
		f := strings.Fields(l)
		if t := strings.TrimSpace(l); t != "" && !strings.HasPrefix(t, "#") && len(f) > 0 {
			if repl, ok := lines[f[0]]; ok {
				done[f[0]] = true
				if repl != "" {
					out = append(out, repl)
				}
				continue
			}
		}
		out = append(out, l)
	}
	for name := range lines {
		if !done[name] {
			return "", errNoUser
		}
	}
	return strings.Join(out, "\n"), nil
}

// adminLeft is the check every role change and removal passes: some person is still NAMED an admin and can sign in —
// not the agent, not a line with no password. Never the fallback (users.go: effective), which would count every
// group-less line: two admins demoting each other at once must not leave the office to whoever has no group.
func adminLeft(st *userStore) error {
	for _, u := range st.byName {
		if !u.agent() && !u.unusable && u.admin() {
			return nil
		}
	}
	return errNoAdmin
}

// adminWouldRemain is adminLeft asked of the office with who taken out, before anything is written: an admin who can
// sign in stays — named, or one the naming would name (a group-less line, on an office whose file names nobody).
func adminWouldRemain(st *userStore, who string) bool {
	for _, u := range st.byName {
		if u.Name == who || u.agent() || u.unusable {
			continue
		}
		if u.admin() || (!st.namesAdmin() && len(u.Groups) == 0) {
			return true
		}
	}
	return false
}

// stillAdmin is the check inside the lock: the caller is an admin in the file as it stands NOW, not only as it stood
// when their request was read (the second reader: two admins demoting each other at the same moment).
func stillAdmin(st *userStore, me string) error {
	if u, ok := st.byName[me]; !ok || !st.effective(u).admin() {
		return errNotAdmin
	}
	return nil
}

// named is the store's lines with the office's admins NAMED: on an office whose file names no admin, every line
// without a group is an admin by the fallback (users.go: effective) — those lines get the group written now, before
// any role changes, so naming one admin never takes the role from the others.
func named(st *userStore, lines map[string]string) map[string]string {
	if st.namesAdmin() {
		return lines
	}
	for _, u := range st.byName {
		if _, set := lines[u.Name]; !set && !u.agent() && len(u.Groups) == 0 {
			c := *u
			c.Groups = []string{adminGroup}
			lines[u.Name] = c.line()
		}
	}
	return lines
}

// ── the account page ───────────────────────────────────────────────────────────────────────────────────────────

type keyRow struct{ ID, Name, At string }

type accountPage struct {
	Token, Name, Display, Email, Role, Back string
	Admin, SecondOn, SecondEnrolled, Keys   bool
	KeyRows                                 []keyRow
	Done, Error                             string
}

func roleOf(st *userStore, u *user) string {
	switch {
	case u.agent():
		return "הסוכן של הלשכה"
	case st.effective(u).admin():
		return "מנהל/ת"
	default:
		return "חבר/ה"
	}
}

func (s *server) accountPage(sess *session, users *userStore) accountPage {
	u := sess.User
	p := accountPage{Token: s.formToken(sess), Name: u.Name, Display: u.Display, Email: u.Email,
		Role: roleOf(users, u), Admin: users.effective(u).admin(), Back: s.consoleURL(), SecondOn: secondStep[u.Name]}
	if p.SecondOn && s.secondBook != nil {
		p.SecondEnrolled, _ = s.secondBook.enrolled(u.Name)
	}
	if s.localKeys != nil {
		p.Keys = true
		if list, err := s.localKeys.list(); err == nil {
			for _, k := range list {
				if k.User == u.Name {
					p.KeyRows = append(p.KeyRows, keyRow{ID: k.ID, Name: k.Name, At: day(time.Unix(k.At, 0))})
				}
			}
		}
	}
	return p
}

// consoleURL is the office's console, where the pages' «back» goes and a signed-in person is sent: the host the office
// declares for it, else the return-to the office allows that starts with console., else the external origin's own root.
func (s *server) consoleURL() string {
	u, err := url.Parse(s.external)
	if err != nil {
		return "/"
	}
	host := u.Host
	if i := strings.Index(host, "."); i > 0 {
		host = "console" + host[i:]
	}
	if s.consoleHost != "" { // as declared, on the port this origin is served at when it names none (the phone's edge)
		host = s.consoleHost
		if p := u.Port(); p != "" && !strings.Contains(host, ":") {
			host += ":" + p
		}
	}
	c := u.Scheme + "://" + host + "/"
	if s.okReturnTo(c) {
		return c
	}
	return s.external + "/"
}

// homeURL is where a signed-in person with nowhere else to go is sent: the console — or, where the office allows no
// console host, their own account page here. Never this host's root, which leads to the sign-in page and would send
// them round for ever (DGO-3978).
func (s *server) homeURL() string {
	c := s.consoleURL()
	if u, err := url.Parse(c); err != nil || u.Hostname() == "" || s.isAuthHost(u.Hostname()) {
		return s.external + accountPath
	}
	return c
}

func (s *server) account(w http.ResponseWriter, r *http.Request) {
	sess, users, ok := s.signedIn(w, r, accountPath)
	if !ok {
		return
	}
	switch r.Method {
	case http.MethodGet, http.MethodHead:
		renderPage(w, http.StatusOK, "account", s.accountPage(sess, users))
		return
	case http.MethodPost:
	default:
		w.Header().Set("Allow", "GET, HEAD, POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !s.checkForm(r, sess) {
		http.Error(w, "this form is not from this office's page", http.StatusForbidden)
		return
	}
	p := s.accountPage(sess, users)
	name := sess.User.Name
	now := time.Now()
	var fresh *session // the session this browser holds after the change, when the change gave it a new one
	// the current password, asked by a password change and an email change: the sign-in's own limiter, per name and
	// per address (the address as the sign-in counts it: an IPv6 /64)
	currentOK := func() (bool, string) {
		keys := []string{"name:" + name, "ip:" + clientKey(clientIP(r))}
		if left := s.limit.begin(time.Now(), keys...); left > 0 {
			return false, fmt.Sprintf("יותר מדי ניסיונות. נסו שוב בעוד %d דקות.", int(left.Minutes())+1)
		}
		_, good := users.verify(name, r.PostFormValue("current"))
		s.limit.end(time.Now(), good, keys...)
		if !good {
			return false, "הסיסמה הנוכחית אינה נכונה."
		}
		return true, ""
	}
	switch r.PostFormValue("do") {
	case "password":
		cur, pw, again := r.PostFormValue("current"), r.PostFormValue("password"), r.PostFormValue("again")
		good, why := currentOK()
		switch {
		case !good:
			p.Error = why
		case len([]rune(pw)) < minPassword:
			p.Error = fmt.Sprintf("הסיסמה החדשה צריכה להיות לפחות %d תווים.", minPassword)
		case pw != again:
			p.Error = "שתי הסיסמאות החדשות אינן זהות."
		case pw == cur:
			p.Error = "הסיסמה החדשה זהה לנוכחית."
		}
		if p.Error != "" {
			break
		}
		hash, err := hashPassword(pw)
		if err == nil {
			err = s.editUsers(func(st *userStore) (map[string]string, error) {
				u, ok := st.byName[name]
				if !ok {
					return nil, errNoUser
				}
				c := *u
				c.hash, c.unusable, c.legacy = hash, false, false
				return map[string]string{name: c.line()}, nil
			}, nil)
		}
		if err != nil {
			log.Printf("forward-auth: account: password of %q not changed: %v", name, err)
			p.Error = "הסיסמה לא שונתה. נסו שוב."
			break
		}
		// every other browser signed in as this person is signed out — now, after the store answers with the new
		// password; this one is signed in again
		fresh = s.signOutOthers(w, sess.User, time.Now())
		log.Printf("forward-auth: account: %q changed their password ip=%q", name, clientIP(r))
		p.Done = "הסיסמה שונתה. כל הדפדפנים האחרים שהיו מחוברים בשם הזה יצטרכו להיכנס מחדש."
	case "profile":
		display, email := strings.TrimSpace(r.PostFormValue("display")), strings.TrimSpace(r.PostFormValue("email"))
		if why := profileProblem(display, email); why != "" {
			p.Error = why
			break
		}
		// the email is where sign-in codes go (code.go): changing it asks the current password, and it is no one
		// else's — a stolen session could otherwise make the account its own for good (the second reader)
		if !strings.EqualFold(email, sess.User.Email) {
			if good, why := currentOK(); !good {
				p.Error = why
				break
			}
		}
		err := s.editUsers(func(st *userStore) (map[string]string, error) {
			u, ok := st.byName[name]
			if !ok {
				return nil, errNoUser
			}
			for _, o := range st.byName {
				if o.Name != name && strings.EqualFold(o.Email, email) {
					return nil, errEmailTaken
				}
			}
			c := *u
			c.Display, c.Email = display, email
			return map[string]string{name: c.line()}, nil
		}, nil)
		if errors.Is(err, errEmailTaken) {
			p.Error = "כתובת המייל הזאת שייכת לאדם אחר בלשכה."
			break
		}
		if err != nil {
			log.Printf("forward-auth: account: profile of %q not changed: %v", name, err)
			p.Error = "הפרטים לא נשמרו. נסו שוב."
			break
		}
		log.Printf("forward-auth: account: %q changed their name or email", name)
		p.Done = "הפרטים נשמרו."
	case "signout":
		fresh = s.signOutOthers(w, sess.User, time.Now())
		log.Printf("forward-auth: account: %q signed out every other browser ip=%q", name, clientIP(r))
		p.Done = "כל הדפדפנים האחרים נותקו. הדפדפן הזה נשאר מחובר."
	case "key":
		id := r.PostFormValue("id")
		if s.localKeys == nil || !okKeyID(id) {
			p.Error = "אין מפתח כזה."
			break
		}
		list, err := s.localKeys.list()
		mine := false
		for _, k := range list {
			mine = mine || (k.ID == id && k.User == name)
		}
		if err != nil || !mine {
			p.Error = "אין מפתח כזה."
			break
		}
		if _, _, err := s.localKeys.revoke(id); err != nil {
			p.Error = "המפתח לא בוטל. נסו שוב."
			break
		}
		log.Printf("forward-auth: account: %q revoked their local key %s", name, id)
		p.Done = "המפתח בוטל. היישום במחשב ההוא יבקש סיסמה בכניסה הבאה."
	default:
		p.Error = "פעולה לא מוכרת."
	}
	// the page again from the store as it stands now (a key revoked, a name saved), with a token for the session this
	// browser holds now — the new one after a password change or a sign-out of the others (the second reader)
	_ = now
	st := s.store()
	if fresh == nil {
		if again, err := s.sessionIn(r, st); err == nil {
			fresh = again
		}
	}
	if fresh != nil {
		if u, ok := st.byName[name]; ok {
			q := s.accountPage(&session{User: u, Exp: fresh.Exp}, st)
			q.Done, q.Error = p.Done, p.Error
			if p.Error != "" { // what the person typed stays in the form they will correct
				q.Display, q.Email = strings.TrimSpace(r.PostFormValue("display")), strings.TrimSpace(r.PostFormValue("email"))
				if r.PostFormValue("do") != "profile" {
					q.Display, q.Email = u.Display, u.Email
				}
			}
			p = q
		}
	}
	status := http.StatusOK
	if p.Error != "" {
		status = http.StatusBadRequest
	}
	renderPage(w, status, "account", p)
}

// signOutOthers ends every session of the person made before now, and gives this browser a new one: minted a second
// past the sign-out's mark (session.go: revoke keeps sessions minted from the next second on), so it outlives it.
// Answers that session, for the page's token.
func (s *server) signOutOthers(w http.ResponseWriter, u *user, now time.Time) *session {
	s.sign.revoke(u.Name, now)
	tok, exp := s.sign.issue(u.Name, now.Truncate(time.Second).Add(time.Second))
	http.SetCookie(w, &http.Cookie{Name: cookieName, Value: tok, Path: "/", Domain: s.cookieDomain, Expires: exp,
		HttpOnly: true, Secure: s.secureCookie, SameSite: http.SameSiteLaxMode})
	return &session{User: u, Exp: exp}
}

var errEmailTaken = errors.New("the email is another person's")

// badRune is what a word of the users file may not hold: a space (the file is space-separated), a control character,
// and the invisible format marks — a U+202E turns a name around where it is read (the second reader).
func badRune(r rune) bool {
	return unicode.IsSpace(r) || unicode.IsControl(r) || unicode.Is(unicode.Cf, r)
}

// profileProblem is what is wrong with a display name and an email, in the person's words, or "". The users file is
// space-separated: a display name is one word (as `-invite` takes it).
func profileProblem(display, email string) string {
	bad := badRune
	switch {
	case display == "" || len([]rune(display)) > inviteDisplayMax || strings.IndexFunc(display, bad) >= 0:
		return fmt.Sprintf("השם המוצג הוא מילה אחת, עד %d תווים, בלי רווחים.", inviteDisplayMax)
	case email == "" || !strings.Contains(email, "@") || strings.IndexFunc(email, bad) >= 0 || len(email) > 254:
		return "כתובת המייל אינה נראית כמו כתובת."
	}
	return ""
}

// ── the office's people ────────────────────────────────────────────────────────────────────────────────────────

type personRow struct {
	Name, Display, Email, Role string
	Me, Agent, Admin           bool
}

type inviteRow struct {
	User, Email, Display, Until string
	Admin                       bool // minted with -invite-admin: the person joins as an admin (msg 1980, DGO-2632)
}

type membersPage struct {
	Token, Back, Link, LinkFor string
	People                     []personRow
	Invites                    []inviteRow
	CanInvite                  bool
	Done, Error                string
}

func (s *server) membersPage(sess *session, users *userStore) membersPage {
	p := membersPage{Token: s.formToken(sess), Back: s.consoleURL(), CanInvite: s.invites != nil}
	for _, u := range users.byName {
		p.People = append(p.People, personRow{Name: u.Name, Display: u.Display, Email: u.Email, Role: roleOf(users, u),
			Me: u.Name == sess.User.Name, Agent: u.agent(), Admin: users.effective(u).admin()})
	}
	sort.Slice(p.People, func(i, j int) bool {
		a, b := p.People[i], p.People[j]
		if a.Me != b.Me {
			return a.Me
		}
		if a.Admin != b.Admin {
			return a.Admin
		}
		return a.Name < b.Name
	})
	if s.invites != nil {
		if list, err := s.invites.read(); err == nil {
			for _, v := range liveInvites(list, time.Now()) {
				p.Invites = append(p.Invites, inviteRow{User: v.User, Email: v.Email, Display: v.Display,
					Until: day(time.Unix(v.Expires, 0)), Admin: v.Admin})
			}
		}
	}
	return p
}

func (s *server) members(w http.ResponseWriter, r *http.Request) {
	sess, users, ok := s.signedIn(w, r, membersPath)
	if !ok {
		return
	}
	// the office's people are managed by its admins — people; never by the office's own agent, which an enter link
	// signs in with the admins' group (the second reader)
	if !users.effective(sess.User).admin() || sess.User.agent() {
		renderProblem(w, http.StatusForbidden, problem{Title: "הדף הזה למנהלי הלשכה", Sub: "חברי הלשכה",
			Text: "רק מי שמנהל את הלשכה רואה את חבריה ומזמין אנשים חדשים.", Action: s.consoleURL(), ActionText: "חזרה ללשכה"})
		return
	}
	switch r.Method {
	case http.MethodGet, http.MethodHead:
		renderPage(w, http.StatusOK, "members", s.membersPage(sess, users))
		return
	case http.MethodPost:
	default:
		w.Header().Set("Allow", "GET, HEAD, POST")
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !s.checkForm(r, sess) {
		http.Error(w, "this form is not from this office's page", http.StatusForbidden)
		return
	}
	me := sess.User.Name
	// a person is named as their line names them (a migrated account may be «Dana.Levi»); a new invitation's name is
	// lower-case, as `-invite` makes it
	who := strings.TrimSpace(r.PostFormValue("user"))
	var done, why, link, linkFor string
	switch r.PostFormValue("do") {
	case "invite":
		who = strings.ToLower(who)
		email, display := strings.TrimSpace(r.PostFormValue("email")), strings.TrimSpace(r.PostFormValue("display"))
		link, why = s.inviteFromPage(who, email, display, time.Now())
		if why == "" {
			linkFor = who
			if display == "" {
				display = who
			}
			if s.mailInvite(sess.User, display, email, link) {
				done = "ההזמנה יצאה במייל אל " + email + ". הקישור גם כאן, אם צריך לשלוח אותו בדרך אחרת: הוא תקף שבעה ימים, ונכנסים בו פעם אחת."
				log.Printf("forward-auth: members: %q invited %q, and the office's mail server took the invitation", me, who)
			} else {
				done = "ההזמנה מוכנה. שלחו את הקישור לאדם הזה: הוא תקף שבעה ימים, ונכנסים בו פעם אחת."
				log.Printf("forward-auth: members: %q invited %q", me, who)
			}
		}
	case "uninvite":
		who = strings.ToLower(who)
		why = s.uninvite(who)
		if why == "" {
			done = "ההזמנה בוטלה."
			log.Printf("forward-auth: members: %q revoked the invitation of %q", me, who)
		}
	case "role":
		to := r.PostFormValue("to")
		why = s.setRole(me, who, to == "admin")
		if why == "" {
			done = "התפקיד שונה."
			log.Printf("forward-auth: members: %q made %q %s", me, who, map[bool]string{true: "an admin", false: "a member"}[to == "admin"])
		}
	case "remove":
		why = s.removePerson(me, who)
		if why == "" {
			done = "האדם הוסר מהלשכה, וכל הכניסות שלו נסגרו."
			log.Printf("forward-auth: members: %q removed %q", me, who)
		}
	default:
		why = "פעולה לא מוכרת."
	}
	p := s.membersPage(sess, s.store())
	p.Done, p.Error, p.Link, p.LinkFor = done, why, link, linkFor
	status := http.StatusOK
	if why != "" {
		status = http.StatusBadRequest
	}
	renderPage(w, status, "members", p)
}

// mailInvite mails the person their invitation from the members' page — the card with its one button (mail.go) —
// when the office sends mail and the address can receive it. It answers whether the office's mail server took the
// message, so the page says «sent» only then; the link is shown to the admin either way (DGO-3813). The words name
// who invited, never a guessed gender: «הוזמנת … מאת owner».
func (s *server) mailInvite(by *user, display, email, link string) bool {
	if s.codes == nil || !s.codes.mailOn() || !mailable(email) {
		return false
	}
	inviter := by.Display
	if inviter == "" {
		inviter = by.Name
	}
	// the card's one line says what the button does and how long the link lives (msg 6191's reference); the plain text,
	// which has no button, says the same of the link under it, and what to do with an invitation nobody expected
	invited := say("הוזמנת ללשכה הדיגיטלית מאת ") + inviter
	lead := invited + say(". בכפתור שלמטה בוחרים סיסמה ונכנסים. הקישור תקף שבעה ימים, לכניסה אחת.")
	plain := invited + say(". בקישור שלמטה בוחרים סיסמה ונכנסים. הוא תקף שבעה ימים, לכניסה אחת.")
	note := say("אם לא ציפית להזמנה, אפשר להתעלם מהמייל.")
	m := mailMsg{
		Subject: say("הזמנה ללשכה הדיגיטלית מאת ") + inviter,
		Text:    say("שלום ") + display + "\n\n" + plain + "\n\n" + link + "\n\n" + note + "\n",
		Card: mailCard{Preheader: lead, Title: say("שלום ") + display, Lead: lead, Link: link,
			Button: say("בחירת סיסמה וכניסה")},
	}
	if err := s.codes.send(s.codes.relay, s.codes.from, email, m); err != nil {
		log.Printf("forward-auth: members: the invitation of %q was not mailed: %v", display, err)
		return false
	}
	return true
}

// inviteFromPage is `-invite` from the members page: the same checks and the same file (invite.go), the link
// shown once to the admin who asked.
func (s *server) inviteFromPage(user, email, display string, now time.Time) (string, string) {
	if s.invites == nil {
		return "", "הלשכה הזאת לא מקבלת הזמנות."
	}
	if display == "" {
		display = user
	}
	bad := badRune
	switch {
	case user == agentName || user == agentLegacyName:
		return "", "השם הזה שמור לעזריה, הסוכן של הלשכה." // its line is Azaria's (enter.go): never a person's
	case !userNameRE.MatchString(user):
		return "", "שם המשתמש: אותיות לטיניות קטנות, ספרות, נקודה, קו תחתון או מקף, עד 32 תווים."
	case !strings.Contains(email, "@") || strings.IndexFunc(email, bad) >= 0:
		return "", "כתובת המייל אינה נראית כמו כתובת."
	case len([]rune(display)) > inviteDisplayMax || strings.IndexFunc(display, bad) >= 0:
		return "", fmt.Sprintf("השם המוצג הוא מילה אחת, עד %d תווים, בלי רווחים.", inviteDisplayMax)
	}
	code := randomToken(24)
	err := s.invites.locked(func() error {
		st, err := loadUsers(s.invites.usersFile)
		if err != nil {
			return errors.New("the users file does not load")
		}
		if _, ok := st.byName[user]; ok {
			return errTaken
		}
		list, err := s.invites.read()
		if err != nil {
			return err
		}
		kept := []invite{}
		for _, v := range liveInvites(list, now) {
			if v.User != user {
				kept = append(kept, v)
			}
		}
		kept = append(kept, invite{Hash: codeHash(code), User: user, Email: email, Display: display, Expires: now.Add(inviteTTL).Unix()})
		return s.invites.write(kept)
	})
	switch {
	case errors.Is(err, errTaken):
		return "", "יש כבר בלשכה אדם עם שם המשתמש הזה."
	case err != nil:
		log.Printf("forward-auth: members: invitation of %q not made: %v", user, err)
		return "", "ההזמנה לא נוצרה. נסו שוב."
	}
	return s.external + "/invite?code=" + code, ""
}

var errTaken = errors.New("taken")

func (s *server) uninvite(user string) string {
	if s.invites == nil {
		return "הלשכה הזאת לא מקבלת הזמנות."
	}
	found := false
	err := s.invites.locked(func() error {
		list, err := s.invites.read()
		if err != nil {
			return err
		}
		kept := []invite{}
		for _, v := range liveInvites(list, time.Now()) {
			if v.User == user {
				found = true
				continue
			}
			kept = append(kept, v)
		}
		return s.invites.write(kept)
	})
	switch {
	case err != nil:
		return "ההזמנה לא בוטלה. נסו שוב."
	case !found:
		return "אין הזמנה פתוחה לשם הזה."
	}
	return ""
}

// setRole makes who an admin, or a member; never the caller themself, never the agent, never the last admin.
func (s *server) setRole(me, who string, admin bool) string {
	if who == me {
		return "אי אפשר לשנות את התפקיד של עצמכם."
	}
	err := s.editUsers(func(st *userStore) (map[string]string, error) {
		if err := stillAdmin(st, me); err != nil {
			return nil, err
		}
		u, ok := st.byName[who]
		if !ok {
			return nil, errNoUser
		}
		if u.agent() {
			return nil, errAgent
		}
		c := *u
		var groups []string
		for _, g := range u.Groups {
			if g != peopleGroup && g != adminGroup && g != "authentik-admins" {
				groups = append(groups, g)
			}
		}
		if admin {
			groups = append(groups, adminGroup)
		} else {
			groups = append(groups, peopleGroup)
		}
		c.Groups = groups
		return named(st, map[string]string{who: c.line()}), nil
	}, adminLeft)
	return personProblem(err)
}

var errAgent = errors.New("the agent")

// removePerson takes who out of the office. What would sign them in again goes FIRST — their desktop keys, their
// open invitations (one whose spend failed would come back to life once the line is gone), their second step — and
// only then their line; their sessions end with it. A cleanup that fails stops the removal: the admin tries again,
// and a name invited again later never inherits the old person's keys or authenticator (the second reader).
func (s *server) removePerson(me, who string) string {
	if who == me {
		return "אי אפשר להסיר את עצמכם."
	}
	cur := s.store()
	if u, ok := cur.byName[who]; !ok {
		return personProblem(errNoUser)
	} else if u.agent() {
		return personProblem(errAgent)
	}
	// decided BEFORE anything is cleaned: the caller is an admin, and an admin who can sign in remains once who is
	// gone — a removal refused after the cleanup would have taken an owner's keys and authenticator (the second reader)
	if err := stillAdmin(cur, me); err != nil {
		return personProblem(err)
	}
	if !adminWouldRemain(cur, who) {
		return personProblem(errNoAdmin)
	}
	if s.localKeys != nil {
		list, err := s.localKeys.list()
		if err != nil {
			log.Printf("forward-auth: members: removing %q: the desktop keys were not read: %v", who, err)
			return "המפתחות של היישומים לא נקראו, ולכן האדם לא הוסר. נסו שוב."
		}
		for _, k := range list {
			if k.User == who {
				if _, _, err := s.localKeys.revoke(k.ID); err != nil {
					return "מפתח של יישום לא בוטל, ולכן האדם לא הוסר. נסו שוב."
				}
			}
		}
	}
	if s.invites != nil {
		if why := s.uninvite(strings.ToLower(who)); why != "" && why != "אין הזמנה פתוחה לשם הזה." {
			return why
		}
	}
	if s.secondBook != nil {
		if _, err := s.secondBook.reset(who); err != nil {
			log.Printf("forward-auth: members: removing %q: the second step was not forgotten: %v", who, err)
			return "השלב השני של האדם לא נמחק, ולכן הוא לא הוסר. נסו שוב."
		}
	}
	err := s.editUsers(func(st *userStore) (map[string]string, error) {
		if err := stillAdmin(st, me); err != nil {
			return nil, err
		}
		u, ok := st.byName[who]
		if !ok {
			return nil, errNoUser
		}
		if u.agent() {
			return nil, errAgent
		}
		return named(st, map[string]string{who: ""}), nil
	}, adminLeft)
	if why := personProblem(err); why != "" {
		return why
	}
	s.sign.revoke(who, time.Now())
	return ""
}

func personProblem(err error) string {
	switch {
	case err == nil:
		return ""
	case errors.Is(err, errNoUser):
		return "אין בלשכה אדם בשם הזה."
	case errors.Is(err, errAgent):
		return "עזריה, הסוכן של הלשכה, מנוהל מההגדרות שלו, לא מכאן."
	case errors.Is(err, errNoAdmin):
		return "בלשכה חייב להישאר לפחות מנהל אחד שנכנס בסיסמה."
	case errors.Is(err, errNotAdmin):
		return "אתם כבר לא מנהלים של הלשכה."
	}
	log.Printf("forward-auth: members: a change was not made: %v", err)
	return "השינוי לא נשמר. נסו שוב."
}
