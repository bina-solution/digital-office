package ci

import (
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

// The action log of one test binary, as the testing package writes it, turned into a package's inputs: files read,
// folders listed (the checkout's root among them), paths asked for that are not there — what lies outside the
// checkout left out, relative paths resolved from the folder the binary ran in, a chdir followed — at the run's head.
func TestRecordGoInputsReadsTheActionLog(t *testing.T) {
	root, logs := t.TempDir(), t.TempDir()
	put := func(rel, body string) {
		p := filepath.Join(root, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	put("mod/a/a_test.go", "package a\n")
	put("data/x.txt", "x\n")
	put("apps/one/app.json", "{}\n")
	pkg := filepath.Join(root, "mod", "a")
	elsewhere := t.TempDir()
	log := strings.Join([]string{
		"# test log",
		"open " + filepath.Join(root, "data", "x.txt"),
		"stat " + filepath.Join(root, "mod", "a", "platform", "manager", "reconcile.py"), // the walk up: not there
		"open " + filepath.Join(root, "apps"),                                            // listed
		"open " + root,                                                                   // the root itself, walked
		"open " + filepath.Join(elsewhere, "tree", "copy.txt"),                           // a temporary tree: outside
		"getenv HOME",
		"chdir ../..",
		"open apps/one/app.json", // relative to the chdir: root/apps/one/app.json
		"",
	}, "\n")
	if err := os.WriteFile(filepath.Join(logs, "a.test-1.log"), []byte(log), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(logs, "a.test-1.cwd"), []byte(pkg+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	rec, err := RecordGoInputs(root, "mod", "abc", logs)
	if err != nil {
		t.Fatal(err)
	}
	want := &PkgInputs{Head: "abc", Files: []string{"apps/one/app.json", "data/x.txt"}, Dirs: []string{".", "apps"},
		Absent: []string{"mod/a/platform/manager/reconcile.py"}}
	if got := rec.Packages["a"]; !reflect.DeepEqual(got, want) || rec.Module != "mod" || rec.Head != "abc" {
		t.Fatalf("record %+v, package a %+v; want %+v", rec, got, want)
	}
	// a log with no folder beside it cannot be placed: an error, never a guess
	if err := os.Remove(filepath.Join(logs, "a.test-1.cwd")); err != nil {
		t.Fatal(err)
	}
	if _, err := RecordGoInputs(root, "mod", "abc", logs); err == nil {
		t.Fatal("a log without its folder was read")
	}
}

// goOffice is a repository with a Go module of three tested packages — the root, a, b — and the record of a run on
// its first commit: a reads data/x.txt and walks the checkout's root; b lists apps/ and apps/one/, reads
// apps/one/app.json, and asked for platform/overrides, which was not there; the root package reads nothing.
func goOffice(t *testing.T) (*office, *GoInputs) {
	o := newOffice(t)
	head := o.commit("a module", map[string]*string{
		"mod/go.mod":             s("module example.invalid/mod\n\nreplace example.invalid/dep => ../dep\n"),
		"mod/root_test.go":       s("package mod\n"),
		"mod/a/a.go":             s("package a\n"),
		"mod/a/a_test.go":        s("package a\n"),
		"mod/b/b_test.go":        s("package b\n"),
		"mod/testdata/x_test.go": s("package x\n"), // never a package of `go test ./...`
		"mod/_old/y_test.go":     s("package y\n"),
		"dep/dep.go":             s("package dep\n"),
		"data/x.txt":             s("x\n"),
		"apps/one/app.json":      s("{}\n"),
		"apps/one/page.js":       s("1\n"),
		"README.md":              s("# office\n"),
	})
	rec := &GoInputs{Module: "mod", Head: head, Packages: map[string]*PkgInputs{
		".": {Head: head, Files: []string{}, Dirs: []string{}},
		"a": {Head: head, Files: []string{"data/x.txt"}, Dirs: []string{"."}},
		"b": {Head: head, Files: []string{"apps/one/app.json"}, Dirs: []string{"apps", "apps/one"}, Absent: []string{"platform/overrides"}},
	}}
	return o, rec
}

func affected(t *testing.T, o *office, recs ...*GoInputs) string {
	t.Helper()
	pkgs, all, why, err := GoAffected(RealGit(o.dir), "mod", recs, "")
	if err != nil {
		t.Fatal(err)
	}
	if all {
		return "all — " + why
	}
	return strings.Join(pkgs, " ")
}

func TestGoAffectedRunsWhatReadTheChange(t *testing.T) {
	for _, c := range []struct {
		name  string
		files map[string]*string
		want  string // the packages, "all…", or "" for none
	}{
		{"a file a reads", map[string]*string{"data/x.txt": s("y\n")}, "./a"},
		{"a file below a listed folder, its entries unchanged", map[string]*string{"apps/one/page.js": s("2\n")}, ""},
		{"an app added to a listed folder", map[string]*string{"apps/two/app.json": s("{}\n")}, "./b"},
		{"a path b asked for, now a folder with a file", map[string]*string{"platform/overrides/x.yaml": s("x: 1\n")}, "./a ./b"}, // a's root listing too
		{"a new file at the checkout's root (a walks it)", map[string]*string{"new.yaml": s("x: 1\n")}, "./a"},
		{"a file at the root nobody reads, the root's entries unchanged", map[string]*string{"README.md": s("# changed\n")}, ""},
		{"the module's Go code", map[string]*string{"mod/a/a.go": s("package a // changed\n")}, "all"},
		{"a file of the module that is no Go code (testdata, an embedded page)", map[string]*string{"mod/testdata/x_test.go": s("package x // changed\n")}, "all"},
		{"a module its go.mod replaces", map[string]*string{"dep/dep.go": s("package dep // changed\n")}, "all"},
		{"the workflow every run depends on", map[string]*string{".github/workflows/go-test.yml": s("on: push\n")}, "all"},
	} {
		t.Run(c.name, func(t *testing.T) {
			o, rec := goOffice(t)
			o.commit(c.name, c.files)
			got := affected(t, o, rec)
			if c.want == "all" && strings.HasPrefix(got, "all — ") {
				return
			}
			if got != c.want {
				t.Fatalf("%q, want %q", got, c.want)
			}
		})
	}
}

// A listed folder whose entry changed kind or mode under the same name: its entries changed.
func TestGoAffectedSeesAModeChangeInAListedFolder(t *testing.T) {
	o, rec := goOffice(t)
	o.git("update-index", "--chmod=+x", "apps/one/page.js")
	o.git("commit", "-q", "-m", "page.js executable")
	if got := affected(t, o, rec); got != "./b" {
		t.Fatalf("%q, want ./b", got)
	}
}

// Each package is measured from the commit IT passed on — on any branch: a package recorded after a change is not
// run for that change again; one whose commit this checkout lacks runs.
func TestGoAffectedMeasuresEachPackageFromItsOwnHead(t *testing.T) {
	o, rec := goOffice(t)
	later := o.commit("b's app changed, and b passed on it", map[string]*string{"apps/one/app.json": s(`{"v":2}` + "\n")})
	rec.Packages["b"].Head = later
	if got := affected(t, o, rec); got != "" {
		t.Fatalf("%q, want nothing: b passed on this very change", got)
	}
	rec.Packages["a"].Head = "0123456789abcdef0123456789abcdef01234567"
	if got := affected(t, o, rec); got != "./a" {
		t.Fatalf("%q, want ./a: the commit a passed on is not here", got)
	}
	// on another branch: a passed there on a tree that differs from HEAD only where a reads nothing
	o.git("checkout", "-q", "-b", "elsewhere")
	there := o.commit("another office's own work", map[string]*string{"apps/one/page.js": s("3\n")})
	o.git("checkout", "-q", "hp-dgo")
	rec.Packages["a"].Head = there
	if got := affected(t, o, rec); got != "" {
		t.Fatalf("%q, want nothing: a's inputs are the same here as where it passed", got)
	}
}

func TestGoAffectedFailsClosed(t *testing.T) {
	o, rec := goOffice(t)
	o.commit("data", map[string]*string{"data/x.txt": s("z\n")})
	git := RealGit(o.dir)
	if _, all, why, _ := GoAffected(git, "mod", nil, ""); !all || !strings.Contains(why, "no record") {
		t.Errorf("no record: all=%v %s", all, why)
	}
	other := &GoInputs{Module: "elsewhere", Packages: rec.Packages}
	if _, all, _, _ := GoAffected(git, "mod", []*GoInputs{other}, ""); !all {
		t.Error("another module's record was read as this one's")
	}
	// a record made with another Go or Python proves nothing about this one
	if _, all, why, _ := GoAffected(git, "mod", []*GoInputs{rec}, "go1.23.0 | Python 3.12.9"); !all || !strings.Contains(why, "this Go and Python") {
		t.Errorf("another environment's record was used: all=%v %s", all, why)
	}
	// a head that is no full commit name moves under the record: its package runs
	rec.Packages["."].Head = "HEAD"
	if got := affected(t, o, rec); got != "./a ." && got != ". ./a" {
		t.Errorf("%q, want the root package run with ./a", got)
	}
	rec.Packages["."].Head = rec.Packages["a"].Head
	delete(rec.Packages, "b") // a tested package the record lacks runs
	if got := affected(t, o, rec); got != "./a ./b" {
		t.Errorf("%q, want ./a ./b", got)
	}
	rec.Packages["b"] = &PkgInputs{Files: []string{}} // a record with no head runs
	if got := affected(t, o, rec); got != "./a ./b" {
		t.Errorf("%q, want ./a ./b", got)
	}
}

// One record per branch, each sound on its own: a package is skipped when ANY of them proves nothing it read changed
// since it passed — here the other branch's, made on a tree nearer HEAD's.
func TestGoAffectedTakesAnyRecordThatProvesIt(t *testing.T) {
	o, here := goOffice(t)
	later := o.commit("a's data changed, and a passed on it on another branch", map[string]*string{"data/x.txt": s("w\n")})
	there := &GoInputs{Module: "mod", Packages: map[string]*PkgInputs{
		"a": {Head: later, Files: []string{"data/x.txt"}, Dirs: []string{"."}},
	}}
	if got := affected(t, o, here); got != "./a" {
		t.Fatalf("this branch's record alone: %q, want ./a", got)
	}
	if got := affected(t, o, here, there); got != "" {
		t.Fatalf("with the other branch's record too: %q, want nothing — a passed on this very data", got)
	}
}

// A module with no test package left at HEAD runs: `go test` says what is wrong, never a quiet skip.
func TestGoAffectedRunsAModuleWithNoTestPackage(t *testing.T) {
	o, rec := goOffice(t)
	o.git("rm", "-q", "-r", "mod")
	o.git("commit", "-q", "-m", "the module is gone")
	if got := affected(t, o, rec); !strings.HasPrefix(got, "all — no test package") {
		t.Fatalf("%q, want all", got)
	}
}

// What a package's tests read only through a child process is declared (Extra): a change there runs it.
func TestGoAffectedReadsTheDeclaredExtras(t *testing.T) {
	o, rec := goOffice(t)
	head := o.commit("a script the root package's child runs", map[string]*string{"scripts/ci-env.sh": s("x=1\n")})
	for _, in := range rec.Packages {
		in.Head = head // every package passed with the script there: the root's entries do not move below
	}
	o.commit("the script changed", map[string]*string{"scripts/ci-env.sh": s("x=2\n")})
	Extra["mod"] = map[string][]string{".": {"scripts/"}}
	defer delete(Extra, "mod")
	if got := affected(t, o, rec); got != "." {
		t.Fatalf("%q, want .", got)
	}
}

func TestMergeKeepsWhatThisRunDidNotTest(t *testing.T) {
	one, two := strings.Repeat("1", 40), strings.Repeat("2", 40)
	old := &GoInputs{Module: "m", Head: one, Packages: map[string]*PkgInputs{"a": {Head: one, Files: []string{"x"}}, "b": {Head: one, Files: []string{"y"}}}}
	newer := &GoInputs{Module: "m", Head: two, Packages: map[string]*PkgInputs{"a": {Head: two, Files: []string{"z"}}}}
	got := Merge(old, newer)
	if got.Head != two || got.Packages["a"].Files[0] != "z" || got.Packages["a"].Head != two ||
		got.Packages["b"].Files[0] != "y" || got.Packages["b"].Head != one {
		t.Fatalf("%+v", got)
	}
	if Merge(&GoInputs{Module: "other"}, newer) != newer {
		t.Fatal("another module's record was merged in")
	}
	if Merge(&GoInputs{Module: "m", Env: "go1.21", Packages: old.Packages}, newer) != newer {
		t.Fatal("a record of another Go or Python was merged in")
	}
	// the commits to fetch: full names only, each once, across the records given
	odd := &GoInputs{Module: "m", Packages: map[string]*PkgInputs{"c": {Head: "HEAD"}, "d": {Head: one}}}
	if h := Heads(got, odd); !reflect.DeepEqual(h, []string{one, two}) {
		t.Fatalf("heads %v", h)
	}
}
