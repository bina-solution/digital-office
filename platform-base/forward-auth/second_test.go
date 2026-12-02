package main

// second_test.go — the second step (second.go, EXU-46, harvested from Exampleu's office): RFC 6238 as the apps
// compute it; enrolment at the first sign-in, bound to that sign-in; a code every sign-in after, never the same
// code twice; backup codes spent once; three wrong codes close a step; a form that does not parse never reaches
// the old sign-in; other accounts untouched. Exampleu's tests on the line's own helpers (inviteOffice, its
// invitations), and what the line's sign-in adds: the address gate before the step, the device after it.

import (
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"
)

const stepNewPassword = "a fresh passphrase 2026"

func TestTOTPIsRFC6238(t *testing.T) {
	// RFC 6238 appendix B, SHA-1, T=59 s: 94287082 (8 digits) → 287082 at 6
	key := b32.EncodeToString([]byte("12345678901234567890"))
	if got := totp(key, 59/30); got != "287082" {
		t.Fatalf("totp = %s, want 287082", got)
	}
	if !totpOK(key, "287082", time.Unix(59+30, 0)) || totpOK(key, "287082", time.Unix(59+90, 0)) {
		t.Fatal("the ±1 step window is wrong")
	}
}

func stepCookies(w *httptest.ResponseRecorder) map[string]*http.Cookie {
	out := map[string]*http.Cookie{}
	for _, c := range w.Result().Cookies() {
		out[c.Name] = c
	}
	return out
}

// a session cookie that signs in: one with a value (an expired, empty one ENDS a session)
func signsIn(w *httptest.ResponseRecorder) bool {
	c := stepCookies(w)[cookieName]
	return c != nil && c.Value != "" && c.MaxAge >= 0
}

var stepSecretRE = regexp.MustCompile(`secret=([A-Z2-7]+)`)
var stepBackupRE = regexp.MustCompile(`<li>([a-z2-9]{5}-[a-z2-9]{5})</li>`)

func stepKeyOf(t *testing.T, body string) string {
	t.Helper()
	m := stepSecretRE.FindStringSubmatch(body)
	if m == nil {
		t.Fatal("no otpauth key on the page")
	}
	return m[1]
}

