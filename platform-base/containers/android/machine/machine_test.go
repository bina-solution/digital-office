package machine

import (
	"bufio"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	serve "github.com/bina-solution/digital-office/platform-base/app-management/core"
)

// ── a machine to fetch, and the place it is published ──────────────────────────────────────────────

type published struct {
	list   []byte
	sha    string
	pieces [][]byte
	whole  []byte
	boot   map[string][]byte // "kernel", "initrd"

	mu       sync.Mutex
	gets     []string          // "<path> <Range>"
	cut      map[string]int    // a piece's first answer cut after this many bytes
	wrong    map[string]bool   // a piece answered with other bytes of its length
	gone     map[string]bool   // a piece answered 404
	noRanges bool              // the server answers every Range with the whole piece
	served   map[string][]byte // by name
}

func publish(t *testing.T, sizes []int, boot bool) *published {
	t.Helper()
	p := &published{cut: map[string]int{}, wrong: map[string]bool{}, gone: map[string]bool{}, served: map[string][]byte{}}
	type piece struct {
		SHA  string `json:"sha256"`
		Size int    `json:"size"`
	}
	var list []piece
	total := 0
	for i, n := range sizes {
		b := bytes.Repeat([]byte(fmt.Sprintf("piece %d of the machine; ", i)), n/24+1)[:n]
		p.pieces = append(p.pieces, b)
		p.whole = append(p.whole, b...)
		s := sumOf(b)
		p.served[s] = b
		list = append(list, piece{s, n})
		total += n
	}
	doc := map[string]any{"version": 1, "total": total, "pieces": list}
	if boot {
		p.boot = map[string][]byte{"kernel": []byte("an arm64 Image"), "initrd": []byte("its initrd, compressed")}
		b := map[string]piece{}
		for name, raw := range p.boot {
			b[name] = piece{sumOf(raw), len(raw)}
			p.served[sumOf(raw)] = raw
		}
		doc["boot"] = b
	}
	p.list, _ = json.Marshal(doc)
	p.sha = sumOf(p.list)
	p.served[p.sha] = p.list
	return p
}

func (p *published) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	name := strings.TrimPrefix(r.URL.Path, "/")
	p.mu.Lock()
	p.gets = append(p.gets, name+" "+r.Header.Get("Range"))
	body, ok := p.served[name]
	cut, wrong, gone := p.cut[name], p.wrong[name], p.gone[name]
	delete(p.cut, name)
	noRanges := p.noRanges
	p.mu.Unlock()
	if !ok || gone {
		http.NotFound(w, r)
		return
	}
	if wrong {
		body = bytes.Repeat([]byte("x"), len(body))
	}
	from := 0
	if rg := r.Header.Get("Range"); rg != "" && !noRanges {
		from, _ = strconv.Atoi(strings.TrimSuffix(strings.TrimPrefix(rg, "bytes="), "-"))
		w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", from, len(body)-1, len(body)))
		w.Header().Set("Content-Length", strconv.Itoa(len(body)-from))
		w.WriteHeader(http.StatusPartialContent)
	} else {
		w.Header().Set("Content-Length", strconv.Itoa(len(body)))
	}
	body = body[from:]
	if cut > 0 && cut < len(body) {
		w.Write(body[:cut])
		w.(http.Flusher).Flush()
		panic(http.ErrAbortHandler) // the connection cut mid-piece
	}
	w.Write(body)
}

func (p *published) got() []string {
	p.mu.Lock()
	defer p.mu.Unlock()
	return append([]string(nil), p.gets...)
}

