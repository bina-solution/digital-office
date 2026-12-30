package phone

import (
	"bufio"
	"bytes"
	"encoding/base64"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// app is the Android app's side of the bridge, as Phone.java answers: one question a connection, one line back,
// bytes after it when the answer says so.
type app struct {
	t      *testing.T
	ln     net.Listener
	mu     sync.Mutex
	asked  []map[string]any
	answer func(req map[string]any) (map[string]any, []byte)
}

func newApp(t *testing.T, answer func(map[string]any) (map[string]any, []byte)) (*app, string) {
	t.Helper()
	dir, err := os.MkdirTemp("", "ph") // short: a Unix socket's path is 104 bytes at most
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	sock := filepath.Join(dir, Socket)
	ln, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	a := &app{t: t, ln: ln, answer: answer}
	t.Cleanup(func() { ln.Close() })
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go a.serve(c)
		}
	}()
	return a, sock
}

func (a *app) serve(c net.Conn) {
	defer c.Close()
	line, err := bufio.NewReader(c).ReadBytes('\n')
	if err != nil {
		return
	}
	var req map[string]any
	if json.Unmarshal(line, &req) != nil {
		return
	}
	a.mu.Lock()
	a.asked = append(a.asked, req)
	a.mu.Unlock()
	out, body := a.answer(req)
	if body != nil {
		out["bytes"] = len(body)
	}
	raw, _ := json.Marshal(out)
	_, _ = c.Write(append(raw, '\n'))
	_, _ = c.Write(body)
}

func (a *app) last() map[string]any {
	a.mu.Lock()
	defer a.mu.Unlock()
	if len(a.asked) == 0 {
		return nil
	}
	return a.asked[len(a.asked)-1]
}

func (a *app) count() int {
	a.mu.Lock()
	defer a.mu.Unlock()
	return len(a.asked)
}

func ok(map[string]any) (map[string]any, []byte) { return map[string]any{"ok": true}, nil }

func call(h http.Handler, method, path, body string, hdr ...string) *httptest.ResponseRecorder {
	var rd *strings.Reader
	if body != "" {
		rd = strings.NewReader(body)
	} else {
		rd = strings.NewReader("")
	}
	r := httptest.NewRequest(method, path, rd)
	if body != "" {
		r.Header.Set("Content-Type", "application/json")
	}
	for i := 0; i+1 < len(hdr); i += 2 {
		r.Header.Set(hdr[i], hdr[i+1])
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}

func fields(t *testing.T, w *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	var out map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatalf("the answer is not JSON: %v: %s", err, w.Body.String())
	}
	return out
}

func TestAMessageReachesTheAppAsAsked(t *testing.T) {
	a, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) {
		return map[string]any{"ok": true, "sent": true, "parts": 1}, nil
	})
	log := filepath.Join(filepath.Dir(sock), "log.jsonl")
	h := New(Config{Socket: sock, Log: log})
	w := call(h, "POST", "/api/sms/send", `{"to": "+972 (50) 123-4567", "text": "  שלום מהלשכה  "}`, "X-Authentik-Username", "owner")
	if w.Code != 200 {
		t.Fatalf("code %d: %s", w.Code, w.Body)
	}
	got := a.last()
	if got["op"] != "sms.send" || got["to"] != "+972501234567" || got["text"] != "שלום מהלשכה" {
		t.Fatalf("the app was asked %v", got)
	}
	if out := fields(t, w); out["sent"] != true || out["parts"] != float64(1) {
		t.Fatalf("answered %v", out)
	}
	// the log says who and to whom — and never the message
	raw, err := os.ReadFile(log)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(raw, []byte(`"who":"owner"`)) || !bytes.Contains(raw, []byte(`"what":"+972501234567"`)) ||
		bytes.Contains(raw, []byte("שלום")) {
		t.Fatalf("the log: %s", raw)
	}
}

