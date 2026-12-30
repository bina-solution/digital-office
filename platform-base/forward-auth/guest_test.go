package main

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// A guest (guest.go, DGO-4591): one person, one link, a few hours, as one account of the office — and then nothing.

func guestOffice(t *testing.T) *server {
	t.Helper()
	s, _, usersFile := inviteOffice(t)
	s.guests = &guests{path: filepath.Join(filepath.Dir(usersFile), "guests")}
	s.sign.ttl = defaultSession // as an office runs: the fixture's hour is shorter than a guest's six
	return s
}

func mintGuestFor(t *testing.T, s *server, now time.Time) (code, name string) {
	t.Helper()
	var out bytes.Buffer
	if rc := mintGuest(s.guests, s.live.path, "http://auth.localhost", "אליעזר כהן", "owner", 6, 7200, &out, now); rc != 0 {
		t.Fatalf("no link: rc %d", rc)
	}
	f := strings.Fields(out.String())
	u, err := url.Parse(f[0])
	if err != nil || u.Path != guestPath || len(f) != 2 {
		t.Fatalf("not a link and a name: %q", out.String())
	}
	return u.Query().Get("code"), f[1]
}

func askGuest(s *server, method, target string, form url.Values, cookies []*http.Cookie) *httptest.ResponseRecorder {
	r := httptest.NewRequest(method, target, strings.NewReader(form.Encode()))
	if form != nil {
		r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	}
	for _, c := range cookies {
		r.AddCookie(c)
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

func pressGuest(s *server, code string) *httptest.ResponseRecorder {
	return askGuest(s, "POST", guestPath, url.Values{"code": {code}}, nil)
}

func gateForGuest(s *server, path string, cookies []*http.Cookie) *httptest.ResponseRecorder {
	r := httptest.NewRequest("GET", path, nil)
	r.Header.Set("X-Forwarded-Host", "console.localhost")
	r.Header.Set("X-Forwarded-Proto", "http")
	r.Header.Set("X-Forwarded-Uri", "/")
	for _, c := range cookies {
		r.AddCookie(c)
	}
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

func TestAGuestActsAsTheAccountAndTheLinkWorksOnce(t *testing.T) {
	s := guestOffice(t)
	code, name := mintGuestFor(t, s, time.Now())
	raw, _ := os.ReadFile(s.guests.path)
	if bytes.Contains(raw, []byte(code)) {
		t.Fatal("the guests file holds the code itself")
	}
	// looking at the card — a chat's preview, a second look — never spends it
	for i := 0; i < 3; i++ {
		w := askGuest(s, "GET", guestPath+"?code="+code, nil, nil)
		if w.Code != 200 || !strings.Contains(w.Body.String(), "שלום אליעזר כהן") || len(w.Result().Cookies()) != 0 {
			t.Fatalf("the card: %d, cookies %v", w.Code, w.Result().Cookies())
		}
	}
	w := pressGuest(s, code)
	jar := w.Result().Cookies()
	if w.Code != http.StatusSeeOther || len(jar) == 0 {
		t.Fatalf("the press: %d", w.Code)
	}
	for _, path := range []string{"/auth/traefik", "/auth/traefik/admins"} {
		g := gateForGuest(s, path, jar)
		if g.Code != 200 || g.Header().Get("X-authentik-username") != "owner" || g.Header().Get("X-authentik-groups") != "admins" ||
			g.Header().Get("X-authentik-uid") != "1" {
			t.Fatalf("%s: %d as %q in %q", path, g.Code, g.Header().Get("X-authentik-username"), g.Header().Get("X-authentik-groups"))
		}
	}
	if again := pressGuest(s, code); again.Code != http.StatusGone || len(again.Result().Cookies()) != 0 {
		t.Fatalf("a second press: %d", again.Code)
	}
	if w := askGuest(s, "GET", guestPath+"?code="+code, nil, nil); !strings.Contains(w.Body.String(), "הקישור הזה כבר לא פעיל") {
		t.Fatal("a used link does not say it is over")
	}
	if w := askGuest(s, "GET", guestPath+"?code="+code, nil, jar); w.Code != http.StatusSeeOther {
		t.Fatalf("the guest's own browser on the used link: %d, want on to the office", w.Code)
	}
	if _, ok := s.store().byName[name]; ok {
		t.Fatal("the guest stands among the office's people")
	}
}

func TestAGuestIsOutAtTheHourAndWhenRevoked(t *testing.T) {
	s := guestOffice(t)
	code, name := mintGuestFor(t, s, time.Now())
	jar := pressGuest(s, code).Result().Cookies()
	at := func(d time.Duration) string {
		now := time.Now().Add(d)
		r := httptest.NewRequest("GET", "/", nil)
		for _, c := range jar {
			r.AddCookie(c)
		}
		_, why := s.sign.readWhy(r, now, s.guests.over(s.live.get(time.Now()), now))
		return why
	}
	if why := at(6*time.Hour - time.Minute); why != "" {
		t.Fatalf("a minute before the hour: %s", why)
	}
	if why := at(6*time.Hour + time.Second); why == "" {
		t.Fatal("a second after the hour the guest is still in")
	}
	// a link nobody pressed ends with the same hour
	late, _ := mintGuestFor(t, s, time.Now().Add(-6*time.Hour-time.Second))
	if w := pressGuest(s, late); w.Code != http.StatusGone {
		t.Fatalf("a link past its hour: %d", w.Code)
	}
	var out bytes.Buffer
	if revokeGuest(s.guests, name, &out, time.Now()); strings.TrimSpace(out.String()) != "revoked" {
		t.Fatalf("revoke said %q", out.String())
	}
	if g := gateForGuest(s, "/auth/traefik", jar); g.Code == 200 {
		t.Fatal("a revoked guest is still let in")
	}
}

// The hours are not a way to a sign-in that lasts, and signing out ends the guest and never the account's owner.
func TestAGuestMakesNoLastingWayInAndSignsOutAlone(t *testing.T) {
	s := guestOffice(t)
	owner := httptest.NewRecorder()
	s.sign.set(owner, "owner", false, "")
	code, _ := mintGuestFor(t, s, time.Now())
	jar := pressGuest(s, code).Result().Cookies()
	for _, path := range []string{accountPath, membersPath} {
		for _, method := range []string{"GET", "POST"} {
			if w := askGuest(s, method, path, url.Values{}, jar); w.Code != http.StatusForbidden {
				t.Errorf("%s %s as a guest: %d, want 403", method, path, w.Code)
			}
		}
	}
	askGuest(s, "POST", "/logout", url.Values{}, jar)
	if g := gateForGuest(s, "/auth/traefik", jar); g.Code == 200 {
		t.Error("a guest who signed out is still in")
	}
	if g := gateForGuest(s, "/auth/traefik", owner.Result().Cookies()); g.Code != 200 {
		t.Error("the guest's sign-out signed the owner out")
	}
}

// An office with an address gate marks a person's browser an approved device for a year; a guest's hours leave no mark.
func TestAGuestsBrowserIsNoApprovedDevice(t *testing.T) {
	s := guestOffice(t)
	s.access = newAccessGate(filepath.Join(t.TempDir(), "access.json"))
	code, _ := mintGuestFor(t, s, time.Now())
	w := pressGuest(s, code)
	jar := w.Result().Cookies()
	in := askGuest(s, "GET", "/login?rd="+url.QueryEscape("http://console.localhost/"), nil, jar)
	if in.Code != http.StatusSeeOther {
		t.Fatalf("a guest already in is asked to sign in again: %d", in.Code)
	}
	for _, c := range append(jar, in.Result().Cookies()...) {
		if c.Name == deviceCookie {
			t.Fatal("the guest's browser was marked an approved device")
		}
	}
}

// The sign-in is handed from the sign-in host to an app's host, as everybody's is (handoff.go).
func TestAGuestIsHandedToAnAppHost(t *testing.T) {
	s := guestOffice(t)
	code, name := mintGuestFor(t, s, time.Now())
	pressGuest(s, code)
	st := "a-state"
	r := httptest.NewRequest("GET", "/auth/traefik", nil)
	r.Header.Set("X-Forwarded-Host", "console.localhost")
	r.Header.Set("X-Forwarded-Proto", "http")
	r.Header.Set("X-Forwarded-Uri", "/?"+codeParam+"="+s.handoff.mint(name, "console.localhost", stateHash(st), time.Now()))
	r.AddCookie(&http.Cookie{Name: s.stateCookie(), Value: st})
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	if g := gateForGuest(s, "/auth/traefik", w.Result().Cookies()); w.Code != http.StatusFound || g.Code != 200 {
		t.Fatalf("the hand-off: %d, then %d", w.Code, g.Code)
	}
}

func TestAGuestLinkIsRefusedForNobody(t *testing.T) {
	s := guestOffice(t)
	for _, c := range []struct {
		name, as string
		hours    int
	}{{"", "owner", 6}, {"אליעזר", "nobody", 6}, {"אליעזר", "owner", 0}, {"אליעזר", "owner", guestMaxHours + 1}} {
		var out bytes.Buffer
		if rc := mintGuest(s.guests, s.live.path, "http://auth.localhost", c.name, c.as, c.hours, 0, &out, time.Now()); rc == 0 || out.Len() > 0 {
			t.Errorf("%+v: rc %d, printed %q", c, rc, out.String())
		}
	}
}
