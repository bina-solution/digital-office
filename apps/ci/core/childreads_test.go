package ci

import (
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"
)

// childTree is a checkout with a module "platform/golib" whose compiler package declares child reads, and the git that
// answers for it.
func childTree(t *testing.T) (root string, git Git, commit func(rel, body string) string) {
	t.Helper()
	root = t.TempDir()
	run := func(args ...string) string {
		cmd := exec.Command("git", append([]string{"-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null"}, args...)...)
		cmd.Dir = root
		out, err := cmd.CombinedOutput()
		if err != nil {
			t.Fatalf("git %v: %v\n%s", args, err, out)
		}
		return strings.TrimSpace(string(out))
	}
	run("init", "-q")
	commit = func(rel, body string) string {
		t.Helper()
		p := filepath.Join(root, filepath.FromSlash(rel))
		if body == "" {
			if err := os.Remove(p); err != nil {
				t.Fatal(err)
			}
		} else {
			if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
				t.Fatal(err)
			}
		}
		run("add", "-A")
		run("commit", "-q", "-m", rel)
		return run("rev-parse", "HEAD")
	}
	commit("platform/golib/go.mod", "module x\n")
	commit("platform/golib/compiler/a_test.go", "package compiler\n")
	commit("apps/one/app.json", "{}\n")
	commit("apps/one/style.css", "a{}\n")
	commit("apps/one/deep/tool.py", "pass\n")
	return root, RealGit(root), commit
}

// A child process — cat, ls: no Go — reads one file and lists one folder: those are what is seen, and nothing else.
func TestReadsSinceSeesWhatAChildRead(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("access times are read on Linux alone (atime_other.go)")
	}
	root, git, _ := childTree(t)
	if err := AgeReads(root, git); err != nil {
		t.Skipf("reads do not show on this file system: %v", err)
	}
	before, err := os.Stat(filepath.Join(root, "apps/one/style.css"))
	if err != nil {
		t.Fatal(err)
	}
	if out, err := exec.Command("sh", "-c", `cat "$0/apps/one/app.json" && ls "$0/apps/one"`, root).CombinedOutput(); err != nil {
		t.Fatalf("%v\n%s", err, out)
	}
	files, dirs, index, err := ReadsSince(root, git)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(files, []string{"apps/one/app.json"}) || !reflect.DeepEqual(dirs, []string{"apps/one"}) {
		t.Fatalf("read %v, listed %v", files, dirs)
	}
	if index {
		t.Fatal("git's index was not read, and is said to have been")
	}
	after, err := os.Stat(filepath.Join(root, "apps/one/style.css"))
	if err != nil || !after.ModTime().Equal(before.ModTime()) {
		t.Fatalf("a file's own time moved: %v → %v (%v)", before.ModTime(), after.ModTime(), err)
	}
	if left, _ := filepath.Glob(filepath.Join(root, ".dgo-ci-reads-*")); len(left) > 0 {
		t.Fatalf("the probe was left behind: %v", left)
	}
}

// A second watch sees a module python imported in the first: its bytecode, which spares reading the source, is gone. And
// git asked for the files is a read of its index.
func TestReadsSinceSeesAnImportAgainAndTheIndex(t *testing.T) {
	py, err := exec.LookPath("python3")
	if err != nil || runtime.GOOS != "linux" {
		t.Skip("no python3 here, or no access times")
	}
	root, git, commit := childTree(t)
	commit(".gitignore", "__pycache__/\n")
	commit("apps/one/deep/main.py", "import tool\n")
	for i := range 2 {
		if err := AgeReads(root, git); err != nil {
			t.Skipf("reads do not show on this file system: %v", err)
		}
		cmd := exec.Command(py, filepath.Join(root, "apps/one/deep/main.py"))
		// bytecode written, whatever this run's environment says; the rest of it stays, or a runner's own python does
		// not start (its libpython is found by LD_LIBRARY_PATH)
		cmd.Env = append(os.Environ(), "PYTHONDONTWRITEBYTECODE=", "PYTHONPYCACHEPREFIX=")
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("%v\n%s", err, out)
		}
		if _, err := os.Stat(filepath.Join(root, "apps/one/deep/__pycache__")); err != nil {
			t.Fatalf("python wrote no bytecode, so this proves nothing: %v", err)
		}
		files, _, index, err := ReadsSince(root, git)
		if err != nil {
			t.Fatal(err)
		}
		if want := []string{"apps/one/deep/main.py", "apps/one/deep/tool.py"}; !reflect.DeepEqual(files, want) || index {
			t.Fatalf("watch %d: read %v (index %v), want %v", i+1, files, index, want)
		}
	}
	if err := AgeReads(root, git); err != nil {
		t.Fatal(err)
	}
	if _, err := git("ls-files"); err != nil {
		t.Fatal(err)
	}
	if _, _, index, err := ReadsSince(root, git); err != nil || !index {
		t.Fatalf("git ls-files did not show as a read of the index (%v)", err)
	}
}

