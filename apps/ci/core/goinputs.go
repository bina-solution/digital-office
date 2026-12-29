package ci

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

// THE GO TRACK'S INPUTS, RECORDED (ci-wheel.yaml wci-101, DGO-2582). Which Go packages a change must test is not
// written by hand: the Go test framework itself logs every file a test process opens or stats — the action log `go
// test` keeps for its own test cache (-test.testlogfile: «open <path>», «stat <path>», «chdir <dir>», «getenv <name>»)
// — so a run of the tests under a wrapper that hands each test binary a log of its own records, per package, what it
// really read of the checkout. Kept per package, beside the commit it passed on (Head):
//
//   - Files: read — the package runs when one of them differs;
//   - Dirs: opened, so listed (a Glob, a ReadDir, a WalkDir — each folder it visits; "." is the checkout's root) — it
//     runs when the entries of one differ (a name, a mode, a type: an app added, a file become a folder), never on a
//     change of content below (generatorTree globs apps/*/app.json: apps/ is listed, and each manifest is a file);
//   - Absent: asked for and not there (the walk up to the checkout's root) — it runs when one appears, as a file or as
//     a folder with anything in it.
//
// THE RULE that makes skipping sound: a package is skipped only when nothing it read differs between the commit it
// PASSED on (its own Head) and HEAD — whatever branch that commit is on — so the verdict it had there is the verdict it
// would have here. Not the line's green: green moves without the Go tests whenever the proof's hand-kept list did not
// name a change (the second reader, 2026-11-25), so "unchanged since green" is not "passed". A package also runs when
// anything under its module's folder differs (embedded files, testdata a child reads, go.mod), or under a folder its
// go.mod replaces a module with (platform-base/updates/core/trust), or a file every run depends on (Always: the workflow, the oracles'
// Python pins). What only a test's CHILD process reads (bash on scripts/ci-env.sh, python on reconcile.py, catalog.py,
// the console) no action log sees: it is declared beside the package (Extra), widely. A package with no record, a
// record with no head, a head this checkout cannot reach: it runs. Fail-closed, as the rest of this package.

// GoInputs is one module's record: per package (its folder, relative to the module), what its tests read.
type GoInputs struct {
	Module   string                `json:"module"`   // the module's folder, relative to the checkout
	Head     string                `json:"head"`     // the commit of the run that wrote the record last
	Env      string                `json:"env"`      // the Go and Python the verdicts were had with (go version; python3 -VV)
	Packages map[string]*PkgInputs `json:"packages"` // package folder ("." or "android/machine") → inputs
}

// PkgInputs is what one package's tests read of the checkout on the commit they passed on, repository-relative and
// sorted.
type PkgInputs struct {
	Head   string   `json:"head"` // the commit the package's tests passed on, reading what follows
	Files  []string `json:"files"`
	Dirs   []string `json:"dirs"`
	Absent []string `json:"absent,omitempty"`
	// ChildrenSeen: Files and Dirs hold what the tests' child processes read too (childreads.go)
	ChildrenSeen bool `json:"children_seen,omitempty"`
	IndexRead    bool `json:"index_read,omitempty"` // …and one of them read git's index, which names every file
}

// Always are the files every Go test run depends on without reading them: the workflow (the Go and Python versions,
// the flags, the oracles' environment) and the Python packages the oracles run under. A change to one runs everything.
var Always = []string{".github/workflows/go-test.yml", "platform-base/console/requirements.txt"}

// Extra are the inputs a package's tests read only through a child process — which the action log cannot see —
// declared here, by package folder within its module, WIDELY: a package that runs reconcile.py, catalog.py, the
// console or app-management on the real checkout runs on any change of the trees those read, until the children's
// reads are recorded too (ci-wheel.yaml wci-101). Each was read off the tests: the engine's oracle_test.go runs bash on
// scripts/ci-env.sh and quotes dgo.cmd, debian-install.sh, packaging/macos and two context/dgo documents; the
// compiler's validate, enabled-apps and read-verb tests run reconcile.py over the checkout; store's oracle runs
// catalog.py over the tree, and store and installer build packaging/relsign (with platform-base/updates/core/trust) and run it.
var Extra = map[string]map[string][]string{
	"platform-base/containers": {
		"core": {"scripts/lib.sh", "scripts/ci-env.sh", "bbox", "dgo", "bbox.cmd", "dgo.cmd", "debian-install.sh",
			".env.ex", "packaging/macos/", "context/dgo/healthy-baseline.md", "context/dgo/running-on-wsl.md"},
	},
	"platform-base/updates/core": {
		"store": {"apps/", "platform-base/", "platform/", "scripts/", "packaging/relsign/"},
	},
	"platform/golib": {
		"compiler": {"apps/", "platform-base/", "platform/", "scripts/", "compose.yml", "platform.state.yaml", "platform.state.default.yaml", "platform.state.core.yaml", ".env.ex"},
	},
	"platform-base/console/core":        {".": {"platform-base/", "platform/", "apps/"}},
	"platform-base/app-management/core": {".": {"platform-base/", "platform/", "apps/"}},
	"packaging/installer": {
		".": {"packaging/relsign/", "platform-base/updates/core/trust/"},
	},
}

