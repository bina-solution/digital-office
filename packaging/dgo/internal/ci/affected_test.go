package ci

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
)

// office is a git repository of its own in a temporary folder — never the checkout around the test — with a
// helper that writes files (nil removes one) and commits them.
type office struct {
	t   *testing.T
	dir string
}

func newOffice(t *testing.T) *office {
	t.Helper()
	if _, err := exec.LookPath("git"); err != nil {
		t.Skip("no git here")
	}
	o := &office{t: t, dir: t.TempDir()}
	o.git("init", "-q", "-b", "hp-dgo")
	return o
}

func (o *office) git(args ...string) string {
	o.t.Helper()
	return strings.TrimSpace(o.gitIn("", args...))
}

// gitIn is git with stdin.
func (o *office) gitIn(stdin string, args ...string) string {
	o.t.Helper()
	cmd := exec.Command("git", append([]string{"-C", o.dir, "-c", "user.name=t", "-c", "user.email=t@t.invalid",
		"-c", "commit.gpgsign=false", "-c", "core.hooksPath=", "-c", "core.autocrlf=false"}, args...)...)
	cmd.Stdin = strings.NewReader(stdin)
	out, err := cmd.CombinedOutput()
	if err != nil {
		o.t.Fatalf("git %v: %v\n%s", args, err, out)
	}
	return string(out)
}

