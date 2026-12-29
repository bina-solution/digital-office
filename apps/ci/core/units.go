package ci

import (
	"fmt"
	"strings"
)

// ONE RULE FOR EVERY KIND OF UNIT (DGO-2582, wci-101 and wci-204): a unit — a Go package, a Python test file — is
// proven unchanged when nothing its record says it read differs between the commit it PASSED on and HEAD. unitChecker
// asks that of one record entry, memoising what changed per commit; the kind of unit adds its own rules for a changed
// path (its module, what its go.mod replaces, the files every run of it depends on, what its children read).

// unitDelta is what differs between a commit and HEAD — or why that cannot be said.
type unitDelta struct {
	paths   []string
	set     map[string]bool
	why     string
	content map[string]bool // the paths whose content alone changed (contentOnly)
}

type unitChecker struct {
	git    Git
	head   string
	deltas map[string]*unitDelta
}

func newUnitChecker(git Git, head string) *unitChecker {
	return &unitChecker{git: git, head: head, deltas: map[string]*unitDelta{}}
}

func (u *unitChecker) since(h string) *unitDelta {
	if d, ok := u.deltas[h]; ok {
		return d
	}
	d := &unitDelta{}
	u.deltas[h] = d
	if _, err := u.git("cat-file", "-e", h+"^{commit}"); err != nil {
		d.why = "the commit it passed on (" + short(h) + ") is not in this checkout"
		return d
	}
	paths, err := Changed(u.git, h, u.head)
	if err == nil {
		d.content, err = contentOnly(u.git, h, u.head)
	}
	switch {
	case err != nil:
		d.why = "git could not say what changed since " + short(h)
	case len(paths) > MaxFiles:
		d.why = fmt.Sprintf("%d paths changed since %s", len(paths), short(h))
	default:
		d.paths, d.set = paths, map[string]bool{}
		for _, p := range paths {
			d.set[p] = true
		}
	}
	return d
}

// reason is why in cannot prove its unit unchanged since the commit it passed on, or "" when it does. also is the
// unit's own rule for one changed path ("" when none applies).
func (u *unitChecker) reason(in *PkgInputs, also func(p string) string) string {
	switch {
	case in == nil:
		return "no record"
	case !fullSHA(in.Head):
		return "its record names no commit it passed on"
	}
	d := u.since(in.Head)
	if d.why != "" {
		return d.why
	}
	for _, p := range d.paths {
		if r := also(p); r != "" {
			return r
		}
	}
	for _, f := range in.Files {
		if d.set[f] {
			return f + " changed"
		}
	}
	for _, a := range in.Absent {
		for _, p := range d.paths {
			if under(p, a) {
				return a + " appeared"
			}
		}
	}
	for _, dir := range in.Dirs {
		moved, err := listingMoved(u.git, in.Head, dir, d.paths)
		if err != nil {
			return "git could not list " + dir
		}
		if moved {
			return "the entries of " + dir + " changed"
		}
	}
	return ""
}

// under is whether p is dir or lies below it ("." is everything).
func under(p, dir string) bool { return dir == "." || p == dir || strings.HasPrefix(p, dir+"/") }

// G72Always are the files every run of G72's tests depends on without a test reading them: the gate that runs them,
// the tracer that records them, and the workflow that installs their Python packages. A change to one runs them all.
var G72Always = []string{"scripts/refactor/plane-tests-lint.py", "scripts/ci/trace/sitecustomize.py",
	".github/workflows/gates-hosted.yml"}

// TestsAffected answers which of G72's test files HEAD must run, by the records of the tests' reads (module "g72", made
// in env): each test measured from the commit it passed on in each record, skipped when ANY proves nothing it read
// changed since. A test no record holds runs — a shell or node test always. all when no record can be used, or when
// every test runs.
func TestsAffected(git Git, tests []string, recs []*GoInputs, env string) (run []string, all bool, why string) {
	var usable []*GoInputs
	for _, rec := range recs {
		if rec != nil && rec.Module == "g72" && len(rec.Packages) > 0 && rec.Env == env {
			usable = append(usable, rec)
		}
	}
	if len(usable) == 0 {
		return nil, true, "no record of what the tests read, made with this Python"
	}
	if len(tests) == 0 {
		return nil, true, "no test was named"
	}
	head, err := git("rev-parse", "HEAD")
	if err != nil {
		return nil, true, "git could not name HEAD (" + err.Error() + ")"
	}
	chk := newUnitChecker(git, strings.TrimSpace(string(head)))
	always := func(p string) string {
		for _, a := range G72Always {
			if p == a {
				return p + " changed (every test depends on it)"
			}
		}
		return ""
	}
	reasons := map[string]string{}
	for _, t := range tests {
		first := ""
		for _, rec := range usable {
			r := chk.reason(rec.Packages[t], always)
			if r == "" {
				first = ""
				break
			}
			if first == "" {
				first = r
			}
		}
		if first != "" {
			run = append(run, t)
			reasons[t] = first
		}
	}
	switch {
	case len(run) == len(tests):
		return nil, true, "every test: " + reasons[run[0]]
	case len(run) == 0:
		return nil, false, fmt.Sprintf("none of the %d tests read anything that changed since it passed", len(tests))
	}
	return run, false, fmt.Sprintf("%d of %d tests run: no record holds them, or something they read changed since they passed",
		len(run), len(tests))
}