// RecordGoInputs reads the action logs a wrapped `go test` left in logs — <name>.log beside <name>.cwd, the folder the
// test binary ran in — into the module's record, each package's at head. root is the checkout; module its folder.
func RecordGoInputs(root, module, head, logs string) (*GoInputs, error) {
	entries, err := os.ReadDir(logs)
	if err != nil {
		return nil, err
	}
	rec := &GoInputs{Module: module, Head: head, Packages: map[string]*PkgInputs{}}
	absRoot, err := filepath.Abs(root)
	if err != nil {
		return nil, err
	}
	modDir := filepath.Join(absRoot, filepath.FromSlash(module))
	for _, e := range entries {
		name, isLog := strings.CutSuffix(e.Name(), ".log")
		if !isLog {
			continue
		}
		cwdRaw, err := os.ReadFile(filepath.Join(logs, name+".cwd"))
		if err != nil {
			return nil, fmt.Errorf("%s.log has no %s.cwd beside it: %w", name, name, err)
		}
		cwd := strings.TrimSpace(string(cwdRaw))
		pkg, err := filepath.Rel(modDir, cwd)
		if err != nil || pkg == ".." || strings.HasPrefix(pkg, ".."+string(filepath.Separator)) {
			return nil, fmt.Errorf("%s.log ran in %s, outside the module %s", name, cwd, module)
		}
		pkg = filepath.ToSlash(pkg)
		in := rec.Packages[pkg]
		if in == nil {
			in = &PkgInputs{Head: head}
			rec.Packages[pkg] = in
		}
		if err := readActionLog(filepath.Join(logs, e.Name()), cwd, absRoot, in); err != nil {
			return nil, err
		}
	}
	for _, in := range rec.Packages {
		in.Files, in.Dirs, in.Absent = uniq(in.Files), uniq(in.Dirs), uniq(in.Absent)
	}
	return rec, nil
}

// readActionLog adds what one test binary's action log says it read of the checkout at absRoot.
func readActionLog(file, cwd, absRoot string, in *PkgInputs) error {
	f, err := os.Open(file)
	if err != nil {
		return err
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 64*1024), 1<<20)
	for sc.Scan() {
		verb, arg, ok := strings.Cut(sc.Text(), " ")
		if !ok {
			continue // "# test log", a blank line
		}
		switch verb {
		case "chdir":
			cwd = resolve(cwd, arg)
		case "open", "stat":
			abs := resolve(cwd, arg)
			rel, err := filepath.Rel(absRoot, abs)
			if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
				continue // outside the checkout: a temporary tree, the toolchain
			}
			rel = filepath.ToSlash(rel) // "." is the checkout's root, listed by a walk of the whole tree
			switch fi, err := os.Lstat(abs); {
			case err != nil:
				in.Absent = append(in.Absent, rel)
			case fi.IsDir():
				in.Dirs = append(in.Dirs, rel)
			default: // a file, or a link (read as its own entry: a change of where it points is a change of it)
				in.Files = append(in.Files, rel)
			}
		}
	}
	return sc.Err()
}

func resolve(cwd, p string) string {
	if filepath.IsAbs(p) {
		return filepath.Clean(p)
	}
	return filepath.Join(cwd, p)
}

func uniq(xs []string) []string {
	sort.Strings(xs)
	out := make([]string, 0, len(xs)) // never nil: the record says [] where nothing was read, not null
	for i, x := range xs {
		if i == 0 || x != xs[i-1] {
			out = append(out, x)
		}
	}
	return out
}

