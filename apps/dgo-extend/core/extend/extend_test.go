package extend

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func newExtend(t *testing.T, door string) *server {
	t.Helper()
	root := t.TempDir()
	static := filepath.Join(root, screenDir)
	if err := os.MkdirAll(static, 0o755); err != nil {
		t.Fatal(err)
	}
	for name, body := range map[string]string{
		"index.html":   "<!doctype html><html><head><title>הרחבת הלשכה</title></head></html>",
		"app.js":       "// the page's code",
		"connect.html": "<!doctype html><title>צימוד</title>",
	} {
		if err := os.WriteFile(filepath.Join(static, name), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return New(Config{Root: root, Label: "הטלפון של שלמה", Door: door}).(*server)
}

func do(t *testing.T, s *server, method, path string) (int, map[string]any, string) {
	t.Helper()
	rec := httptest.NewRecorder()
	s.ServeHTTP(rec, httptest.NewRequest(method, path, strings.NewReader("{}")))
	var out map[string]any
	if strings.HasPrefix(rec.Header().Get("Content-Type"), "application/json") {
		if err := json.Unmarshal(rec.Body.Bytes(), &out); err != nil {
			t.Fatalf("%s %s: %v", method, path, err)
		}
	}
	return rec.Code, out, rec.Body.String()
}

func TestTheScreenOpensAndSaysWhatAPhoneIs(t *testing.T) {
	s := newExtend(t, "https://console.staging.digital-office.co.il/")
	code, out, _ := do(t, s, "GET", "/api/pair")
	if code != 409 || !strings.Contains(out["error"].(string), "console.staging.digital-office.co.il") {
		t.Fatalf("pair: %d %v", code, out) // the screen draws a 409 as the office's state (loadSelf)
	}
	if code, _, _ = do(t, s, "GET", "/api/pair/giving"); code != 404 {
		t.Fatalf("giving: %d", code)
	}
	_, out, _ = do(t, s, "GET", "/api/context")
	if out["home"].(map[string]any)["error"] == "" || len(out["machines"].([]any)) != 0 {
		t.Fatalf("context: %v", out) // home.error: «add an office» drawn disabled
	}
	for _, p := range []string{"/api/office", "/api/link", "/api/invite"} {
		if code, out, _ = do(t, s, "GET", p); code != 200 || len(out["items"].([]any)) != 0 {
			t.Fatalf("%s: %d %v", p, code, out)
		}
	}
	_, out, _ = do(t, s, "GET", "/api/join")
	if out["door"].(map[string]any)["host"] != "" || len(out["requests"].([]any)) != 0 {
		t.Fatalf("join: %v", out) // no hub: no join card, no «invite»
	}
	_, out, _ = do(t, s, "GET", "/api/map")
	if out["home"].(map[string]any)["label"] != "הטלפון של שלמה" || len(out["items"].([]any)) != 0 {
		t.Fatalf("map: %v", out)
	}
}

func TestEveryVerbOfLinkingIsRefusedInWords(t *testing.T) {
	s := newExtend(t, "")
	for _, c := range [][2]string{{"POST", "/api/pair/offer"}, {"POST", "/api/office"}, {"DELETE", "/api/pair/x"},
		{"POST", "/api/join/r/approve"}, {"POST", "/api/invite"}, {"POST", "/api/office/x/converge"}} {
		code, out, _ := do(t, s, c[0], c[1])
		if code != 409 || !strings.Contains(out["error"].(string), "לבד") {
			t.Fatalf("%s %s: %d %v", c[0], c[1], code, out)
		}
	}
}

func TestTheScreensFilesAndItsPages(t *testing.T) {
	s := newExtend(t, "")
	for _, p := range []string{"/", "/map/vps1/meet", "/office"} {
		if code, _, body := do(t, s, "GET", p); code != 200 || !strings.Contains(body, "הרחבת הלשכה") {
			t.Fatalf("%s: %d", p, code)
		}
	}
	// the page loads its code at static/ (app.py's mount), and the pairing screen is /connect
	if code, _, body := do(t, s, "GET", "/static/app.js"); code != 200 || !strings.Contains(body, "the page's code") {
		t.Fatalf("/static/app.js: %d", code)
	}
	if code, _, body := do(t, s, "GET", "/connect"); code != 200 || !strings.Contains(body, "צימוד") {
		t.Fatalf("/connect: %d", code)
	}
	// a deep page carries the console's <base>, so its relative static/ and api/ resolve under the app
	rec := httptest.NewRecorder()
	req := httptest.NewRequest("GET", "/map/vps1/meet", nil)
	req.Header.Set("X-Forwarded-Prefix", "/a/dgo-extend")
	s.ServeHTTP(rec, req)
	if !strings.Contains(rec.Body.String(), `<head><base href="/a/dgo-extend/">`) {
		t.Fatalf("a deep page without its base: %q", rec.Body.String())
	}
	// an API path under a deep page is JSON's or nothing — never the page
	for _, p := range []string{"/nope.js", "/../app.json", "/.git", "/map/vps1/api/office", "/static/../app.json"} {
		if code, _, _ := do(t, s, "GET", p); code != 404 {
			t.Fatalf("%s: %d", p, code)
		}
	}
}

func TestNothingOnTheScreenOffersWhatIsRefused(t *testing.T) {
	s := newExtend(t, "")
	_, out, _ := do(t, s, "GET", "/api/join")
	if out["joiner"].(map[string]any)["state"] != "off" {
		t.Fatalf("a joiner that is not off draws a join card: %v", out)
	}
	_, out, _ = do(t, s, "GET", "/api/context")
	if out["home"].(map[string]any)["refused"] != true {
		t.Fatalf("context: %v", out)
	}
	_, out, _ = do(t, s, "GET", "/api/map")
	if out["home"].(map[string]any)["label"] != "הטלפון הזה" && newExtend(t, "").c.Label == "" {
		t.Fatalf("map: %v", out)
	}
}

type fakeJoiner struct {
	status           map[string]any
	again, drops     int
	took, tookToward string
	records          map[string]map[string]any
}

func (f *fakeJoiner) Records() (map[string]map[string]any, map[string]string, error) {
	return f.records, nil, nil
}
func (f *fakeJoiner) Forget(office string) (int, error) {
	if f.records[office] == nil {
		return 404, errors.New("אין כאן לשכה מצומדת בשם הזה")
	}
	delete(f.records, office)
	return 200, nil
}

func (f *fakeJoiner) Status() map[string]any { return f.status }
func (f *fakeJoiner) Again() map[string]any  { f.again++; return map[string]any{"state": "asking"} }
func (f *fakeJoiner) Drop() map[string]any   { f.drops++; return f.status }
func (f *fakeJoiner) Take(_ context.Context, text, direction string) (map[string]any, int, error) {
	if !strings.HasPrefix(text, "DGOJOIN1:") {
		return nil, 400, errors.New("זה אינו קוד הזמנה")
	}
	f.took, f.tookToward = text, direction
	return f.status, 200, nil
}

func TestAPhoneThatJoinsShowsItsJoin(t *testing.T) {
	s := newExtend(t, "")
	f := &fakeJoiner{status: map[string]any{"state": "off", "joined": map[string]any{}}}
	s.c.Joiner = f
	code, out, _ := do(t, s, "GET", "/api/pair")
	if code != 409 || !strings.Contains(out["error"].(string), "בהזמנה") {
		t.Fatalf("a phone not joined yet says how it joins: %d %v", code, out)
	}
	rec := httptest.NewRecorder()
	s.ServeHTTP(rec, httptest.NewRequest("POST", "/api/join/accept", strings.NewReader(`{"text":"DGOJOIN1:abc","direction":"use"}`)))
	if rec.Code != 200 || f.took != "DGOJOIN1:abc" || f.tookToward != "use" {
		t.Fatalf("POST /api/join/accept: %d %s (took %q %q)", rec.Code, rec.Body, f.took, f.tookToward)
	}
	rec = httptest.NewRecorder()
	s.ServeHTTP(rec, httptest.NewRequest("POST", "/api/join/accept", strings.NewReader(`{"text":"DGOPAIR1:abc"}`)))
	if rec.Code != 400 || !strings.Contains(rec.Body.String(), "אינו קוד הזמנה") {
		t.Fatalf("an offer given where an invite is asked: %d %s", rec.Code, rec.Body)
	}
	if code, _, _ := do(t, s, "DELETE", "/api/join/accept"); code != 200 || f.drops != 1 {
		t.Fatalf("DELETE /api/join/accept: %d (dropped %d)", code, f.drops)
	}

	f.status = map[string]any{"state": "waiting", "fingerprint": "AAAA-BBBB-CCCC-DDDD", "declared_by": "screen",
		"hub": "https://link.staging.digital-office.co.il", "joined": map[string]any{}}
	code, out, _ = do(t, s, "GET", "/api/join")
	if me, _ := out["joiner"].(map[string]any); code != 200 || me["state"] != "waiting" || me["fingerprint"] != "AAAA-BBBB-CCCC-DDDD" {
		t.Fatalf("GET /api/join: %d %v", code, out)
	}
	if code, _, _ := do(t, s, "POST", "/api/join/again"); code != 200 || f.again != 1 {
		t.Fatalf("POST /api/join/again: %d (asked %d)", code, f.again)
	}
	code, out, _ = do(t, s, "POST", "/api/pair/offer")
	if code != 409 || !strings.Contains(out["error"].(string), "מבקש להצטרף") {
		t.Fatalf("a verb of pairing while the request waits: %d %v", code, out)
	}
	f.status["joined"] = map[string]any{"vps1": map[string]any{"hub": "https://link.staging.digital-office.co.il"}}
	// joined, it is an office like any other (offices_test.go), and what it has no way to do is still a sentence
	if code, out, _ = do(t, s, "GET", "/api/pair"); code != 200 || out["phone"] != true {
		t.Fatalf("a joined phone's pairs: %d %v", code, out)
	}
	if code, out, _ = do(t, s, "POST", "/api/pair/offer"); code != 409 || !strings.Contains(out["error"].(string), "צימוד לשכה") {
		t.Fatalf("a verb a phone has no way to do: %d %v", code, out)
	}

	s.c.Joiner = nil // a phone with no join: again is one more refused verb, as before
	if code, _, _ := do(t, s, "POST", "/api/join/again"); code != 409 {
		t.Fatalf("POST /api/join/again with no joiner: %d", code)
	}
}

// A phone that waits for an invite opens «הרחבת הלשכה» on the joining screen itself, so the scan is its next tap
// (DGO-3799); one that asked, or joined, opens on the home as before — and so does a phone with no join at all.
// "/" is asked as a WebView asks again for a page it holds (If-Modified-Since): the joining screen comes by a
// redirect that is never kept, and "/" itself is only ever the home — the two pages share one Last-Modified, so
// a "/" that was either page answered 304 and the WebView kept the wrong one (the second reader).
func TestAPhoneThatWaitsForAnInviteOpensOnJoining(t *testing.T) {
	home := func(s *server) string {
		rec := httptest.NewRecorder()
		req := httptest.NewRequest("GET", "/", nil)
		req.Header.Set("If-Modified-Since", time.Now().Add(time.Hour).UTC().Format(http.TimeFormat))
		s.ServeHTTP(rec, req)
		switch rec.Code {
		case http.StatusFound:
			if loc, cc := rec.Header().Get("Location"), rec.Header().Get("Cache-Control"); loc != "/connect" || cc != "no-store" {
				t.Fatalf("the joining screen is a redirect to /connect that is never kept: %q %q", loc, cc)
			}
			code, _, body := do(t, s, "GET", "/connect")
			if code != 200 {
				t.Fatalf("GET /connect: %d", code)
			}
			return body
		case http.StatusNotModified: // the page it holds for "/" is the home: read what that is
			code, _, body := do(t, s, "GET", "/")
			if code != 200 {
				t.Fatalf("GET /: %d", code)
			}
			return body
		}
		t.Fatalf("GET /: %d", rec.Code)
		return ""
	}
	s := newExtend(t, "")
	if got := home(s); !strings.Contains(got, "הרחבת הלשכה") {
		t.Fatalf("a phone with no joiner opens on the home: %q", got)
	}
	f := &fakeJoiner{status: map[string]any{"state": "off", "joined": map[string]any{}}}
	s.c.Joiner = f
	if got := home(s); !strings.Contains(got, "צימוד") {
		t.Fatalf("a phone that waits for an invite opens on joining: %q", got)
	}
	if code, _, body := do(t, s, "GET", "/connect"); code != 200 || !strings.Contains(body, "צימוד") {
		t.Fatalf("/connect stays the joining screen: %d", code)
	}
	f.status = map[string]any{"state": "waiting", "joined": map[string]any{}}
	if got := home(s); !strings.Contains(got, "הרחבת הלשכה") {
		t.Fatalf("a phone whose request waits opens on the home, where its join card stands: %q", got)
	}
	f.status = map[string]any{"state": "joined", "joined": map[string]any{"vps1": map[string]any{}}}
	if got := home(s); !strings.Contains(got, "הרחבת הלשכה") {
		t.Fatalf("a joined phone opens on the home: %q", got)
	}
	// a join the app declares takes no code from the screen: its phone keeps the home, failed or not
	f.status = map[string]any{"state": "failed", "joined": map[string]any{}, "declared_by": "app"}
	if got := home(s); !strings.Contains(got, "הרחבת הלשכה") {
		t.Fatalf("a phone whose app declares its join opens on the home: %q", got)
	}
	f.status = map[string]any{"state": "failed", "joined": map[string]any{}, "declared_by": "screen"}
	if got := home(s); !strings.Contains(got, "צימוד") {
		t.Fatalf("a phone whose screen-made join failed opens on joining, to take another code: %q", got)
	}
	// a deep page of the home is never the joining screen: only the home's own address is
	f.status = map[string]any{"state": "off", "joined": map[string]any{}}
	if code, _, body := do(t, s, "GET", "/map/vps1/meet"); code != 200 || !strings.Contains(body, "הרחבת הלשכה") {
		t.Fatalf("/map/vps1/meet: %d %q", code, body)
	}
}

// The screen puts away every verb a refusal covers. The sentence of a phone that waits for an invite sends the
// person to «צימוד לשכה» — so that one verb is named as standing, and only while it is true (DGO-3686).
func TestThePairingScreenStandsWhileThePhoneWaitsForAnInvite(t *testing.T) {
	stands := func(s *server) string {
		code, out, _ := do(t, s, "GET", "/api/pair")
		verbs, ok := out["stands"].([]any)
		if !ok || code != 409 && s.joining() != "joined" {
			t.Fatalf("GET /api/pair lists what stands, always, and is a refusal until the phone joined: %d %v", code, out)
		}
		names := []string{}
		for _, v := range verbs {
			names = append(names, v.(string))
		}
		return strings.Join(names, " ")
	}
	s := newExtend(t, "")
	if got := stands(s); got != "" {
		t.Fatalf("a phone with no joiner answers no verb of linking: %q", got)
	}
	f := &fakeJoiner{status: map[string]any{"state": "off", "joined": map[string]any{}}}
	s.c.Joiner = f
	_, out, _ := do(t, s, "GET", "/api/pair")
	if got := stands(s); got != "connect" || !strings.Contains(out["error"].(string), "צימוד לשכה") {
		t.Fatalf("the sentence sends the person to «צימוד לשכה», so its button stands: %q %v", got, out)
	}
	f.status = map[string]any{"state": "waiting", "joined": map[string]any{}}
	if got := stands(s); got != "" {
		t.Fatalf("a request that waits on the host's screen takes no second invite: %q", got)
	}
	f.status = map[string]any{"state": "joined", "joined": map[string]any{"vps1": map[string]any{}}}
	if got := stands(s); got != "connect" {
		t.Fatalf("a joined phone connects one more office, and nothing else (DGO-4040): %q", got)
	}
	// a join the app declares refuses every code the screen takes (Take: 409): neither the button nor the
	// sentence sends the person to a scan that cannot work (the second reader, DGO-3799)
	f.status = map[string]any{"state": "failed", "joined": map[string]any{}, "declared_by": "app"}
	_, out, _ = do(t, s, "GET", "/api/pair")
	if got := stands(s); got != "" || strings.Contains(out["error"].(string), "צימוד לשכה") {
		t.Fatalf("a declared join takes no code from the screen, by button or by sentence: %q %v", got, out)
	}
	f.status = map[string]any{"state": "failed", "joined": map[string]any{}, "declared_by": "screen"}
	if got := stands(s); got != "connect" {
		t.Fatalf("a join the screen made, failed, takes another code: %q", got)
	}
}
