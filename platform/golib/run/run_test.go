package run

import (
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

const pyApp = `
import json, os, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import helper
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/die": os._exit(3)
        body = json.dumps({"path": self.path, "who": self.headers.get("X-authentik-username"), "from": self.client_address[0],
            "env": sorted(os.environ), "data": os.environ["APP_DATA"], "helper": helper.WORD, "pid": os.getpid()}).encode()
        self.send_response(200); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): self.address_string()
if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8123), H).serve_forever()
`

const jsApp = `
import http from "node:http";
import { word } from "./helper.mjs";
http.createServer((q, r) => {
  if (q.url === "/die") process.exit(4);
  r.end(JSON.stringify({ path: q.url, who: q.headers["x-authentik-username"], env: Object.keys(process.env).sort(), data: process.env.APP_DATA, helper: word, pid: process.pid }));
}).listen(8124, "0.0.0.0", () => console.log("up"));
`

func engine(t *testing.T, name string) string {
	p, err := exec.LookPath(name)
	if err != nil {
		t.Skipf("no %s here", name)
	}
	return p
}

func files(t *testing.T, m map[string]string) string {
	d := t.TempDir()
	for n, b := range m {
		p := filepath.Join(d, n)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(b), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return d
}

func runner(t *testing.T, cfg Config) *Runner {
	d, err := os.MkdirTemp("", "run") // short: a socket's path has 103 bytes
	if err != nil {
		t.Fatal(err)
	}
	cfg.Dir, cfg.Data, cfg.Logf = filepath.Join(d, "r"), filepath.Join(d, "data"), t.Logf
	r, err := New(cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { r.Close(); os.RemoveAll(d) })
	return r
}

func ask(t *testing.T, h http.Handler, path string) (int, map[string]any) {
	q := httptest.NewRequest("GET", path, nil)
	q.Header.Set("X-authentik-username", "owner")
	w := httptest.NewRecorder()
	h.ServeHTTP(w, q)
	var m map[string]any
	_ = json.Unmarshal(w.Body.Bytes(), &m)
	return w.Code, m
}

func TestAnAppRunsWithNoContainerAndNoPort(t *testing.T) {
	t.Setenv("FORWARD_AUTH_SECRET", "the-core's-own")
	for _, c := range []struct {
		engine, program, entry string
		port                   int
		files                  map[string]string
	}{
		{"python", "python3", "core/app.py", 8123, map[string]string{"core/app.py": pyApp, "core/helper.py": "WORD = 'beside'"}},
		{"js", "node", "core/server.mjs", 8124, map[string]string{"core/server.mjs": jsApp, "core/helper.mjs": "export const word = 'beside';"}},
	} {
		t.Run(c.engine, func(t *testing.T) {
			r := runner(t, Config{Engines: map[string]string{c.engine: engine(t, c.program)}})
			h, err := r.Door(App{ID: "small", Dir: files(t, c.files), Engine: c.engine, Entry: c.entry, Port: c.port, Env: map[string]string{"APP_DATA": "{data}/x"}})
			if err != nil {
				t.Fatal(err)
			}
			if r.Status()[0]["running"] != false {
				t.Fatal("it runs before anybody asked")
			}
			code, m := ask(t, h, "/a/b?c=1")
			if code != 200 || m["path"] != "/a/b?c=1" || m["who"] != "owner" || m["helper"] != "beside" {
				t.Fatalf("%d %v", code, m)
			}
			if want := filepath.Join(r.cfg.Data, "small") + "/x"; m["data"] != want {
				t.Errorf("data %v, want %s", m["data"], want)
			}
			for _, k := range m["env"].([]any) {
				if k == "FORWARD_AUTH_SECRET" {
					t.Error("the core's secret reached the app")
				}
			}
			if c, err := net.DialTimeout("tcp", "127.0.0.1:"+map[int]string{8123: "8123", 8124: "8124"}[c.port], 200*time.Millisecond); err == nil {
				c.Close()
				t.Error("it listens on a loopback port, which every app of a phone may open")
			}
			if st, err := os.Stat(filepath.Join(r.cfg.Dir, "small.sock")); err != nil || st.Mode().Perm() != 0o600 {
				t.Errorf("the socket: %v %v", st, err)
			}
			pid := m["pid"]
			if _, m = ask(t, h, "/again"); m["pid"] != pid {
				t.Error("a second request started a second process")
			}
			// it falls, says why, and comes back
			if code, _ = ask(t, h, "/die"); code != 502 {
				t.Errorf("a request it died in answered %d", code)
			}
			time.Sleep(200 * time.Millisecond)
			if code, m = ask(t, h, "/"); code != 502 || !strings.Contains(m["error"].(string), "ended") {
				t.Errorf("right after it fell: %d %v", code, m)
			}
			if why, _ := r.Status()[0]["why"].(string); !strings.Contains(why, "ended") {
				t.Errorf("fallen, the office says %q", why)
			}
			time.Sleep(rest)
			if code, m = ask(t, h, "/"); code != 200 || m["pid"] == pid {
				t.Errorf("it did not come back: %d %v", code, m)
			}
			// killed by the system for room, as Android does: no failure of the app's, and it comes back too
			if err := syscall.Kill(int(m["pid"].(float64)), syscall.SIGKILL); err != nil {
				t.Fatal(err)
			}
			for end := time.Now().Add(8 * time.Second); r.Status()[0]["running"] == true && time.Now().Before(end); {
				time.Sleep(20 * time.Millisecond)
			}
			if st := r.Status()[0]; st["running"] != false || st["why"] != nil {
				t.Errorf("killed for room, the office says %v", st)
			}
			time.Sleep(rest)
			if code, m = ask(t, h, "/"); code != 200 {
				t.Errorf("killed for room, it did not come back: %d %v", code, m)
			}
			// closed: the process is gone, and nothing starts it again
			p := int(m["pid"].(float64))
			r.Close()
			if syscall.Kill(p, 0) == nil {
				t.Error("it outlived the core")
			}
			if code, _ = ask(t, h, "/"); code != 502 {
				t.Errorf("after the core closed: %d", code)
			}
		})
	}
}

func TestAnAppNobodyUsesStopsAndComesBack(t *testing.T) {
	r := runner(t, Config{Engines: map[string]string{"python": engine(t, "python3")}, Idle: 400 * time.Millisecond})
	h, err := r.Door(App{ID: "idle", Dir: files(t, map[string]string{"app.py": pyApp, "helper.py": "WORD=1"}), Engine: "python", Entry: "app.py", Port: 8123, Env: map[string]string{"APP_DATA": "x"}})
	if err != nil {
		t.Fatal(err)
	}
	_, m := ask(t, h, "/")
	first := m["pid"]
	for end := time.Now().Add(8 * time.Second); r.Status()[0]["running"] == true; time.Sleep(50 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal("it never stopped")
		}
	}
	if code, m := ask(t, h, "/"); code != 200 || m["pid"] == first {
		t.Fatalf("%d %v", code, m)
	}
}

func TestAnAppThatCannotStartSaysWhy(t *testing.T) {
	d := files(t, map[string]string{"broken.py": "import nothing_like_this", "mute.py": "import time; time.sleep(60)"})
	for entry, want := range map[string]string{"broken.py": "nothing_like_this", "mute.py": "did not listen"} {
		// one that falls says so whenever it falls; only the one that never listens is measured against a short wait
		wait := 30 * time.Second
		if entry == "mute.py" {
			wait = 1500 * time.Millisecond
		}
		r := runner(t, Config{Engines: map[string]string{"python": engine(t, "python3")}, Start: wait})
		h, err := r.Door(App{ID: strings.TrimSuffix(entry, ".py"), Dir: d, Engine: "python", Entry: entry, Port: 8123})
		if err != nil {
			t.Fatal(err)
		}
		if code, m := ask(t, h, "/"); code != 502 || !strings.Contains(m["error"].(string), want) {
			t.Errorf("%s: %d %v", entry, code, m)
		}
		if why, _ := r.Status()[0]["why"].(string); !strings.Contains(why, want) {
			t.Errorf("%s: the office says %q", entry, why)
		}
		r.Stop(strings.TrimSuffix(entry, ".py"), "switched off")
		if why := r.Status()[0]["why"]; why != nil {
			t.Errorf("%s: switched off, the office still says %v", entry, why)
		}
	}
}

// TestWhatThePhoneLacks: compiled Python is kept in the core's folder and never beside an app's code, and a system that
// names only the folder of its trusted roots has them handed to the app as one file.
func TestWhatThePhoneLacks(t *testing.T) {
	const pem = "-----BEGIN CERTIFICATE-----\n%s\n-----END CERTIFICATE-----"
	roots := files(t, map[string]string{"1.0": fmt.Sprintf(pem, "one"), "2.0": fmt.Sprintf(pem, "two"), "README": "no root"})
	t.Setenv("SSL_CERT_FILE", "")
	t.Setenv("SSL_CERT_DIR", filepath.Join(roots, "none")+string(filepath.ListSeparator)+roots)
	r := runner(t, Config{Engines: map[string]string{"python": engine(t, "python3")}})
	d := files(t, map[string]string{"app.py": strings.Replace(pyApp, `"path": self.path`, `"path": self.path, "roots": open(os.environ["SSL_CERT_FILE"]).read()`, 1), "helper.py": "WORD=1"})
	h, err := r.Door(App{ID: "a", Dir: d, Engine: "python", Entry: "app.py", Port: 8123, Env: map[string]string{"APP_DATA": "x"}})
	if err != nil {
		t.Fatal(err)
	}
	code, m := ask(t, h, "/")
	if got, _ := m["roots"].(string); code != 200 || got != fmt.Sprintf(pem+"\n"+pem+"\n", "one", "two") {
		t.Errorf("%d, the roots: %q", code, got)
	}
	if _, err := os.Stat(filepath.Join(d, "__pycache__")); err == nil {
		t.Error("compiled Python beside the app's code")
	}
	t.Setenv("SSL_CERT_FILE", filepath.Join(roots, "1.0"))
	r2 := runner(t, Config{Engines: map[string]string{"python": engine(t, "python3")}})
	if h, err = r2.Door(App{ID: "a", Dir: d, Engine: "python", Entry: "app.py", Port: 8123, Env: map[string]string{"APP_DATA": "x"}}); err != nil {
		t.Fatal(err)
	}
	if _, m = ask(t, h, "/"); m["roots"] != fmt.Sprintf(pem, "one") {
		t.Errorf("a system that names its file has it handed on: %v", m["roots"])
	}
	if kept, _ := filepath.Glob(filepath.Join(r.cfg.Dir, "pyc", "*")); len(kept) == 0 {
		t.Error("no compiled Python in the core's folder")
	}
}

// TestManyAtOnce: a page asks for its files together, and a Unix socket whose queue is full refuses at once.
func TestManyAtOnce(t *testing.T) {
	r := runner(t, Config{Engines: map[string]string{"python": engine(t, "python3")}})
	h, err := r.Door(App{ID: "many", Dir: files(t, map[string]string{"app.py": pyApp, "helper.py": "WORD=1"}), Engine: "python", Entry: "app.py", Port: 8123, Env: map[string]string{"APP_DATA": "x"}})
	if err != nil {
		t.Fatal(err)
	}
	if code, m := ask(t, h, "/"); code != 200 {
		t.Fatalf("%d %v", code, m)
	}
	codes := make(chan int, 60)
	for range cap(codes) {
		go func() {
			w := httptest.NewRecorder()
			h.ServeHTTP(w, httptest.NewRequest("GET", "/", nil))
			codes <- w.Code
		}()
	}
	bad := 0
	for range cap(codes) {
		if <-codes != 200 {
			bad++
		}
	}
	if bad > 0 {
		t.Errorf("%d of %d were refused", bad, cap(codes))
	}
}

// TestCloseWhileItStarts: the core stops while an app is on its way up, and nothing of it stays.
func TestCloseWhileItStarts(t *testing.T) {
	r := runner(t, Config{Engines: map[string]string{"python": engine(t, "python3")}})
	h, err := r.Door(App{ID: "slow", Dir: files(t, map[string]string{"slow.py": "import time; time.sleep(60)"}), Engine: "python", Entry: "slow.py", Port: 8123})
	if err != nil {
		t.Fatal(err)
	}
	said := make(chan map[string]any, 1)
	go func() { _, m := ask(t, h, "/"); said <- m }()
	time.Sleep(20 * time.Millisecond)
	r.Close()
	select {
	case m := <-said:
		if why, _ := m["error"].(string); why == "" {
			t.Errorf("no reason: %v", m)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("the request still waits")
	}
	if on := r.Status()[0]["running"]; on != false {
		t.Errorf("running after Close: %v", on)
	}
}

func TestWhatIsRefused(t *testing.T) {
	r := runner(t, Config{})
	d := files(t, map[string]string{"a.py": "", "site/index.html": "home", "site/x/y.txt": "y", "site/.secret": "s"})
	for _, a := range []App{
		{ID: "../x", Dir: d, Engine: "static", Entry: "site"},
		{ID: "x", Dir: filepath.Join(d, "site"), Engine: "static", Entry: "../a.py"},
		{ID: "x", Dir: d, Engine: "static", Entry: "a.py"},
		{ID: "x", Dir: d, Engine: "static"},
		{ID: "x", Dir: d, Engine: "python", Entry: "a.py", Port: 1},
		{ID: "x", Dir: d, Engine: "ruby", Entry: "a.py", Port: 1},
	} {
		if _, err := r.Door(a); err == nil {
			t.Errorf("taken: %+v", a)
		}
	}
	if r.Has("python") || !r.Has("static") {
		t.Error("Has")
	}
	h, err := r.Door(App{ID: "site", Dir: d, Engine: "static", Entry: "site", Pages: []string{"/expr/"}})
	if err != nil {
		t.Fatal(err)
	}
	for path, want := range map[string]int{"/expr/3.5*2": 200, "/expr/": 404, "/": 200, "/x/y.txt": 200, "/x/": 404, "/.secret": 404, "/none": 404, "/healthz": 200} {
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
		if b, _ := io.ReadAll(w.Body); w.Code != want {
			t.Errorf("%s: %d %s", path, w.Code, b)
		}
	}
}
