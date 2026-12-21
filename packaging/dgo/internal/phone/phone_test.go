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
	for _, body := range []string{`{"to": "tel:5"}`, `{}`, `{"to": "**21*0500000028#"}`, `{"to": "*100#"}`, `{"to": "#31#0500000028"}`} {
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