// unzstd stands in for libzstd-cli.so: it copies its stdin to -o (or fails, saying so, when told to).
func unzstd(t *testing.T, fail bool) string {
	t.Helper()
	if runtime.GOOS == "windows" {
		t.Skip("the unpacker stand-in is a shell script")
	}
	body := `out=""; while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done; cat > "$out"`
	if fail {
		body = `cat >/dev/null; echo "zstd: /dev/stdin: unsupported format" >&2; exit 1`
	}
	z := filepath.Join(t.TempDir(), "libzstd-cli.so")
	if err := os.WriteFile(z, []byte("#!/bin/sh\n"+body+"\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	return z
}

type rig struct {
	pub    *published
	srv    *httptest.Server
	f      *Fetcher
	events *bytes.Buffer
	net    atomic.Value // the network's state
}

func newRig(t *testing.T, sizes []int, boot bool) *rig {
	t.Helper()
	r := &rig{pub: publish(t, sizes, boot), events: &bytes.Buffer{}}
	r.srv = httptest.NewTLSServer(r.pub)
	t.Cleanup(r.srv.Close)
	r.net.Store(NetUnmetered)
	files := t.TempDir()
	r.f = &Fetcher{
		URL: r.srv.URL, List: r.pub.sha, Dir: filepath.Join(files, "machine-pieces"),
		Client: r.srv.Client(),
		Net:    func(context.Context) (string, error) { return r.net.Load().(string), nil },
		Free:   func(string) (int64, error) { return 1 << 40, nil },
		Pause:  func(context.Context, int) error { return nil },
		Room:   1 << 20, Unpacker: unzstd(t, false), Disk: filepath.Join(files, "guest.img"),
		Report: &Report{Events: &syncBuf{b: &bytes.Buffer{}}, Step: filepath.Join(files, "machine-step")},
	}
	r.events = r.f.Report.Events.(*syncBuf).b
	return r
}

type syncBuf struct {
	mu sync.Mutex
	b  *bytes.Buffer
}

func (s *syncBuf) Write(p []byte) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.b.Write(p)
}

func refusalOf(t *testing.T, err error) serve.Refusal {
	t.Helper()
	var r *Refused
	if !errors.As(err, &r) {
		t.Fatalf("want a refusal, got %v", err)
	}
	return r.Refusal
}

// ── the fetch ────────────────────────────────────────────────────────────────────────────────────────

func TestFetchBringsTheMachineAndLeavesItsPiecesToTheApp(t *testing.T) {
	r := newRig(t, []int{3000, 5000, 700}, false)
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	got, err := os.ReadFile(r.f.Disk + ".part")
	if err != nil || !bytes.Equal(got, r.pub.whole) {
		t.Fatalf("the disk's .part is not the pieces in order (%v)", err)
	}
	// the pieces and the list stay until the app has placed the disk: a placing that fails costs no fetch
	left, _ := os.ReadDir(r.f.Dir)
	if len(left) != 4 {
		t.Fatalf("left beside the disk: %v, want the three pieces and the list", left)
	}
	ev := r.events.String()
	for _, want := range []string{`{"done":0,"stage":"fetch","total":8700}`, `"stage":"unpack"`, `{"s":0,"took":"fetch"}`, `"took":"unpack"`} {
		if !strings.Contains(ev, want) {
			t.Errorf("events lack %s:\n%s", want, ev)
		}
	}
	if step, _ := os.ReadFile(r.f.Report.Step); !strings.HasPrefix(string(step), "the office's machine is being unpacked: ") {
		t.Errorf("the wizard's step is %q", step)
	}
}

func TestACutPieceIsResumedFromWhereItWasCut(t *testing.T) {
	r := newRig(t, []int{3000, 5000}, false)
	name := sumOf(r.pub.pieces[1]) // the second piece's first answer is cut at 1200 bytes
	r.pub.cut[name] = 1200
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	var asks []string
	for _, g := range r.pub.got() {
		if strings.HasPrefix(g, name) {
			asks = append(asks, g)
		}
	}
	if len(asks) != 2 || asks[0] != name+" " || asks[1] != name+" bytes=1200-" {
		t.Fatalf("the cut piece was asked %q, want whole then from byte 1200", asks)
	}
	if got, _ := os.ReadFile(r.f.Disk + ".part"); !bytes.Equal(got, r.pub.whole) {
		t.Fatal("the resumed piece is not the piece")
	}
}

func TestAServerThatIgnoresTheRangeGivesThePieceWhole(t *testing.T) {
	r := newRig(t, []int{4000}, false)
	name := sumOf(r.pub.pieces[0])
	r.pub.cut[name] = 1000
	r.pub.noRanges = true
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got, _ := os.ReadFile(r.f.Disk + ".part"); !bytes.Equal(got, r.pub.whole) {
		t.Fatal("a 200 to a Range was appended, not taken from the start")
	}
}

func TestACutFetchIsTakenUpByTheNextFetch(t *testing.T) {
	r := newRig(t, []int{3000, 5000}, false)
	name := sumOf(r.pub.pieces[1])
	r.pub.gone[name] = true
	if err := r.f.Fetch(context.Background()); err == nil {
		t.Fatal("a piece that is not there fetched")
	}
	r.pub.mu.Lock()
	r.pub.gone[name] = false
	r.pub.gets = nil
	r.pub.mu.Unlock()
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	for _, g := range r.pub.got() {
		if !strings.HasPrefix(g, name) {
			t.Errorf("the next fetch asked again for %q: the list and the first piece were kept", g)
		}
	}
}

func TestAPieceThatDoesNotHashToItsNameIsRefusedAndNotKept(t *testing.T) {
	r := newRig(t, []int{3000, 2000}, false)
	name := sumOf(r.pub.pieces[0])
	r.pub.wrong[name] = true
	err := r.f.Fetch(context.Background())
	if err == nil || !strings.Contains(err.Error(), "does not match its name") {
		t.Fatalf("a piece of other bytes: %v", err)
	}
	if size(filepath.Join(r.f.Dir, name)) >= 0 || size(filepath.Join(r.f.Dir, name+".part")) >= 0 {
		t.Fatal("the bad piece was kept")
	}
	if size(r.f.Disk+".part") >= 0 {
		t.Fatal("an unpack ran on a bad piece")
	}
	if n := len(r.pub.got()); n != 5 { // the list, and four tries
		t.Errorf("asked %d times, want the list and four tries", n)
	}
}

func TestAMissingPieceIsAFailedFetch(t *testing.T) {
	r := newRig(t, []int{3000, 2000}, false)
	r.pub.gone[sumOf(r.pub.pieces[1])] = true
	err := r.f.Fetch(context.Background())
	if err == nil || !strings.Contains(err.Error(), "HTTP 404") {
		t.Fatalf("a missing piece: %v", err)
	}
	var ref *Refused
	if errors.As(err, &ref) {
		t.Fatalf("a missing piece is a failure, not a refusal of %s", ref.Code)
	}
}

func TestAListThatIsNotTheOneNamedIsRefused(t *testing.T) {
	r := newRig(t, []int{3000}, false)
	r.f.List = strings.Repeat("ab", 32)
	r.pub.served[r.f.List] = r.pub.list
	if err := r.f.Fetch(context.Background()); err == nil || !strings.Contains(err.Error(), "does not match the one this app names") {
		t.Fatalf("another list: %v", err)
	}
}

func TestAKeptPieceGoneBadIsFetchedAgain(t *testing.T) {
	r := newRig(t, []int{3000, 2000}, false)
	if err := os.MkdirAll(r.f.Dir, 0o700); err != nil {
		t.Fatal(err)
	}
	name := sumOf(r.pub.pieces[0])
	os.WriteFile(filepath.Join(r.f.Dir, name), bytes.Repeat([]byte("y"), 3000), 0o600)
	os.WriteFile(filepath.Join(r.f.Dir, "an-older-machines-piece"), []byte("old"), 0o600)
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got, _ := os.ReadFile(r.f.Disk + ".part"); !bytes.Equal(got, r.pub.whole) {
		t.Fatal("a kept piece of the right length and other bytes was unpacked")
	}
	if size(filepath.Join(r.f.Dir, "an-older-machines-piece")) >= 0 {
		t.Fatal("what an older list left was not swept")
	}
}

func TestNoRoomIsSaidBeforeAnythingIsFetched(t *testing.T) {
	r := newRig(t, []int{3000}, false)
	r.f.Room = 10 << 30
	r.f.Free = func(string) (int64, error) { return 3 << 30, nil }
	r.net.Store(NetMetered) // no room is said before «Wi-Fi only»
	ref := refusalOf(t, r.f.Fetch(context.Background()))
	if ref.Code != serve.RefusedNoRoom || ref.FreeGB != 3 || ref.NeedGB != 12 {
		t.Fatalf("no room: %+v", ref)
	}
	if n := len(r.pub.got()); n != 0 {
		t.Fatalf("%d asks with no room", n)
	}
}

func TestOnADataPlanNothingIsFetched(t *testing.T) {
	r := newRig(t, []int{3000}, false)
	r.net.Store(NetMetered)
	ref := refusalOf(t, r.f.Fetch(context.Background()))
	if ref.Code != serve.RefusedMetered || ref.GB != 2 {
		t.Fatalf("metered: %+v", ref)
	}
	r.net.Store(NetNone)
	if ref := refusalOf(t, r.f.Fetch(context.Background())); ref.Code != serve.RefusedOffline {
		t.Fatalf("no network: %+v", ref)
	}
	if n := len(r.pub.got()); n != 0 {
		t.Fatalf("%d asks on a data plan or none", n)
	}
}

func TestANetworkGoneMeteredMidFetchIsSaidAtOnce(t *testing.T) {
	r := newRig(t, []int{3000, 5000}, false)
	name := sumOf(r.pub.pieces[1])
	r.pub.cut[name] = 1000
	tries := 0
	r.f.Net = func(context.Context) (string, error) {
		tries++
		if tries == 1 {
			return NetUnmetered, nil // the first ask, before the list
		}
		return NetMetered, nil // Wi-Fi gone: the phone is on its data plan now
	}
	ref := refusalOf(t, r.f.Fetch(context.Background()))
	if ref.Code != serve.RefusedMetered || ref.GB != 1 {
		t.Fatalf("gone metered: %+v", ref)
	}
	if n := len(r.pub.got()); n != 3 {
		t.Fatalf("%d asks, want the list, the first piece and the cut one — no retry on a data plan", n)
	}
	if size(filepath.Join(r.f.Dir, name+".part")) != 1000 {
		t.Fatal("what came down before the cut was not kept for the resume")
	}
	// back on Wi-Fi, the next fetch takes the cut piece up from byte 1000, and nothing else
	r.f.Net = func(context.Context) (string, error) { return NetUnmetered, nil }
	r.pub.mu.Lock()
	r.pub.gets = nil
	r.pub.mu.Unlock()
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := r.pub.got(); len(got) != 1 || got[0] != name+" bytes=1000-" {
		t.Fatalf("the next fetch asked %q, want the cut piece from byte 1000 alone", got)
	}
	if got, _ := os.ReadFile(r.f.Disk + ".part"); !bytes.Equal(got, r.pub.whole) {
		t.Fatal("the machine resumed across two fetches is not the machine")
	}
}

func TestAWiFiBlipIsTriedAgainAndANetworkGoneForGoodIsOffline(t *testing.T) {
	r := newRig(t, []int{3000, 5000}, false)
	name := sumOf(r.pub.pieces[1])
	r.pub.cut[name] = 1000
	asks := 0
	r.f.Net = func(context.Context) (string, error) {
		asks++
		if asks == 2 { // asked after the cut: away for a moment
			return NetNone, nil
		}
		return NetUnmetered, nil
	}
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatalf("a blip of no network failed the fetch: %v", err)
	}
	r2 := newRig(t, []int{3000}, false)
	r2.pub.gone[sumOf(r2.pub.pieces[0])] = true
	asks2 := 0
	r2.f.Net = func(context.Context) (string, error) {
		asks2++
		if asks2 == 1 {
			return NetUnmetered, nil
		}
		return NetNone, nil
	}
	if ref := refusalOf(t, r2.f.Fetch(context.Background())); ref.Code != serve.RefusedOffline {
		t.Fatalf("a network gone for good: %+v", ref)
	}
	if n := len(r2.pub.got()); n != 5 {
		t.Fatalf("%d asks, want the list and four tries before «no network»", n)
	}
}

