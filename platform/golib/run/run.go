// Package run starts the apps of a DGO that run as plain processes — no container — the same way on every operating
// system (context/dgo/app-folder-standard.md §2, DGO-4049).
//
// An app names an engine and an entry in its app.json; it never names a process. `static` is a folder this package
// serves itself. `python` and `js` are an entry the core starts with the engine it ships, through one small boot file
// per engine (boot.py, boot.mjs): the app listens on its own port exactly as it does in a container, and the boot file
// makes that one listener a Unix socket in the core's own directory. A phone is why: any app on the phone may connect
// to a loopback port, and an app behind the core trusts the identity headers it is handed.
//
// An app starts at its first request and stops when nobody asked it anything for a while: Android ends child processes
// once all the apps of the phone hold 32 of them.
package run

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

//go:embed boot.py
var bootPy []byte

//go:embed boot.mjs
var bootJS []byte

// App is one app as its manifest's `runtime` declares it.
type App struct {
	ID     string
	Dir    string            // the app's own folder
	Engine string            // static, python or js
	Entry  string            // inside Dir: the folder served (static), or the file started
	Port   int               // the port the entry listens on; its listener becomes the app's socket
	Env    map[string]string // the app's own settings; `{data}` is its data folder
	Pages  []string          // static only: addresses under these are the page's own, answered by its index.html
}

// Config is where the runner keeps what is its own, and the engines this machine has.
type Config struct {
	Dir     string            // the core's own directory, mode 700: the sockets and the boot files
	Data    string            // each app's data is <Data>/<id>
	Engines map[string]string // python, js → the program that runs an entry
	Logf    func(string, ...any)
	Start   time.Duration // how long an app may take to listen (30 s)
	Idle    time.Duration // stopped after this long with no request (10 min); negative: never
}

// Runner holds the apps it was given and the processes of those that run.
type Runner struct {
	cfg  Config
	mu   sync.Mutex
	apps map[string]*app
	stop chan struct{}
	once sync.Once
	born chan func()
	base []string // what every app's environment holds, whoever it is
}