// Merge takes newer's packages over old's: a run that tested some packages records those, each at the head it passed
// on, and the rest keep theirs.
func Merge(old, newer *GoInputs) *GoInputs {
	if old == nil || old.Module != newer.Module || old.Env != newer.Env { // another Go or Python: its entries prove nothing
		return newer
	}
	out := &GoInputs{Module: newer.Module, Head: newer.Head, Env: newer.Env, Packages: map[string]*PkgInputs{}}
	for k, v := range old.Packages {
		out.Packages[k] = v
	}
	for k, v := range newer.Packages {
		out.Packages[k] = v
	}
	return out
}

// Heads is every commit the records' packages passed on, sorted: what a checkout must have (fetched) to measure from.
func Heads(recs ...*GoInputs) []string {
	seen := map[string]bool{}
	var out []string
	for _, rec := range recs {
		if rec == nil {
			continue
		}
		for _, in := range rec.Packages {
			if in != nil && fullSHA(in.Head) && !seen[in.Head] {
				seen[in.Head] = true
				out = append(out, in.Head)
			}
		}
	}
	sort.Strings(out)
	return out
}

// fullSHA is a 40-hex commit name: a head the record may name. Anything else — "HEAD", a branch, a short name — would
// move under the record, and is no head (its package runs).
func fullSHA(s string) bool {
	if len(s) != 40 {
		return false
	}
	for _, c := range s {
		if !(c >= '0' && c <= '9' || c >= 'a' && c <= 'f') {
			return false
		}
	}
	return true
}

// GoAffected answers which packages of module HEAD must test: "./..." (all, with why), the package folders as `go
// test` names them ("./android/machine"), or none. Each package is measured from the commit it passed on in each record
// given — one per branch it passed on, each sound on its own — and skipped when ANY of them proves nothing it read
// changed since. Only records made in env count (the Go and Python the verdict was had with): none, and all run.
func GoAffected(git Git, module string, recs []*GoInputs, env string) (pkgs []string, all bool, why string, err error) {
	var usable []*GoInputs
	for _, rec := range recs {
		if rec != nil && rec.Module == module && len(rec.Packages) > 0 && rec.Env == env {
			usable = append(usable, rec)
		}
	}
	if len(usable) == 0 {
		return nil, true, "no record of what this module's tests read, made with this Go and Python", nil
	}
	head, err := git("rev-parse", "HEAD")
	if err != nil {
		return nil, true, "git could not name HEAD (" + err.Error() + ")", nil
	}
	tested, replaced, err := testedPackages(git, module)
	if err != nil {
		return nil, true, "git could not list the module (" + err.Error() + ")", nil
	}
	if len(tested) == 0 { // a module gone, or with no test left: `go test` itself must say so, never a quiet green
		return nil, true, "no test package of the module at HEAD", nil
	}
	// what differs between a package's head and HEAD, once per head; nil with a reason when it cannot be said
	chk := newUnitChecker(git, strings.TrimSpace(string(head)))
	// changedFor is why one record's entry for pkg cannot prove it unchanged, or "" when it can: the shared rule
	// (unitChecker), and a Go package's own — its module, what its go.mod replaces, Always, its children's reads
	changedFor := func(pkg string, in *PkgInputs) string {
		return chk.reason(in, func(p string) string {
			switch {
			case under(p, module):
				return "its module changed (" + p + ")"
			}
			for _, r := range replaced {
				if under(p, r) {
					return "a module it replaces changed (" + p + ")"
				}
			}
			for _, a := range Always {
				if p == a {
					return p + " changed"
				}
			}
			for _, x := range Extra[module][pkgKey(pkg)] {
				if p == x || (strings.HasSuffix(x, "/") && strings.HasPrefix(p, x)) {
					if in.ChildrenSeen && chk.since(in.Head).readsWouldShow(p, in.IndexRead) {
						break // the shared rule asks the recorded reads about it
					}
					return p + " changed (read by a child process)"
				}
			}
			return ""
		})
	}
	runs, reasons := []string{}, map[string]string{}
	for _, pkg := range tested {
		first := ""
		for _, rec := range usable {
			r := changedFor(pkg, rec.Packages[pkgKey(pkg)])
			if r == "" { // this record proves it: nothing it read changed since it passed
				first = ""
				break
			}
			if first == "" {
				first = r
			}
		}
		if first != "" {
			runs = append(runs, pkg)
			reasons[pkg] = first
		}
	}
	for _, p := range runs {
		pkgs = append(pkgs, goTestName(p))
	}
	if len(pkgs) == len(tested) && len(tested) > 0 {
		return nil, true, "every package: " + reasons[runs[0]], nil
	}
	if len(pkgs) == 0 {
		return nil, false, "nothing any package read changed since the commit it passed on", nil
	}
	var said []string
	for _, p := range runs {
		said = append(said, goTestName(p)+" ("+reasons[p]+")")
	}
	return pkgs, false, strings.Join(said, "; "), nil
}