func TestAPieceWithNoByteForItsIdleTimeIsCut(t *testing.T) {
	r := newRig(t, []int{3000}, false)
	hold := make(chan struct{})
	defer close(hold)
	name := sumOf(r.pub.pieces[0])
	r.srv.Config.Handler = http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if strings.TrimPrefix(req.URL.Path, "/") == name {
			w.Header().Set("Content-Length", "3000")
			w.Write(r.pub.pieces[0][:500])
			w.(http.Flusher).Flush()
			<-hold // and then nothing
			return
		}
		r.pub.ServeHTTP(w, req)
	})
	r.f.Idle = 100 * time.Millisecond
	err := r.f.Fetch(context.Background())
	if err == nil || !strings.Contains(err.Error(), errIdle.Error()) {
		t.Fatalf("a stalled piece: %v", err)
	}
}

func TestNoRoomForWhatIsMissingIsSaidOnceTheListIsKnown(t *testing.T) {
	r := newRig(t, []int{3000, 5000}, false)
	if err := r.f.Fetch(context.Background()); err != nil {
		t.Fatal(err)
	}
	os.Remove(filepath.Join(r.f.Dir, sumOf(r.pub.pieces[1])))
	r.f.Room = 3 << 30
	r.f.Free = func(string) (int64, error) { return 2 << 30, nil }
	ref := refusalOf(t, r.f.Fetch(context.Background()))
	if ref.Code != serve.RefusedNoRoom || ref.FreeGB != 2 || ref.NeedGB != 4 {
		t.Fatalf("no room for a missing piece: %+v", ref)
	}
}

