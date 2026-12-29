package machine

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"hash"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	serve "github.com/bina-solution/digital-office/platform-base/app-management/core"
)

// The network's states, as the app's proxy answers them (Unmetered.java): only on an unmetered one is
// anything fetched.
const (
	NetUnmetered = "unmetered"
	NetMetered   = "metered"
	NetNone      = "none"
)

// Refused is why the machine could not be brought: one of DGO-3611's refusals, the line the app writes to
// run/machine-refused as it is.
type Refused struct{ serve.Refusal }

func (r *Refused) Error() string { return r.Words }

func refuse(code, words string) *Refused {
	return &Refused{serve.Refusal{Code: code, Words: words}}
}

const gib = 1 << 30

// NoRoom: free bytes on the phone, need what the machine asks.
func NoRoom(free, need int64) *Refused {
	r := refuse(serve.RefusedNoRoom, fmt.Sprintf("the phone has %d GB free, and the machine needs %d GB", free/gib, (need+gib-1)/gib))
	r.FreeGB, r.NeedGB = int(free/gib), int((need+gib-1)/gib)
	return r
}

// Metered: left bytes to fetch, and the phone's network is a data plan.
func Metered(left int64) *Refused {
	gb := (left + gib/2) / gib
	if gb < 1 {
		gb = 1
	}
	r := refuse(serve.RefusedMetered, fmt.Sprintf("the machine is %d GB to fetch and the phone's network is metered: on Wi-Fi it is fetched — open the app again there", gb))
	r.GB = int(gb)
	return r
}

// Offline: the phone is on no network now.
func Offline() *Refused {
	return refuse(serve.RefusedOffline, "the machine could not be fetched: the phone is on no network now")
}

// Failed: the fetch or the unpack failed; what came down stays.
func Failed(what string, err error) *Refused {
	return refuse(serve.RefusedFetchFailed, what+": "+err.Error())
}

// Fetcher brings the machine named by List (the SHA-256 of its list) from URL into Dir, piece by piece, and
// unpacks it into Disk's .part.
type Fetcher struct {
	URL  string // where the list and the pieces are, each by its SHA-256: https only
	List string // the SHA-256 of the list, in hex, as the APK carries it
	Dir  string // where the list and the pieces are kept until the machine is whole (files/machine-pieces)

	Client *http.Client                             // through the app's proxy
	Net    func(context.Context) (string, error)    // the network's state (NetUnmetered…); nil: unmetered
	Free   func(dir string) (int64, error)          // free bytes where dir is; nil: Free
	Pause  func(ctx context.Context, try int) error // between tries; nil: 5 s a try
	Idle   time.Duration                            // a fetch with no byte for this long is cut; 0: 60 s

	Room     int64  // free room asked beyond what is fetched: the unpacked machine
	Unpacker string // libzstd-cli.so
	Disk     string // the machine's disk: the unpack writes Disk.part
	Report   *Report
}

func (f *Fetcher) report() *Report {
	if f.Report == nil {
		f.Report = &Report{}
	}
	return f.Report
}

// keptList is where the list is kept beside the pieces.
func (f *Fetcher) keptList() string { return filepath.Join(f.Dir, "list-"+f.List) }

// room refuses when the phone has less than need free.
func (f *Fetcher) room(need int64) error {
	free := f.Free
	if free == nil {
		free = Free
	}
	n, err := free(f.Dir)
	if err != nil {
		return fmt.Errorf("the phone's free room could not be read: %v", err)
	}
	if n < need {
		return NoRoom(n, need)
	}
	return nil
}

// need refuses unless the network is unmetered: left bytes are what is still to fetch, said on a data plan.
func (f *Fetcher) need(ctx context.Context, left int64) error {
	if f.Net == nil {
		return nil
	}
	st, err := f.Net(ctx)
	if err != nil {
		return fmt.Errorf("the phone's network could not be asked: %v", err)
	}
	switch st {
	case NetUnmetered:
		return nil
	case NetMetered:
		return Metered(left)
	default:
		return Offline()
	}
}