// listingMoved is whether the entries of dir (names, modes, types) differ between from and HEAD — asked only when a
// changed path lies below it.
func listingMoved(git Git, from, dir string, changed []string) (bool, error) {
	below := false
	for _, p := range changed {
		if dir == "." || strings.HasPrefix(p, dir+"/") {
			below = true
			break
		}
	}
	if !below {
		return false, nil
	}
	entries := func(rev string) (string, error) {
		args := []string{"ls-tree", "-z", rev}
		if dir != "." {
			args = append(args, "--", dir+"/")
		}
		out, err := git(args...)
		if err != nil {
			return "", err
		}
		var lines []string
		for _, e := range nulList(out) { // "<mode> <type> <object>\t<name>": the object left out, its content is not the listing's
			meta, name, _ := strings.Cut(e, "\t")
			f := strings.Fields(meta)
			if len(f) == 3 {
				lines = append(lines, f[0]+" "+f[1]+"\t"+name)
			}
		}
		return strings.Join(lines, "\n"), nil
	}
	a, err := entries(from)
	if err != nil {
		return false, err
	}
	b, err := entries("HEAD")
	if err != nil {
		return false, err
	}
	return a != b, nil
}

// testedPackages is every folder of module at HEAD that `go test ./...` tests (a _test.go in it; never testdata, a
// folder named _x or .x, or a nested module), and the folders its go.mod replaces modules with (local paths only).
func testedPackages(git Git, module string) (tested, replaced []string, err error) {
	out, err := git("ls-tree", "-r", "-z", "--name-only", "HEAD", "--", module)
	if err != nil {
		return nil, nil, err
	}
	files := nulList(out)
	nested := map[string]bool{}
	for _, f := range files {
		if path.Base(f) == "go.mod" && path.Dir(f) != module {
			nested[path.Dir(f)] = true
		}
	}
	seen := map[string]bool{}
	for _, f := range files {
		if !strings.HasSuffix(f, "_test.go") {
			continue
		}
		dir := path.Dir(f)
		rel := strings.TrimPrefix(strings.TrimPrefix(dir, module), "/")
		skip := false
		for _, seg := range strings.Split(rel, "/") {
			if seg == "testdata" || strings.HasPrefix(seg, "_") || strings.HasPrefix(seg, ".") {
				skip = true
			}
		}
		for n := range nested {
			if dir == n || strings.HasPrefix(dir, n+"/") {
				skip = true
			}
		}
		if !skip && !seen[rel] {
			seen[rel] = true
			tested = append(tested, rel)
		}
	}
	sort.Strings(tested)
	if mod, err := git("show", "HEAD:"+module+"/go.mod"); err == nil {
		for _, line := range strings.Split(string(mod), "\n") {
			if _, target, ok := strings.Cut(line, "=>"); ok {
				t := strings.Fields(target)
				if len(t) > 0 && (strings.HasPrefix(t[0], "./") || strings.HasPrefix(t[0], "../")) {
					replaced = append(replaced, path.Clean(module+"/"+t[0]))
				}
			}
		}
	}
	return tested, replaced, nil
}

// goTestName is a package folder as `go test` is given it: "./android/machine", or "." for the module's root.
func goTestName(dir string) string {
	if dir == "" || dir == "." {
		return "."
	}
	return "./" + dir
}

// pkgKey is a package folder as the record keys it: "." for the module's root.
func pkgKey(dir string) string {
	if dir == "" {
		return "."
	}
	return dir
}

// ReadGoInputs reads a record; a missing file is no record (nil, nil).
func ReadGoInputs(file string) (*GoInputs, error) {
	raw, err := os.ReadFile(file)
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var rec GoInputs
	if err := json.Unmarshal(raw, &rec); err != nil {
		return nil, fmt.Errorf("%s: %w", file, err)
	}
	return &rec, nil
}