func TestBootBringsTheKernelAndInitrd(t *testing.T) {
	r := newRig(t, []int{3000}, true)
	boot := filepath.Join(filepath.Dir(r.f.Dir), "boot")
	if err := r.f.Boot(context.Background(), boot); err != nil {
		t.Fatal(err)
	}
	for name, want := range r.pub.boot {
		if got, _ := os.ReadFile(filepath.Join(boot, name)); !bytes.Equal(got, want) {
			t.Errorf("boot/%s is %q", name, got)
		}
	}
	r.pub.mu.Lock()
	r.pub.gets = nil
	r.pub.mu.Unlock()
	r.net.Store(NetMetered)
	if err := r.f.Boot(context.Background(), boot); err != nil { // all there: the network is not asked
		t.Fatal(err)
	}
	if n := len(r.pub.got()); n != 0 {
		t.Fatalf("%d asks for files that are there", n)
	}
	r2 := newRig(t, []int{3000}, false)
	if err := r2.f.Boot(context.Background(), boot); err != nil {
		t.Fatalf("a list with no kernel: %v", err)
	}
}

func TestParseListRefusesWhatIsNoList(t *testing.T) {
	ok := `{"version":1,"total":3,"pieces":[{"sha256":"` + strings.Repeat("a", 64) + `","size":3}]}`
	if _, err := ParseList([]byte(ok)); err != nil {
		t.Fatal(err)
	}
	for name, raw := range map[string]string{
		"version": strings.Replace(ok, `"version":1`, `"version":2`, 1),
		"total":   strings.Replace(ok, `"total":3`, `"total":4`, 1),
		"sha":     strings.Replace(ok, strings.Repeat("a", 64), strings.Repeat("A", 64), 1),
		"size":    strings.Replace(ok, `"size":3`, `"size":0`, 1),
		"none":    `{"version":1,"total":0,"pieces":[]}`,
		"boot":    strings.Replace(ok, `}]}`, `}],"boot":{"kernel":{"sha256":"x","size":1}}}`, 1),
		"json":    `{`,
	} {
		if _, err := ParseList([]byte(raw)); err == nil {
			t.Errorf("%s: a list that is none was read", name)
		}
	}
}