// stepServer is the line's invitation office (inviteOffice: the owner, an admin, on a real users file) with a
// worker (not named) beside the owner, and the second step for the owner.
func stepServer(t *testing.T) (*server, http.Handler, string) {
	t.Helper()
	s, _, usersFile := inviteOffice(t)
	hash, err := hashPassword(testPassword)
	if err != nil {
		t.Fatal(err)
	}
	f, err := os.OpenFile(usersFile, os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := f.WriteString("worker worker@localhost עובד 2 people " + hash + "\n"); err != nil {
		t.Fatal(err)
	}
	f.Close()
	s.live.reload()
	if _, ok := s.store().byName["worker"]; !ok {
		t.Fatal("the worker's line did not load")
	}
	// an address gate in observe (nobody refused): where there is a gate a sign-in marks the browser (device.go)
	gs, _ := gated(t, listDoc("observe", time.Now().Add(time.Hour), ""))
	s.access = gs.access
	secondFile := filepath.Join(filepath.Dir(usersFile), "second")
	names := map[string]bool{"owner": true}
	secondStep = names
	t.Cleanup(func() { secondStep = map[string]bool{} })
	return s, s.withSecondStep(s.routes(), newSecondBook(secondFile), names), secondFile
}

func stepPost(h http.Handler, path string, form url.Values, c *http.Cookie) *httptest.ResponseRecorder {
	r := httptest.NewRequest("POST", path, strings.NewReader(form.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	if c != nil {
		r.AddCookie(c)
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}

func stepLogin(h http.Handler, name, password string) *httptest.ResponseRecorder {
	return stepPost(h, "/login", url.Values{"user": {name}, "password": {password}}, nil)
}

func totpAt(key string, d int64) string { return totp(key, uint64(time.Now().Unix()/30+d)) }

// wrongCode is six digits that no step near now accepts for key (a fixed "000000" is right 3 times in a million).
func wrongCode(key string) string {
	for _, c := range []string{"000000", "111111", "222222", "333333"} {
		near := false
		for d := int64(-2); d <= 2; d++ {
			near = near || totpAt(key, d) == c
		}
		if !near {
			return c
		}
	}
	return "999999"
}

// stepEnrol signs the owner in for the first time and confirms; it answers the key and the backup codes.
func stepEnrol(t *testing.T, h http.Handler) (string, []string) {
	t.Helper()
	w := stepLogin(h, "owner", testPassword)
	c := stepCookies(w)
	if w.Code != 200 || c[stepCookie] == nil || c[cookieName] != nil {
		t.Fatalf("first sign-in = %d; want the enrolment page with a step cookie only", w.Code)
	}
	key := stepKeyOf(t, w.Body.String())
	w = stepPost(h, "/second", url.Values{"code": {totpAt(key, 0)}}, c[stepCookie])
	if w.Code != 200 || !signsIn(w) {
		t.Fatalf("enrolment confirm = %d; want a session", w.Code)
	}
	if stepCookies(w)[deviceCookie] == nil {
		t.Fatal("a sign-in that ends at the second step does not mark the browser as a device, as doLogin does")
	}
	var backups []string
	for _, m := range stepBackupRE.FindAllStringSubmatch(w.Body.String(), -1) {
		backups = append(backups, m[1])
	}
	if len(backups) != backupCount {
		t.Fatalf("%d backup codes, want %d", len(backups), backupCount)
	}
	return key, backups
}

func TestSecondStepEnrolsThenAsksEveryTime(t *testing.T) {
	_, h, secondFile := stepServer(t)
	key, _ := stepEnrol(t, h)
	if fi, err := os.Stat(secondFile); err != nil || fi.Mode().Perm() != 0o600 {
		t.Fatalf("the second-step file: %v %v, want 0600", fi, err)
	}
	w := stepLogin(h, "owner", testPassword)
	c := stepCookies(w)
	if w.Code != 200 || strings.Contains(w.Body.String(), "otpauth://") || c[cookieName] != nil {
		t.Fatalf("second sign-in = %d; want the code page, no session", w.Code)
	}
	// the code that enrolled is spent (RFC 6238 §5.2): same step again is refused
	if w := stepPost(h, "/second", url.Values{"code": {totpAt(key, 0)}}, c[stepCookie]); w.Code != http.StatusUnauthorized {
		t.Fatalf("a replayed code = %d, want 401", w.Code)
	}
	w = stepPost(h, "/second", url.Values{"code": {totpAt(key, 1)}}, c[stepCookie])
	if w.Code != http.StatusSeeOther || !signsIn(w) {
		t.Fatalf("the next step's code = %d; want 303 with a session", w.Code)
	}
	if stepCookies(w)[deviceCookie] == nil {
		t.Fatal("the code's sign-in does not mark the browser as a device")
	}
}

func TestBackupCodeOpensOnce(t *testing.T) {
	_, h, _ := stepServer(t)
	_, backups := stepEnrol(t, h)
	step := stepCookies(stepLogin(h, "owner", testPassword))[stepCookie]
	if w := stepPost(h, "/second", url.Values{"code": {backups[3]}}, step); w.Code != http.StatusSeeOther {
		t.Fatalf("a backup code = %d, want 303", w.Code)
	}
	step = stepCookies(stepLogin(h, "owner", testPassword))[stepCookie]
	if w := stepPost(h, "/second", url.Values{"code": {backups[3]}}, step); w.Code != http.StatusUnauthorized {
		t.Fatalf("the same backup code again = %d, want 401", w.Code)
	}
}

func TestThreeWrongCodesCloseTheStep(t *testing.T) {
	_, h, _ := stepServer(t)
	key, _ := stepEnrol(t, h)
	step := stepCookies(stepLogin(h, "owner", testPassword))[stepCookie]
	for i := 1; i <= stepTries; i++ {
		w := stepPost(h, "/second", url.Values{"code": {wrongCode(key)}}, step)
		if i < stepTries && w.Code != http.StatusUnauthorized || i == stepTries && w.Code != http.StatusTooManyRequests {
			t.Fatalf("wrong code #%d = %d", i, w.Code)
		}
	}
	if w := stepPost(h, "/second", url.Values{"code": {totpAt(key, 1)}}, step); w.Code != http.StatusTooManyRequests || signsIn(w) {
		t.Fatalf("the right code on a closed step = %d; want 429 and no session", w.Code)
	}
}

func TestParallelWrongCodesAreCountedOneByOne(t *testing.T) {
	_, h, _ := stepServer(t)
	key, _ := stepEnrol(t, h)
	wrong := wrongCode(key)
	step := stepCookies(stepLogin(h, "owner", testPassword))[stepCookie]
	var mu sync.Mutex
	checked := 0
	var wg sync.WaitGroup
	for i := 0; i < 50; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if w := stepPost(h, "/second", url.Values{"code": {wrong}}, step); w.Code == http.StatusUnauthorized {
				mu.Lock()
				checked++
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	if checked > stepTries-1 {
		t.Fatalf("%d parallel wrong codes were answered as checked; at most %d may be", checked, stepTries-1)
	}
}

func TestAReloadKeepsTheEnrolmentKey(t *testing.T) {
	_, h, _ := stepServer(t)
	a := stepLogin(h, "owner", testPassword)
	keyA, stepA := stepKeyOf(t, a.Body.String()), stepCookies(a)[stepCookie]
	again := stepPost(h, "/login", url.Values{"user": {"owner"}, "password": {testPassword}}, stepA)
	if stepKeyOf(t, again.Body.String()) != keyA {
		t.Fatal("the same browser signing in again was given a new key — the phone already holds the old one")
	}
	if w := stepPost(h, "/second", url.Values{"code": {totpAt(keyA, 0)}}, stepCookies(again)[stepCookie]); !signsIn(w) {
		t.Fatalf("the kept key does not confirm: %d", w.Code)
	}
}

func TestAKeySeenByOneSignInIsNotAnothersToConfirm(t *testing.T) {
	_, h, _ := stepServer(t)
	a := stepLogin(h, "owner", testPassword)
	keyA, stepA := stepKeyOf(t, a.Body.String()), stepCookies(a)[stepCookie]
	b := stepLogin(h, "owner", testPassword)
	keyB, stepB := stepKeyOf(t, b.Body.String()), stepCookies(b)[stepCookie]
	if keyA == keyB {
		t.Fatal("two sign-ins were shown the same enrolment key")
	}
	if w := stepPost(h, "/second", url.Values{"code": {totpAt(keyA, 0)}}, stepB); signsIn(w) {
		t.Fatal("A's key confirmed on B's step")
	}
	if w := stepPost(h, "/second", url.Values{"code": {totpAt(keyA, 0)}}, stepA); signsIn(w) {
		t.Fatal("a key superseded by a later sign-in still confirms")
	}
}

func TestAFormThatDoesNotParseNeverSignsANamedAccountIn(t *testing.T) {
	_, h, _ := stepServer(t)
	r := httptest.NewRequest("POST", "/login", strings.NewReader("user=owner&password="+url.QueryEscape(testPassword)+"&x=%zz"))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != http.StatusBadRequest || signsIn(w) {
		t.Fatalf("a broken form = %d session=%v; want 400 and no session", w.Code, signsIn(w))
	}
}

func TestSecondStepLeavesOtherAccountsAndWrongPasswordsAlone(t *testing.T) {
	_, h, _ := stepServer(t)
	w := stepLogin(h, "worker", testPassword)
	if w.Code != http.StatusSeeOther || !signsIn(w) {
		t.Fatalf("an account without a second step = %d; want the usual 303 with a session", w.Code)
	}
	w = stepLogin(h, "owner", "wrong password here")
	if w.Code != http.StatusUnauthorized || stepCookies(w)[stepCookie] != nil {
		t.Fatalf("a wrong password = %d step=%v; want 401 and no step cookie", w.Code, stepCookies(w)[stepCookie] != nil)
	}
	if w := stepPost(h, "/second", url.Values{"code": {"123456"}}, nil); w.Code != http.StatusSeeOther || signsIn(w) {
		t.Fatalf("/second without a step = %d", w.Code)
	}
	forged := &http.Cookie{Name: stepCookie, Value: "b3duZXIKOTk5OTk5OTk5OQoKCm4.AAAA"}
	if w := stepPost(h, "/second", url.Values{"code": {"123456"}}, forged); w.Code != http.StatusSeeOther || signsIn(w) {
		t.Fatalf("/second with a forged step = %d", w.Code)
	}
}

// The line's address gate stands before the step: in enforce, a stranger's address meets the card at /login's POST
// and at /second — no password is checked, no step cookie is given, no code is tried.
func TestAStrangersAddressMeetsTheCardBeforeTheStep(t *testing.T) {
	s, h, _ := stepServer(t)
	key, _ := stepEnrol(t, h) // from no address at all: no gate yet
	step := stepCookies(stepLogin(h, "owner", testPassword))[stepCookie]
	gs, _ := enforcing(t)
	s.access = gs.access
	post := func(path string, form url.Values, c *http.Cookie) *httptest.ResponseRecorder {
		r := from(httptest.NewRequest("POST", path, strings.NewReader(form.Encode())), stranger)
		r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		if c != nil {
			r.AddCookie(c)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w
	}
	if w := post("/login", url.Values{"user": {"owner"}, "password": {testPassword}}, nil); !isCard(w) || stepCookies(w)[stepCookie] != nil {
		t.Fatalf("a stranger's password for a named account = %d; want the card and no step", w.Code)
	}
	if w := post("/second", url.Values{"code": {totpAt(key, 1)}}, step); !isCard(w) || signsIn(w) {
		t.Fatalf("a stranger's code = %d; want the card and no session", w.Code)
	}
}

func TestInviteForASecondStepAccountDoesNotSignIn(t *testing.T) {
	s, h, _ := stepServer(t)
	secondStep["galit"] = true
	code, rc := mint(t, s.invites, "galit galit@example.com גלית", time.Now())
	if rc != 0 {
		t.Fatalf("-invite = %d", rc)
	}
	w := stepPost(h, "/invite", url.Values{"code": {code}, "password": {stepNewPassword}, "again": {stepNewPassword}}, nil)
	if w.Code != http.StatusSeeOther || signsIn(w) || !strings.Contains(w.Header().Get("Location"), "/login") {
		t.Fatalf("invite for a second-step account = %d → %q; want the sign-in page, no session", w.Code, w.Header().Get("Location"))
	}
	if stepCookies(w)[deviceCookie] == nil {
		t.Fatal("an accepted invitation must still mark the browser as a device, or the sign-in after it meets the card")
	}
	// and that sign-in begins the step: the enrolment page, no session
	if w := stepLogin(h, "galit", stepNewPassword); w.Code != 200 || !strings.Contains(w.Body.String(), "otpauth://") || signsIn(w) {
		t.Fatalf("the invited account's first sign-in = %d; want the enrolment page", w.Code)
	}
}

// Exampleu's EXU-148, 26.11 15:05: the owner accepted his own invitation in a browser signed in as the shared account.
// /login saw that session and sent him on as it — the new account was never signed into, so its second step never
// began. The accept now ends the other account's session in THIS browser (and only here: no revoke).
func TestInviteForASecondStepAccountEndsAnotherAccountsSessionHere(t *testing.T) {
	s, h, _ := stepServer(t)
	secondStep["galit"] = true
	other, _ := s.sign.issue("owner", time.Now())
	code, _ := mint(t, s.invites, "galit galit@example.com גלית", time.Now())
	w := stepPost(h, "/invite", url.Values{"code": {code}, "password": {stepNewPassword}, "again": {stepNewPassword}},
		&http.Cookie{Name: cookieName, Value: other})
	c := stepCookies(w)[cookieName]
	if w.Code != http.StatusSeeOther || c == nil || c.Value != "" || c.MaxAge >= 0 {
		t.Fatalf("accept while signed in as another account = %d, cookie %+v; want that session ended here", w.Code, c)
	}
	if !strings.Contains(w.Header().Get("Location"), "/login") {
		t.Fatalf("accept → %q; want the sign-in page", w.Header().Get("Location"))
	}
	if nb := s.sign.revokedBefore("owner"); !nb.IsZero() {
		t.Fatalf("the other account was revoked everywhere (%v); it must end in this browser only", nb)
	}
}

func TestAnInvitationForAnAccountNotNamedStillSignsIn(t *testing.T) {
	s, h, _ := stepServer(t)
	code, _ := mint(t, s.invites, "dana dana@example.com דנה", time.Now())
	w := stepPost(h, "/invite", url.Values{"code": {code}, "password": {stepNewPassword}, "again": {stepNewPassword}}, nil)
	if w.Code != http.StatusSeeOther || !signsIn(w) {
		t.Fatalf("an invitation for a person with no second step = %d; want 303 with a session, as before", w.Code)
	}
}

func TestSecondResetAndAnUnreadableFile(t *testing.T) {
	_, h, secondFile := stepServer(t)
	stepEnrol(t, h)
	if rc := resetSecond(secondFile, "OWNER"); rc != 0 {
		t.Fatalf("reset rc=%d", rc)
	}
	if w := stepLogin(h, "owner", testPassword); !strings.Contains(w.Body.String(), "otpauth://") {
		t.Fatal("after a reset the account does not enrol again")
	}
	// a file that does not read is an error — never «nobody enrolled», which would re-enrol over a key
	if err := os.WriteFile(secondFile, []byte("owner broken\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if w := stepLogin(h, "owner", testPassword); w.Code != http.StatusInternalServerError || stepCookies(w)[stepCookie] != nil {
		t.Fatalf("an unreadable second-step file = %d; want 500 and no step", w.Code)
	}
}

func TestNoAccountNamedMeansTheRoutesAsTheyWere(t *testing.T) {
	s, _, _ := stepServer(t)
	routes := s.routes()
	if h := s.withSecondStep(routes, newSecondBook(filepath.Join(t.TempDir(), "second")), map[string]bool{}); h != http.Handler(routes) {
		t.Fatal("with no account named, the handler is not the routes themselves")
	}
	w := stepLogin(routes, "owner", testPassword)
	if w.Code != http.StatusSeeOther || !signsIn(w) {
		t.Fatalf("with no second step the owner's sign-in = %d; want 303 with a session", w.Code)
	}
}
