package main

// EXU-157 (harvested from Exampleu's office): the gate says, in its own log only, why a browser that carried a session
// cookie was sent to sign in — and the answer to the browser does not change. Exampleu's tests (its signout_test.go),
// on the line's signer: its revoke returns nothing, and its sign-out file is the line's own (v040-122).

import (
	"bytes"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"
)

var refusalStateToken = regexp.MustCompile(`st=[0-9a-f]+`)

func refusalCookieReq(value string) *http.Request {
	r := httptest.NewRequest("GET", "/", nil)
	if value != "" {
		r.AddCookie(&http.Cookie{Name: cookieName, Value: value})
	}
	return r
}

func refusalStore() *userStore {
	return &userStore{byName: map[string]*user{"owner": {Name: "owner"}, "dana": {Name: "dana"}}}
}

func TestTheReasonACookieWasRefused(t *testing.T) {
	s := &signer{key: []byte(testSecret), ttl: time.Hour}
	now := time.Now()
	good, _ := s.issue("owner", now)
	expired, _ := s.issue("owner", now.Add(-2*time.Hour))
	gone, _ := s.issue("nobody", now)
	other := &signer{key: []byte("another office's secret, 32 bytes long!"), ttl: time.Hour}
	forged, _ := other.issue("owner", now)
	tampered := good[:len(good)-1] + map[bool]string{true: "B", false: "A"}[strings.HasSuffix(good, "A")]
	longer := &signer{key: []byte(testSecret), ttl: 14 * 24 * time.Hour} // a cookie from before the lifetime was lowered
	tooLong, _ := longer.issue("owner", now)
	cases := map[string]string{
		"":             refusedNoCookie,
		"not-a-cookie": refusedMalformed,
		good:           "",
		expired:        refusedExpired,
		gone:           refusedNoAccount,
		forged:         refusedSignature,
		tampered:       refusedSignature,
		tooLong:        refusedLifetime,
	}
	for v, want := range cases {
		if _, why := s.readWhy(refusalCookieReq(v), now, refusalStore()); why != want {
			t.Errorf("cookie %.12q…: %q, want %q", v, why, want)
		}
		if _, err := s.read(refusalCookieReq(v), now, refusalStore()); (err != nil) != (want != "") || (err != nil && err != errBadCookie) {
			t.Errorf("cookie %.12q…: read gave %v — every refusal must stay the one error", v, err)
		}
	}
	s.revoke("owner", now.Add(time.Second))
	if _, why := s.readWhy(refusalCookieReq(good), now.Add(3*time.Second), refusalStore()); why != refusedSignedOut {
		t.Errorf("signed out: %q", why)
	}
}

// A sign-out made while the lifetime was longer: the copied cookie is refused after the lifetime is lowered, where
// «expiry less the new lifetime» would have dated it after the sign-out and let it back in.
func TestACookieFromALongerLifetimeDoesNotOutliveItsSignOut(t *testing.T) {
	now := time.Now()
	longer := &signer{key: []byte(testSecret), ttl: 14 * 24 * time.Hour}
	copied, _ := longer.issue("owner", now.Add(-time.Hour)) // minted an hour before the sign-out
	s := &signer{key: []byte(testSecret), ttl: 24 * time.Hour}
	s.revoke("owner", now)
	if _, err := s.read(refusalCookieReq(copied), now.Add(time.Minute), refusalStore()); err == nil {
		t.Fatal("a cookie signed out under the longer lifetime was accepted after it was lowered")
	}
}

// The browser's answer is the same for every reason (a forgery learns nothing), the log says the reason once a
// minute per address, never the cookie's value or the name inside it, and a request with no cookie says nothing.
func TestTheGateLogsWhyButAnswersTheSame(t *testing.T) {
	s := testServer(t)
	now := time.Now()
	expired, _ := s.sign.issue("owner", now.Add(-2*time.Hour))
	gone, _ := s.sign.issue("nobody", now)
	other := &signer{key: []byte("another office's secret, 32 bytes long!"), ttl: time.Hour}
	forged, _ := other.issue("owner", now)
	copied, _ := s.sign.issue("owner", now.Add(-time.Minute)) // EXU-157's own case: a session the person signed out
	s.sign.revoke("owner", now)

	var buf bytes.Buffer
	log.SetOutput(&buf)
	defer log.SetOutput(os.Stderr)
	refused.mu.Lock()
	refused.last = nil
	refused.mu.Unlock()

	answer := func(v string) string {
		var c *http.Cookie
		if v != "" {
			c = &http.Cookie{Name: cookieName, Value: v}
		}
		r := fwdReq("GET", "app.localhost", "/x", c)
		r.RemoteAddr = "192.0.2.7:4000"
		w := httptest.NewRecorder()
		s.forwardAuth(w, r)
		// the state token (st=…) is per browser by design, in the Location and in a redirect's body alike
		return refusalStateToken.ReplaceAllString(strconv.Itoa(w.Code)+" "+w.Header().Get("Location")+" "+w.Body.String(), "st=X")
	}
	base := answer("")
	if !strings.HasPrefix(base, "302 ") && !strings.HasPrefix(base, "401 ") {
		t.Fatalf("no cookie: %q", base)
	}
	if buf.Len() != 0 {
		t.Fatalf("no cookie must log nothing: %q", buf.String())
	}
	for _, v := range []string{expired, gone, forged, "garbage", copied} {
		if a := answer(v); a != base {
			t.Errorf("a refused cookie answered %q, no cookie %q — the answer must not tell them apart", a, base)
		}
	}
	got := buf.String()
	for _, want := range []string{"reason=expired", "reason=unknown-account", "reason=bad-signature", "reason=malformed",
		"reason=signed-out"} {
		if !strings.Contains(got, want) {
			t.Errorf("the log lacks %s: %q", want, got)
		}
	}
	for _, secret := range []string{expired, gone, forged, copied, "nobody", "owner"} {
		if strings.Contains(got, secret) {
			t.Errorf("the log carries a cookie's value or the name inside it: %q", got)
		}
	}
	before := strings.Count(got, "session refused")
	answer(expired)
	if after := strings.Count(buf.String(), "session refused"); after != before {
		t.Errorf("the same address and reason within a minute logged again (%d → %d)", before, after)
	}
}

func TestTheRefusalLogCannotBeFlooded(t *testing.T) {
	var buf bytes.Buffer
	log.SetOutput(&buf)
	defer log.SetOutput(os.Stderr)
	l := &refusalLog{}
	now := time.Now()
	for i := 0; i < 50; i++ {
		ip := "2001:db8:1:2::" + strconv.FormatInt(int64(i+1), 16)
		l.allow(clientKey(ip)+" malformed", now)
	}
	if len(l.last) != 1 {
		t.Fatalf("one /64 made %d keys", len(l.last))
	}
	logged := 0
	for i := 0; i < 3*refusalLogKeys; i++ {
		ip := "10." + strconv.Itoa(i/65536%256) + "." + strconv.Itoa(i/256%256) + "." + strconv.Itoa(i%256)
		if l.allow(clientKey(ip)+" malformed", now) {
			logged++
		}
	}
	if logged > refusalLogKeys || len(l.last) > refusalLogKeys {
		t.Fatalf("%d logged, %d kept — past the cap of %d", logged, len(l.last), refusalLogKeys)
	}
	if n := strings.Count(buf.String(), "not logged this minute"); n != 1 {
		t.Fatalf("the suppressed refusals were said %d times, want once a minute", n)
	}
}