// ── the unpack ───────────────────────────────────────────────────────────────────────────────────────

func TestAFailedUnpackSaysWhatZstdSaidAndLeavesNoPart(t *testing.T) {
	disk := filepath.Join(t.TempDir(), "guest.img")
	err := Unpack(context.Background(), strings.NewReader("not xz"), unzstd(t, true), disk, nil)
	if err == nil || !strings.Contains(err.Error(), "unsupported format") {
		t.Fatalf("a failed unpack: %v", err)
	}
	if size(disk+".part") >= 0 {
		t.Fatal("a failed unpack left its .part")
	}
}

type cancelling struct {
	cancel context.CancelFunc
	n      int
}

func (c *cancelling) Read(p []byte) (int, error) {
	c.n++
	if c.n == 2 {
		c.cancel()
	}
	return copy(p, "xxxxxxxx"), nil
}

func TestACancelledUnpackLeavesNoPart(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	disk := filepath.Join(t.TempDir(), "guest.img")
	err := Unpack(ctx, &cancelling{cancel: cancel}, unzstd(t, false), disk, nil)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("a cancelled unpack: %v", err)
	}
	if size(disk+".part") >= 0 {
		t.Fatal("a cancelled unpack left its .part")
	}
}

// ── the command, through a proxy as the app's ─────────────────────────────────────────────────────────

