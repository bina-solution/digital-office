package main

import (
	"errors"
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

// Signing in with a mailed code (code.go, DGO-2632, msg 1980). The real handler, the real store on disk; only the
// mail is caught instead of sent.

type caughtMail struct {
	mu   sync.Mutex
	to   []string
	body []string  // the subject and the plain text, as one string
	msgs []mailMsg // the whole message, card included (mail_test.go)
}

func (c *caughtMail) send(relay, from, to string, m mailMsg) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.to, c.body, c.msgs = append(c.to, to), append(c.body, m.Subject+"\n"+m.Text), append(c.msgs, m)
	return nil
}

func (c *caughtMail) last() (string, string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if len(c.to) == 0 {
		return "", ""
	}
	return c.to[len(c.to)-1], c.body[len(c.body)-1]
}

var sixDigits = regexp.MustCompile(`\b\d{6}\b`)

// codeServer is testServer with the owner's address a real one, a second account with a placeholder address, and
// codes on.
// at is a fixture address written so the public export cannot rewrite it. The export turns every address literal it
// does not keep into personN-x@example.com, and mailable() rightly refuses example.com: on v0.4.1's public tree the mail
// road was off, five tests failed, and forward-auth — whose image runs these tests — did not build (DGO-3520, DGO-3588).
func at(local, domain string) string { return local + "@" + domain }

func codeServer(t *testing.T) (*server, *caughtMail) {
	t.Helper()
	s := testServer(t)
	s.users.byName["owner"].Email = at("owner", "bina-solutions.co.il")
	s.users.byName["agent"] = &user{Name: "agent", Email: "agent@office.local", UID: "2", Groups: []string{"admins"}}
	mail := &caughtMail{}
	s.codes = newMailCodes(filepath.Join(t.TempDir(), "codes"), "mailserver:25", at("no-reply", "staging.digital-office.co.il"))
	s.codes.send = mail.send
	return s, mail
}

func postCode(s *server, form url.Values) *httptest.ResponseRecorder {
	r := httptest.NewRequest("POST", "/code", strings.NewReader(form.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

func TestCodeIsOffWithoutARelayOrAWorldAddress(t *testing.T) {
	for _, tc := range []struct{ relay, from string }{
		{"", at("no-reply", "staging.digital-office.co.il")},
		{"mailserver:25", ""},
		{"mailserver:25", "no-reply@localhost"}, // a laptop's office: MAIL_DOMAIN=localhost
	} {
		s := testServer(t)
		s.codes = newMailCodes(filepath.Join(t.TempDir(), "codes"), tc.relay, tc.from)
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, httptest.NewRequest("GET", "/code", nil))
		if w.Code != http.StatusNotFound {
			t.Errorf("relay %q from %q: /code = %d, want 404", tc.relay, tc.from, w.Code)
		}
		w = httptest.NewRecorder()
		s.routes().ServeHTTP(w, httptest.NewRequest("GET", "/login", nil))
		if strings.Contains(w.Body.String(), `href="/code`) {
			t.Errorf("relay %q from %q: the sign-in card offers a code", tc.relay, tc.from)
		}
	}
	s := testServer(t) // and no codes at all (a test server, an old start)
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, httptest.NewRequest("GET", "/code", nil))
	if w.Code != http.StatusNotFound {
		t.Errorf("no codes: /code = %d, want 404", w.Code)
	}
}

func TestCodeIsOfferedOnTheSignInCard(t *testing.T) {
	s, _ := codeServer(t)
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, httptest.NewRequest("GET", "/login?rd=http://console.localhost/x", nil))
	if !strings.Contains(strings.ToLower(w.Body.String()), `href="/code?rd=http%3a%2f%2fconsole.localhost%2fx`) {
		t.Errorf("the sign-in card does not offer the code with its return-to:\n%s", w.Body.String())
	}
}

