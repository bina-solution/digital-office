package main

// second.go — the second step at sign-in for the accounts that open everything (EXU-46).
//
// WHY IT EXISTS: the owner's account opens every app of the office; a password alone is one leak away
// from all of it. The accounts named in FORWARD_AUTH_SECOND_STEP (comma-separated sign-in names) are
// signed in only after a six-digit code from an authenticator app (RFC 6238: HMAC-SHA1, 30 s, ±1 step,
// a code never accepted twice), or one of ten single-use backup codes. Every other account signs in
// exactly as before: this file answers a sign-in only when the name typed is one of those, and hands
// every other request on — a form that does not parse is refused here and never handed on, so no
// difference in parsing can route a named account around its step (the second reader's high finding).
//
// NOBODY IS LOCKED OUT BY TURNING IT ON: a named account with no second step yet is enrolled at its
// next sign-in, after the password — a link that adds the account to the authenticator app on the same
// phone (otpauth://, no QR to scan off one's own screen), the key as text for any other app, one code
// to confirm, and the ten backup codes, shown once. Each sign-in that enrols gets a key of its own, bound
// to its step cookie, so a key seen by one browser is never the key another confirms. Enrolment is still
// first-come by nature: the account should enrol at once, by the person who just chose its password.
// Taking it off is an empty FORWARD_AUTH_SECOND_STEP; a lost phone without its backup codes is
// `forward-auth -second-reset <name>`, run in the container by whoever holds the machine.
//
// GUESSING: a step cookie allows three wrong codes and is then dead — the password is needed again, and
// passwords are limited per address (limit.go); a named account also stops taking codes from the app after
// 20 wrong ones in a day from one address (dayTries) and 200 from every address together
// (dayTriesPerAccount) — a backup code still opens past both. Each is logged. The counts and the last
// accepted code are this process's: a restart forgets them (on the line, the address gate stands in front).
//
// WHAT IS KEPT: `second` beside the users file (FORWARD_AUTH_SECOND_FILE), 0600: per account the
// authenticator key (the gate must read it to check a code — the same trust as the session key it already
// holds), the SHA-256 of each unused backup code, and while enrolling the nonce of the step it belongs to.
// A file that cannot be read is an error, never «nobody enrolled». Between the password and the code the
// browser holds a signed, five-minute step cookie naming the account, never a session: no app opens on it.
//
// HARVESTED FROM EXAMPLEU'S OFFICE (EXU-46, 2026-11-26; on the line 2026-11-28). On the line the sign-in has
// more than Exampleu's had, and the step keeps all of it: the address gate (access.go) answers /login and
// /second before anything is read, as at /login itself; a sign-in that ends here marks the browser as an
// approved device, as doLogin does (device.go); and an invitation for an account named here is accepted
// without signing in (invite.go), so the person signs in and enrols. The first-run owner (setup.go) and
// the office's agent by its one-time link (enter.go) are signed in by their own one-time proofs, as before;
// a named owner enrols at the next sign-in.

import (
	"bufio"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha1" // #nosec — RFC 6238's default, what every authenticator app computes
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base32"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"html/template"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	defaultSecondFile = "/etc/forward-auth/second"
	stepCookie        = "dgo_step"
	stepTTL           = 5 * time.Minute
	stepTries         = 3  // wrong codes one step cookie may carry
	dayTries          = 20 // wrong codes one account may take in a day from one address
	totpPeriod        = 30
	totpDigits        = 6
	backupCount       = 10
	backupLetters     = "abcdefghjkmnpqrstuvwxyz23456789" // no 0/o, 1/l/i: read off a screen, typed on a phone
	secondFileHead    = "# forward-auth second step (second.go): name key on|pending backup-sha256s since nonce\n"
)

var b32 = base32.StdEncoding.WithPadding(base32.NoPadding)

