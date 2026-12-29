package machine

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// Unpack feeds in (the machine's .xz) through the APK's zstd (unpacker: libzstd-cli.so, built with QEMU, reads
// .xz) into disk.part, sparse — the disk is 24 GB raw and mostly zeros, and zstd skips a zero block — and syncs
// it. The app names it the machine (its marker first): a cut unpack is never the machine. On a failure or a
// cancel the .part is removed.
func Unpack(ctx context.Context, in io.Reader, unpacker, disk string, rep *Report) (err error) {
	if rep == nil {
		rep = &Report{}
	}
	part := disk + ".part"
	os.Remove(part)
	defer func() {
		if err != nil {
			os.Remove(part)
		}
	}()
	said := &tail{max: 300}
	z := exec.Command(unpacker, "-d", "-q", "-f", "--sparse", "-o", part, "-")
	z.Env = append(os.Environ(), "LD_LIBRARY_PATH="+filepath.Dir(unpacker))
	z.Stdout, z.Stderr = said, said
	z.SysProcAttr = dieWithParent() // killed with this process, never left writing a .part nobody wants
	to, err := z.StdinPipe()
	if err != nil {
		return err
	}
	if err := z.Start(); err != nil {
		return fmt.Errorf("%s could not start: %v", filepath.Base(unpacker), err)
	}
	stop := func() {
		to.Close()
		z.Process.Kill()
		z.Wait()
	}
	buf := make([]byte, 1<<20)
	var read int64
	for {
		if ctx.Err() != nil {
			stop()
			return ctx.Err()
		}
		n, rerr := in.Read(buf)
		if n > 0 {
			if _, werr := to.Write(buf[:n]); werr != nil { // it stopped reading: what it said is why
				stop()
				return fmt.Errorf("the unpack stopped (%v); %s said: %s", werr, filepath.Base(unpacker), said.String())
			}
			read += int64(n)
			rep.Done(read)
		}
		if rerr == io.EOF {
			break
		}
		if rerr != nil {
			stop()
			return fmt.Errorf("the unpack stopped (%v); %s said: %s", rerr, filepath.Base(unpacker), said.String())
		}
	}
	to.Close()
	if err := z.Wait(); err != nil {
		return fmt.Errorf("%s %v: %s", filepath.Base(unpacker), err, said.String())
	}
	out, err := os.OpenFile(part, os.O_RDWR, 0)
	if err != nil {
		return err
	}
	err = out.Sync() // on the phone's storage before it is named the machine
	if cerr := out.Close(); err == nil {
		err = cerr
	}
	return err
}

// tail keeps the last max bytes written to it.
type tail struct {
	mu  sync.Mutex
	max int
	b   []byte
}

func (t *tail) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.b = append(t.b, p...)
	if len(t.b) > t.max {
		t.b = append([]byte(nil), t.b[len(t.b)-t.max:]...)
	}
	return len(p), nil
}

func (t *tail) String() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	return strings.TrimSpace(string(t.b))
}

// ── what it does now ────────────────────────────────────────────────────────────────────────────────

// Report says the progress: one line of JSON per event on Events, which the app reads for its status
// screen — {"stage": "fetch"|"unpack"|"boot", "done": <bytes>, "total": <bytes>}, {"took": <stage>, "s":
// <seconds>}, and at the end {"refused": {…}} — and the wizard's step, in words, at Step (run/machine-step)
// as each percent changes.
type Report struct {
	Events io.Writer
	Step   string

	mu          sync.Mutex
	stage       string
	total, sent int64
	percent     int
}

// Stage starts a stage of total bytes.
func (r *Report) Stage(stage string, total int64) {
	if total < 1 {
		total = 1
	}
	r.mu.Lock()
	r.stage, r.total, r.sent, r.percent = stage, total, -1, -1
	r.mu.Unlock()
	r.Done(0)
}

// Done says done bytes of the stage's total: an event at most once a MiB (and at the end), the step at every percent.
func (r *Report) Done(done int64) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.stage == "" {
		return
	}
	if r.sent < 0 || done-r.sent >= 1<<20 || done < r.sent || done >= r.total {
		r.sent = done
		r.event(map[string]any{"stage": r.stage, "done": done, "total": r.total})
	}
	p := int(done * 100 / r.total)
	if p > 99 {
		p = 99
	}
	if p == r.percent || r.Step == "" {
		return
	}
	r.percent = p
	var words string
	switch r.stage {
	case "fetch":
		words = fmt.Sprintf("the office's machine is being fetched: %d%%", p)
	case "unpack":
		words = fmt.Sprintf("the office's machine is being unpacked: %d%%", p)
	default:
		return // the kernel's fetch is no step of the wizard's
	}
	// unsynced: a line only read while the app runs, and a sync would wait behind the unpack's gigabytes
	writeFile(r.Step, []byte(words), false)
}

// Took says how long a stage took, for the status screen's times.
func (r *Report) Took(stage string, d time.Duration) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.event(map[string]any{"took": stage, "s": int64(d / time.Second)})
}

// Refused says why it could not, as the last event.
func (r *Report) Refused(why *Refused) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.event(map[string]any{"refused": why.Refusal})
}

func (r *Report) event(v any) {
	if r.Events == nil {
		return
	}
	line, err := json.Marshal(v)
	if err != nil {
		return
	}
	r.Events.Write(append(line, '\n')) // one write a line: the app reads lines
}
