package compiler

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/bina-solution/digital-office/packaging/dgo/internal/yamlish"
)

// The bugs in reconcile.py that porting it to Go found (cyc-227…237, DGO-627…637), on the Go side: each
// case fails on the code before its fix, with no Python needed. platform/manager/test_port_findings.py
// holds the same cases on the Python side, and the oracle tests (render_test.go and the rest) keep the
// two compilers answering alike.

// DGO-631: syncIdentity writes a stale slug back in the file's own line endings.
func TestSyncIdentityKeepsTheFilesLineEndings(t *testing.T) {
	for _, c := range []struct{ name, before, after string }{
		{"a CRLF .env stays CRLF",
			"BUSINESS_NAME=\"Bina Solutions Ltd.\"\r\n#@derived slug\r\nCOMPANY_SLUG=old\r\nX=1\r\n",
			"BUSINESS_NAME=\"Bina Solutions Ltd.\"\r\n#@derived slug\r\nCOMPANY_SLUG=bina-solutions-ltd\r\nX=1\r\n"},
		{"an LF .env stays LF",
			"BUSINESS_NAME=\"Bina Solutions Ltd.\"\n#@derived slug\nCOMPANY_SLUG=old\n",
			"BUSINESS_NAME=\"Bina Solutions Ltd.\"\n#@derived slug\nCOMPANY_SLUG=bina-solutions-ltd\n"},
		{"a lone CR still ends a line, and stays",
			"A=1\rBUSINESS_NAME=\"Bina Solutions Ltd.\"\r\n#@derived slug\r\nCOMPANY_SLUG=old\r\n",
			"A=1\rBUSINESS_NAME=\"Bina Solutions Ltd.\"\r\n#@derived slug\r\nCOMPANY_SLUG=bina-solutions-ltd\r\n"},
		{"one CRLF line in an LF file keeps its own ending only",
			"BUSINESS_NAME=\"Bina Solutions Ltd.\"\n#@derived slug\nCOMPANY_SLUG=old\r\nX=1\n",
			"BUSINESS_NAME=\"Bina Solutions Ltd.\"\n#@derived slug\nCOMPANY_SLUG=bina-solutions-ltd\r\nX=1\n"},
		{"the planted slug takes the ending of BUSINESS_NAME's line",
			"A=1\r\nBUSINESS_NAME=\"Bina Solutions Ltd.\"\r\nB=2\r\n",
			"A=1\r\nBUSINESS_NAME=\"Bina Solutions Ltd.\"\r\n#@derived slug\r\nCOMPANY_SLUG=bina-solutions-ltd\r\nB=2\r\n"},
		{"under a last line with no ending, the file still ends without one",
			"A=1\nBUSINESS_NAME=\"Bina Solutions Ltd.\"",
			"A=1\nBUSINESS_NAME=\"Bina Solutions Ltd.\"\n#@derived slug\nCOMPANY_SLUG=bina-solutions-ltd"},
	} {
		t.Run(c.name, func(t *testing.T) {
			env := filepath.Join(t.TempDir(), ".env")
			if err := os.WriteFile(env, []byte(c.before), 0o666); err != nil {
				t.Fatal(err)
			}
			if err := syncIdentity(filepath.Dir(env), io.Discard); err != nil {
				t.Fatal(err)
			}
			got, err := os.ReadFile(env)
			if err != nil {
				t.Fatal(err)
			}
			if string(got) != c.after {
				t.Errorf(".env after syncIdentity:\n got %q\nwant %q", got, c.after)
			}
		})
	}
}