// secondAccounts is the FORWARD_AUTH_SECOND_STEP list, lower-cased.
func secondAccounts(v string) map[string]bool {
	out := map[string]bool{}
	for _, n := range strings.Split(v, ",") {
		if n = strings.TrimSpace(strings.ToLower(n)); n != "" {
			out[n] = true
		}
	}
	return out
}

type secondEntry struct {
	Name    string
	Key     string   // base32, no padding
	On      bool     // confirmed with a code; false = shown to one step and not yet confirmed
	Backups []string // hex sha256 of each unused backup code
	Since   int64
	Nonce   string // while pending: the step this key was shown to
}

type secondBook struct {
	mu   sync.Mutex
	path string
	// in memory, per process: the last accepted code's step per account (no replay), and the wrong codes
	// per step cookie, per account and address and day, and per account and day. Counted and checked
	// under the same lock as the code itself, so codes sent in parallel are counted one by one.
	last  map[string]uint64
	tries map[string]tryRec
	day   map[string]int
}

type tryRec struct {
	n  int
	at time.Time
}

const dayTriesPerAccount = 200 // every address together; a backup code still opens past it

// newSecondBook is the second-step file at path (FORWARD_AUTH_SECOND_FILE, beside the users file).
func newSecondBook(path string) *secondBook {
	return &secondBook{path: path, last: map[string]uint64{}, tries: map[string]tryRec{}, day: map[string]int{}}
}

// capsLocked: may this step still try (stepOK), and may this account try a code from the app today from
// this address (dayOK)? A backup code is not held to the day: it cannot be guessed, and it is what lets
// the owner in on a day someone who knows the password spent the account's tries (the second reader).
func (b *secondBook) capsLocked(name, ip, nonce string, now time.Time) (stepOK, dayOK bool) {
	d := now.UTC().Format("2006-01-02")
	n := strings.ToLower(name)
	return b.tries[nonce].n < stepTries, b.day[n+"|"+ip+"|"+d] < dayTries && b.day[n+"|"+d] < dayTriesPerAccount
}

// countLocked records one wrong code, and forgets steps whose cookie has expired anyway.
func (b *secondBook) countLocked(name, ip, nonce string, now time.Time) {
	d := now.UTC().Format("2006-01-02")
	n := strings.ToLower(name)
	b.tries[nonce] = tryRec{n: b.tries[nonce].n + 1, at: now}
	b.day[n+"|"+ip+"|"+d]++
	b.day[n+"|"+d]++
	for k, v := range b.tries {
		if now.Sub(v.at) > stepTTL {
			delete(b.tries, k)
		}
	}
}

// hold is one writer at a time across processes — the service and a `-second-reset` run beside it — with an
// exclusive flock on `<file>.lock`, as the invitations hold theirs (invite.go), and in this process the mutex.
func (b *secondBook) hold() (func(), error) {
	b.mu.Lock()
	f, err := os.OpenFile(b.path+".lock", os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		b.mu.Unlock()
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX); err != nil {
		f.Close()
		b.mu.Unlock()
		return nil, err
	}
	return func() { _ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN); f.Close(); b.mu.Unlock() }, nil
}

// sameOwner answers whether this process may replace path without changing whose file it is: a file left
// owned by another uid (an exec as root) is one the service can no longer read at its next start — fatal
// for every sign-in of a named account, the owner's first (Exampleu's second reader).
func sameOwner(path string) bool {
	fi, err := os.Stat(path)
	if err != nil {
		return true // nothing there yet
	}
	st, ok := fi.Sys().(*syscall.Stat_t)
	return !ok || int(st.Uid) == os.Geteuid()
}

// open answers, before anything is read, whether this step may try at all.
func (b *secondBook) open(nonce string) bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.tries[nonce].n < stepTries
}

var errSecondFile = errors.New("the second-step file does not read")

