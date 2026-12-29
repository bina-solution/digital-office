package ci

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

const usage = `dgo ci — the office's CI, decided natively (DGO-2582)

  dgo ci affected [--base auto|<commit>] [--json]
      Which apps a change touches. Every path that differs from the base is an app's (apps/<id>/…: that app runs,
      and every app whose own files reach into it), inert for the apps (context/, reports/, issues/: no app's
      suites run; the core's gates still do) or the core's (anything else: everything runs). The base must be a
      proven tree: with auto, the green ref of dgo-stable (the fetched one first), else none — and with none,
      everything runs. So does an empty --base (CI's "$green" when no green could be fetched), a base this checkout
      lacks, a change of more than 400 paths, and a git that cannot answer: a run too many, never a red nobody ran.
      --json prints the answer as CI reads it: {"all": …, "apps": […], "reason": …, "because": {…}, …}.

  dgo ci graph [--json]
      Who reads whom among the apps at HEAD, as their own files show it — what makes each app's suites run besides
      its own change and the core's: the apps it reaches into, and every app when it walks them all.

  dgo ci go-inputs --module <dir> --logs <dir> --out <file> [--env <text>] [--merge] [--children <file>]
      Record what a Go module's tests read of the checkout, from the action logs a wrapped "go test" left (each test
      binary's -test.testlogfile beside the folder it ran in), each package at HEAD, made with --env (the Go and
      Python of the run). --merge keeps the packages this run did not test. --children: what go-reads saw read while
      the packages that declare child reads (go-children) ran alone.

  dgo ci go-reads --begin | --end --out <file>
      What ANY process reads of the checkout between the two, by the files' access times: --begin gives every tracked
      file and folder an old one, --end writes those read or listed since. It exits 1, and says why, where reads do
      not show (noatime, another OS): then what a package declares stands, whole.

  dgo ci go-children --module <dir>
      The module's packages whose tests' child processes read the checkout, as "go test" names them, on one line.

  dgo ci go-affected --module <dir> --inputs <file>[,<file>…] [--env <text>]
      Which of the module's packages HEAD must test — each package measured from the commit it passed on in each
      record (one per branch), skipped when any proves nothing it read changed since: one line for "go test" —
      "./..." (everything: no record made with this --env, its commits not here, the module or a module it replaces
      changed, the workflow changed, no test package left, a git that cannot answer), the packages, or nothing — and
      why, on stderr.

  dgo ci py-affected --tests <file> --inputs <file>[,<file>…] [--env <text>]
      Which of G72's test files (one per line in --tests) HEAD must run, by the records of what each read (G72 with
      G72_TRACE_DIR): each measured from the commit it passed on, skipped when any record proves nothing it read
      changed since. Prints the tests, one per line, or ALL (no record made with this --env, the gate, the tracer or
      gates-hosted.yml changed, every test runs) — and why, on stderr. A test no record holds runs.
`

// Owns says whether `dgo ci <verb>` is this package's — decided natively on every OS. Any other verb is the CI app's
// (apps/ci: `dgo ci pull|runs|gates|waste|recent|report|inventory`, DGO-3855), handed on like any app's hook; no verb at
// all, or a help word, is this package's usage. The app never declares a hook by one of these names
// (ci_verbs_test.go).
func Owns(verb string) bool {
	switch verb {
	case "", "-h", "--help", "help", "affected", "graph", "go-inputs", "go-reads", "go-children", "go-affected", "py-affected":
		return true
	}
	return false
}