func TestWhatIsNotANumberOrAMessageNeverReachesTheApp(t *testing.T) {
	a, sock := newApp(t, ok)
	h := New(Config{Socket: sock})
	for _, body := range []string{
		`{"to": "abc", "text": "x"}`, `{"to": "", "text": "x"}`, `{"to": "1", "text": "x"}`,
		`{"to": "+12345", "text": "   "}`, `{"to": "+12345"}`, `{"to": "12;rm -rf", "text": "x"}`,
		`{"to": "+12345", "text": "` + strings.Repeat("א", 1001) + `"}`, `not json`,
		`{"to": "*100#", "text": "x"}`,
	} {
		if w := call(h, "POST", "/api/sms/send", body); w.Code != 400 {
			t.Errorf("%s: code %d", body[:min(len(body), 40)], w.Code)
		}
	}
	// «**21*…#» is the network's command that forwards the owner's calls, not a number: it is never dialled
	for _, body := range []string{`{"to": "tel:5"}`, `{}`, `{"to": "**21*0500000195#"}`, `{"to": "*100#"}`, `{"to": "#31#0500000195"}`} {
		if w := call(h, "POST", "/api/call", body); w.Code != 400 {
			t.Errorf("call %s: code %d", body, w.Code)
		}
	}
	for _, body := range []string{`{"package": "settings"}`, `{"package": "com.x/../y"}`, `{"package": "com.x; id"}`, `{}`} {
		if w := call(h, "POST", "/api/apps/open", body); w.Code != 400 {
			t.Errorf("open %s: code %d", body, w.Code)
		}
	}
	for _, body := range []string{`{"action": "tap", "x": 1}`, `{"action": "tap", "x": -1, "y": 2}`, `{"action": "tap", "x": 1.5, "y": 2}`,
		`{"action": "key", "key": "power"}`, `{"action": "type", "text": ""}`, `{"action": "swipe", "x1": 1, "y1": 1, "x2": 1}`, `{"action": "shell"}`} {
		if w := call(h, "POST", "/api/input", body); w.Code != 400 {
			t.Errorf("input %s: code %d", body, w.Code)
		}
	}
	if w := call(h, "GET", "/api/sms?box=drafts", ""); w.Code != 400 {
		t.Errorf("box: code %d", w.Code)
	}
	if n := a.count(); n != 0 {
		t.Fatalf("the app was asked %d times: %v", n, a.last())
	}
}

func TestEveryRouteAsksItsOwnQuestion(t *testing.T) {
	a, sock := newApp(t, ok)
	h := New(Config{Socket: sock})
	for _, c := range []struct{ method, path, body, op string }{
		{"GET", "/api/status", "", "status"},
		{"GET", "/api/sms?limit=5&box=sent", "", "sms.list"},
		{"GET", "/api/calls", "", "calls"},
		{"POST", "/api/call", `{"to": "5554"}`, "call"},
		{"POST", "/api/call/end", "", "call.end"},
		{"GET", "/api/apps", "", "apps"},
		{"POST", "/api/apps/open", `{"package": "com.android.settings"}`, "app.open"},
		{"POST", "/api/sms/show", `{"to": "055-123 4567"}`, "sms.show"},
		{"GET", "/api/screen/text", "", "screen.read"},
		{"POST", "/api/input", `{"action": "tap", "x": 540, "y": 1200}`, "tap"},
		{"POST", "/api/input", `{"action": "swipe", "x1": 540, "y1": 1800, "x2": 540, "y2": 600}`, "swipe"},
		{"POST", "/api/input", `{"action": "type", "text": "שלום"}`, "type"},
		{"POST", "/api/contacts/find", `{"q": "אמא"}`, "contacts.find"},
		{"GET", "/api/location", "", "location"},
		{"POST", "/api/reminders", `{"at": "+10m", "text": "לקנות חלב"}`, "remind"},
		{"GET", "/api/reminders", "", "reminders"},
		{"POST", "/api/reminders/cancel", `{"id": 3}`, "reminder.cancel"},
		{"POST", "/api/navigate", `{"to": "היכל מנורה מבטחים"}`, "navigate"},
		{"POST", "/api/input", `{"action": "key", "key": "home"}`, "key"},
	} {
		w := call(h, c.method, c.path, c.body)
		if w.Code != 200 {
			t.Errorf("%s %s: code %d: %s", c.method, c.path, w.Code, w.Body)
			continue
		}
		if got := a.last(); got["op"] != c.op {
			t.Errorf("%s %s asked %v, not %s", c.method, c.path, got, c.op)
		}
	}
	if got := a.last(); got["key"] != "home" {
		t.Errorf("the key: %v", got)
	}
	// a list's limit is bounded, and a swipe with no time takes the default
	call(h, "GET", "/api/sms?limit=99999", "")
	if got := a.last(); got["limit"] != float64(200) || got["box"] != "all" {
		t.Errorf("the limit: %v", got)
	}
	if w := call(h, "GET", "/api/nothing", ""); w.Code != 404 {
		t.Errorf("an unknown route: %d", w.Code)
	}
	if w := call(h, "GET", "/api/sms/send", ""); w.Code != 404 {
		t.Errorf("a send by GET: %d", w.Code)
	}
}