// readLocked is every entry, keyed by the lower-cased name. A missing file is «nobody enrolled»; any other
// failure — a file that will not open or read, a line that is not one — is an error.
func (b *secondBook) readLocked() (map[string]*secondEntry, error) {
	out := map[string]*secondEntry{}
	f, err := os.Open(b.path)
	if errors.Is(err, os.ErrNotExist) {
		return out, nil
	}
	if err != nil {
		return nil, fmt.Errorf("%w: %v", errSecondFile, err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		x := strings.Fields(line)
		if len(x) != 6 || (x[2] != "on" && x[2] != "pending") {
			return nil, fmt.Errorf("%w: a line that is not one", errSecondFile)
		}
		e := &secondEntry{Name: x[0], Key: x[1], On: x[2] == "on", Nonce: x[5]}
		if x[3] != "-" {
			e.Backups = strings.Split(x[3], ",")
		}
		e.Since, _ = strconv.ParseInt(x[4], 10, 64)
		out[strings.ToLower(e.Name)] = e
	}
	if err := sc.Err(); err != nil {
		return nil, fmt.Errorf("%w: %v", errSecondFile, err)
	}
	return out, nil
}

func (b *secondBook) writeLocked(all map[string]*secondEntry) error {
	var sb strings.Builder
	sb.WriteString(secondFileHead)
	for _, e := range all {
		state, bk, nonce := "pending", "-", e.Nonce
		if e.On {
			state, nonce = "on", "-"
		}
		if len(e.Backups) > 0 {
			bk = strings.Join(e.Backups, ",")
		}
		if nonce == "" {
			nonce = "-"
		}
		fmt.Fprintf(&sb, "%s %s %s %s %d %s\n", e.Name, e.Key, state, bk, e.Since, nonce)
	}
	if !sameOwner(b.path) {
		return fmt.Errorf("%s belongs to another user than this process: run as the service's own user", filepath.Base(b.path))
	}
	return replaceFile(b.path, []byte(sb.String())) // a temporary file, 0600, synced, renamed in (invite.go)
}

// enrolled answers whether the account has a confirmed second step.
func (b *secondBook) enrolled(name string) (bool, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	all, err := b.readLocked()
	if err != nil {
		return false, err
	}
	e := all[strings.ToLower(name)]
	return e != nil && e.On, nil
}

// pendingKey makes a NEW key for this one step (nonce) of an account that has not enrolled: a key shown
// to one browser is never the key another confirms (the second reader). Refused once the account is on.
func (b *secondBook) pendingKey(name, nonce string, now time.Time) (string, error) {
	release, err := b.hold()
	if err != nil {
		return "", err
	}
	defer release()
	all, err := b.readLocked()
	if err != nil {
		return "", err
	}
	if e := all[strings.ToLower(name)]; e != nil && e.On {
		return "", errors.New("already on")
	}
	raw := make([]byte, 20)
	if _, err := rand.Read(raw); err != nil {
		return "", err
	}
	all[strings.ToLower(name)] = &secondEntry{Name: name, Key: b32.EncodeToString(raw), Since: now.Unix(), Nonce: nonce}
	return all[strings.ToLower(name)].Key, b.writeLocked(all)
}

// keyFor is the pending key of this step, to show it again after a wrong code or a reload.
func (b *secondBook) keyFor(name, nonce string) (string, error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	all, err := b.readLocked()
	if err != nil {
		return "", err
	}
	if e := all[strings.ToLower(name)]; e != nil && !e.On && e.Nonce == nonce {
		return e.Key, nil
	}
	return "", nil
}

// confirm turns this step's pending key on with a right code, and returns the ten backup codes — the
// only time they exist outside the person's own keeping. closed: this step may try no more.
func (b *secondBook) confirm(name, nonce, ip, code string, now time.Time) (codes []string, good, closed bool, err error) {
	release, err := b.hold()
	if err != nil {
		return nil, false, false, err
	}
	defer release()
	if stepOK, dayOK := b.capsLocked(name, ip, nonce, now); !stepOK || !dayOK {
		return nil, false, true, nil
	}
	all, err := b.readLocked()
	if err != nil {
		return nil, false, false, err
	}
	e := all[strings.ToLower(name)]
	if e == nil || e.On || e.Nonce != nonce {
		return nil, false, true, nil
	}
	c, ok := totpStep(e.Key, code, now)
	if !ok {
		b.countLocked(name, ip, nonce, now)
		stepOK, dayOK := b.capsLocked(name, ip, nonce, now)
		return nil, false, !stepOK || !dayOK, nil
	}
	codes = make([]string, backupCount)
	e.Backups = make([]string, backupCount)
	for i := range codes {
		codes[i] = backupCode()
		// kept as typed without the dash, the form check() compares (a person may type it either way)
		sum := sha256.Sum256([]byte(strings.ReplaceAll(codes[i], "-", "")))
		e.Backups[i] = hex.EncodeToString(sum[:])
	}
	e.On, e.Since, e.Nonce = true, now.Unix(), ""
	if err := b.writeLocked(all); err != nil {
		return nil, false, false, err
	}
	b.last[strings.ToLower(name)] = c
	return codes, true, false, nil
}

// check is a sign-in's second step: a code from the app (never one already accepted, and not past the
// day's tries), or a backup code, which is spent. closed: this step may try no more.
func (b *secondBook) check(name, nonce, ip, code string, now time.Time) (good, closed bool, err error) {
	release, err := b.hold()
	if err != nil {
		return false, false, err
	}
	defer release()
	stepOK, dayOK := b.capsLocked(name, ip, nonce, now)
	if !stepOK {
		return false, true, nil
	}
	all, err := b.readLocked()
	if err != nil {
		return false, false, err
	}
	key := strings.ToLower(name)
	e := all[key]
	if e == nil || !e.On {
		return false, true, nil
	}
	code = strings.ToLower(strings.Join(strings.Fields(code), ""))
	if dayOK {
		if c, ok := totpStep(e.Key, code, now); ok {
			if last, seen := b.last[key]; !seen || c > last { // RFC 6238 §5.2: a code is accepted once
				b.last[key] = c
				return true, false, nil
			}
		}
	}
	sum := sha256.Sum256([]byte(strings.ReplaceAll(code, "-", "")))
	got := hex.EncodeToString(sum[:])
	for i, h := range e.Backups {
		if subtle.ConstantTimeCompare([]byte(got), []byte(h)) == 1 {
			e.Backups = append(e.Backups[:i:i], e.Backups[i+1:]...)
			return true, false, b.writeLocked(all)
		}
	}
	b.countLocked(name, ip, nonce, now)
	stepOK, _ = b.capsLocked(name, ip, nonce, now)
	return false, !stepOK, nil
}

// reset forgets an account's second step (a lost phone): it enrols again at its next sign-in.
func (b *secondBook) reset(name string) (bool, error) {
	release, err := b.hold()
	if err != nil {
		return false, err
	}
	defer release()
	all, err := b.readLocked()
	if err != nil {
		return false, err
	}
	key := strings.ToLower(name)
	if all[key] == nil {
		return false, nil
	}
	delete(all, key)
	return true, b.writeLocked(all)
}

func backupCode() string {
	raw := make([]byte, 10)
	if _, err := rand.Read(raw); err != nil {
		panic("forward-auth: no entropy: " + err.Error())
	}
	out := make([]byte, 10)
	for i, c := range raw {
		out[i] = backupLetters[int(c)%len(backupLetters)]
	}
	return string(out[:5]) + "-" + string(out[5:])
}

// totp is RFC 6238 at a counter (t/30).
func totp(key string, counter uint64) string {
	k, err := b32.DecodeString(strings.ToUpper(key))
	if err != nil {
		return ""
	}
	var msg [8]byte
	binary.BigEndian.PutUint64(msg[:], counter)
	m := hmac.New(sha1.New, k)
	m.Write(msg[:])
	sum := m.Sum(nil)
	off := sum[len(sum)-1] & 0x0f
	v := binary.BigEndian.Uint32(sum[off:off+4]) & 0x7fffffff
	return fmt.Sprintf("%06d", v%1000000)
}

// totpStep accepts the code of this 30 s step or of the steps either side (a phone's clock drifts), and
// answers which step it was.
func totpStep(key, code string, now time.Time) (uint64, bool) {
	if len(code) != totpDigits {
		return 0, false
	}
	c := uint64(now.Unix() / totpPeriod)
	var hit uint64
	ok := false
	for _, d := range []int64{-1, 0, 1} {
		n := uint64(int64(c) + d)
		if subtle.ConstantTimeCompare([]byte(totp(key, n)), []byte(code)) == 1 {
			hit, ok = n, true
		}
	}
	return hit, ok
}

func totpOK(key, code string, now time.Time) bool {
	_, ok := totpStep(key, code, now)
	return ok
}

// ── the step cookie: "the password was right for <name>" for five minutes, and nothing else ─────────

func (s *server) stepMAC(enc string) string {
	m := hmac.New(sha256.New, s.sign.key)
	m.Write([]byte("second-step\n" + enc))
	return base64.RawURLEncoding.EncodeToString(m.Sum(nil))
}

type step struct{ Name, ReturnTo, State, Nonce string }

func (s *server) setStep(w http.ResponseWriter, st step, now time.Time) {
	body := strings.Join([]string{st.Name, strconv.FormatInt(now.Add(stepTTL).Unix(), 10), st.ReturnTo, st.State, st.Nonce}, "\n")
	enc := base64.RawURLEncoding.EncodeToString([]byte(body))
	http.SetCookie(w, &http.Cookie{Name: stepCookie, Value: enc + "." + s.stepMAC(enc), Path: "/",
		MaxAge: int(stepTTL / time.Second), HttpOnly: true, Secure: s.secureCookie, SameSite: http.SameSiteLaxMode})
}

func (s *server) clearStep(w http.ResponseWriter) {
	http.SetCookie(w, &http.Cookie{Name: stepCookie, Value: "", Path: "/", MaxAge: -1, HttpOnly: true,
		Secure: s.secureCookie, SameSite: http.SameSiteLaxMode})
}

func (s *server) readStep(r *http.Request, now time.Time) (step, bool) {
	c, err := r.Cookie(stepCookie)
	if err != nil {
		return step{}, false
	}
	enc, sig, cut := strings.Cut(c.Value, ".")
	if !cut || !hmac.Equal([]byte(sig), []byte(s.stepMAC(enc))) {
		return step{}, false
	}
	raw, err := base64.RawURLEncoding.DecodeString(enc)
	if err != nil {
		return step{}, false
	}
	f := strings.Split(string(raw), "\n")
	if len(f) != 5 || f[4] == "" {
		return step{}, false
	}
	exp, err := strconv.ParseInt(f[1], 10, 64)
	if err != nil || !now.Before(time.Unix(exp, 0)) {
		return step{}, false
	}
	if _, known := s.store().byName[f[0]]; !known {
		return step{}, false
	}
	return step{Name: f[0], ReturnTo: f[2], State: f[3], Nonce: f[4]}, true
}

// ── the pages ────────────────────────────────────────────────────────────────────────────────────

type secondForm struct {
	Name, Error   string
	Enrol         bool
	Key, KeySpace string
	Link          template.URL
	Backups       []string
	Continue      string
}

var secondPages = template.Must(template.Must(pages.Clone()).Parse(`
{{define "second"}}{{template "top" (head "שלב שני" "")}}
<h1>{{if .Enrol}}שלב שני לכניסה{{else}}הקוד מהיישום{{end}}</h1>
{{if .Enrol}}
<div class="xn-sub">החשבון הזה פותח את כל הלשכה, ולכן הכניסה אליו צריכה גם קוד מהטלפון. פעם אחת:</div>
<p>1. <a class="btn" href="{{.Link}}">הוספה ליישום האימות</a></p>
<p><small>או מקלידים ביישום (Google Authenticator, Microsoft Authenticator, 1Password…) את המפתח:</small><br><code dir="ltr" style="user-select:all;word-break:break-all">{{.KeySpace}}</code></p>
<p>2. מקלידים כאן את 6 הספרות שהיישום מציג.</p>
{{else}}
<div class="xn-sub">פתחו את יישום האימות והקלידו את 6 הספרות של «{{.Name}}». אין טלפון בהישג יד? אחד מקודי הגיבוי.</div>
{{end}}
{{if .Error}}<p class="xn-alert" role="alert">{{.Error}}</p>{{end}}
<form class="xn-form" method="post" action="/second">
<label class="xn-field">קוד <input name="code" dir="ltr" inputmode="{{if .Enrol}}numeric{{else}}text{{end}}" autocomplete="one-time-code" maxlength="11" required autofocus></label>
<button class="btn" type="submit">{{if .Enrol}}אישור{{else}}כניסה{{end}}</button>
</form>
{{template "bottom"}}{{end}}

{{define "backups"}}{{template "top" (head "קודי גיבוי" "")}}
<h1>השלב השני פעיל</h1>
<div class="xn-sub">אלה 10 קודי גיבוי — כל אחד נכנס פעם אחת, אם הטלפון לא בהישג יד. הם מוצגים עכשיו בלבד: צלמו או שמרו אותם במקום בטוח.</div>
<ol dir="ltr" style="font-family:monospace;text-align:start">{{range .Backups}}<li>{{.}}</li>{{end}}</ol>
<a class="btn" href="{{.Continue}}">המשך ללשכה</a>
{{template "bottom"}}{{end}}
`))

func renderSecond(w http.ResponseWriter, status int, name string, data any) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("X-Frame-Options", "DENY")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.WriteHeader(status)
	writePage(w, secondPages, name, data)
}