// proxy is the app's Unmetered.java as a test sees it: CONNECT with its token, and GET /network.
type proxy struct {
	ln       net.Listener
	token    string
	network  atomic.Value
	connects atomic.Int32
}

func newProxy(t *testing.T) *proxy {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	p := &proxy{ln: ln, token: "a-token"}
	p.network.Store(NetUnmetered)
	t.Cleanup(func() { ln.Close() })
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go p.serve(c)
		}
	}()
	return p
}

func (p *proxy) url() string { return "http://dgo:" + p.token + "@" + p.ln.Addr().String() }

func (p *proxy) serve(c net.Conn) {
	defer c.Close()
	req, err := http.ReadRequest(bufio.NewReader(c))
	if err != nil {
		return
	}
	auth := "Basic " + base64.StdEncoding.EncodeToString([]byte("dgo:"+p.token))
	if req.Method == http.MethodGet && req.URL.Path == "/network" {
		body := `{"network":"` + p.network.Load().(string) + `"}`
		fmt.Fprintf(c, "HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s", len(body), body)
		return
	}
	if req.Method != http.MethodConnect || req.Header.Get("Proxy-Authorization") != auth {
		io.WriteString(c, "HTTP/1.1 407 Proxy Authentication Required\r\nContent-Length: 0\r\n\r\n")
		return
	}
	if p.network.Load().(string) != NetUnmetered {
		io.WriteString(c, "HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
		return
	}
	up, err := net.Dial("tcp", req.Host)
	if err != nil {
		io.WriteString(c, "HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
		return
	}
	defer up.Close()
	p.connects.Add(1)
	io.WriteString(c, "HTTP/1.1 200 Connection established\r\n\r\n")
	go io.Copy(up, c)
	io.Copy(c, up)
}

func TestTheCommandFetchesThroughTheProxyAndSaysARefusalAsItsLastEvent(t *testing.T) {
	pub := publish(t, []int{3000, 4000}, false)
	srv := httptest.NewTLSServer(pub)
	defer srv.Close()
	roots = srv.Client().Transport.(*http.Transport).TLSClientConfig.RootCAs
	defer func() { roots = nil }()
	px := newProxy(t)
	files := t.TempDir()
	args := []string{"fetch", "--url", srv.URL, "--list", pub.sha, "--dir", filepath.Join(files, "pieces"),
		"--disk", filepath.Join(files, "guest.img"), "--unpacker", unzstd(t, false), "--room", "1",
		"--step", filepath.Join(files, "machine-step")}
	var out, errs bytes.Buffer
	if st := run(context.Background(), args, nil, &out, &errs, px.url()); st != 0 {
		t.Fatalf("fetch: %d, %s", st, errs.String())
	}
	if px.connects.Load() == 0 {
		t.Fatal("the fetch did not go through the proxy")
	}
	if got, _ := os.ReadFile(filepath.Join(files, "guest.img.part")); !bytes.Equal(got, pub.whole) {
		t.Fatal("the disk's .part is not the machine")
	}
	// on a data plan: refused with the code, as the last line, and exit 3
	px.network.Store(NetMetered)
	os.RemoveAll(filepath.Join(files, "pieces"))
	out.Reset()
	if st := run(context.Background(), args, nil, &out, &errs, px.url()); st != ExitRefused {
		t.Fatalf("metered: exit %d, want %d", st, ExitRefused)
	}
	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	var last struct{ Refused serve.Refusal }
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &last); err != nil || last.Refused.Code != serve.RefusedMetered {
		t.Fatalf("the last event is %q", lines[len(lines)-1])
	}
}

func TestTheCommandUnpacksStdinAndRefusesWithNoRoom(t *testing.T) {
	files := t.TempDir()
	args := []string{"unpack", "--disk", filepath.Join(files, "guest.img"), "--unpacker", unzstd(t, false), "--room", "1", "--size", "11"}
	var out, errs bytes.Buffer
	if st := run(context.Background(), args, strings.NewReader("the machine"), &out, &errs, ""); st != 0 {
		t.Fatalf("unpack: %d, %s", st, errs.String())
	}
	if got, _ := os.ReadFile(filepath.Join(files, "guest.img.part")); string(got) != "the machine" {
		t.Fatalf("unpacked %q", got)
	}
	if !strings.Contains(out.String(), `{"done":11,"stage":"unpack","total":11}`) {
		t.Errorf("events: %s", out.String())
	}
	args[6] = strconv.FormatInt(1<<60, 10)
	out.Reset()
	if st := run(context.Background(), args, strings.NewReader("the machine"), &out, &errs, ""); st != ExitRefused ||
		!strings.Contains(out.String(), `"code":"no_room"`) {
		t.Fatalf("no room: exit %d, %s", st, out.String())
	}
	args = []string{"unpack", "--disk", filepath.Join(files, "guest.img"), "--unpacker", unzstd(t, true), "--room", "1"}
	out.Reset()
	if st := run(context.Background(), args, strings.NewReader("x"), &out, &errs, ""); st != ExitRefused ||
		!strings.Contains(out.String(), `"code":"fetch_failed","words":"the machine could not be unpacked: `) {
		t.Fatalf("a failed unpack: exit %d, %s", st, out.String())
	}
}

func TestTheCommandStoppedMidUnpackExitsCancelledAndLeavesNoPart(t *testing.T) {
	files := t.TempDir()
	disk := filepath.Join(files, "guest.img")
	ctx, cancel := context.WithCancel(context.Background()) // what a SIGTERM does to Main's context
	args := []string{"unpack", "--disk", disk, "--unpacker", unzstd(t, false), "--room", "1", "--size", "100"}
	var out, errs bytes.Buffer
	if st := run(ctx, args, &cancelling{cancel: cancel}, &out, &errs, ""); st != ExitCancelled {
		t.Fatalf("stopped mid-unpack: exit %d, %s", st, out.String())
	}
	if size(disk+".part") >= 0 {
		t.Fatal("a stopped unpack left its .part")
	}
	if strings.Contains(out.String(), `"refused"`) {
		t.Fatal("a stop is said as a refusal")
	}
}

func TestOnAPhoneThereIsNoWayOutButTheProxy(t *testing.T) {
	if _, _, err := viaProxy("", "android"); err == nil {
		t.Fatal("a phone with no proxy would fetch on its default network — its data plan, maybe")
	}
	if _, ask, err := viaProxy("", "linux"); err != nil || ask != nil {
		t.Fatalf("a computer with no proxy: %v", err)
	}
}