var idRE = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,62}$`)

// New makes a runner; the boot files are written now, so a start needs nothing but the engine.
func New(cfg Config) (*Runner, error) {
	if cfg.Logf == nil {
		cfg.Logf = func(string, ...any) {}
	}
	if cfg.Start <= 0 {
		cfg.Start = 30 * time.Second
	}
	if cfg.Idle == 0 {
		cfg.Idle = 10 * time.Minute
	}
	if err := os.MkdirAll(cfg.Dir, 0o700); err != nil {
		return nil, err
	}
	if st, err := os.Stat(cfg.Dir); err != nil {
		return nil, err
	} else if privateDir && st.Mode().Perm()&0o077 != 0 {
		return nil, fmt.Errorf("%s is open to others (mode %o): the apps' sockets need a private directory", cfg.Dir, st.Mode().Perm())
	}
	for name, body := range map[string][]byte{"boot.py": bootPy, "boot.mjs": bootJS} {
		if err := os.WriteFile(filepath.Join(cfg.Dir, name), body, 0o600); err != nil {
			return nil, err
		}
	}
	r := &Runner{cfg: cfg, apps: map[string]*app{}, stop: make(chan struct{}), born: make(chan func()),
		// compiled Python is kept here and not beside its source, which an office may not write to: a phone starts an app
		// again after every rest, and would compile the standard library each time
		base: []string{"PYTHONPYCACHEPREFIX=" + filepath.Join(cfg.Dir, "pyc"), "PYTHONUNBUFFERED=1", "PYTHONUTF8=1"}}
	if cfg.Has("python") {
		if roots, err := trusted(cfg.Dir); err != nil {
			cfg.Logf("run: an app that calls a site will trust none: %v", err)
		} else if roots != "" {
			r.base = append(r.base, "SSL_CERT_FILE="+roots)
		}
	}
	go r.births()
	if cfg.Idle > 0 {
		go r.reap()
	}
	return r, nil
}

// trusted is the system's trusted roots as one file, for a system that names only their folder (SSL_CERT_DIR): Android's
// files are named by a hash that OpenSSL has stopped looking for, so Python, given the folder, trusts no site at all. The
// first folder that holds any is taken. "" is a system that finds its own.
func trusted(dir string) (string, error) {
	if os.Getenv("SSL_CERT_FILE") != "" {
		return "", nil // it is handed on as it is
	}
	for _, from := range filepath.SplitList(os.Getenv("SSL_CERT_DIR")) {
		files, _ := os.ReadDir(from) // a folder this Android does not have
		var all []byte
		for _, f := range files {
			if b, err := os.ReadFile(filepath.Join(from, f.Name())); err == nil && bytes.Contains(b, []byte("BEGIN CERTIFICATE")) {
				all = append(append(all, b...), '\n')
			}
		}
		if len(all) > 0 {
			file := filepath.Join(dir, "roots.pem")
			return file, os.WriteFile(file, all, 0o600)
		}
	}
	return "", nil
}

// Has says whether this machine can run an app of that engine: `static` always, the others when their engine is here.
func (r *Runner) Has(engine string) bool { return r.cfg.Has(engine) }

// Has is a Runner's, asked before there is one.
func (c Config) Has(engine string) bool { return engine == "static" || c.Engines[engine] != "" }

// Door is the app as a handler: it answers the app's own paths, from "/".
func (r *Runner) Door(a App) (http.Handler, error) {
	if !idRE.MatchString(a.ID) {
		return nil, fmt.Errorf("%q is no app id", a.ID)
	}
	entry := filepath.Join(a.Dir, filepath.FromSlash(a.Entry))
	if a.Entry == "" || !filepath.IsLocal(filepath.FromSlash(a.Entry)) {
		return nil, fmt.Errorf("%s: the entry %q is not inside the app's folder", a.ID, a.Entry)
	}
	st, err := os.Stat(entry)
	if err != nil {
		return nil, fmt.Errorf("%s: %w", a.ID, err)
	}
	if a.Engine == "static" {
		if !st.IsDir() {
			return nil, fmt.Errorf("%s: %s is no folder", a.ID, a.Entry)
		}
		return static(entry, a.Pages), nil
	}
	if a.Engine != "python" && a.Engine != "js" {
		return nil, fmt.Errorf("%s: no engine is called %q", a.ID, a.Engine)
	}
	if !r.Has(a.Engine) {
		return nil, fmt.Errorf("%s needs the %s engine, and this DGO has none", a.ID, a.Engine)
	}
	if a.Port < 1 || a.Port > 65535 {
		return nil, fmt.Errorf("%s: runtime.port is %d", a.ID, a.Port)
	}
	x := &app{App: a, r: r, entry: entry, sock: filepath.Join(r.cfg.Dir, a.ID+".sock")}
	if len(x.sock) > 103 { // sun_path: 104 on a Mac, 108 on Linux, the closing zero included
		return nil, fmt.Errorf("%s: the socket's path is too long for the system: %s", a.ID, x.sock)
	}
	x.proxy = &httputil.ReverseProxy{
		Rewrite: func(p *httputil.ProxyRequest) {
			p.SetURL(&url.URL{Scheme: "http", Host: a.ID})
			p.Out.Host = p.In.Host
			for _, k := range []string{"X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto"} {
				p.Out.Header[k] = p.In.Header[k]
			}
		},
		Transport: &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				return (&net.Dialer{}).DialContext(ctx, "unix", x.sock)
			},
			DisableCompression: true, MaxIdleConnsPerHost: 8, IdleConnTimeout: 30 * time.Second,
		},
		FlushInterval: -1, // an app's event stream reaches the page as it is written
		ErrorHandler: func(w http.ResponseWriter, _ *http.Request, err error) {
			refuse(w, a.ID, "the app did not answer: "+err.Error())
		},
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.apps[a.ID] != nil {
		return nil, fmt.Errorf("%s: given twice", a.ID)
	}
	r.apps[a.ID] = x
	return x, nil
}

// Status is every process app and what it does now, by id — what the apps screen and the status file read.
func (r *Runner) Status() []map[string]any {
	r.mu.Lock()
	list := make([]*app, 0, len(r.apps))
	for _, a := range r.apps {
		list = append(list, a)
	}
	r.mu.Unlock()
	sort.Slice(list, func(i, j int) bool { return list[i].ID < list[j].ID })
	out := []map[string]any{}
	for _, a := range list {
		a.mu.Lock()
		row := map[string]any{"id": a.ID, "engine": a.Engine, "running": a.cmd != nil}
		if a.cmd != nil {
			row["pid"], row["since"] = a.cmd.Process.Pid, a.since.UTC().Format(time.RFC3339)
		} else if a.why != "" && !a.killed {
			row["why"] = a.why
		}
		a.mu.Unlock()
		out = append(out, row)
	}
	return out
}

// Stop ends an app's process, if it runs; its next request starts it again.
func (r *Runner) Stop(id, why string) {
	r.mu.Lock()
	a := r.apps[id]
	r.mu.Unlock()
	if a != nil {
		a.end(why, 0)
		a.mu.Lock()
		a.fell, a.why = time.Time{}, "" // switched on again, it starts with nothing against it
		a.mu.Unlock()
	}
}

// Close stops every app; none starts again.
func (r *Runner) Close() {
	r.once.Do(func() { close(r.stop) })
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, a := range r.apps {
		a.mu.Lock()
		a.closed = true
		a.mu.Unlock()
		a.end("the core stops", 0)
	}
}

// births starts every process from one thread that lives as long as the runner: Linux ends a child of Pdeathsig when
// the THREAD that started it ends, and Go ends threads when it likes.
func (r *Runner) births() {
	runtime.LockOSThread()
	for f := range r.born {
		f()
	}
}

func (r *Runner) spawn(cmd *exec.Cmd) error {
	done := make(chan error, 1)
	r.born <- func() { done <- cmd.Start() }
	return <-done
}

func (r *Runner) reap() {
	every := min(r.cfg.Idle/4+time.Millisecond, 30*time.Second)
	t := time.NewTicker(every)
	defer t.Stop()
	for {
		select {
		case <-r.stop:
			return
		case <-t.C:
		}
		r.mu.Lock()
		list := make([]*app, 0, len(r.apps))
		for _, a := range r.apps {
			list = append(list, a)
		}
		r.mu.Unlock()
		for _, a := range list {
			a.end("nobody used it for "+r.cfg.Idle.String(), r.cfg.Idle)
		}
	}
}

type app struct {
	App
	r     *Runner
	entry string
	sock  string
	proxy *httputil.ReverseProxy

	starting sync.Mutex // one start at a time; a request waits for it
	mu       sync.Mutex
	cmd      *exec.Cmd
	gone     chan struct{} // closed when this process ended
	ending   bool          // it ends because we asked
	closed   bool
	since    time.Time
	used     time.Time
	open     int // requests in it now
	fell     time.Time
	why      string
	heard    bool // this process listened
	killed   bool // …and the system killed it, as Android does to make room: no fault of the app, up at its next request
}

// after an app fell, it is not started again before this: a page asks several times a second
const rest = 2 * time.Second

func (a *app) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	a.mu.Lock()
	a.open++
	a.used = time.Now()
	a.mu.Unlock()
	defer func() {
		a.mu.Lock()
		a.open--
		a.used = time.Now()
		a.mu.Unlock()
	}()
	if err := a.up(); err != nil {
		refuse(w, a.ID, err.Error())
		return
	}
	a.proxy.ServeHTTP(w, r)
}

// up returns once the app listens, starting it when it does not run.
func (a *app) up() error {
	a.starting.Lock()
	defer a.starting.Unlock()
	a.mu.Lock()
	running, closed, fell, why := a.cmd != nil, a.closed, a.fell, a.why
	if running && a.ending { // it was idle and is stopping: this request starts it again
		gone := a.gone
		a.mu.Unlock()
		<-gone
		a.mu.Lock()
		running = false
	}
	a.mu.Unlock()
	switch {
	case closed:
		return errors.New("the core stops")
	case running:
		return nil
	case !fell.IsZero() && time.Since(fell) < rest:
		return errors.New(why)
	}
	data := filepath.Join(a.r.cfg.Data, a.ID)
	if err := os.MkdirAll(data, 0o700); err != nil {
		return err
	}
	if err := os.Remove(a.sock); err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	boot := map[string]string{"python": "boot.py", "js": "boot.mjs"}[a.Engine]
	cmd := exec.Command(a.r.cfg.Engines[a.Engine], filepath.Join(a.r.cfg.Dir, boot), a.entry)
	cmd.Dir = filepath.Dir(a.entry)
	cmd.Env = a.env(data)
	said := &tail{}
	cmd.Stdout, cmd.Stderr = said, said
	cmd.WaitDelay = 2 * time.Second
	own(cmd)
	if err := a.r.spawn(cmd); err != nil {
		return a.fall(fmt.Sprintf("%s did not start: %v", a.ID, err))
	}
	gone := make(chan struct{})
	a.mu.Lock()
	a.cmd, a.gone, a.ending, a.since, a.why, a.heard, a.killed = cmd, gone, false, time.Now(), "", false, false
	closed = a.closed // Close may have come while it was being started, and found nothing to stop
	a.mu.Unlock()
	go func() {
		err := cmd.Wait()
		a.mu.Lock()
		asked := a.ending
		a.cmd = nil
		if st := cmd.ProcessState; st != nil && a.heard {
			ws, known := st.Sys().(syscall.WaitStatus)
			a.killed = known && ws.Signaled() && ws.Signal() == syscall.SIGKILL
		}
		a.mu.Unlock()
		if !asked {
			_ = a.fall(fmt.Sprintf("%s ended (%v): %s", a.ID, err, said.last()))
		}
		close(gone)
	}()
	if closed {
		a.end("the core stops", 0)
		return errors.New("the core stops")
	}
	deadline := time.Now().Add(a.r.cfg.Start)
	for {
		if c, err := net.DialTimeout("unix", a.sock, time.Second); err == nil {
			c.Close()
			a.mu.Lock()
			a.heard = true
			a.mu.Unlock()
			a.r.cfg.Logf("run: %s runs (%s, pid %d) after %d ms", a.ID, a.Engine, cmd.Process.Pid, time.Since(a.since).Milliseconds())
			return nil
		}
		select {
		case <-gone:
			a.mu.Lock()
			defer a.mu.Unlock()
			if a.why == "" { // it did not fall: it was stopped while it was starting
				return errors.New(a.ID + " was stopped while it was starting")
			}
			return errors.New(a.why)
		case <-time.After(20 * time.Millisecond):
		}
		if time.Now().After(deadline) {
			a.end("it did not listen", 0)
			return a.fall(fmt.Sprintf("%s did not listen on its port %d within %s: %s", a.ID, a.Port, a.r.cfg.Start, said.last()))
		}
	}
}

// fall keeps why an app is not up, for the pages that ask next.
func (a *app) fall(why string) error {
	a.mu.Lock()
	a.fell, a.why = time.Now(), why
	a.mu.Unlock()
	a.r.cfg.Logf("run: %s", why)
	return errors.New(why)
}

// end stops the process and waits for it: asked first, killed after three seconds. With idle, only an app that nobody
// used for that long.
func (a *app) end(why string, idle time.Duration) {
	a.mu.Lock()
	cmd, gone := a.cmd, a.gone
	if cmd == nil || a.ending || idle > 0 && (a.open > 0 || time.Since(a.used) <= idle) {
		a.mu.Unlock()
		return
	}
	a.ending = true
	a.mu.Unlock()
	a.r.cfg.Logf("run: %s stops: %s", a.ID, why)
	terminate(cmd)
	select {
	case <-gone:
	case <-time.After(3 * time.Second):
		kill(cmd)
		<-gone
	}
}

// env is all an app's process is given. The core's own environment holds the sign-in's secret and the machine's
// token, so nothing of it is handed on but what a program needs to run at all.
func (a *app) env(data string) []string {
	out := []string{"DGO_APP=" + a.ID, "DGO_DATA=" + data, "DGO_SOCKET=" + a.sock, "DGO_PORT=" + strconv.Itoa(a.Port), "HOME=" + data}
	for _, k := range []string{"PATH", "TMPDIR", "TZ", "LANG", "LD_LIBRARY_PATH", "SSL_CERT_FILE", "SSL_CERT_DIR", "PYTHONHOME",
		"ANDROID_ROOT", "ANDROID_DATA", "ANDROID_TZDATA_ROOT", "ANDROID_I18N_ROOT", "SYSTEMROOT", "TEMP", "TMP"} {
		if v, ok := os.LookupEnv(k); ok {
			out = append(out, k+"="+v)
		}
	}
	out = append(out, a.r.base...) // the last of a name is the one that holds: an empty SSL_CERT_FILE is not
	keys := make([]string, 0, len(a.Env))
	for k := range a.Env {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		out = append(out, k+"="+strings.ReplaceAll(a.Env[k], "{data}", data))
	}
	return out
}

// refuse answers for an app that is not up, with the reason and never an empty page.
func refuse(w http.ResponseWriter, id, why string) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusBadGateway)
	_ = json.NewEncoder(w).Encode(map[string]string{"error": why, "app": id})
}

// static serves a folder: its files, index.html for a folder that has one and for the page's own addresses, and no
// listing of a folder that has none.
func static(dir string, pages []string) http.Handler {
	files := http.FileServer(http.Dir(dir))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/healthz" {
			w.Header().Set("Content-Type", "application/json")
			_, _ = io.WriteString(w, `{"ok":true}`)
			return
		}
		for _, seg := range strings.Split(r.URL.Path, "/") {
			if strings.HasPrefix(seg, ".") {
				http.NotFound(w, r)
				return
			}
		}
		for _, p := range pages {
			if len(r.URL.Path) > len(p) && strings.HasPrefix(r.URL.Path, p) {
				http.ServeFile(w, r, filepath.Join(dir, "index.html"))
				return
			}
		}
		if strings.HasSuffix(r.URL.Path, "/") {
			if _, err := os.Stat(filepath.Join(dir, filepath.FromSlash(r.URL.Path), "index.html")); err != nil {
				http.NotFound(w, r)
				return
			}
		}
		files.ServeHTTP(w, r)
	})
}

// tail keeps the end of what a process said: why it fell is in its last lines.
type tail struct {
	mu sync.Mutex
	b  []byte
}

func (t *tail) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.b = append(t.b, p...)
	if n := len(t.b) - 4096; n > 0 {
		t.b = append(t.b[:0], t.b[n:]...)
	}
	return len(p), nil
}

func (t *tail) last() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	lines := strings.Split(strings.TrimSpace(strings.ToValidUTF8(string(t.b), "")), "\n")
	if s := strings.TrimSpace(lines[len(lines)-1]); s != "" {
		return s
	}
	return "it said nothing"
}