// retry tries do four times, a pause between; after a failure the network is asked: one gone metered is said
// at once, not after four tries — one gone away is tried again (a Wi-Fi's blip, a roam), and said as no network
// if it is still away after the last try.
func (f *Fetcher) retry(ctx context.Context, what string, left func() int64, do func() error) error {
	var last error
	away := false
	for try := 0; try < 4; try++ {
		if try > 0 {
			if err := f.pause(ctx, try); err != nil {
				return err
			}
		}
		err := do()
		if err == nil {
			return nil
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		var r *Refused
		if errors.As(err, &r) {
			return err
		}
		last = err
		away = false
		if err := f.need(ctx, left()); err != nil {
			if !errors.As(err, &r) || r.Code != serve.RefusedOffline {
				return err // metered, or the network could not be asked
			}
			away = true
		}
	}
	if away {
		return Offline()
	}
	return fmt.Errorf("%s could not be fetched: %v", what, last)
}

func (f *Fetcher) pause(ctx context.Context, try int) error {
	if f.Pause != nil {
		return f.Pause(ctx, try)
	}
	t := time.NewTimer(time.Duration(5*try) * time.Second)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

// Fetch brings the machine: the list (kept beside the pieces once it checks out), every piece it names —
// each kept once it checks out, so a cut fetch, or the next one, fetches only what it lacks, from where it was
// cut — then unpacked from them in the list's order into Disk.part; the pieces and the list stay, for the app to
// remove once the disk is placed (and for Boot). No room is said before «Wi-Fi only», and the network is asked
// only where something is fetched.
func (f *Fetcher) Fetch(ctx context.Context) error {
	if !strings.HasPrefix(f.URL, "https://") || !hex64.MatchString(f.List) {
		return errors.New("the machine is named by an https URL and the SHA-256 of its list")
	}
	os.Remove(f.Disk + ".part") // a cut one's would count against the room
	if err := os.MkdirAll(f.Dir, 0o700); err != nil {
		return err
	}
	rep := f.report()
	kept := f.keptList()
	l, ok := cached(kept, f.List)
	asked := false
	if !ok {
		if err := f.room(About + f.Room); err != nil {
			return err
		}
		if err := f.need(ctx, About); err != nil {
			return err
		}
		asked = true
		var err error
		if l, err = f.fetchList(ctx, kept); err != nil {
			return err
		}
	}
	sweep(f.Dir, l, kept)
	// the network first where a piece is missing by its length alone: on a data plan the fetch is refused
	// before a piece is read back
	var missing int64
	for _, p := range l.Pieces {
		if size(f.file(p)) != p.Size {
			missing += p.Size
		}
	}
	if err := f.room(missing + f.Room); err != nil {
		return err
	}
	if missing > 0 && !asked {
		if err := f.need(ctx, missing); err != nil {
			return err
		}
		asked = true
	}
	// a kept piece is hashed again: a byte gone bad on the phone's storage would fail every unpack after
	var need, done int64
	for _, p := range l.Pieces {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		file := f.file(p)
		if size(file) == p.Size && fileSum(file) == p.SHA {
			done += p.Size
		} else {
			os.Remove(file)
			need += p.Size
		}
	}
	if err := f.room(need + f.Room); err != nil {
		return err
	}
	if need > 0 && !asked {
		if err := f.need(ctx, need); err != nil {
			return err
		}
	}
	rep.Stage("fetch", l.Total)
	rep.Done(done)
	from := time.Now()
	for _, p := range l.Pieces {
		file := f.file(p)
		if size(file) == p.Size { // checked above, or fetched just now for a piece of the same name
			continue
		}
		base, at := done, done
		err := f.retry(ctx, "the machine's piece "+p.SHA[:12], func() int64 { return l.Total - at }, func() error {
			return f.piece(ctx, p, file, func(got int64) {
				at = base + got
				rep.Done(at)
			})
		})
		if err != nil {
			return err
		}
		done += p.Size
	}
	if need > 0 {
		rep.Took("fetch", time.Since(from))
	}
	rep.Stage("unpack", l.Total)
	from = time.Now()
	in := &pieces{dir: f.Dir, list: l.Pieces}
	err := Unpack(ctx, in, f.Unpacker, f.Disk, rep)
	in.Close()
	if err != nil {
		return err
	}
	rep.Took("unpack", time.Since(from))
	// the pieces stay until the app has placed the disk (and fetched its kernel): a placing that fails must not
	// cost the next start the whole fetch
	return nil
}

// Boot brings the machine's AVF kernel and initrd into dir (as dir/kernel and dir/initrd), where its list
// names them — each by its SHA-256, as a piece is. A list that names none is no failure: QEMU boots it.
func (f *Fetcher) Boot(ctx context.Context, dir string) error {
	if !strings.HasPrefix(f.URL, "https://") || !hex64.MatchString(f.List) {
		return errors.New("the machine is named by an https URL and the SHA-256 of its list")
	}
	if err := os.MkdirAll(f.Dir, 0o700); err != nil {
		return err
	}
	kept := f.keptList()
	l, ok := cached(kept, f.List)
	asked := false
	if !ok {
		if err := f.need(ctx, 1<<27); err != nil {
			return err
		}
		asked = true
		var err error
		if l, err = f.fetchList(ctx, kept); err != nil {
			return err
		}
	}
	if l.Boot == nil {
		return nil
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	rep := f.report()
	total := l.Boot.Kernel.Size + l.Boot.Initrd.Size
	rep.Stage("boot", total)
	from := time.Now()
	var base int64
	for _, b := range []struct {
		name string
		p    Piece
	}{{"kernel", l.Boot.Kernel}, {"initrd", l.Boot.Initrd}} {
		file := filepath.Join(dir, b.name)
		if !(size(file) == b.p.Size && fileSum(file) == b.p.SHA) {
			if !asked { // every piece was kept: the network is asked now
				if err := f.need(ctx, total); err != nil {
					return err
				}
				asked = true
			}
			at, b0 := base, base
			err := f.retry(ctx, "the machine's "+b.name, func() int64 { return total - at }, func() error {
				return f.piece(ctx, b.p, file, func(got int64) {
					at = b0 + got
					rep.Done(at)
				})
			})
			if err != nil {
				return err
			}
		}
		base += b.p.Size
		rep.Done(base)
	}
	rep.Took("boot-files", time.Since(from))
	return nil
}

func (f *Fetcher) file(p Piece) string { return filepath.Join(f.Dir, p.SHA) }

// fetchList fetches the list, holds it to the SHA-256 the APK carries, and keeps it.
func (f *Fetcher) fetchList(ctx context.Context, kept string) (List, error) {
	var l List
	err := f.retry(ctx, "the machine's list", func() int64 { return About }, func() error {
		raw, err := f.get(ctx, f.URL+"/"+f.List, MaxList)
		if err != nil {
			return err
		}
		if sumOf(raw) != f.List {
			return errors.New("the machine's list does not match the one this app names")
		}
		if l, err = ParseList(raw); err != nil {
			return err
		}
		return writeFile(kept, raw, true)
	})
	return l, err
}

// piece fetches p into file: into file.part — from where a cut fetch left it — hashed as it comes, and
// named file only once it is all there and its SHA-256 is its name.
func (f *Fetcher) piece(ctx context.Context, p Piece, file string, got func(int64)) error {
	part := file + ".part"
	if err := f.into(ctx, p, part, got); err != nil {
		return err
	}
	return os.Rename(part, file)
}

func (f *Fetcher) into(ctx context.Context, p Piece, part string, got func(int64)) error {
	have := size(part)
	if have > p.Size || have < 0 { // longer than the piece: from the start
		os.Remove(part)
		have = 0
	}
	h := sha256.New()
	if have > 0 {
		if err := hashInto(h, part); err != nil {
			os.Remove(part)
			have = 0
			h.Reset()
		}
	}
	if have == p.Size { // all there, cut before its rename: checked, not fetched again
		if hex.EncodeToString(h.Sum(nil)) == p.SHA {
			return nil
		}
		os.Remove(part)
		have = 0
		h.Reset()
	}
	resp, done, err := f.open(ctx, f.URL+"/"+p.SHA, have)
	if err != nil {
		return err
	}
	defer done()
	switch {
	case resp.StatusCode == http.StatusOK && have > 0: // the range not taken: all of it again
		have = 0
		h.Reset()
	case resp.StatusCode == http.StatusPartialContent:
		if have == 0 || !strings.HasPrefix(resp.Header.Get("Content-Range"), "bytes "+strconv.FormatInt(have, 10)+"-") {
			os.Remove(part) // a resume this server will not answer: the next try takes it whole
			return fmt.Errorf("answered another range: %q", resp.Header.Get("Content-Range"))
		}
	case resp.StatusCode != http.StatusOK:
		return fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	flags := os.O_CREATE | os.O_WRONLY | os.O_TRUNC
	if have > 0 {
		flags = os.O_WRONLY | os.O_APPEND
	}
	out, err := os.OpenFile(part, flags, 0o600)
	if err != nil {
		return err
	}
	buf := make([]byte, 1<<20)
	for {
		n, rerr := resp.Body.Read(buf)
		if n > 0 {
			if have+int64(n) > p.Size {
				out.Close()
				os.Remove(part)
				return errors.New("longer than its list says")
			}
			if _, err := out.Write(buf[:n]); err != nil {
				out.Close()
				return err
			}
			h.Write(buf[:n])
			have += int64(n)
			got(have)
		}
		if rerr == io.EOF {
			break
		}
		if rerr != nil {
			out.Close()
			return rerr
		}
	}
	if err := out.Sync(); err != nil {
		out.Close()
		return err
	}
	if err := out.Close(); err != nil {
		return err
	}
	if have != p.Size {
		return fmt.Errorf("cut short at %d of %d bytes", have, p.Size)
	}
	if hex.EncodeToString(h.Sum(nil)) != p.SHA {
		os.Remove(part)
		return errors.New("does not match its name")
	}
	return nil
}

func hashInto(h hash.Hash, path string) error {
	in, err := os.Open(path)
	if err != nil {
		return err
	}
	defer in.Close()
	_, err = io.Copy(h, in)
	return err
}

// get is a small answer, whole: the list.
func (f *Fetcher) get(ctx context.Context, url string, max int64) ([]byte, error) {
	resp, done, err := f.open(ctx, url, 0)
	if err != nil {
		return nil, err
	}
	defer done()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("the machine's list: HTTP %d", resp.StatusCode)
	}
	raw, err := io.ReadAll(io.LimitReader(resp.Body, max+1))
	if err != nil {
		return nil, err
	}
	if int64(len(raw)) > max {
		return nil, errors.New("the machine's list is larger than a list")
	}
	return raw, nil
}

var errIdle = errors.New("no byte came for a minute")

// open is a plain GET — from byte `from` on, when above 0 — whose body is cut once no byte has come for Idle.
func (f *Fetcher) open(ctx context.Context, url string, from int64) (*http.Response, func(), error) {
	idle := f.Idle
	if idle <= 0 {
		idle = time.Minute
	}
	rctx, cancel := context.WithCancelCause(ctx)
	t := time.AfterFunc(idle, func() { cancel(errIdle) })
	req, err := http.NewRequestWithContext(rctx, http.MethodGet, url, nil)
	if err != nil {
		t.Stop()
		cancel(nil)
		return nil, nil, err
	}
	req.Header.Set("Accept-Encoding", "identity") // the bytes as named, never a re-encoding of them
	if from > 0 {
		req.Header.Set("Range", "bytes="+strconv.FormatInt(from, 10)+"-")
	}
	client := f.Client
	if client == nil {
		client = Client(nil)
	}
	resp, err := client.Do(req)
	if err != nil {
		t.Stop()
		cancel(nil)
		if ctx.Err() == nil && errors.Is(context.Cause(rctx), errIdle) {
			return nil, nil, errIdle
		}
		return nil, nil, err
	}
	resp.Body = &idleBody{ReadCloser: resp.Body, t: t, d: idle, ctx: rctx, parent: ctx}
	return resp, func() {
		t.Stop()
		resp.Body.Close()
		cancel(nil)
	}, nil
}

// idleBody restarts its timer at every read, and says a cut for idleness as that.
type idleBody struct {
	io.ReadCloser
	t           *time.Timer
	d           time.Duration
	ctx, parent context.Context
}

func (b *idleBody) Read(p []byte) (int, error) {
	n, err := b.ReadCloser.Read(p)
	if n > 0 {
		b.t.Reset(b.d)
	}
	if err != nil && err != io.EOF && b.parent.Err() == nil && errors.Is(context.Cause(b.ctx), errIdle) {
		err = errIdle
	}
	return n, err
}

// pieces reads the pieces one after another, each opened as it is reached.
type pieces struct {
	dir  string
	list []Piece
	next int
	cur  *os.File
}

func (r *pieces) Read(p []byte) (int, error) {
	for {
		if r.cur == nil {
			if r.next >= len(r.list) {
				return 0, io.EOF
			}
			f, err := os.Open(filepath.Join(r.dir, r.list[r.next].SHA))
			if err != nil {
				return 0, fmt.Errorf("the machine's piece %s is gone", r.list[r.next].SHA[:12])
			}
			r.cur = f
			r.next++
		}
		n, err := r.cur.Read(p)
		if err == io.EOF {
			r.cur.Close()
			r.cur = nil
			if n > 0 {
				return n, nil
			}
			continue
		}
		return n, err
	}
}

func (r *pieces) Close() error {
	if r.cur != nil {
		r.cur.Close()
		r.cur = nil
	}
	return nil
}