// Main is `dgo ci <verb> …`.
func Main(root string, args []string, stdout, stderr io.Writer) int {
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" || args[0] == "help" {
		fmt.Fprint(stdout, usage)
		return 0
	}
	verb, rest := args[0], args[1:]
	switch verb {
	case "graph":
		return graphMain(root, rest, stdout, stderr)
	case "go-inputs":
		return goInputsMain(root, rest, stdout, stderr)
	case "go-reads":
		return goReadsMain(root, rest, stdout, stderr)
	case "go-children":
		f, err := flags(rest, map[string]bool{"--module": true}, nil)
		if err != nil || f["--module"] == "" {
			fmt.Fprintf(stderr, "dgo ci go-children: %v\n%s", err, usage)
			return 2
		}
		fmt.Fprintln(stdout, strings.Join(ChildPackages(f["--module"]), " "))
		return 0
	case "go-affected":
		return goAffectedMain(root, rest, stdout, stderr)
	case "py-affected":
		return pyAffectedMain(root, rest, stdout, stderr)
	}
	if verb != "affected" {
		fmt.Fprintf(stderr, "dgo ci: unknown verb %q\n%s", verb, usage)
		return 2
	}
	base, asJSON := "auto", false
	for i := 0; i < len(rest); i++ {
		switch a := rest[i]; {
		case a == "--json":
			asJSON = true
		case a == "--base" && i+1 < len(rest):
			i++
			base = rest[i]
		case strings.HasPrefix(a, "--base="):
			base = strings.TrimPrefix(a, "--base=")
		case a == "-h" || a == "--help":
			fmt.Fprint(stdout, usage)
			return 0
		default:
			fmt.Fprintf(stderr, "dgo ci affected: unknown argument %q\n%s", a, usage)
			return 2
		}
	}
	git := RealGit(root)
	sha, from := Base(git, base) // an empty --base is "empty": nothing to measure from, never a local ref
	a, err := Compute(git, sha, from)
	if err != nil {
		fmt.Fprintln(stderr, "dgo ci affected:", err)
		return 1
	}
	if asJSON {
		enc := json.NewEncoder(stdout)
		enc.SetIndent("", "  ")
		_ = enc.Encode(a)
		return 0
	}
	Print(stdout, a)
	return 0
}

// Print writes the answer as a person reads it.
func Print(w io.Writer, a *Affected) {
	base := "none"
	if a.Base != "" {
		base = short(a.Base) + " (" + a.BaseFrom + ")"
	}
	fmt.Fprintf(w, "base   %s → head %s\n", base, short(a.Head))
	fmt.Fprintf(w, "files  %d changed, %d of them inert\n", a.Files, a.Inert)
	if a.All {
		fmt.Fprintf(w, "runs   EVERYTHING (%d apps): %s\n", len(a.Apps), a.Reason)
		return
	}
	if len(a.Apps) == 0 {
		fmt.Fprintf(w, "runs   no app: %s\n", a.Reason)
		return
	}
	fmt.Fprintf(w, "runs   %d app(s): %s\n", len(a.Apps), strings.Join(a.Apps, " "))
	for _, id := range a.Apps {
		fmt.Fprintf(w, "       %-22s %s\n", id, a.Because[id])
	}
}

// flags reads `--name value` / `--name=value` pairs and bare switches; an unknown one is an error.
func flags(args []string, valued, switches map[string]bool) (map[string]string, error) {
	got := map[string]string{}
	for i := 0; i < len(args); i++ {
		a := args[i]
		name, value, hasValue := strings.Cut(a, "=")
		switch {
		case valued[name] && hasValue:
			got[name] = value
		case valued[name] && i+1 < len(args):
			i++
			got[name] = args[i]
		case switches[a]:
			got[a] = "true"
		default:
			return nil, fmt.Errorf("unknown argument %q", a)
		}
	}
	return got, nil
}

// goInputsMain is `dgo ci go-inputs --module <dir> --logs <dir> --out <file> [--merge]`.
func goInputsMain(root string, args []string, stdout, stderr io.Writer) int {
	f, err := flags(args, map[string]bool{"--module": true, "--logs": true, "--out": true, "--env": true, "--children": true}, map[string]bool{"--merge": true})
	if err != nil || f["--module"] == "" || f["--logs"] == "" || f["--out"] == "" {
		fmt.Fprintf(stderr, "dgo ci go-inputs: %v\n%s", err, usage)
		return 2
	}
	head := ""
	if out, err := RealGit(root)("rev-parse", "HEAD"); err == nil {
		head = strings.TrimSpace(string(out))
	}
	rec, err := RecordGoInputs(root, f["--module"], head, f["--logs"])
	if err != nil {
		fmt.Fprintln(stderr, "dgo ci go-inputs:", err)
		return 1
	}
	rec.Env = f["--env"]
	if f["--children"] != "" {
		var got childReads
		raw, err := os.ReadFile(f["--children"])
		if err == nil {
			err = json.Unmarshal(raw, &got)
		}
		if err != nil { // recorded without them: what the package declares stands
			fmt.Fprintf(stderr, "dgo ci go-inputs: what the children read cannot be read (%v): left out\n", err)
		}
		rec.AddChildReads(got.Files, got.Dirs, got.IndexRead)
	}
	if f["--merge"] != "" {
		old, err := ReadGoInputs(f["--out"])
		if err != nil {
			fmt.Fprintf(stderr, "dgo ci go-inputs: the record there is unreadable (%v): written anew\n", err)
		}
		rec = Merge(old, rec)
	}
	raw, err := json.MarshalIndent(rec, "", " ")
	if err == nil {
		err = os.MkdirAll(filepath.Dir(f["--out"]), 0o755)
	}
	if err == nil {
		tmp := f["--out"] + ".tmp"
		if err = os.WriteFile(tmp, append(raw, '\n'), 0o644); err == nil {
			err = os.Rename(tmp, f["--out"])
		}
	}
	if err != nil {
		fmt.Fprintln(stderr, "dgo ci go-inputs:", err)
		return 1
	}
	files := 0
	for _, in := range rec.Packages {
		files += len(in.Files)
	}
	fmt.Fprintf(stdout, "%s: %d package(s) recorded, %d file(s) of the checkout read → %s\n", rec.Module, len(rec.Packages), files, f["--out"])
	return 0
}