func TestACodeGoesToTheAccountsOwnAddressAndSignsIn(t *testing.T) {
	s, mail := codeServer(t)
	w := postCode(s, url.Values{"user": {at("Owner", "Bina-Solutions.co.il")}, "rd": {"http://console.localhost/x"}})
	s.codes.wg.Wait()
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), `autocomplete="one-time-code"`) {
		t.Fatalf("asking for a code: %d, no code field", w.Code)
	}
	to, body := mail.last()
	if to != at("owner", "bina-solutions.co.il") {
		t.Fatalf("mailed to %q, want the account's own address", to)
	}
	code := sixDigits.FindString(body)
	if code == "" {
		t.Fatalf("no six digits in the mail: %q", body)
	}
	if raw, _ := os.ReadFile(s.codes.path); strings.Contains(string(raw), code) {
		t.Fatalf("the code file holds the code itself: %s", raw)
	}
	// the code, as a person types it (spaces), with what they typed first
	w = postCode(s, url.Values{"user": {at("Owner", "Bina-Solutions.co.il")}, "code": {code[:3] + " " + code[3:]},
		"rd": {"http://console.localhost/x"}})
	if w.Code != http.StatusSeeOther || w.Header().Get("Location") != "http://console.localhost/x" {
		t.Fatalf("the right code: %d to %q, want 303 to the return-to", w.Code, w.Header().Get("Location"))
	}
	if !strings.Contains(w.Header().Get("Set-Cookie"), cookieName+"=") {
		t.Fatalf("the right code set no session: %q", w.Header().Get("Set-Cookie"))
	}
	// once
	w = postCode(s, url.Values{"user": {"owner"}, "code": {code}})
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("the same code again: %d, want 401", w.Code)
	}
}

func TestTheSameCardWhetherOrNotAnAccountMatched(t *testing.T) {
	s, mail := codeServer(t)
	strip := func(b, typed string) string { return strings.ReplaceAll(b, typed, "") }
	known := postCode(s, url.Values{"user": {"owner"}})
	none := postCode(s, url.Values{"user": {"nobody"}})
	placeholder := postCode(s, url.Values{"user": {"agent"}}) // an account, but no address mail can reach
	s.codes.wg.Wait()
	if known.Code != none.Code || known.Code != placeholder.Code {
		t.Fatalf("statuses %d / %d / %d", known.Code, none.Code, placeholder.Code)
	}
	a, b, c := strip(known.Body.String(), "owner"), strip(none.Body.String(), "nobody"), strip(placeholder.Body.String(), "agent")
	if a != b || a != c {
		t.Fatalf("the card differs between a matched account and none")
	}
	if len(mail.to) != 1 {
		t.Fatalf("mailed %d times, want once (only the account with a real address): %v", len(mail.to), mail.to)
	}
}

func TestAMinuteBetweenMailsAndFiveWrongTries(t *testing.T) {
	s, mail := codeServer(t)
	postCode(s, url.Values{"user": {"owner"}})
	postCode(s, url.Values{"user": {"owner"}}) // within the minute: nothing more is mailed
	s.codes.wg.Wait()
	if len(mail.to) != 1 {
		t.Fatalf("two asks in a minute mailed %d times, want 1", len(mail.to))
	}
	_, body := mail.last()
	code := sixDigits.FindString(body)
	now := time.Now()
	wrong := "000000"
	if code == wrong {
		wrong = "111111"
	}
	for i := 0; i < mailCodeTries; i++ {
		if s.codes.spend("owner", wrong, now) {
			t.Fatalf("a wrong code was taken")
		}
	}
	if s.codes.spend("owner", code, now) {
		t.Fatalf("the right code still works after %d wrong tries", mailCodeTries)
	}
}

func TestACodeEndsAfterTenMinutesAndBelongsToItsAccount(t *testing.T) {
	s, _ := codeServer(t)
	now := time.Now()
	code, err := s.codes.mint("owner", now)
	if err != nil {
		t.Fatal(err)
	}
	if s.codes.spend("agent", code, now) {
		t.Fatalf("one account's code signed another in")
	}
	if s.codes.spend("owner", code, now.Add(mailCodeTTL+time.Second)) {
		t.Fatalf("a code worked after its ten minutes")
	}
	code, _ = s.codes.mint("owner", now.Add(2*mailCodeResend))
	if !s.codes.spend("owner", code, now.Add(2*mailCodeResend)) {
		t.Fatalf("a fresh code did not work")
	}
}