func secondUnavailable(w http.ResponseWriter, err error) {
	log.Printf("forward-auth: second step unavailable: %v", err)
	renderProblem(w, http.StatusInternalServerError, problem{Title: "הכניסה לא הושלמה", Sub: "שלב שני",
		Text: "הלשכה לא הצליחה לקרוא או לשמור את השלב השני. נסו שוב בעוד רגע.", Action: "/login", ActionText: "לדף הכניסה"})
}

func spaced(key string) string {
	var sb strings.Builder
	for i, c := range key {
		if i > 0 && i%4 == 0 {
			sb.WriteByte(' ')
		}
		sb.WriteRune(c)
	}
	return sb.String()
}

func (s *server) enrolForm(name string, key string) secondForm {
	issuer := "DGO"
	if u, err := url.Parse(s.external); err == nil && u.Hostname() != "" {
		issuer = strings.TrimPrefix(u.Hostname(), "signin.")
	}
	label := url.PathEscape(issuer + ":" + name)
	q := url.Values{"secret": {key}, "issuer": {issuer}, "digits": {"6"}, "period": {"30"}}
	return secondForm{Name: name, Enrol: true, Key: key, KeySpace: spaced(key),
		Link: template.URL("otpauth://totp/" + label + "?" + q.Encode())}
}