// childReads is what go-reads writes and go-inputs --children reads.
type childReads struct {
	Files     []string `json:"files"`
	Dirs      []string `json:"dirs"`
	IndexRead bool     `json:"index_read"`
}

// goReadsMain is `dgo ci go-reads --begin | --end --out <file>`.
func goReadsMain(root string, args []string, stdout, stderr io.Writer) int {
	f, err := flags(args, map[string]bool{"--out": true}, map[string]bool{"--begin": true, "--end": true})
	if err != nil || (f["--begin"] == "") == (f["--end"] == "") || (f["--end"] != "") != (f["--out"] != "") {
		fmt.Fprintf(stderr, "dgo ci go-reads: %v\n%s", err, usage)
		return 2
	}
	if f["--begin"] != "" {
		err = AgeReads(root, RealGit(root))
	} else {
		var got childReads
		if got.Files, got.Dirs, got.IndexRead, err = ReadsSince(root, RealGit(root)); err == nil {
			var raw []byte
			if raw, err = json.Marshal(got); err == nil {
				err = os.WriteFile(f["--out"], raw, 0o644)
			}
			fmt.Fprintf(stdout, "%d file(s) read and %d folder(s) listed since --begin (git's index read: %v)\n", len(got.Files), len(got.Dirs), got.IndexRead)
		}
	}
	if err != nil {
		fmt.Fprintln(stderr, "dgo ci go-reads:", err)
		return 1
	}
	return 0
}

// goAffectedMain is `dgo ci go-affected --module <dir> --inputs <file>`.
func goAffectedMain(root string, args []string, stdout, stderr io.Writer) int {
	f, err := flags(args, map[string]bool{"--module": true, "--inputs": true, "--env": true}, nil)
	if err != nil || f["--module"] == "" {
		fmt.Fprintf(stderr, "dgo ci go-affected: %v\n%s", err, usage)
		return 2
	}
	git := RealGit(root)
	var recs []*GoInputs
	for _, file := range strings.Split(f["--inputs"], ",") {
		if file = strings.TrimSpace(file); file == "" {
			continue
		}
		rec, err := ReadGoInputs(file)
		if err != nil { // one unreadable record proves nothing; the others still may
			fmt.Fprintf(stderr, "%s: a record cannot be read (%v) — left out\n", f["--module"], err)
			continue
		}
		recs = append(recs, rec)
	}
	pkgs, all, why, err := GoAffected(git, f["--module"], recs, f["--env"])
	switch {
	case err != nil || all:
		fmt.Fprintf(stdout, "./...\n")
		fmt.Fprintf(stderr, "%s: everything — %s\n", f["--module"], why)
	case len(pkgs) == 0:
		fmt.Fprintln(stdout)
		fmt.Fprintf(stderr, "%s: nothing — %s\n", f["--module"], why)
	default:
		fmt.Fprintln(stdout, strings.Join(pkgs, " "))
		fmt.Fprintf(stderr, "%s: %s — %s\n", f["--module"], strings.Join(pkgs, " "), why)
	}
	return 0
}