// DGO-629: compose-files' own overlay that is not UTF-8 is written again, as a missing one is —
// instead of stopping compose-files (and with it every compose call), or handing compose a broken file.
func TestAnOverlayThatIsNotUTF8IsWrittenAgain(t *testing.T) {
	repo := t.TempDir()
	put(t, repo, ".generated/cpu-budget.yml", "services:\n  traefik: {cpus: 1}\n  gone: {cpus: 1}\n")
	put(t, repo, ".generated/cpu-budget.effective.yml", "old \xff\n")
	// the compiled set as compose_files() reads it since a9b42eda7: the included files' service lines, as text
	put(t, repo, ".generated/compose.yml", "include:\n  - apps/traefik.yml\n")
	put(t, repo, "apps/traefik.yml", "services:\n  traefik:\n    image: traefik\n")
	f, err := effectiveCPUBudget(repo)
	if err != nil {
		t.Fatalf("effectiveCPUBudget stopped: %v", err)
	}
	for _, c := range []struct{ got, want, holds string }{
		{f, ".generated/cpu-budget.effective.yml", "Dropped — no such service in the compiled set any more: gone"},
	} {
		body, err := os.ReadFile(filepath.Join(repo, c.want))
		if err != nil {
			t.Fatal(err)
		}
		if c.got != c.want || !utf8.Valid(body) || !strings.Contains(string(body), c.holds) {
			t.Errorf("%s: answered %q, holds:\n%s", c.want, c.got, body)
		}
	}
}

// DGO-628: a second render in a row leaves the edge's files alone — traefik's file provider reloads on
// any write — where zz-serve.yaml, zz-https.yaml and remote.override.yml were written on every render.
// The state is the test's own, never the checkout's: vps1's publishes a public domain, which a localhost
// .env refuses to render (DGO-3632).
func TestASecondRenderLeavesTheEdgesFilesAlone(t *testing.T) {
	state := stateHead + "  traefik: { enabled: true }\n" + remoteShapes
	dir := generatorTree(t, renderCase{name: "twice", state: state}, state)
	render := func() {
		var out, said bytes.Buffer
		if code := RenderCmd(dir, nil, &out, &said); code != 0 {
			t.Fatalf("render: exit %d\n%s%s", code, out.String(), said.String())
		}
	}
	files := []string{"platform-base/traefik/config/zz-serve.yaml", "platform-base/traefik/config/zz-https.yaml",
		".generated/remote.override.yml"}
	render()
	old := time.Unix(1_000_000_000, 0)
	for _, f := range files {
		if err := os.Chtimes(filepath.Join(dir, filepath.FromSlash(f)), old, old); err != nil {
			t.Fatalf("%s after the first render: %v", f, err)
		}
	}
	render()
	for _, f := range files {
		if fi, err := os.Stat(filepath.Join(dir, filepath.FromSlash(f))); err != nil || !fi.ModTime().Equal(old) {
			t.Errorf("%s was written again by a render that changed nothing (%v)", f, err)
		}
	}
}

// DGO-627: a linked office's `order` that is not a number — a null, a word — reads as a missing one
// (900), so the sorts that follow never meet a null beside numbers; a number stays as it is.
func TestALinkedOfficesOrderIsANumber(t *testing.T) {
	v, err := yamlish.Unmarshal([]byte(strings.NewReplacer("order: 2.5", "order: null", "order: 260", "order: soon").Replace(remoteShapes)))
	if err != nil {
		t.Fatal(err)
	}
	block, _ := get(v.(*yamlish.Map), "remote").([]any)
	entries, errs, err := planRemote(t.TempDir(), "remote", block)
	if err != nil || len(errs) != 0 {
		t.Fatalf("planRemote: %v %v", err, errs)
	}
	got := map[string]any{}
	for _, e := range entries {
		for _, a := range e.apps {
			got[a.app] = a.order
		}
	}
	want := map[string]any{"bina-ds": int64(1), "drive": int64(900), "browser42": int64(900), "sites": int64(900)}
	for app, w := range want {
		if !pyEqual(got[app], w) {
			t.Errorf("%s: order %#v, want %#v", app, got[app], w)
		}
	}
}

// indent puts a route's `auth` line under its list item ("" stays "").
func indent(line string) string {
	if line == "" {
		return ""
	}
	return "  " + line
}
