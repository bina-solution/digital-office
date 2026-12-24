package main

import (
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
)

// The owner's msg 7120 (DGO-3978): a person who is signed in and opens the sign-in page is taken to the office's home,
// not asked again — on every page that signs a person in, and right after a sign-in from the bare page.

// signIn posts the owner's password to the bare sign-in page and gives the answer.
func signIn(t *testing.T, s *server) *httptest.ResponseRecorder {
	t.Helper()
	form := url.Values{"user": {"owner"}, "password": {testPassword}}
	r := httptest.NewRequest("POST", "/login", strings.NewReader(form.Encode()))
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	if w.Code != http.StatusSeeOther {
		t.Fatalf("the sign-in answered %d, want 303", w.Code)
	}
	return w
}

// walk follows redirects on the auth host itself with the cookies held, and gives the first place off it or the first
// page that is not a redirect.
func walk(t *testing.T, s *server, from string, cookies []*http.Cookie) (string, int) {
	t.Helper()
	at := from
	for range 6 {
		u, err := url.Parse(at)
		if err != nil {
			t.Fatalf("a bad address %q: %v", at, err)
		}
		if u.Hostname() != "" && !s.isAuthHost(u.Hostname()) {
			return at, 0
		}
		r := httptest.NewRequest("GET", u.RequestURI(), nil)
		for _, c := range cookies {
			r.AddCookie(c)
		}
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, r)
		if w.Code < 300 || w.Code > 399 {
			return u.Path, w.Code
		}
		at = w.Header().Get("Location")
	}
	t.Fatalf("from %q the browser goes round and round (last: %q)", from, at)
	return "", 0
}

func TestASignedInPersonIsTakenHomeNotAskedAgain(t *testing.T) {
	s := testServer(t)
	in := signIn(t, s)
	cookies := in.Result().Cookies()
	if at, _ := walk(t, s, in.Header().Get("Location"), cookies); at != "http://console.localhost/" {
		t.Errorf("right after a sign-in from the bare page: %q, want the console", at)
	}
	for _, page := range []string{"/", "/login", "/login?rd=" + url.QueryEscape("http://evil.example/")} {
		if at, _ := walk(t, s, page, cookies); at != "http://console.localhost/" {
			t.Errorf("signed in, at %s: %q, want the console", page, at)
		}
	}
	if at, _ := walk(t, s, "/login?rd="+url.QueryEscape("http://plane.localhost/x"), cookies); at != "http://plane.localhost/x" {
		t.Errorf("signed in, with a return-to: %q, want the return-to", at)
	}
	if at, code := walk(t, s, "/login", nil); at != "/login" || code != http.StatusOK {
		t.Errorf("nobody signed in: %q %d, want the form", at, code)
	}
}

// An office whose console host is not one it allows: the person's own account page, and never a circle.
func TestWithNoConsoleHostASignedInPersonGetsTheirAccountPage(t *testing.T) {
	s := testServer(t)
	s.suffixes = []string{"auth.localhost"}
	in := signIn(t, s)
	if at, code := walk(t, s, "/login", in.Result().Cookies()); at != accountPath || code != http.StatusOK {
		t.Errorf("signed in with no console host: %q %d, want %s and 200", at, code, accountPath)
	}
}

// The office declares its console's host: that one, on this origin's port, and never the guess (the second reader).
func TestTheConsoleIsTheHostTheOfficeDeclares(t *testing.T) {
	s := testServer(t)
	for _, c := range []struct{ external, declared, want string }{
		{"http://auth.localhost", "", "http://console.localhost/"},
		{"http://auth.localhost", "desk.localhost", "http://desk.localhost/"},
		{"http://auth.localhost:8080", "desk.localhost", "http://desk.localhost:8080/"},
		{"http://auth.localhost:8080", "desk.localhost:9090", "http://desk.localhost:9090/"},
		{"http://auth.localhost", "console.elsewhere.example", "http://auth.localhost" + accountPath}, // not a host it allows
	} {
		s.external, s.consoleHost = c.external, c.declared
		if got := s.homeURL(); got != c.want {
			t.Errorf("at %s, declared %q: %q, want %q", c.external, c.declared, got, c.want)
		}
	}
}

// Signing in as someone else in the same browser: the form is there when it is asked for, on both pages, its links keep
// the choice, and the account page leads to it.
func TestASignedInPersonCanAskForTheForm(t *testing.T) {
	s := testServer(t)
	s.codes = newMailCodes(t.TempDir()+"/codes", "mailserver:25", at("no-reply", "staging.digital-office.co.il"))
	cookies := signIn(t, s).Result().Cookies()
	get := func(page string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", page, nil)
		for _, c := range cookies {
			r.AddCookie(c)
		}
		w := httptest.NewRecorder()
		s.routes().ServeHTTP(w, r)
		return w
	}
	if w := get("/code"); w.Code != http.StatusSeeOther {
		t.Errorf("signed in, at /code: %d, want 303 home", w.Code)
	}
	for page, link := range map[string]string{
		"/login?as=other": `href="/code?rd=&amp;st=&amp;as=other"`, "/code?as=other": `href="/login?rd=&amp;st=&amp;as=other"`,
		accountPath: `href="/login?as=other"`} {
		if w := get(page); w.Code != http.StatusOK || !strings.Contains(w.Body.String(), link) {
			t.Errorf("signed in, at %s: %d, want the page with %s", page, w.Code, link)
		}
	}
}
