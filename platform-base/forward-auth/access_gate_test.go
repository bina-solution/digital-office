package main

// The address gate (access.go, v040-106) and the approved device / door code (device.go, v040-107), through
// the server's own mux as traefik and a browser reach it: a stranger's address meets the card at the
// sign-in host and never the sign-in page, a redirect to it from an app is all an app host says; a listed,
// a private address, a signed-in person (handed back to the app) and an approved device pass; a forged
// first hop changes nothing; observe mode only says; a broken list keeps the last good one; a list that is
// gone or past its end is no gate; a door code approves a browser once.

import (
	"bytes"
	"fmt"
	"log"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const stranger, listed = "198.51.100.7", "203.0.113.7"

func listDoc(mode string, until time.Time, extra string) string {
	return fmt.Sprintf(`{"v":1,"mode":%q,"nets":["203.0.113.7","2001:db8:7::/48","192.0.2.0/24","junk"],"until":%d%s}`,
		mode, until.Unix(), extra)
}

// gated is a test server whose access list is `doc` (a file in a temp dir), with door codes beside it.
func gated(t *testing.T, doc string) (*server, string) {
	t.Helper()
	dir := t.TempDir()
	path := filepath.Join(dir, "access.json")
	if doc != "" {
		if err := os.WriteFile(path, []byte(doc), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	s := testServer(t)
	s.access = newAccessGate(path)
	s.doors = &doorCodes{path: filepath.Join(dir, "door")}
	return s, path
}

func enforcing(t *testing.T) (*server, string) {
	return gated(t, listDoc("enforce", time.Now().Add(time.Hour), ""))
}

// from is a request as traefik sends it, from the address `xff` (the last X-Forwarded-For hop).
func from(r *http.Request, xff string) *http.Request {
	r.Header.Set("X-Forwarded-For", xff)
	return r
}

func serve(s *server, r *http.Request) *httptest.ResponseRecorder {
	w := httptest.NewRecorder()
	s.routes().ServeHTTP(w, r)
	return w
}

func with(r *http.Request, cs ...*http.Cookie) *http.Request {
	for _, c := range cs {
		if c != nil {
			r.AddCookie(c)
		}
	}
	return r
}

func cookieNamed(w *httptest.ResponseRecorder, name string) *http.Cookie {
	for _, c := range w.Result().Cookies() {
		if c.Name == name {
			return c
		}
	}
	return nil
}

// logs captures what the service writes to its log while fn runs.
func logs(fn func()) string {
	var buf bytes.Buffer
	prev := log.Writer()
	log.SetOutput(&buf)
	defer log.SetOutput(prev)
	fn()
	return buf.String()
}

func isCard(w *httptest.ResponseRecorder) bool {
	return w.Code == http.StatusForbidden && strings.Contains(w.Body.String(), "הכתובת הזו אינה מאושרת ללשכה")
}

func TestAStrangersAddressMeetsTheCardNotTheSignInPage(t *testing.T) {
	s, _ := enforcing(t)
	for _, c := range []struct {
		name string
		r    *http.Request
	}{
		{"the sign-in page", httptest.NewRequest("GET", "/login?rd="+url.QueryEscape("http://computers.localhost/"), nil)},
		{"the sign-in page, HEAD", httptest.NewRequest("HEAD", "/login", nil)},
		{"a password sent to the sign-in", httptest.NewRequest("POST", "/login", strings.NewReader("user=owner&password="+testPassword))},
	} {
		r := from(c.r, stranger)
		if r.Method == "POST" {
			r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		}
		w := serve(s, r)
		body := w.Body.String()
		if w.Code != http.StatusForbidden || (r.Method != "HEAD" && !isCard(w)) {
			t.Errorf("%s from a stranger: %d, want 403 and the card; body %.200s", c.name, w.Code, body)
		}
		if w.Header().Get("Location") != "" || len(w.Result().Cookies()) != 0 {
			t.Errorf("%s from a stranger: Location %q, %d cookies — the card sends nowhere and sets nothing",
				c.name, w.Header().Get("Location"), len(w.Result().Cookies()))
		}
		if strings.Contains(body, "<input") || strings.Contains(body, "password") {
			t.Errorf("%s from a stranger: the card carries a field", c.name)
		}
		// asking is a button that POSTs, never a link a scanner follows (DGO-3653)
		if r.Method != "HEAD" && !strings.Contains(body, `<form method="post" action="/access/request">`) {
			t.Errorf("%s from a stranger: the card does not offer to ask with a POST; body %.400s", c.name, body)
		}
	}
	// an app's host says only «go to the sign-in host» — where the card is
	w := serve(s, from(fwdReq("GET", "computers.localhost", "/", nil), stranger))
	loc, _ := url.Parse(w.Header().Get("Location"))
	if w.Code != http.StatusFound || loc == nil || loc.Host != "auth.localhost" || loc.Path != "/login" {
		t.Fatalf("an app host to a stranger: %d → %q, want 302 to the sign-in host's /login", w.Code, w.Header().Get("Location"))
	}
	if !isCard(serve(s, from(httptest.NewRequest("GET", loc.RequestURI(), nil), stranger))) {
		t.Error("the sign-in host did not answer the stranger with the card")
	}
}

func TestAListedPrivateOrSignedInRequestPassesAsBefore(t *testing.T) {
	s, _ := enforcing(t)
	for _, ip := range []string{listed, "192.0.2.44", "2001:db8:7::1", "10.0.0.5", "172.18.0.1", "127.0.0.1", "100.70.1.2", "fe80::1"} {
		w := serve(s, from(httptest.NewRequest("GET", "/login", nil), ip))
		if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "<form") {
			t.Errorf("the sign-in page from %s: %d, want 200 and its form", ip, w.Code)
		}
	}
	// signed in on the sign-in host, now on an address not on the list, opening an app it holds no cookie for:
	// the app host sends it to /login, and /login hands it back with a code — never the card
	cookie := signedIn(t, s, "owner")
	w := serve(s, from(with(httptest.NewRequest("GET", "/login?rd="+url.QueryEscape("http://computers.localhost/"), nil), cookie), stranger))
	if w.Code != http.StatusSeeOther || !strings.Contains(w.Header().Get("Location"), "computers.localhost") {
		t.Errorf("a signed-in person on a new address: %d → %q, want 303 back to the app with a code", w.Code, w.Header().Get("Location"))
	}
	w = serve(s, from(fwdReq("GET", "computers.localhost", "/", cookie), stranger))
	if w.Code != http.StatusOK || w.Header().Get("X-authentik-username") != "owner" {
		t.Errorf("a signed-in person on an app host from a new address: %d, want 200 owner", w.Code)
	}
}

func TestAForgedFirstHopChangesNothing(t *testing.T) {
	s, _ := enforcing(t)
	// the client wrote the listed address first; traefik appended the address it really saw
	if w := serve(s, from(httptest.NewRequest("GET", "/login", nil), listed+", "+stranger)); !isCard(w) {
		t.Errorf("a forged X-Forwarded-For first hop: %d, want the card — the gate judges the last hop", w.Code)
	}
}

func TestObserveModeRefusesNobodyAndSaysWhoItWouldOnce(t *testing.T) {
	s, _ := gated(t, listDoc("observe", time.Now().Add(time.Hour), ""))
	var codes []int
	out := logs(func() {
		for i := 0; i < 3; i++ {
			codes = append(codes, serve(s, from(httptest.NewRequest("GET", "/login?rd="+url.QueryEscape("http://esign.localhost/s/secret-token"), nil), stranger)).Code)
		}
	})
	for _, c := range codes {
		if c != http.StatusOK {
			t.Fatalf("observe mode: %v, want the sign-in page every time", codes)
		}
	}
	if strings.Count(out, `access would-refuse: ip="`+stranger+`"`) != 1 {
		t.Errorf("observe mode: want ONE would-refuse line for the address in %s; log:\n%s", accessSay, out)
	}
	if strings.Contains(out, "secret-token") {
		t.Errorf("the log carries the request's path (a code or a token can be in it):\n%s", out)
	}
}

func TestABrokenListKeepsTheLastGoodOneAndAGoneOrEndedListIsNoGate(t *testing.T) {
	s, path := enforcing(t)
	if !isCard(serve(s, from(httptest.NewRequest("GET", "/login", nil), stranger))) {
		t.Fatal("the good list did not refuse a stranger")
	}
	look := func() { s.access.mu.Lock(); s.access.checked = time.Time{}; s.access.mu.Unlock() }
	out := logs(func() {
		if err := os.WriteFile(path, []byte(`{"v":1,"mode":"enforce","nets":[`), 0o644); err != nil {
			t.Fatal(err)
		}
		look()
		if !isCard(serve(s, from(httptest.NewRequest("GET", "/login", nil), stranger))) {
			t.Error("after a broken write a stranger was let in — the last good list must stay")
		}
		if c := serve(s, from(httptest.NewRequest("GET", "/login", nil), listed)).Code; c != http.StatusOK {
			t.Errorf("after a broken write a listed address got %d, want 200", c)
		}
	})
	if !strings.Contains(out, "previous one stays in force") {
		t.Errorf("a list that did not load is not said in the log:\n%s", out)
	}
	out = logs(func() {
		if err := os.Remove(path); err != nil {
			t.Fatal(err)
		}
		look()
		if c := serve(s, from(httptest.NewRequest("GET", "/login", nil), stranger)).Code; c != http.StatusOK {
			t.Errorf("the list is gone: a stranger got %d, want the sign-in page (no gate)", c)
		}
	})
	if !strings.Contains(out, "is gone") {
		t.Errorf("a list that is gone is not said:\n%s", out)
	}
	// a list past its end — the security app stopped rewriting it — is no gate, said once
	s2, _ := gated(t, listDoc("enforce", time.Now().Add(-time.Minute), ""))
	out = logs(func() {
		for i := 0; i < 2; i++ {
			if c := serve(s2, from(httptest.NewRequest("GET", "/login", nil), stranger)).Code; c != http.StatusOK {
				t.Errorf("a list past its end: a stranger got %d, want 200 (no gate)", c)
			}
		}
	})
	if strings.Count(out, "was not rewritten") != 1 {
		t.Errorf("a list past its end is not said once:\n%s", out)
	}
	for _, doc := range []string{"", `{"v":2,"mode":"enforce","nets":[],"until":9999999999}`,
		`{"v":1,"mode":"lockdown","nets":[],"until":9999999999}`, `{"v":1,"mode":"enforce","nets":[]}`} {
		var s3 *server
		said := logs(func() { s3, _ = gated(t, doc) })
		if c := serve(s3, from(httptest.NewRequest("GET", "/login", nil), stranger)).Code; c != http.StatusOK {
			t.Errorf("list %q never loaded: a stranger got %d, want 200 (no gate until a list loads)", doc, c)
		}
		if doc == "" && !strings.Contains(said, "no list at") {
			t.Errorf("no list at start is not said (a mount that keeps it away must not be a silent no-gate): %q", said)
		}
	}
	// in observe mode nobody meets the card, so nobody has anything to ask
	s5, _ := gated(t, listDoc("observe", time.Now().Add(time.Hour), ""))
	var w5 *httptest.ResponseRecorder
	said := logs(func() { w5 = serve(s5, press(stranger)) })
	if w5.Code != http.StatusFound || strings.Contains(said, "access request") {
		t.Errorf("a request in observe mode: %d, log %q — want 302 to the sign-in and no request line", w5.Code, said)
	}
	s4 := testServer(t) // no FORWARD_AUTH_ACCESS_FILE
	if c := serve(s4, from(httptest.NewRequest("GET", "/login", nil), stranger)).Code; c != http.StatusOK {
		t.Errorf("no access file configured: %d, want 200 as before 0.4", c)
	}
}

// press is the card's own button: a POST from the sign-in host's page.
func press(ip string) *http.Request {
	r := from(httptest.NewRequest("POST", "/access/request", nil), ip)
	r.Header.Set("Origin", "http://auth.localhost")
	r.Header.Set("Sec-Fetch-Site", "same-origin")
	return r
}

func TestAskingForApprovalIsSaidOnceAndAListedAddressHasNothingToAsk(t *testing.T) {
	s, _ := enforcing(t)
	var first, again, foreign, followed, bare, byOrigin, byFetch *httptest.ResponseRecorder
	out := logs(func() {
		first = serve(s, press(stranger))
		again = serve(s, press(stranger))
		r := press("198.51.100.8")
		r.Header.Set("Origin", "https://elsewhere.example")
		r.Header.Set("Sec-Fetch-Site", "cross-site")
		foreign = serve(s, r)
		// DGO-3653: a scanner following the card's link (GET), or POSTing with no browser's headers at all
		followed = serve(s, from(httptest.NewRequest("GET", "/access/request", nil), "93.184.216.22"))
		bare = serve(s, from(httptest.NewRequest("POST", "/access/request", nil), "93.184.216.23"))
		// a browser that sends Origin and no Sec-Fetch-Site still asks
		r = from(httptest.NewRequest("POST", "/access/request", nil), "198.51.100.9")
		r.Header.Set("Origin", "http://auth.localhost")
		byOrigin = serve(s, r)
		// and one whose Origin is "null" (a no-referrer page) asks by Sec-Fetch-Site alone
		r = from(httptest.NewRequest("POST", "/access/request", nil), "198.51.100.10")
		r.Header.Set("Origin", "null")
		r.Header.Set("Sec-Fetch-Site", "same-origin")
		byFetch = serve(s, r)
	})
	if first.Code != http.StatusOK || !strings.Contains(first.Body.String(), "הבקשה נשלחה") || again.Code != http.StatusOK {
		t.Errorf("a request: %d / %d, want 200 and the card that says it was sent", first.Code, again.Code)
	}
	if strings.Count(out, `access request: ip="`+stranger+`"`) != 1 {
		t.Errorf("want ONE request line for two presses within %s; log:\n%s", accessSay, out)
	}
	if strings.Contains(out, "198.51.100.8") || !isCard(foreign) {
		t.Errorf("a request another site made was written down, or not refused; log:\n%s", out)
	}
	for name, w := range map[string]*httptest.ResponseRecorder{"a GET (a followed link)": followed, "a POST with no origin": bare} {
		if w.Code != http.StatusForbidden || !isCard(w) {
			t.Errorf("%s: %d, want 403 and the card", name, w.Code)
		}
	}
	if strings.Contains(out, "93.184.216.22") || strings.Contains(out, "93.184.216.23") {
		t.Errorf("a followed link or a bare POST was written down as a request; log:\n%s", out)
	}
	if byOrigin.Code != http.StatusOK || !strings.Contains(out, `access request: ip="198.51.100.9"`) {
		t.Errorf("a POST with this origin and no Sec-Fetch-Site: %d, not written; log:\n%s", byOrigin.Code, out)
	}
	if byFetch.Code != http.StatusOK || !strings.Contains(out, `access request: ip="198.51.100.10"`) {
		t.Errorf("a POST with Sec-Fetch-Site same-origin and Origin null: %d, not written; log:\n%s", byFetch.Code, out)
	}
	w := serve(s, press(listed))
	if w.Code != http.StatusFound || !strings.HasSuffix(w.Header().Get("Location"), "/login") {
		t.Errorf("a listed address asking: %d → %q, want 302 to the sign-in", w.Code, w.Header().Get("Location"))
	}
	if c := serve(s, from(httptest.NewRequest("PUT", "/access/request", nil), stranger)).Code; c != http.StatusMethodNotAllowed {
		t.Errorf("PUT /access/request: %d, want 405", c)
	}
	// IPv6: one /48 is one line, not one per /64
	out = logs(func() {
		for i := 0; i < 5; i++ {
			serve(s, press(fmt.Sprintf("2001:db8:99:%x::1", i)))
		}
	})
	if n := strings.Count(out, "access request:"); n != 1 {
		t.Errorf("five /64s of one /48: %d request lines, want 1", n)
	}
}

func TestALiveInvitationIsItsOwnApprovalAndItsPersonIsHandedBack(t *testing.T) {
	s, iv, _ := inviteOffice(t)
	path := filepath.Join(t.TempDir(), "access.json")
	if err := os.WriteFile(path, []byte(listDoc("enforce", time.Now().Add(time.Hour), "")), 0o644); err != nil {
		t.Fatal(err)
	}
	s.access = newAccessGate(path)
	code, rc := mint(t, iv, "galit galit@example.com גלית", time.Now())
	if rc != 0 {
		t.Fatal("mint failed")
	}
	if !isCard(serve(s, from(httptest.NewRequest("GET", "/invite?code=not-a-code", nil), stranger))) {
		t.Error("an invitation page with no live code, from a stranger: want the card")
	}
	w := serve(s, from(httptest.NewRequest("GET", "/invite?code="+url.QueryEscape(code), nil), stranger))
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "<form") {
		t.Fatalf("a live invitation from a stranger's address: %d, want 200 and the form", w.Code)
	}
	pw := "a-long-enough-password-1"
	form := url.Values{"code": {code}, "password": {pw}, "again": {pw}, "rd": {"http://computers.localhost/"}}
	r := from(httptest.NewRequest("POST", "/invite", strings.NewReader(form.Encode())), stranger)
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	w = serve(s, r)
	sess, dev := cookieNamed(w, cookieName), cookieNamed(w, deviceCookie)
	if w.Code != http.StatusSeeOther || sess == nil || dev == nil {
		t.Fatalf("accepting the invitation: %d, session %v, device %v — want 303 with both cookies; body %.300s", w.Code, sess != nil, dev != nil, w.Body.String())
	}
	// the app sends the new person to /login; their session there hands them back — from the same stranger address
	w = serve(s, from(with(httptest.NewRequest("GET", "/login?rd="+url.QueryEscape("http://computers.localhost/"), nil), sess, dev), stranger))
	if w.Code != http.StatusSeeOther {
		t.Errorf("the invited person opening an app from their (unlisted) address: %d, want 303 back to it", w.Code)
	}
	// their session over, the device still shows them the sign-in page
	w = serve(s, from(with(httptest.NewRequest("GET", "/login", nil), dev), stranger))
	if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), "<form") {
		t.Errorf("an approved device from an unlisted address: %d, want the sign-in page", w.Code)
	}
}