// withSecondStep puts the second step in front of the routes for the accounts named. book is the
// second-step file (newSecondBook).
func (s *server) withSecondStep(next http.Handler, book *secondBook, names map[string]bool) http.Handler {
	if len(names) == 0 {
		return next
	}
	m := http.NewServeMux()
	m.HandleFunc("/login", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			next.ServeHTTP(w, r)
			return
		}
		// the address gate first, as login() asks it before doLogin: a stranger's address meets the card
		// (access.go) and never a form's answer — not the password's, not the step's
		if !s.accessOK(w, r) {
			return
		}
		// A form that does not parse is answered HERE: Go keeps the pairs it did parse, and the handler
		// behind would read them as a whole form and sign a named account in without its step.
		if err := r.ParseForm(); err != nil {
			s.renderLogin(w, http.StatusBadRequest, loginForm{Error: "הבקשה לא נקראה."})
			return
		}
		if !names[strings.ToLower(strings.TrimSpace(r.PostFormValue("user")))] {
			next.ServeHTTP(w, r) // not an account with a second step: the sign-in as it always was
			return
		}
		s.passwordThenStep(w, r, book)
	})
	m.HandleFunc("/second", func(w http.ResponseWriter, r *http.Request) {
		if !s.accessOK(w, r) {
			return
		}
		s.secondHandler(w, r, book)
	})
	m.Handle("/", next)
	return m
}

