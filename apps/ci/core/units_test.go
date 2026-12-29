package ci

import (
	"strings"
	"testing"
)

// g72Office is a repository with three app test files and a record of a run on its first commit: chat's test reads
// n8n's blueprint; drive's walks apps/ (a listing); notes' reads only itself. sh's is a shell test: never recorded.
func g72Office(t *testing.T) (*office, *GoInputs, []string) {
	o := newOffice(t)
	head := o.commit("tests", map[string]*string{
		"apps/chat/tests/test_send.py":         s("import json\n"),
		"apps/n8n/blueprint.yml":               s("workflows: []\n"),
		"apps/drive/test_engines.py":           s("import os\n"),
		"apps/drive/engines.py":                s("X = 1\n"),
		"apps/notes/test_notes.py":             s("pass\n"),
		"apps/notes/test_shell.sh":             s("true\n"),
		"apps/one/app.json":                    s("{}\n"),
		"scripts/refactor/plane-tests-lint.py": s("# G72\n"),
	})
	rec := &GoInputs{Module: "g72", Head: head, Packages: map[string]*PkgInputs{
		"apps/chat/tests/test_send.py": {Head: head, Files: []string{"apps/chat/tests/test_send.py", "apps/n8n/blueprint.yml"}},
		"apps/drive/test_engines.py":   {Head: head, Files: []string{"apps/drive/test_engines.py", "apps/drive/engines.py"}, Dirs: []string{"apps"}},
		"apps/notes/test_notes.py":     {Head: head, Files: []string{"apps/notes/test_notes.py"}},
	}}
	tests := []string{"apps/chat/tests/test_send.py", "apps/drive/test_engines.py", "apps/notes/test_notes.py", "apps/notes/test_shell.sh"}
	return o, rec, tests
}

func testsRun(t *testing.T, o *office, tests []string, recs ...*GoInputs) string {
	t.Helper()
	run, all, why := TestsAffected(RealGit(o.dir), tests, recs, "")
	if all {
		return "all — " + why
	}
	return strings.Join(run, " ")
}

func TestTestsAffectedRunsWhatReadTheChange(t *testing.T) {
	for _, c := range []struct {
		name  string
		files map[string]*string
		want  string
	}{
		// the shell test has no record: it always runs
		{"another app's file a test reads", map[string]*string{"apps/n8n/blueprint.yml": s("workflows: [1]\n")}, "apps/chat/tests/test_send.py apps/notes/test_shell.sh"},
		{"a module a test imports", map[string]*string{"apps/drive/engines.py": s("X = 2\n")}, "apps/drive/test_engines.py apps/notes/test_shell.sh"},
		{"an app added to a folder a test lists", map[string]*string{"apps/two/app.json": s("{}\n")}, "apps/drive/test_engines.py apps/notes/test_shell.sh"},
		{"the test file itself", map[string]*string{"apps/notes/test_notes.py": s("pass  # changed\n")}, "apps/notes/test_notes.py apps/notes/test_shell.sh"},
		{"a file no test reads", map[string]*string{"apps/one/app.json": s(`{"x":1}` + "\n")}, "apps/notes/test_shell.sh"},
		{"the gate that runs them", map[string]*string{"scripts/refactor/plane-tests-lint.py": s("# G72, changed\n")}, "all"},
	} {
		t.Run(c.name, func(t *testing.T) {
			o, rec, tests := g72Office(t)
			o.commit(c.name, c.files)
			got := testsRun(t, o, tests, rec)
			if c.want == "all" && strings.HasPrefix(got, "all — ") {
				return
			}
			if got != c.want {
				t.Fatalf("%q, want %q", got, c.want)
			}
		})
	}
}

func TestTestsAffectedFailsClosed(t *testing.T) {
	o, rec, tests := g72Office(t)
	o.commit("n8n", map[string]*string{"apps/n8n/blueprint.yml": s("workflows: [2]\n")})
	git := RealGit(o.dir)
	if _, all, why := TestsAffected(git, tests, nil, ""); !all || !strings.Contains(why, "no record") {
		t.Errorf("no record: all=%v %s", all, why)
	}
	if _, all, _ := TestsAffected(git, tests, []*GoInputs{rec}, "Python 3.13.0"); !all {
		t.Error("a record of another Python was used")
	}
	goRec := &GoInputs{Module: "packaging/dgo", Packages: rec.Packages}
	if _, all, _ := TestsAffected(git, tests, []*GoInputs{goRec}, ""); !all {
		t.Error("a Go module's record was read as the tests'")
	}
	if _, all, _ := TestsAffected(git, nil, []*GoInputs{rec}, ""); !all {
		t.Error("no test named must run everything")
	}
}