func TestTheScreenshotIsThePNGTheAppSent(t *testing.T) {
	png := append([]byte("\x89PNG\r\n\x1a\n"), bytes.Repeat([]byte{7}, 200_000)...)
	_, sock := newApp(t, func(map[string]any) (map[string]any, []byte) {
		return map[string]any{"ok": true, "width": 1080, "height": 2400}, png
	})
	w := call(New(Config{Socket: sock}), "GET", "/api/screen", "")
	if w.Code != 200 || w.Header().Get("Content-Type") != "image/png" || !bytes.Equal(w.Body.Bytes(), png) {
		t.Fatalf("code %d, type %s, %d bytes", w.Code, w.Header().Get("Content-Type"), w.Body.Len())
	}
	// …and the same picture inside a JSON answer, for a caller whose channel carries text only.
	w = call(New(Config{Socket: sock}), "GET", "/api/screen?as=json", "")
	var got struct {
		OK    bool   `json:"ok"`
		Type  string `json:"type"`
		Bytes int    `json:"bytes"`
		PNG   string `json:"png"`
		Width int    `json:"width"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &got); err != nil || w.Code != 200 {
		t.Fatalf("as=json: code %d, %v", w.Code, err)
	}
	back, err := base64.StdEncoding.DecodeString(got.PNG)
	if err != nil || !bytes.Equal(back, png) || got.Bytes != len(png) || got.Type != "image/png" || got.Width != 1080 || !got.OK {
		t.Fatalf("as=json: %d bytes said, %d decoded, type %q, width %d, %v", got.Bytes, len(back), got.Type, got.Width, err)
	}
}

func TestARefusalKeepsItsCode(t *testing.T) {
	answers := map[string]map[string]any{
		"sms.send": {"ok": false, "code": "permission", "needs": "sms", "error": "הבעלים לא אישר SMS"},
		"screen":   {"ok": false, "code": "unsupported", "error": "אנדרואיד 11 ומעלה"},
		"call":     {"ok": false, "error": "אין SIM"},
	}
	_, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) { return answers[req["op"].(string)], nil })
	log := filepath.Join(filepath.Dir(sock), "log.jsonl")
	h := New(Config{Socket: sock, Log: log})
	w := call(h, "POST", "/api/sms/send", `{"to": "5554", "text": "x"}`)
	if out := fields(t, w); w.Code != 403 || out["needs"] != "sms" || out["code"] != "permission" {
		t.Fatalf("permission: %d %v", w.Code, out)
	}
	if w := call(h, "GET", "/api/screen", ""); w.Code != 501 {
		t.Fatalf("unsupported: %d", w.Code)
	}
	w = call(h, "POST", "/api/call", `{"to": "5554"}`)
	if out := fields(t, w); w.Code != 502 || out["code"] != "failed" || out["error"] != "אין SIM" {
		t.Fatalf("failed: %d %v", w.Code, out)
	}
	// the log holds the three, the newest first, each with how it ended
	rows := fields(t, call(h, "GET", "/api/log", ""))["log"].([]any)
	if len(rows) != 3 || rows[0].(map[string]any)["op"] != "call" || rows[2].(map[string]any)["code"] != "permission" {
		t.Fatalf("the log: %v", rows)
	}
}

func TestAMessageTheNetworkHasNotConfirmedIsNotAFailure(t *testing.T) {
	answers := map[string]map[string]any{
		"sms.send": {"ok": false, "code": "pending", "error": "הרשת עוד לא אישרה"},
		"call":     {"ok": false, "code": "busy", "error": "הטלפון עסוק"},
	}
	_, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) { return answers[req["op"].(string)], nil })
	h := New(Config{Socket: sock})
	w := call(h, "POST", "/api/sms/send", `{"to": "5554", "text": "x"}`)
	if out := fields(t, w); w.Code != 504 || out["code"] != "pending" {
		t.Fatalf("pending: %d %v", w.Code, out)
	}
	w = call(h, "POST", "/api/call", `{"to": "5554"}`)
	if out := fields(t, w); w.Code != 429 || out["code"] != "busy" {
		t.Fatalf("busy: %d %v", w.Code, out)
	}
}

func TestAnActThatReachesAPersonIsWrittenBeforeThePhoneIsAsked(t *testing.T) {
	var mu sync.Mutex
	var log string
	var before []byte
	_, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) {
		mu.Lock()
		before, _ = os.ReadFile(log) // what the log holds while the phone is still sending
		mu.Unlock()
		return map[string]any{"ok": true, "sent": true}, nil
	})
	mu.Lock()
	log = filepath.Join(filepath.Dir(sock), "log.jsonl")
	mu.Unlock()
	h := New(Config{Socket: sock, Log: log})
	if w := call(h, "POST", "/api/sms/send", `{"to": "5554", "text": "x"}`); w.Code != 200 {
		t.Fatalf("code %d: %s", w.Code, w.Body)
	}
	mu.Lock()
	defer mu.Unlock()
	if !bytes.Contains(before, []byte(`"code":"asked"`)) || !bytes.Contains(before, []byte(`"what":"5554"`)) {
		t.Fatalf("the log before the phone answered: %s", before)
	}
	// the list shows the act once, as it ended
	rows := fields(t, call(h, "GET", "/api/log", ""))["log"].([]any)
	if len(rows) != 1 || rows[0].(map[string]any)["ok"] != true {
		t.Fatalf("the log: %v", rows)
	}
	// an act whose answer never came stays, as asked
	f, err := os.OpenFile(log, os.O_APPEND|os.O_WRONLY, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = f.WriteString(`{"at":"2026-12-18T15:00:00Z","who":"hp-laptop","op":"sms.send","ok":false,"code":"asked","what":"5556","id":"zz.9"}` + "\n")
	f.Close()
	rows = fields(t, call(h, "GET", "/api/log", ""))["log"].([]any)
	if len(rows) != 2 || rows[0].(map[string]any)["code"] != "asked" || rows[0].(map[string]any)["what"] != "5556" {
		t.Fatalf("the log with an unanswered act: %v", rows)
	}
}

func TestANullAnswerIsNoAnswer(t *testing.T) {
	_, sock := newApp(t, func(map[string]any) (map[string]any, []byte) { return nil, nil }) // the line is `null`
	h := New(Config{Socket: sock})
	w := call(h, "POST", "/api/call", `{"to": "5554"}`)
	if out := fields(t, w); w.Code != 503 || out["code"] != "bridge" {
		t.Fatalf("%d %v", w.Code, out)
	}
}

func TestTheLogReadsTheFileBeforeItWhenItWasJustCut(t *testing.T) {
	dir := t.TempDir()
	log := filepath.Join(dir, "log.jsonl")
	old := `{"at":"1","who":"a","op":"screen","ok":true}` + "\n" + `{"at":"2","who":"a","op":"apps","ok":true}` + "\n"
	if err := os.WriteFile(log+".1", []byte(old), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(log, []byte(`{"at":"3","who":"a","op":"calls","ok":true}`+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	h := New(Config{Socket: filepath.Join(dir, "none.sock"), Log: log})
	rows := fields(t, call(h, "GET", "/api/log?limit=3", ""))["log"].([]any)
	if len(rows) != 3 || rows[0].(map[string]any)["op"] != "calls" || rows[1].(map[string]any)["op"] != "apps" ||
		rows[2].(map[string]any)["op"] != "screen" {
		t.Fatalf("the log: %v", rows)
	}
}

func TestNoAppToAskIsSaidAsThat(t *testing.T) {
	h := New(Config{Socket: filepath.Join(t.TempDir(), "none.sock")})
	w := call(h, "GET", "/api/status", "")
	if out := fields(t, w); w.Code != 503 || out["code"] != "bridge" {
		t.Fatalf("%d %v", w.Code, out)
	}
}

func TestAMinuteHoldsTenMessagesAndFiveCalls(t *testing.T) {
	a, sock := newApp(t, ok)
	s := New(Config{Socket: sock})
	now := time.Date(2026, 12, 18, 14, 0, 0, 0, time.UTC)
	s.now = func() time.Time { return now }
	for i := 0; i < 10; i++ {
		if w := call(s, "POST", "/api/sms/send", `{"to": "5554", "text": "x"}`); w.Code != 200 {
			t.Fatalf("message %d: %d", i+1, w.Code)
		}
	}
	w := call(s, "POST", "/api/sms/send", `{"to": "5554", "text": "x"}`)
	if out := fields(t, w); w.Code != 429 || out["code"] != "rate" {
		t.Fatalf("the eleventh: %d %v", w.Code, out)
	}
	if a.count() != 10 {
		t.Fatalf("the app was asked %d times", a.count())
	}
	for i := 0; i < 5; i++ {
		if w := call(s, "POST", "/api/call", `{"to": "5554"}`); w.Code != 200 {
			t.Fatalf("call %d: %d", i+1, w.Code)
		}
	}
	if w := call(s, "POST", "/api/call", `{"to": "5554"}`); w.Code != 429 {
		t.Fatalf("the sixth call: %d", w.Code)
	}
	now = now.Add(61 * time.Second) // a minute on, both are let through again
	if w := call(s, "POST", "/api/sms/send", `{"to": "5554", "text": "x"}`); w.Code != 200 {
		t.Fatalf("after a minute: %d", w.Code)
	}
}

func TestAnAnswerThatPromisesMoreThanItSendsIsNoAnswer(t *testing.T) {
	dir, _ := os.MkdirTemp("", "ph")
	t.Cleanup(func() { os.RemoveAll(dir) })
	sock := filepath.Join(dir, Socket)
	ln, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ln.Close() })
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			_, _ = bufio.NewReader(c).ReadBytes('\n')
			_, _ = c.Write([]byte(`{"ok": true, "bytes": 5000}` + "\nshort"))
			c.Close()
		}
	}()
	if w := call(New(Config{Socket: sock}), "GET", "/api/screen", ""); w.Code != 503 {
		t.Fatalf("a cut screenshot: %d %s", w.Code, w.Body)
	}
}

func TestTheScreenIsTheRootsFiles(t *testing.T) {
	root := t.TempDir()
	static := filepath.Join(root, screenDir)
	if err := os.MkdirAll(static, 0o700); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(static, "index.html"), []byte("<!doctype html><title>הטלפון</title>"), 0o600)
	_ = os.WriteFile(filepath.Join(static, "app.js"), []byte("// js"), 0o600)
	h := New(Config{Root: root, Socket: filepath.Join(root, "none.sock")})
	if w := call(h, "GET", "/", ""); w.Code != 200 || !strings.Contains(w.Body.String(), "הטלפון") {
		t.Fatalf("the page: %d %s", w.Code, w.Body)
	}
	if w := call(h, "GET", "/static/app.js", ""); w.Code != 200 || w.Body.String() != "// js" {
		t.Fatalf("its code: %d %s", w.Code, w.Body)
	}
	if w := call(h, "GET", "/../../etc/passwd", ""); w.Code != 404 {
		t.Fatalf("a path out of the screen: %d", w.Code)
	}
	if w := call(h, "POST", "/", ""); w.Code != 404 {
		t.Fatalf("a POST to the page: %d", w.Code)
	}
}

// ── what only the phone has: contacts, its place, a reminder, navigation (DGO-4374) ─────────────────

func TestAContactIsAskedByNameAndTheLogKeepsNoName(t *testing.T) {
	a, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) {
		return map[string]any{"ok": true, "contacts": []any{
			map[string]any{"name": "אמא", "number": "0501234567", "label": "נייד"}}}, nil
	})
	log := filepath.Join(filepath.Dir(sock), "log.jsonl")
	h := New(Config{Socket: sock, Log: log})
	w := call(h, "POST", "/api/contacts/find", `{"q": "  אמא "}`, "X-Authentik-Username", "owner")
	if w.Code != 200 {
		t.Fatalf("code %d: %s", w.Code, w.Body)
	}
	if got := a.last(); got["op"] != "contacts.find" || got["q"] != "אמא" {
		t.Fatalf("the app was asked %v", got)
	}
	found := fields(t, w)["contacts"].([]any)
	if len(found) != 1 || found[0].(map[string]any)["number"] != "0501234567" {
		t.Fatalf("answered %v", found)
	}
	// the log says a contact was asked, and by whom — never the name asked, never a name or a number found
	raw, err := os.ReadFile(log)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Contains(raw, []byte(`"op":"contacts.find"`)) || !bytes.Contains(raw, []byte(`"who":"owner"`)) ||
		bytes.Contains(raw, []byte("אמא")) || bytes.Contains(raw, []byte("0501234567")) || bytes.Contains(raw, []byte(`"what"`)) {
		t.Fatalf("the log: %s", raw)
	}
	// a name goes in the body: a URL is written to the edge's log
	if w := call(h, "GET", "/api/contacts/find?q=x", ""); w.Code != 404 {
		t.Fatalf("a contact by GET: %d", w.Code)
	}
}

func TestAReminderTimeIsAMomentOrTheOwnersClock(t *testing.T) {
	a, sock := newApp(t, ok)
	log := filepath.Join(filepath.Dir(sock), "log.jsonl")
	s := New(Config{Socket: sock, Log: log})
	now := time.Date(2026, 12, 27, 12, 0, 0, 0, time.UTC)
	s.now = func() time.Time { return now }
	ms := func(t time.Time) float64 { return float64(t.UnixMilli()) }
	for _, c := range []struct {
		at    string
		field string
		want  any
	}{
		{"+10m", "at", ms(now.Add(10 * time.Minute))},
		{"+2h", "at", ms(now.Add(2 * time.Hour))},
		{"+1d", "at", ms(now.Add(24 * time.Hour))},
		{"2026-12-27T16:30:00+02:00", "at", ms(time.Date(2026, 12, 27, 14, 30, 0, 0, time.UTC))},
		// a time with no zone is the owner's clock: the app resolves it, the core does not guess a zone
		{"18:30", "local", "18:30"},
		{"7:05", "local", "07:05"},
		{"2026-12-28T09:00", "local", "2026-12-28T09:00"},
		{"2026-12-28 09:00", "local", "2026-12-28T09:00"},
		{"2026-12-28T9:00", "local", "2026-12-28T09:00"},
		{"2026-12-28 9:00:30", "local", "2026-12-28T09:00:30"},
	} {
		body, _ := json.Marshal(map[string]any{"at": c.at, "text": " לקנות חלב "})
		if w := call(s, "POST", "/api/reminders", string(body)); w.Code != 200 {
			t.Fatalf("%s: code %d: %s", c.at, w.Code, w.Body)
		}
		got := a.last()
		other := map[string]string{"at": "local", "local": "at"}[c.field]
		if got["op"] != "remind" || got["text"] != "לקנות חלב" || got[c.field] != c.want || got[other] != nil {
			t.Errorf("%s: the app was asked %v", c.at, got)
		}
	}
	// its words are the owner's: the log says a reminder was asked, and nothing of it
	raw, _ := os.ReadFile(log)
	if !bytes.Contains(raw, []byte(`"op":"remind"`)) || bytes.Contains(raw, []byte("חלב")) {
		t.Fatalf("the log: %s", raw)
	}
	// cancelling names the reminder, and the log does
	if w := call(s, "POST", "/api/reminders/cancel", `{"id": 7}`); w.Code != 200 || a.last()["id"] != float64(7) {
		t.Fatalf("cancel: %d, asked %v", w.Code, a.last())
	}
	if raw, _ := os.ReadFile(log); !bytes.Contains(raw, []byte(`"op":"reminder.cancel","what":"7"`)) {
		t.Fatalf("the log after a cancel: %s", raw)
	}
}

func TestANavigationGoesToWordsOrToAPoint(t *testing.T) {
	a, sock := newApp(t, ok)
	log := filepath.Join(filepath.Dir(sock), "log.jsonl")
	h := New(Config{Socket: sock, Log: log})
	if w := call(h, "POST", "/api/navigate", `{"to": " היכל מנורה מבטחים "}`); w.Code != 200 {
		t.Fatalf("code %d: %s", w.Code, w.Body)
	}
	if got := a.last(); got["op"] != "navigate" || got["to"] != "היכל מנורה מבטחים" || got["lat"] != nil {
		t.Fatalf("words: the app was asked %v", got)
	}
	if w := call(h, "POST", "/api/navigate", `{"to": "32.0617, 34.7896"}`); w.Code != 200 {
		t.Fatalf("code %d: %s", w.Code, w.Body)
	}
	if got := a.last(); got["lat"] != 32.0617 || got["lon"] != 34.7896 || got["to"] != nil {
		t.Fatalf("a point: the app was asked %v", got)
	}
	// where the owner goes is not in the log
	if raw, _ := os.ReadFile(log); bytes.Contains(raw, []byte("מנורה")) || bytes.Contains(raw, []byte("32.06")) {
		t.Fatalf("the log: %s", raw)
	}
}

func TestWhatIsNotANameATimeOrAPlaceNeverReachesTheApp(t *testing.T) {
	a, sock := newApp(t, ok)
	s := New(Config{Socket: sock})
	now := time.Date(2026, 12, 27, 12, 0, 0, 0, time.UTC)
	s.now = func() time.Time { return now }
	for _, c := range []struct{ path, body string }{
		{"/api/contacts/find", `{}`},
		{"/api/contacts/find", `{"q": "   "}`},
		{"/api/contacts/find", `{"q": 5}`},
		{"/api/contacts/find", `{"q": "` + strings.Repeat("א", 81) + `"}`},
		{"/api/reminders", `{"text": "x"}`},
		{"/api/reminders", `{"at": "+10m"}`},
		{"/api/reminders", `{"at": "+10m", "text": "  "}`},
		{"/api/reminders", `{"at": "+10m", "text": "` + strings.Repeat("א", 501) + `"}`},
		{"/api/reminders", `{"at": "soon", "text": "x"}`},
		{"/api/reminders", `{"at": "+0m", "text": "x"}`},
		{"/api/reminders", `{"at": "+400d", "text": "x"}`},
		{"/api/reminders", `{"at": "25:00", "text": "x"}`},
		{"/api/reminders", `{"at": "2026-12-27T11:00:00Z", "text": "x"}`}, // an hour ago
		{"/api/reminders", `{"at": "2028-01-01T00:00:00Z", "text": "x"}`}, // more than a year on
		{"/api/reminders/cancel", `{}`},
		{"/api/reminders/cancel", `{"id": "3"}`},
		{"/api/reminders/cancel", `{"id": 0}`},
		{"/api/reminders/cancel", `{"id": 1.5}`},
		{"/api/navigate", `{}`},
		{"/api/navigate", `{"to": ""}`},
		{"/api/navigate", `{"to": "a\nb"}`},
		{"/api/navigate", `{"to": "` + strings.Repeat("א", 201) + `"}`},
		{"/api/navigate", `{"to": "91.0,34.0"}`},
		{"/api/navigate", `{"to": "32.0,181.0"}`},
	} {
		if w := call(s, "POST", c.path, c.body); w.Code != 400 {
			t.Errorf("%s %s: code %d", c.path, c.body[:min(len(c.body), 40)], w.Code)
		}
	}
	if n := a.count(); n != 0 {
		t.Fatalf("the app was asked %d times: %v", n, a.last())
	}
}

func TestTheOwnersNoOnThePhoneIsARefusalAndNamesItself(t *testing.T) {
	answers := map[string]map[string]any{
		"call":     {"ok": false, "code": "declined", "error": "לא אושר בטלפון"},
		"location": {"ok": false, "code": "permission", "needs": "location", "error": "הבעלים עוד לא אישר מיקום"},
	}
	_, sock := newApp(t, func(req map[string]any) (map[string]any, []byte) { return answers[req["op"].(string)], nil })
	h := New(Config{Socket: sock})
	w := call(h, "POST", "/api/call", `{"to": "5554"}`)
	if out := fields(t, w); w.Code != 403 || out["code"] != "declined" || out["error"] != "לא אושר בטלפון" {
		t.Fatalf("declined: %d %v", w.Code, out)
	}
	w = call(h, "GET", "/api/location", "")
	if out := fields(t, w); w.Code != 403 || out["code"] != "permission" || out["needs"] != "location" {
		t.Fatalf("a row not given: %d %v", w.Code, out)
	}
}

func TestAMinuteHoldsTheActsThatRingOpenAndRead(t *testing.T) {
	a, sock := newApp(t, ok)
	log := filepath.Join(filepath.Dir(sock), "log.jsonl")
	s := New(Config{Socket: sock, Log: log})
	now := time.Date(2026, 12, 27, 12, 0, 0, 0, time.UTC)
	s.now = func() time.Time { return now }
	for _, c := range []struct {
		method, path, body string
		n                  int
	}{
		{"POST", "/api/reminders", `{"at": "+10m", "text": "x"}`, 10},
		{"POST", "/api/navigate", `{"to": "x"}`, 10},
		{"GET", "/api/location", "", 20},
		{"POST", "/api/contacts/find", `{"q": "x"}`, 30},
	} {
		before := a.count()
		for i := 0; i < c.n; i++ {
			if w := call(s, c.method, c.path, c.body); w.Code != 200 {
				t.Fatalf("%s %d: %d", c.path, i+1, w.Code)
			}
		}
		w := call(s, c.method, c.path, c.body)
		if out := fields(t, w); w.Code != 429 || out["code"] != "rate" {
			t.Fatalf("%s, one more than %d: %d %v", c.path, c.n, w.Code, out)
		}
		if got := a.count() - before; got != c.n {
			t.Fatalf("%s: the app was asked %d times, not %d", c.path, got, c.n)
		}
	}
	// only an act that reaches a person is written before the phone is asked: these have one row each
	if raw, _ := os.ReadFile(log); bytes.Contains(raw, []byte(`"code":"asked"`)) {
		t.Fatalf("the log: %s", raw)
	}
}