// passwordThenStep is doLogin's first half for an account with a second step: the same limiter and the
// same one sentence for any failure — and on success a step cookie, not a session.
func (s *server) passwordThenStep(w http.ResponseWriter, r *http.Request, book *secondBook) {
	rd := r.PostFormValue("rd")
	if !s.okReturnTo(rd) {
		rd = ""
	}
	st := r.PostFormValue(stateParam)
	if !okState(st) {
		st = ""
	}
	name := r.PostFormValue("user")
	now := time.Now()
	keys := limitKeys(name, r)
	if left := s.limit.begin(now, keys...); left > 0 {
		secs := int(left/time.Second) + 1
		log.Printf("forward-auth: sign-in refused, %d s of a block left: user=%q ip=%q", secs, s.logName(name), clientIP(r))
		w.Header().Set("Retry-After", strconv.Itoa(secs))
		s.renderLogin(w, http.StatusTooManyRequests, loginForm{ReturnTo: rd, State: st,
			Error: "יותר מדי ניסיונות כניסה. נסו שוב בעוד " + strconv.Itoa(secs) + " שניות."})
		return
	}
	// settled whatever happens next, as in doLogin: a reservation left behind by a panic would never be forgotten
	var u *user
	ok := false
	func() {
		defer func() { s.limit.end(time.Now(), ok, keys...) }()
		u, ok = s.store().verify(name, r.PostFormValue("password"))
	}()
	if !ok {
		log.Printf("forward-auth: sign-in failed: user=%q ip=%q", s.logName(name), clientIP(r))
		s.renderLogin(w, http.StatusUnauthorized, loginForm{ReturnTo: rd, State: st, Error: "שם המשתמש או הסיסמה שגויים."})
		return
	}
	s.stepAfter(w, r, book, u, rd, st, now, "password accepted")
}