func TestAnApprovedDeviceAndTheDoorCode(t *testing.T) {
	s, path := enforcing(t)
	// a sign-in from a listed address marks the browser
	form := url.Values{"user": {"owner"}, "password": {testPassword}}
	r := from(httptest.NewRequest("POST", "/login", strings.NewReader(form.Encode())), listed)
	r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	dev := cookieNamed(serve(s, r), deviceCookie)
	if dev == nil || !dev.HttpOnly {
		t.Fatal("a sign-in did not mark the browser as an approved device (HttpOnly)")
	}
	if w := serve(s, from(with(httptest.NewRequest("GET", "/login", nil), dev), stranger)); w.Code != http.StatusOK {
		t.Errorf("the marked browser from another address: %d, want the sign-in page", w.Code)
	}
	forged := &http.Cookie{Name: deviceCookie, Value: strings.Replace(dev.Value, ".", "x.", 1)}
	if !isCard(serve(s, from(with(httptest.NewRequest("GET", "/login", nil), forged), stranger))) {
		t.Error("a forged device cookie passed")
	}
	// the list forgets the devices issued before a time
	if err := os.WriteFile(path, []byte(listDoc("enforce", time.Now().Add(time.Hour), fmt.Sprintf(`,"devices_since":%d`, time.Now().Add(time.Minute).Unix()))), 0o644); err != nil {
		t.Fatal(err)
	}
	s.access.mu.Lock()
	s.access.checked = time.Time{}
	s.access.mu.Unlock()
	if !isCard(serve(s, from(with(httptest.NewRequest("GET", "/login", nil), dev), stranger))) {
		t.Error("a device issued before devices_since still passed")
	}
	if err := os.WriteFile(path, []byte(listDoc("enforce", time.Now().Add(time.Hour), "")), 0o644); err != nil {
		t.Fatal(err) // the list as before: the door's device below is a new one
	}
	s.access.mu.Lock()
	s.access.checked = time.Time{}
	s.access.mu.Unlock()
	// the door code: from the office's own machine, once, and it marks the browser that opens it
	var out bytes.Buffer
	if rc := mintDoorCode(s.doors, s.external, &out, time.Now()); rc != 0 {
		t.Fatalf("-door-code = %d: %s", rc, out.String())
	}
	link := strings.SplitN(out.String(), "\n", 2)[0]
	u, err := url.Parse(link)
	if err != nil || u.Path != "/door" || len(u.Query().Get("code")) != 8 {
		t.Fatalf("the door link %q", link)
	}
	raw, _ := os.ReadFile(s.doors.path)
	if strings.Contains(string(raw), u.Query().Get("code")) {
		t.Error("the door file holds the code itself, not its hash")
	}
	// opening the link (a chat's preview does just that) spends nothing: it asks for one press
	w := serve(s, from(httptest.NewRequest("GET", u.RequestURI(), nil), stranger))
	if w.Code != http.StatusOK || cookieNamed(w, deviceCookie) != nil || !strings.Contains(w.Body.String(), "go=1") {
		t.Fatalf("opening a door link: %d, cookie %v — want 200, a press to confirm, and nothing spent", w.Code, cookieNamed(w, deviceCookie) != nil)
	}
	press := "/door?go=1&code=" + u.Query().Get("code")
	w = serve(s, from(httptest.NewRequest("GET", press, nil), stranger))
	door := cookieNamed(w, deviceCookie)
	if w.Code != http.StatusFound || !strings.HasSuffix(w.Header().Get("Location"), "/login") || door == nil {
		t.Fatalf("pressing the door's confirm from a stranger: %d → %q, device %v — want 302 to the sign-in with a device", w.Code, w.Header().Get("Location"), door != nil)
	}
	if c := serve(s, from(with(httptest.NewRequest("GET", "/login", nil), door), stranger)).Code; c != http.StatusOK {
		t.Errorf("the door's browser at the sign-in: %d, want 200", c)
	}
	if !isCard(serve(s, from(httptest.NewRequest("GET", press, nil), stranger))) {
		t.Error("a door code worked twice")
	}
	if !isCard(serve(s, from(httptest.NewRequest("GET", "/door?go=1&code=AAAAAAAA", nil), "198.51.100.20"))) {
		t.Error("a wrong door code did not meet the card")
	}
	if serve(s, from(httptest.NewRequest("HEAD", u.RequestURI(), nil), stranger)).Code == http.StatusFound {
		t.Error("a HEAD spent nothing but answered as if it had")
	}
	for i := 0; i < doorLive+2; i++ {
		var b bytes.Buffer
		mintDoorCode(s.doors, s.external, &b, time.Now())
	}
	live, _ := s.doors.live(time.Now())
	if len(live) != doorLive {
		t.Errorf("%d live door codes, want at most %d", len(live), doorLive)
	}
}

// A quiet DGO: nobody comes to the sign-in page, and the list renewed meanwhile is read all the same — and said, the
// line the security app reads as the gate's heartbeat (DGO-2619; examplen's gate was silent for 140 minutes).
func TestAccessListIsReadWithNobodyAsking(t *testing.T) {
	s, path := gated(t, listDoc("observe", time.Now().Add(time.Hour), ""))
	next := path + ".new"
	if err := os.WriteFile(next, []byte(listDoc("enforce", time.Now().Add(2*time.Hour), "")), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(next, path); err != nil {
		t.Fatal(err)
	}
	mode := func() string { s.access.mu.Lock(); defer s.access.mu.Unlock(); return s.access.mode }
	if got := mode(); got != "observe" {
		t.Fatalf("before a look the old list stands, got %q", got)
	}
	stop, ended := make(chan struct{}), make(chan struct{})
	go func() { s.access.keepReading(5*time.Millisecond, stop); close(ended) }()
	for end := time.Now().Add(10 * time.Second); mode() != "enforce"; time.Sleep(5 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal("the renewed list was never read with nobody asking")
		}
	}
	close(stop)
	<-ended
	(*accessGate)(nil).keepReading(time.Millisecond, nil) // no gate set up: returns at once
}