// The second reader's attack: burn a code's tries, ask again at once, repeat. A burned code stays in the account's
// hour, so the minute still holds, and three burned codes stop the account's codes for the hour.
func TestBurnedCodesStillCountForTheAccountsHour(t *testing.T) {
	s, _ := codeServer(t)
	now := time.Now()
	burn := func(at time.Time) {
		code, err := s.codes.mint("owner", at)
		if err != nil {
			t.Fatalf("mint at +%v: %v", at.Sub(now), err)
		}
		wrong := "000000"
		if code == wrong {
			wrong = "111111"
		}
		for i := 0; i < mailCodeTries; i++ {
			s.codes.spend("owner", wrong, at)
		}
		if _, err := s.codes.mint("owner", at); !errors.Is(err, errCodeTooSoon) {
			t.Fatalf("a code asked for right after burning one: %v, want errCodeTooSoon", err)
		}
	}
	for i := 0; i < mailCodeHourBurned; i++ {
		burn(now.Add(time.Duration(i) * 2 * mailCodeResend))
	}
	if _, err := s.codes.mint("owner", now.Add(10*mailCodeResend)); !errors.Is(err, errCodeHour) {
		t.Fatalf("after %d burned codes: %v, want errCodeHour", mailCodeHourBurned, err)
	}
	if _, err := s.codes.mint("owner", now.Add(mailCodeKeep+time.Minute)); err != nil {
		t.Fatalf("after the hour: %v, want a code again", err)
	}
}

func TestSixMailsAnHourPerAccount(t *testing.T) {
	s, _ := codeServer(t)
	now := time.Now()
	for i := 0; i < mailCodeHourMints; i++ {
		if _, err := s.codes.mint("owner", now.Add(time.Duration(i)*2*mailCodeResend)); err != nil {
			t.Fatalf("mail %d: %v", i+1, err)
		}
	}
	if _, err := s.codes.mint("owner", now.Add(30*time.Minute)); !errors.Is(err, errCodeHour) {
		t.Fatalf("mail %d in the hour: %v, want errCodeHour", mailCodeHourMints+1, err)
	}
}

func TestOneAddressCannotAskWithoutEnd(t *testing.T) {
	s, _ := codeServer(t)
	for i := 0; i < limitFails; i++ {
		if w := postCode(s, url.Values{"user": {"stranger" + string(rune('a'+i))}}); w.Code != http.StatusOK {
			t.Fatalf("ask %d: %d", i+1, w.Code)
		}
	}
	if w := postCode(s, url.Values{"user": {"owner"}}); w.Code != http.StatusTooManyRequests {
		t.Fatalf("ask %d from one address: %d, want 429", limitFails+1, w.Code)
	}
	s.codes.wg.Wait()
}

// Asking for a code is not a sign-in: it must not clear a guesser's failures (limit.go release).
func TestAskingForACodeDoesNotClearTheLimiter(t *testing.T) {
	s, _ := codeServer(t)
	for i := 0; i < limitFails; i++ {
		postCode(s, url.Values{"user": {"owner"}, "code": {"999999"}})
		postCode(s, url.Values{"user": {"owner"}}) // between the guesses
	}
	s.codes.wg.Wait()
	w := postCode(s, url.Values{"user": {"owner"}, "code": {"999999"}})
	if w.Code != http.StatusTooManyRequests {
		t.Fatalf("after %d wrong codes with asks between them: %d, want 429", limitFails, w.Code)
	}
}

func TestMailable(t *testing.T) {
	for addr, want := range map[string]bool{
		at("owner", "bina-solutions.co.il"): true, at("a", "gmail.com"): true, at("no-reply", "staging.digital-office.co.il"): true,
		"owner@localhost": false, "agent@office.local": false, "ci@example.com": false, "x@y.test": false,
		"no-reply@": false, "": false, "a person142@example.com": false, "x@host": false, "a@b.invalid": false,
	} {
		if got := mailable(addr); got != want {
			t.Errorf("mailable(%q) = %v, want %v", addr, got, want)
		}
	}
}