// stepAfter is what follows a first step that proved the account — its password, or a code to its own address or
// Telegram (code.go, DGO-2632): never a session, but a step cookie and the second step's card (enrolment first while
// the account has no key yet). `what` names the first step in the log.
func (s *server) stepAfter(w http.ResponseWriter, r *http.Request, book *secondBook, u *user, rd, st string, now time.Time, what string) {
	on, err := book.enrolled(u.Name)
	if err != nil {
		secondUnavailable(w, err)
		return
	}
	nonce := randomToken(16)
	log.Printf("forward-auth: %s, second step next: user=%q ip=%q enrolled=%t", what, u.Name, clientIP(r), on)
	if !on {
		// The SAME browser coming back (a reload, a resubmit after leaving for the authenticator app)
		// keeps its key — the phone already holds it; any other browser gets a new one.
		key := ""
		if prev, ok := s.readStep(r, now); ok && prev.Name == u.Name && book.open(prev.Nonce) {
			if k, err := book.keyFor(u.Name, prev.Nonce); err == nil && k != "" {
				nonce, key = prev.Nonce, k
			}
		}
		if key == "" {
			if key, err = book.pendingKey(u.Name, nonce, now); err != nil {
				secondUnavailable(w, err)
				return
			}
		}
		s.setStep(w, step{Name: u.Name, ReturnTo: rd, State: st, Nonce: nonce}, now)
		renderSecond(w, http.StatusOK, "second", s.enrolForm(u.Name, key))
		return
	}
	s.setStep(w, step{Name: u.Name, ReturnTo: rd, State: st, Nonce: nonce}, now)
	renderSecond(w, http.StatusOK, "second", secondForm{Name: u.Name})
}