// commit writes files (a nil body removes the file) and commits them; the commit's id.
func (o *office) commit(msg string, files map[string]*string) string {
	o.t.Helper()
	for rel, body := range files {
		p := filepath.Join(o.dir, filepath.FromSlash(rel))
		if body == nil {
			if err := os.Remove(p); err != nil {
				o.t.Fatal(err)
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			o.t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(*body), 0o644); err != nil {
			o.t.Fatal(err)
		}
	}
	o.git("add", "-A")
	o.git("commit", "-q", "--allow-empty", "-m", msg)
	return o.git("rev-parse", "HEAD")
}

func s(text string) *string { return &text }

// manifest is an app's app.json.
func manifest(id string) *string { return s(`{"id": "` + id + `"}`) }

// base is the office every case starts from: five apps, a core, and the line's green ref on its first commit.
//
//	mail     — its test reads drive's module whole (apps/drive/…), and a comment names notes
//	drive    — its module imports apitools' code (sys.path on apps/apitools): apitools' change is drive's
//	apitools — reads nothing; its page's script names mail (static/: no path into the checkout)
//	walker   — a test that walks every app's manifest
//	notes    — a module that reads chat's data in pieces (REPO / "apps" / "chat" / …), keys "apps" in a dict
//	chat     — reads nothing
func base(t *testing.T) (*office, string) {
	o := newOffice(t)
	first := o.commit("the office", map[string]*string{
		"platform/manager/reconcile.py": s("# the compiler\n"),
		"README.md":                     s("# the office\n"),
		"apps/mail/app.json":            manifest("mail"),
		"apps/mail/test_send.py": s("import sys\n" +
			"DRIVE = 'apps/drive/app.py'\n" +
			"# see also apps/notes/notes.py\n"),
		"apps/drive/app.json": manifest("drive"),
		"apps/drive/app.py": s("import sys, pathlib\n" +
			"sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / \"apps\" / \"apitools\"))\n" +
			"\"\"\"its OCR is apitools'\"\"\"\n"),
		"apps/apitools/app.json":                  manifest("apitools"),
		"apps/apitools/ocr.py":                    s("def ocr(): pass\n"),
		"apps/apitools/static/app.js":             s("const MAIL = ['apps', 'mail'].join('/');\n"),
		"apps/walker/app.json":                    manifest("walker"),
		"apps/walker/test_manifests.py":           s("import glob, os\nfor f in glob.glob(os.path.join(REPO, \"apps\", \"*\", \"app.json\")):\n    pass\n"),
		"apps/notes/app.json":                     manifest("notes"),
		"apps/notes/notes.py":                     s("REPO = None\nDATA = REPO / \"apps\" / \"chat\" / \"rooms.json\"\nseen = state.get(\"apps\") or {}\n"),
		"apps/chat/app.json":                      manifest("chat"),
		"apps/chat/rooms.json":                    s("[]\n"),
		"context/private/research/ci/affected.md": s("# notes\n"),
		"issues/a-defect.yaml":                    s("title: x\n"),
		"apps/_template-wrapped/README.md":        s("# a folder that is no app\n"),
	})
	o.git("update-ref", "refs/green/dgo-stable", first)
	return o, first
}

func compute(t *testing.T, o *office, given string) *Affected {
	t.Helper()
	git := RealGit(o.dir)
	sha, from := Base(git, given)
	a, err := Compute(git, sha, from)
	if err != nil {
		t.Fatal(err)
	}
	return a
}

func apps(a *Affected) string { return strings.Join(a.Apps, " ") }

func TestOneAppRunsItselfItsReadersAndTheWalkers(t *testing.T) {
	o, green := base(t)
	o.commit("chat: a room", map[string]*string{"apps/chat/rooms.json": s("[1]\n")})
	a := compute(t, o, "auto")
	if a.All || a.Base != green || a.BaseFrom != "green" {
		t.Fatalf("all=%v base=%s from=%s, want a narrowed answer from green %s: %s", a.All, a.Base, a.BaseFrom, green, a.Reason)
	}
	// chat changed; notes reads chat's data in pieces; walker's test walks every app. mail names notes only in a
	// comment, and nobody imports notes' module through a line that runs it: mail stays out.
	if got, want := apps(a), "chat notes walker"; got != want {
		t.Fatalf("apps %q, want %q — because %v", got, want, a.Because)
	}
	if !strings.Contains(a.Because["notes"], "apps/notes/notes.py") || !strings.Contains(a.Because["walker"], "walks every app") {
		t.Fatalf("because %v", a.Because)
	}
}

func TestAnImportedAppCarriesItsChangeOn(t *testing.T) {
	o, _ := base(t)
	o.commit("apitools: faster OCR", map[string]*string{"apps/apitools/ocr.py": s("def ocr(): return 1\n")})
	a := compute(t, o, "auto")
	// drive's module puts apitools on sys.path: drive's code changed with it, so mail — whose test reads drive —
	// runs too (that apitools' page, which names mail, adds no edge is TestGraphOfTheOffice's to hold).
	if got, want := apps(a), "apitools drive mail walker"; got != want {
		t.Fatalf("apps %q, want %q — because %v", got, want, a.Because)
	}
	if !strings.Contains(a.Because["drive"], "its module apps/drive/app.py") ||
		!strings.Contains(a.Because["mail"], "apps/mail/test_send.py reaches into apps/drive/") {
		t.Fatalf("because %v", a.Because)
	}
}

func TestTheCoreRunsEverything(t *testing.T) {
	for name, files := range map[string]map[string]*string{
		"the compiler":                  {"platform/manager/reconcile.py": s("# changed\n")},
		"a file at the root":            {"README.md": s("# changed\n")},
		"a folder under apps/ no app":   {"apps/_template-wrapped/README.md": s("# changed\n")},
		"an app and the core, together": {"apps/chat/rooms.json": s("[2]\n"), "scripts/lib.sh": s("x=1\n")},
	} {
		t.Run(name, func(t *testing.T) {
			o, _ := base(t)
			o.commit("a change", files)
			a := compute(t, o, "auto")
			if !a.All || apps(a) != "apitools chat drive mail notes walker" || !strings.Contains(a.Reason, "the core changed") {
				t.Fatalf("all=%v apps=%q reason=%q core=%v", a.All, apps(a), a.Reason, a.Core)
			}
		})
	}
}

func TestInertPathsRunNothing(t *testing.T) {
	o, _ := base(t)
	o.commit("notes and a defect", map[string]*string{
		"context/private/research/ci/affected.md": s("# more\n"),
		"issues/a-defect.yaml":                    s("title: y\n"),
		"context/private/reports/ci.md":           s("# a report\n"),
	})
	a := compute(t, o, "auto")
	if a.All || len(a.Apps) != 0 || a.Inert != 3 || a.Files != 3 {
		t.Fatalf("all=%v apps=%q inert=%d files=%d: %s", a.All, apps(a), a.Inert, a.Files, a.Reason)
	}
}

func TestARemovedAppsReadersStillRun(t *testing.T) {
	o, _ := base(t)
	o.commit("chat: retired", map[string]*string{"apps/chat/app.json": nil, "apps/chat/rooms.json": nil})
	a := compute(t, o, "auto")
	// chat has no suites left; notes still reaches into apps/chat/ (now missing), and the walker walks the rest
	if got, want := apps(a), "notes walker"; got != want {
		t.Fatalf("apps %q, want %q — because %v", got, want, a.Because)
	}
}

func TestANewAppRunsItself(t *testing.T) {
	o, _ := base(t)
	o.commit("calendar: a new app", map[string]*string{"apps/calendar/app.json": manifest("calendar"),
		"apps/calendar/test_calendar.py": s("def test(): pass\n")})
	a := compute(t, o, "auto")
	if got, want := apps(a), "calendar walker"; got != want {
		t.Fatalf("apps %q, want %q — because %v", got, want, a.Because)
	}
}

func TestTheBase(t *testing.T) {
	t.Run("a green ref that is no ancestor is still the base: what differs from a proven tree runs", func(t *testing.T) {
		o, first := base(t)
		o.git("checkout", "-q", "-b", "elsewhere", first)
		other := o.commit("the line's own work", map[string]*string{"apps/mail/x.py": s("x = 1\n")})
		o.git("update-ref", "refs/green/dgo-stable", other)
		o.git("checkout", "-q", "hp-dgo")
		o.commit("chat", map[string]*string{"apps/chat/rooms.json": s("[3]\n")})
		a := compute(t, o, "auto")
		// mail differs from the green (the line's x.py, which this branch has not), chat by this branch's change
		if a.BaseFrom != "green" || a.Base != other || a.All || apps(a) != "chat mail notes walker" {
			t.Fatalf("from=%s base=%s all=%v apps=%q, want green %s", a.BaseFrom, a.Base, a.All, apps(a), other)
		}
	})
	t.Run("a branch the line already took, and no green: everything, never a merge-base that is HEAD", func(t *testing.T) {
		o, _ := base(t)
		o.commit("chat", map[string]*string{"apps/chat/rooms.json": s("[3]\n")})
		o.git("branch", "dgo-stable", "HEAD")
		o.git("update-ref", "-d", "refs/green/dgo-stable")
		a := compute(t, o, "auto")
		if !a.All || a.BaseFrom != "none" || len(a.Apps) != 6 || !strings.Contains(a.Reason, "nothing to measure from") {
			t.Fatalf("all=%v from=%s apps=%q: %s", a.All, a.BaseFrom, apps(a), a.Reason)
		}
	})
	t.Run("nothing to measure from: everything", func(t *testing.T) {
		o, _ := base(t)
		o.git("update-ref", "-d", "refs/green/dgo-stable")
		a := compute(t, o, "auto")
		if !a.All || a.BaseFrom != "none" || len(a.Apps) != 6 || !strings.Contains(a.Reason, "nothing to measure from") {
			t.Fatalf("all=%v from=%s apps=%q: %s", a.All, a.BaseFrom, apps(a), a.Reason)
		}
	})
	t.Run("an empty base (no green fetched): everything, never a local green", func(t *testing.T) {
		o, _ := base(t) // the fixture HAS a local green: it must not be read
		a := compute(t, o, "")
		if !a.All || a.BaseFrom != "empty" || !strings.Contains(a.Reason, "no base was given") {
			t.Fatalf("all=%v from=%s: %s", a.All, a.BaseFrom, a.Reason)
		}
	})
	t.Run("a given base this checkout does not have: everything", func(t *testing.T) {
		o, _ := base(t)
		a := compute(t, o, "0123456789abcdef0123456789abcdef01234567")
		if !a.All || a.BaseFrom != "missing" || !strings.Contains(a.Reason, "not a commit in this checkout") {
			t.Fatalf("all=%v from=%s: %s", a.All, a.BaseFrom, a.Reason)
		}
	})
	t.Run("a given base", func(t *testing.T) {
		o, first := base(t)
		o.commit("chat", map[string]*string{"apps/chat/rooms.json": s("[4]\n")})
		a := compute(t, o, first)
		if a.BaseFrom != "given" || a.Base != first || apps(a) != "chat notes walker" {
			t.Fatalf("from=%s base=%s apps=%q", a.BaseFrom, a.Base, apps(a))
		}
	})
}

func TestPastMaxFilesEverythingRuns(t *testing.T) {
	o, _ := base(t)
	files := map[string]*string{}
	for i := 0; i <= MaxFiles; i++ {
		files[fmt.Sprintf("apps/chat/rooms/%03d.json", i)] = s("[]\n")
	}
	o.commit("chat: many rooms", files)
	a := compute(t, o, "auto")
	if !a.All || a.Files != MaxFiles+1 || !strings.Contains(a.Reason, "past the 400") {
		t.Fatalf("all=%v files=%d: %s", a.All, a.Files, a.Reason)
	}
}

// A git that cannot answer is everything, never nothing.
func TestAGitThatCannotAnswerRunsEverything(t *testing.T) {
	o, green := base(t)
	head := o.commit("chat", map[string]*string{"apps/chat/rooms.json": s("[5]\n")})
	real := RealGit(o.dir)
	for _, failing := range []string{"diff", "grep"} {
		t.Run(failing, func(t *testing.T) {
			git := func(args ...string) ([]byte, error) {
				if args[0] == failing {
					return nil, errors.New("git " + failing + ": the disk is gone")
				}
				return real(args...)
			}
			a, err := Compute(git, green, "green")
			if err != nil {
				t.Fatal(err)
			}
			if !a.All || a.Head != head || len(a.Apps) != 6 || !strings.Contains(a.Reason, "the disk is gone") {
				t.Fatalf("all=%v apps=%q: %s", a.All, apps(a), a.Reason)
			}
		})
	}
}

func TestGraphOfTheOffice(t *testing.T) {
	o, _ := base(t)
	git := RealGit(o.dir)
	ids, err := AppsAt(git, "HEAD")
	if err != nil {
		t.Fatal(err)
	}
	targets := map[string]bool{}
	for _, id := range ids {
		targets[id] = true
	}
	g, err := ReadGraph(git, "HEAD", ids, targets)
	if err != nil {
		t.Fatal(err)
	}
	reads := map[string][]string{}
	for owner, m := range g.Reads {
		for id := range m {
			reads[owner] = append(reads[owner], id)
		}
		sort.Strings(reads[owner])
	}
	want := map[string][]string{"mail": {"drive"}, "drive": {"apitools"}, "notes": {"chat"}}
	if !reflect.DeepEqual(reads, want) {
		t.Errorf("reads %v, want %v", reads, want)
	}
	if !reflect.DeepEqual(g.Imports, map[string]map[string]string{"drive": {"apitools": "apps/drive/app.py"}}) {
		t.Errorf("imports %v", g.Imports)
	}
	if !reflect.DeepEqual(g.Everyone, map[string]string{"walker": "apps/walker/test_manifests.py"}) {
		t.Errorf("everyone %v", g.Everyone)
	}
}

// The second reader's three real cases (2026-11-25): a path built on to an app's id with no "apps" in the file at
// all — os.path.join(dirname(__file__), "..", "..", "computers", "herd.yaml"), join(here,'..','..','indox',…),
// os.path.join(APPS, "drive-local", …) — still reaches into the app.
func TestAPathJoinedWithoutAppsStillReaches(t *testing.T) {
	o, _ := base(t)
	o.commit("mail reads chat's rooms by a joined path", map[string]*string{
		"apps/mail/hooks/rooms": s("#!/usr/bin/env python3\nimport os\nHERE = os.path.dirname(__file__)\n" +
			"ROOMS = os.path.join(HERE, \"..\", \"..\", \"chat\", \"rooms.json\")\n"),
	})
	o.git("update-ref", "refs/green/dgo-stable", "HEAD")
	o.commit("chat: a room", map[string]*string{"apps/chat/rooms.json": s("[7]\n")})
	a := compute(t, o, "auto")
	if got, want := apps(a), "chat mail notes walker"; got != want {
		t.Fatalf("apps %q, want %q — because %v", got, want, a.Because)
	}
}

// A symbolic link is a blob git grep never reads: a link of mail's into chat makes chat's change mail's.
func TestALinkIntoAnotherAppReaches(t *testing.T) {
	o, _ := base(t)
	blob := strings.TrimSpace(o.gitIn("../../chat/rooms.json", "hash-object", "-w", "--stdin"))
	o.git("update-index", "--add", "--cacheinfo", "120000,"+blob+",apps/mail/data/rooms.json")
	o.git("commit", "-q", "-m", "mail links chat's rooms")
	o.git("update-ref", "refs/green/dgo-stable", "HEAD")
	o.git("reset", "-q", "--hard")
	o.commit("chat: a room", map[string]*string{"apps/chat/rooms.json": s("[8]\n")})
	a := compute(t, o, "auto")
	if got, want := apps(a), "chat mail notes walker"; got != want {
		t.Fatalf("apps %q, want %q — because %v", got, want, a.Because)
	}
}

// What a user's git config may change in git grep's output — a colour code, a line or column number before each line
// — must not change the graph: the flags say it (and a line the reader cannot read stops it: everything runs).
func TestGitConfigCannotNarrowTheGraph(t *testing.T) {
	o, _ := base(t)
	graph := func() *Graph {
		t.Helper()
		git := RealGit(o.dir)
		ids, err := AppsAt(git, "HEAD")
		if err != nil {
			t.Fatal(err)
		}
		targets := map[string]bool{}
		for _, id := range ids {
			targets[id] = true
		}
		g, err := ReadGraph(git, "HEAD", ids, targets)
		if err != nil {
			t.Fatal(err)
		}
		return g
	}
	plain := graph()
	t.Setenv("GIT_CONFIG_COUNT", "4")
	for i, kv := range [][2]string{{"color.grep", "always"}, {"color.ui", "always"}, {"grep.lineNumber", "true"}, {"grep.column", "true"}} {
		t.Setenv(fmt.Sprintf("GIT_CONFIG_KEY_%d", i), kv[0])
		t.Setenv(fmt.Sprintf("GIT_CONFIG_VALUE_%d", i), kv[1])
	}
	if configured := graph(); !reflect.DeepEqual(plain, configured) {
		t.Fatalf("the graph moved with the user's git config:\n plain %+v\n configured %+v", plain, configured)
	}
}

func TestALineGitGrepShapedOtherwiseRunsEverything(t *testing.T) {
	o, green := base(t)
	o.commit("chat", map[string]*string{"apps/chat/rooms.json": s("[9]\n")})
	real := RealGit(o.dir)
	git := func(args ...string) ([]byte, error) {
		if args[0] == "grep" {
			return []byte("apps/notes/notes.py:2:DATA = REPO / \"apps\" / \"chat\"\n"), nil // no rev, no NUL
		}
		return real(args...)
	}
	a, err := Compute(git, green, "green")
	if err != nil {
		t.Fatal(err)
	}
	if !a.All || !strings.Contains(a.Reason, "not shaped") {
		t.Fatalf("all=%v: %s", a.All, a.Reason)
	}
}

func TestPathPart(t *testing.T) {
	// each as partRE matches it: up to 12 characters before the quoted word, at most one after it
	for match, want := range map[string]bool{
		`REPO / "apps" `:          true,
		`join(ROOT, "apps",`:      true,
		`(entry.get("apps")`:      false,
		`o["apps"]`:               false,
		`{"apps":`:                false,
		`for base in ("apps",`:    true,
		`state.setdefault("apps"`: false,
		`REPO / "apps"→`:          true, // a character of three bytes after it is still one character
	} {
		if word, got := pathPart(match); word != "apps" || got != want {
			t.Errorf("pathPart(%q) = %q, %v; want apps, %v", match, word, got, want)
		}
	}
}

func TestCodeLines(t *testing.T) {
	for line, want := range map[string]bool{
		"# see apps/x/y.py": true, "  // apps/x": true, " * apps/x/y.js": true, "*)": false, "*": true,
		"--volume ../x:/y \\": false, "-- a lua comment": true, "x = 'apps/x'": false,
	} {
		if got := isComment(line); got != want {
			t.Errorf("isComment(%q) = %v, want %v", line, got, want)
		}
	}
	if got := codePart(`import x  # apps/y/z.py`, ".py"); got != "import x " {
		t.Errorf("codePart = %q", got)
	}
	if got := codePart(`const u = "http://x"; // apps/y`, ".mjs"); got != `const u = "http://x";` {
		t.Errorf("codePart = %q", got)
	}
	for line, want := range map[string]bool{
		"import os":                                true,
		"from x import y":                          true,
		`sys.path.insert(0, "apps/drive")`:         true,
		`const m = require("../drive/x.js")`:       true,
		`source "$ROOT/apps/n8n/lib.sh"`:           true,
		`"$REPO/apps/n8n/hooks/push" --dry-run`:    true,
		`DRIVE = "apps/drive/app.py"  # its route`: false,
		`"""the OCR is apps/apitools' """`:         false,
	} {
		if got := executesRE.MatchString(line); got != want {
			t.Errorf("executes(%q) = %v, want %v", line, got, want)
		}
	}
}

func TestMainSaysItInJSONAndInWords(t *testing.T) {
	o, _ := base(t)
	o.commit("chat", map[string]*string{"apps/chat/rooms.json": s("[6]\n")})
	var out, errb strings.Builder
	if code := Main(o.dir, []string{"affected", "--json"}, &out, &errb); code != 0 {
		t.Fatalf("exit %d: %s", code, errb.String())
	}
	for _, want := range []string{`"all": false`, `"apps": [`, `"chat"`, `"base_from": "green"`} {
		if !strings.Contains(out.String(), want) {
			t.Errorf("--json lacks %s:\n%s", want, out.String())
		}
	}
	out.Reset()
	if code := Main(o.dir, []string{"affected"}, &out, &errb); code != 0 || !strings.Contains(out.String(), "runs   3 app(s): chat notes walker") {
		t.Errorf("exit %d:\n%s", code, out.String())
	}
	out.Reset()
	if code := Main(o.dir, []string{"graph"}, &out, &errb); code != 0 || !strings.Contains(out.String(), "walker") {
		t.Errorf("graph: exit %d:\n%s", code, out.String())
	}
	out.Reset()
	if code := Main(o.dir, []string{"affected", "--base", "", "--json"}, &out, &errb); code != 0 ||
		!strings.Contains(out.String(), `"all": true`) || !strings.Contains(out.String(), `"base_from": "empty"`) {
		t.Errorf("an empty --base (no green fetched) must run everything, never fall back to a local ref: exit %d:\n%s", code, out.String())
	}
	if code := Main(o.dir, []string{"affected", "--nope"}, &out, &errb); code != 2 {
		t.Errorf("an unknown argument: exit %d", code)
	}
	if code := Main(o.dir, []string{"nope"}, &out, &errb); code != 2 {
		t.Errorf("an unknown verb: exit %d", code)
	}
}