// With the children's reads recorded, the compiler runs for what they read or could ask for by name, and not for the
// rest of the trees it declares; with none recorded, every change of those trees runs it, as before.
func TestChildReadsNarrowWhatAPackageDeclares(t *testing.T) {
	const mod = "platform/golib"
	for _, c := range []struct {
		name, path, body string
		seen, runs       bool
		index            bool // a child asked git for the files
	}{
		{"a file no child read", "apps/one/style.css", "b{}\n", true, false, false},
		{"the same, nothing recorded", "apps/one/style.css", "b{}\n", false, true, false},
		{"a file a child read", "apps/one/app.json", "{\"a\":1}\n", true, true, false},
		{"a new file, which a child may ask for by name", "apps/one/deep/new.sh", "x\n", true, true, false},
		{"a file removed", "apps/one/style.css", "", true, true, false},
		{"a new test in a folder no child listed", "apps/one/deep/test_new.py", "x\n", true, false, false},
		{"a new test in a folder a child listed", "apps/one/test_new.py", "x\n", true, true, false},
		{"a new test, and a child asked git for the files", "apps/one/deep/test_new.py", "x\n", true, true, true},
		{"the module itself", "platform/golib/compiler/b.go", "package compiler\n", true, true, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			_, git, commit := childTree(t)
			head, err := git("rev-parse", "HEAD")
			if err != nil {
				t.Fatal(err)
			}
			rec := &GoInputs{Module: mod, Env: "e", Packages: map[string]*PkgInputs{"compiler": {Head: strings.TrimSpace(string(head))}}}
			if c.seen {
				rec.AddChildReads([]string{"apps/one/app.json"}, []string{"apps/one"}, c.index)
			}
			commit(c.path, c.body)
			pkgs, all, why, err := GoAffected(git, mod, []*GoInputs{rec}, "e")
			if err != nil {
				t.Fatal(err)
			}
			if got := all || len(pkgs) > 0; got != c.runs {
				t.Fatalf("runs %v (%s), want %v", got, why, c.runs)
			}
		})
	}
	// a mode change is no change of content, and a watch that saw nothing is no watch
	root, git, commit := childTree(t)
	head, _ := git("rev-parse", "HEAD")
	rec := &GoInputs{Module: mod, Env: "e", Packages: map[string]*PkgInputs{"compiler": {Head: strings.TrimSpace(string(head))}}}
	rec.AddChildReads(nil, []string{"apps"}, false)
	if rec.Packages["compiler"].ChildrenSeen {
		t.Fatal("a watch that saw no file read was taken for one")
	}
	rec.AddChildReads([]string{"apps/one/app.json"}, nil, false)
	if err := os.Chmod(filepath.Join(root, "apps/one/deep/tool.py"), 0o755); err != nil {
		t.Fatal(err)
	}
	commit("apps/one/style.css", "c{}\n")
	if runtime.GOOS != "windows" {
		if pkgs, all, _, _ := GoAffected(git, mod, []*GoInputs{rec}, "e"); !all && len(pkgs) == 0 {
			t.Fatal("a file made executable did not run the package that may look at modes")
		}
	}
}

// A package with no child reads declared is left as its action log has it.
func TestChildReadsAreOnlyTheDeclaringPackages(t *testing.T) {
	rec := &GoInputs{Module: "platform/golib", Packages: map[string]*PkgInputs{"compiler": {}, "yamlish": {Files: []string{"a"}}}}
	rec.AddChildReads([]string{"b"}, []string{"."}, false)
	if got := rec.Packages["yamlish"]; got.ChildrenSeen || !reflect.DeepEqual(got.Files, []string{"a"}) {
		t.Fatalf("yamlish: %+v", got)
	}
	if got := ChildPackages("platform/golib"); !reflect.DeepEqual(got, []string{"./compiler"}) {
		t.Fatalf("the module's child packages: %v", got)
	}
}