// pyAffectedMain is `dgo ci py-affected --tests <file> --inputs <file>[,<file>…] [--env <text>]`.
func pyAffectedMain(root string, args []string, stdout, stderr io.Writer) int {
	f, err := flags(args, map[string]bool{"--tests": true, "--inputs": true, "--env": true}, nil)
	if err != nil || f["--tests"] == "" {
		fmt.Fprintf(stderr, "dgo ci py-affected: %v\n%s", err, usage)
		return 2
	}
	raw, err := os.ReadFile(f["--tests"])
	if err != nil {
		fmt.Fprintln(stdout, "ALL")
		fmt.Fprintf(stderr, "G72: everything — the list of tests cannot be read (%v)\n", err)
		return 0
	}
	var tests []string
	for _, line := range strings.Split(strings.ReplaceAll(string(raw), "\r\n", "\n"), "\n") {
		if line = strings.TrimSpace(line); line != "" {
			tests = append(tests, line)
		}
	}
	var recs []*GoInputs
	for _, file := range strings.Split(f["--inputs"], ",") {
		if file = strings.TrimSpace(file); file == "" {
			continue
		}
		rec, err := ReadGoInputs(file)
		if err != nil {
			fmt.Fprintf(stderr, "G72: a record cannot be read (%v) — left out\n", err)
			continue
		}
		recs = append(recs, rec)
	}
	run, all, why := TestsAffected(RealGit(root), tests, recs, f["--env"])
	if all {
		fmt.Fprintln(stdout, "ALL")
	} else {
		for _, t := range run {
			fmt.Fprintln(stdout, t)
		}
	}
	fmt.Fprintf(stderr, "G72: %s\n", why)
	return 0
}

// graphMain is `dgo ci graph [--json]`.
func graphMain(root string, args []string, stdout, stderr io.Writer) int {
	asJSON := false
	for _, a := range args {
		switch a {
		case "--json":
			asJSON = true
		case "-h", "--help":
			fmt.Fprint(stdout, usage)
			return 0
		default:
			fmt.Fprintf(stderr, "dgo ci graph: unknown argument %q\n%s", a, usage)
			return 2
		}
	}
	git := RealGit(root)
	apps, err := AppsAt(git, "HEAD")
	if err != nil {
		fmt.Fprintln(stderr, "dgo ci graph:", err)
		return 1
	}
	targets := map[string]bool{}
	for _, id := range apps {
		targets[id] = true
	}
	g, err := ReadGraph(git, "HEAD", apps, targets)
	if err != nil {
		fmt.Fprintln(stderr, "dgo ci graph:", err)
		return 1
	}
	// the blast radius: how many apps' suites one app's own change runs (the core's runs them all)
	radius := map[string]int{}
	sizes := make([]int, 0, len(apps))
	for _, id := range apps {
		radius[id] = len(g.Closure([]string{id}, targets))
		sizes = append(sizes, radius[id])
	}
	sort.Ints(sizes)
	if asJSON {
		enc := json.NewEncoder(stdout)
		enc.SetIndent("", "  ")
		_ = enc.Encode(struct {
			*Graph
			Radius map[string]int `json:"radius"`
		}{g, radius})
		return 0
	}
	fmt.Fprintf(stdout, "%d apps; %d read other apps, %d walk every app\n", len(apps), len(g.Reads), len(g.Everyone))
	if len(sizes) > 0 {
		fmt.Fprintf(stdout, "one app's change runs %d–%d apps (median %d) of %d; the core's runs all %d\n",
			sizes[0], sizes[len(sizes)-1], sizes[len(sizes)/2], len(apps), len(apps))
	}
	for _, id := range sortedKeys(g.Everyone) {
		fmt.Fprintf(stdout, "  %-22s runs on ANY app's change — %s\n", id, g.Everyone[id])
	}
	for _, id := range apps {
		var parts []string
		for _, target := range sortedKeys(g.Reads[id]) {
			parts = append(parts, target+" ("+g.Reads[id][target]+")")
		}
		line := "reads no other app"
		if len(parts) > 0 {
			line = "runs when these change: " + strings.Join(parts, ", ")
		}
		fmt.Fprintf(stdout, "  %-22s its change runs %2d · %s\n", id, radius[id], line)
	}
	return 0
}

func sortedKeys[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func short(sha string) string {
	if len(sha) > 12 {
		return sha[:12]
	}
	return sha
}