func (s *server) secondHandler(w http.ResponseWriter, r *http.Request, book *secondBook) {
	now := time.Now()
	stp, ok := s.readStep(r, now)
	if !ok || r.Method != http.MethodPost || r.ParseForm() != nil {
		http.Redirect(w, r, "/login", http.StatusSeeOther)
		return
	}
	name := stp.Name
	dead := func() {
		s.clearStep(w)
		log.Printf("forward-auth: second step closed after wrong codes: user=%q ip=%q", name, clientIP(r))
		renderProblem(w, http.StatusTooManyRequests, problem{Title: "יותר מדי קודים שגויים", Sub: "שלב שני",
			Text:   "הכניסה הזאת נסגרה. נכנסים מחדש מדף הכניסה, עם הסיסמה ואחריה קוד חדש מהיישום.",
			Action: "/login", ActionText: "לדף הכניסה"})
	}
	if !book.open(stp.Nonce) {
		dead()
		return
	}
	code := strings.TrimSpace(r.PostFormValue("code"))
	ip := clientKey(clientIP(r))
	on, err := book.enrolled(name)
	if err != nil {
		secondUnavailable(w, err)
		return
	}
	if !on {
		codes, good, closed, err := book.confirm(name, stp.Nonce, ip, code, now)
		if err != nil {
			secondUnavailable(w, err)
			return
		}
		if !good {
			if closed {
				dead()
				return
			}
			key, err := book.keyFor(name, stp.Nonce)
			if err != nil {
				secondUnavailable(w, err)
				return
			}
			if key == "" {
				dead()
				return
			}
			f := s.enrolForm(name, key)
			f.Error = "הקוד לא מתאים. הקלידו את 6 הספרות שמוצגות עכשיו ביישום."
			renderSecond(w, http.StatusBadRequest, "second", f)
			return
		}
		log.Printf("forward-auth: second step turned on: user=%q ip=%q", name, clientIP(r))
		log.Printf("forward-auth: signed in: user=%q ip=%q", name, clientIP(r))
		s.clearStep(w)
		s.sign.set(w, name, s.secureCookie, s.cookieDomain)
		s.setDevice(w, now) // this browser may see the sign-in page again from any address (device.go), as doLogin
		rd := stp.ReturnTo
		if rd == "" {
			rd = s.external + "/"
		}
		renderSecond(w, http.StatusOK, "backups", secondForm{Name: name, Backups: codes, Continue: rd})
		return
	}
	good, closed, err := book.check(name, stp.Nonce, ip, code, now)
	if err != nil {
		secondUnavailable(w, err)
		return
	}
	if !good {
		log.Printf("forward-auth: second step failed: user=%q ip=%q", name, clientIP(r))
		if closed {
			dead()
			return
		}
		renderSecond(w, http.StatusUnauthorized, "second", secondForm{Name: name, Error: "הקוד שגוי."})
		return
	}
	log.Printf("forward-auth: signed in: user=%q ip=%q", name, clientIP(r))
	s.clearStep(w)
	s.sign.set(w, name, s.secureCookie, s.cookieDomain)
	s.setDevice(w, now) // as doLogin (device.go)
	rd := stp.ReturnTo
	if rd == "" {
		rd = s.external + "/"
	}
	s.sendBack(w, r, name, rd, stp.State)
}

// resetSecond is `forward-auth -second-reset <name>`: forgets an account's second step (path: the
// second-step file).
func resetSecond(path, name string) int {
	ok, err := newSecondBook(path).reset(strings.TrimSpace(name))
	switch {
	case err != nil:
		fmt.Fprintln(os.Stderr, "forward-auth: -second-reset:", err)
		return 2
	case !ok:
		fmt.Println("none")
	default:
		fmt.Println("reset")
	}
	return 0
}

// secondStep is FORWARD_AUTH_SECOND_STEP as main read it: invite.go asks it too, so a new account
// that needs a second step is sent to sign in (and enrol) rather than signed in by its invitation.
var secondStep = map[string]bool{}
