package compiler

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"math"
	"math/rand"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// ── the oracle for the generating verbs: reconcile.py and dgo on two copies of one tree ────────────
//
// render, compose-files and serve-plan write and print what reconcile.py writes and prints. Each case
// builds a tree from this checkout — reconcile.py and serve.py, every manifest and every file one
// names, dgo-extend's identity.py, the state file — reshapes it
// (another state, a .env, .dgo/, a fixture app, an earlier render made by reconcile.py itself), copies
// it, runs `python3 reconcile.py <verb>` in one copy and dgo's verb in the other, and then holds the
// two to each other: the exit status, stdout and stderr, and the WHOLE resulting tree — every file and
// directory under it, its bytes and its permission bits — wherever either wrote, .generated/ and the
// files render writes into traefik's own config directory included.

// genCmds are the generating verbs as dgo routes them.
var genCmds = map[string]func(string, []string, io.Writer, io.Writer) int{
	"render": RenderCmd, "compose-files": ComposeFilesCmd, "serve-plan": ServePlanCmd,
}

const removed = "\x00removed" // a files value: the file is taken out of the tree

// renderCase is one command line, the tree it runs on, and how reconcile.py answers it: dies marks a
// traceback, where dgo prints one FATAL line instead (the read verbs' rule).
type renderCase struct {
	name  string
	argv  []string
	state string            // "" is this checkout's platform.state.yaml; noState removes it
	files map[string]string // repo-relative path → content (removed takes the file out)
	setup func(t *testing.T, py []string, dir string)
	// hold is a condition of each tree only while its verb runs (a file no one may read), let go of
	// before the trees are compared
	hold func(t *testing.T, dir string) (release func())
	dies bool
	seed string // PYTHONHASHSEED for reconcile.py ("" is 0)
}

// generatorTree is the tree a case starts from.
func generatorTree(t *testing.T, c renderCase, realState string) string {
	t.Helper()
	src, dir := repoRoot(t), t.TempDir()
	copyIn := func(rel string) {
		raw, err := os.ReadFile(filepath.Join(src, filepath.FromSlash(rel)))
		if err != nil {
			return // a file the checkout does not have is one the tree does not have
		}
		put(t, dir, rel, string(raw))
	}
	for _, f := range []string{"platform/manager/reconcile.py", "platform/manager/serve.py", "platform/manager/instances.py",
		"platform/schema/app.schema.json",
		"platform/legacy-capabilities.yaml", "compose.yml", "platform.state.default.yaml", "apps/dgo-extend/identity.py",
		// the office's vault (render_vault): its declaration, the herd file it scopes by and the diagrams it
		// draws — the documents it names are left out here (each a «missing» note), copied in by one case
		"apps/obsidian/vault.yaml", "apps/computers/herd.yaml"} {
		copyIn(f)
	}
	diagrams, _ := filepath.Glob(filepath.Join(src, "apps", "archify", "diagrams", "*.json"))
	for _, d := range diagrams {
		copyIn("apps/archify/diagrams/" + filepath.Base(d))
	}
	for _, root := range []string{"apps", "platform-base"} {
		ms, _ := filepath.Glob(filepath.Join(src, root, "*", "app.json"))
		for _, m := range ms {
			app := root + "/" + filepath.Base(filepath.Dir(m))
			copyIn(app + "/app.json")
			var man struct {
				Compose any `json:"compose"`
				Agent   struct {
					Context string `json:"context"`
				} `json:"agent"`
				Runtime struct {
					Entry string `json:"entry"`
				} `json:"runtime"`
			}
			raw, _ := os.ReadFile(m)
			json.Unmarshal(raw, &man)
			if comp, ok := man.Compose.(string); ok && comp != "" {
				copyIn(app + "/" + comp)
			}
			if man.Agent.Context != "" {
				copyIn(app + "/" + man.Agent.Context)
			}
			if entry := man.Runtime.Entry; entry != "" { // how it runs without a container (DGO-4049): that it is there
				put(t, dir, app+"/"+entry+map[bool]string{true: "/index.html"}[filepath.Ext(entry) == ""], "")
			}
		}
	}
	if err := os.MkdirAll(filepath.Join(dir, "platform-base", "traefik", "config"), 0o755); err != nil {
		t.Fatal(err)
	}
	switch c.state {
	case noState:
	case "":
		put(t, dir, stateName, realState)
	default:
		put(t, dir, stateName, c.state)
	}
	for rel, body := range c.files {
		if body == removed {
			os.Remove(filepath.Join(dir, filepath.FromSlash(rel)))
			continue
		}
		put(t, dir, rel, body)
	}
	return dir
}

// copyTreeForTest copies a tree file for file, modes kept exactly (setgid and the rest; the umask does
// not get a say), and each directory listing as the original's does — so a render that stops half way
// through a listing stops at the same entry in both trees. Where a filesystem lists in creation order
// (XFS, tmpfs since Linux 6.6) the entries are made in the order they are listed; where it lists the
// newest first (tmpfs before 6.6 — the Dell's runner, where the two "no one may read" cases archived
// different files in every go-test run until 2026-11-02), in the reverse; one that orders by name or by
// hash lists both trees alike either way. A copy that still lists otherwise is refused here, never
// reported as a difference between the twins.
func copyTreeForTest(t *testing.T, from, to string) {
	t.Helper()
	newestFirst := listsNewestFirst(t)
	var copyDir func(from, to string) error
	copyDir = func(from, to string) error {
		entries, err := dirEntries(from)
		if err != nil {
			return err
		}
		made := entries
		if newestFirst {
			made = make([]os.DirEntry, len(entries))
			for i, e := range entries {
				made[len(entries)-1-i] = e
			}
		}
		for _, e := range made {
			src, dst := filepath.Join(from, e.Name()), filepath.Join(to, e.Name())
			info, err := e.Info()
			if err != nil {
				return err
			}
			switch {
			case e.Type()&fs.ModeSymlink != 0: // a link stays a link
				target, err := os.Readlink(src)
				if err == nil {
					err = os.Symlink(target, dst)
				}
				if err != nil {
					return err
				}
				continue
			case e.IsDir():
				if err := os.Mkdir(dst, 0o700); err != nil { // writable while it is filled
					return err
				}
				if err := copyDir(src, dst); err != nil {
					return err
				}
			default:
				raw, err := os.ReadFile(src)
				if err == nil {
					err = os.WriteFile(dst, raw, 0o600)
				}
				if err != nil {
					return err
				}
			}
			if err := os.Chmod(dst, imode(info)); err != nil {
				return err
			}
		}
		// to is still this user's to read: its own mode is set by the caller, after this returns
		copied, err := dirEntries(to)
		if err != nil {
			return err
		}
		if want, got := entryNames(entries), entryNames(copied); want != got {
			return fmt.Errorf("the copy %s lists [%s], the original %s lists [%s]: this filesystem's order cannot be made again", to, got, from, want)
		}
		return nil
	}
	if err := copyDir(from, to); err != nil {
		t.Fatal(err)
	}
}

// listsNewestFirst reports whether the filesystem of this test's temporary directories lists a
// directory's entries newest first: three files made a, b, c and listed c, b, a.
func listsNewestFirst(t *testing.T) bool {
	t.Helper()
	dir := t.TempDir()
	for _, name := range []string{"a", "b", "c"} {
		if err := os.WriteFile(filepath.Join(dir, name), nil, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	entries, err := dirEntries(dir)
	if err != nil {
		t.Fatal(err)
	}
	return entryNames(entries) == "c b a"
}

// entryNames is a listing's names, space-separated, in its order.
func entryNames(entries []os.DirEntry) string {
	names := make([]string, len(entries))
	for i, e := range entries {
		names[i] = e.Name()
	}
	return strings.Join(names, " ")
}

// pyVerb runs reconcile.py's verb in dir under a hash seed: stdout, stderr (LF, as the contract is) and
// the exit status — through the long-lived driver (pydriver_test.go); as its own process under DGO_ORACLE_PROCESS=1;
// both ways and held to each other under DGO_ORACLE_CROSSCHECK=1 (go-test.yml's `oracle` input asks either).
func pyVerb(t *testing.T, py []string, dir, seed string, argv ...string) (string, string, int) {
	t.Helper()
	switch {
	case os.Getenv("DGO_ORACLE_CROSSCHECK") != "":
		return pyCrossCheck(t, py, dir, seed, argv...)
	case os.Getenv("DGO_ORACLE_PROCESS") != "":
		return pyVerbProcess(t, py, dir, seed, argv...)
	}
	return pyVerbDriven(t, py, dir, seed, argv...)
}

// pyVerbProcess is pyVerb as its own process: `python3 reconcile.py <argv>` in dir.
func pyVerbProcess(t *testing.T, py []string, dir, seed string, argv ...string) (string, string, int) {
	t.Helper()
	cmd := exec.Command(py[0], append(append(append([]string{}, py[1:]...), filepath.Join(dir, "platform", "manager", "reconcile.py")), argv...)...)
	cmd.Dir = dir
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8", "PYTHONDONTWRITEBYTECODE=1", "PYTHONHASHSEED="+seed)
	var out, errb bytes.Buffer
	cmd.Stdout, cmd.Stderr = &out, &errb
	code := 0
	if err := cmd.Run(); err != nil {
		ee, ok := err.(*exec.ExitError)
		if !ok {
			t.Fatalf("running reconcile.py: %v", err)
		}
		code = ee.ExitCode()
	}
	return strings.ReplaceAll(out.String(), "\r\n", "\n"), strings.ReplaceAll(errb.String(), "\r\n", "\n"), code
}

// pyRender is a setup step: reconcile.py renders the tree (an earlier render), and must succeed.
func pyRender(t *testing.T, py []string, dir string) {
	t.Helper()
	if out, errs, code := pyVerb(t, py, dir, "0", "render"); code != 0 {
		t.Fatalf("the setup render failed (%d):\n%s%s", code, out, errs)
	}
}

// lockedOutHolds reports whether lockedOut keeps this user out — root reads a file of mode 0 — and
// so whether a case built on it is one where reconcile.py raises.
func lockedOutHolds(t *testing.T) bool {
	t.Helper()
	probe := filepath.Join(t.TempDir(), "probe")
	if err := os.WriteFile(probe, []byte("x"), 0o666); err != nil {
		t.Fatal(err)
	}
	defer lockedOut(t, probe)()
	_, err := os.ReadFile(probe)
	return err != nil
}

// treeOf is every file, directory and link under root but Python's bytecode caches: its kind, its mode
// — the permission bits and setuid, setgid and sticky, S_IMODE's twelve, which copystat carries — and,
// for a file, its bytes; for a link, where it points.
func treeOf(t *testing.T, root string) map[string]string {
	t.Helper()
	out := map[string]string{}
	filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			t.Fatal(err)
		}
		if d.IsDir() && d.Name() == "__pycache__" {
			return filepath.SkipDir
		}
		rel, _ := filepath.Rel(root, p)
		info, _ := d.Info()
		switch {
		case d.Type()&fs.ModeSymlink != 0:
			target, _ := os.Readlink(p)
			out[filepath.ToSlash(rel)] = "link " + target
		case d.IsDir():
			out[filepath.ToSlash(rel)] = fmt.Sprintf("dir %v", imode(info))
		default:
			raw, _ := os.ReadFile(p)
			out[filepath.ToSlash(rel)] = fmt.Sprintf("file %v\n%s", imode(info), raw)
		}
		return nil
	})
	return out
}

// imode is S_IMODE: a file's permission bits with setuid, setgid and sticky.
func imode(info fs.FileInfo) fs.FileMode {
	return info.Mode() & (fs.ModePerm | fs.ModeSetuid | fs.ModeSetgid | fs.ModeSticky)
}

// diagnostic is a resolver diagnostic as main() prints it.
var diagnostic = regexp.MustCompile(`^  (info  |ERROR )`)

// sameOutput holds two outputs to each other: their lines in order, but the resolver's diagnostics as
// a set, each "X: pulled in as provider …" cut after X — which consumer and capability Python names
// depends on the order its set iteration meets them in (the hash seed), dgo's on sorted order.
func sameOutput(a, b string) bool {
	split := func(s string) (string, string) {
		var diags, rest []string
		for _, l := range strings.SplitAfter(s, "\n") {
			if diagnostic.MatchString(l) {
				diags = append(diags, pulledFor.ReplaceAllString(strings.TrimSuffix(l, "\n"), "$1"))
			} else {
				rest = append(rest, l)
			}
		}
		sort.Strings(diags)
		return strings.Join(diags, "\n"), strings.Join(rest, "")
	}
	ad, ar := split(a)
	bd, br := split(b)
	return ad == bd && ar == br
}

// oracleSlots holds how many oracle cases run at once: DGO_ORACLE_JOBS, 1 when unset. Each case is a whole
// reconcile.py beside a whole dgo on trees of its own. Two at a time was measured on the CI runner (the Dell, two
// cores, beside go-test's `-p 2`; run 45599562171, 2026-11-25, DGO-2511): no gain — the compiler package took 803 s
// where the read-verb memo alone predicted ~744 s, and the packages beside it ran 1.5–2× slower. So one, as before; a
// machine with idle cores may ask for more.
var oracleSlots = make(chan struct{}, func() int {
	if n, err := strconv.Atoi(os.Getenv("DGO_ORACLE_JOBS")); err == nil && n > 0 {
		return n
	}
	return 1
}())

// runRenderCases builds each case's tree, copies it, and holds dgo to reconcile.py on the two copies — each
// case a subtest of its own, run beside the others (oracleSlots at a time): every case has its own two trees,
// and the verbs keep no state between calls.
func runRenderCases(t *testing.T, cases []renderCase) {
	t.Helper()
	py := python(t)
	realState, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			oracleSlots <- struct{}{}
			defer func() { <-oracleSlots }()
			// the subtest's own line («--- PASS: … (N s)») counts its wait for a slot too: its work alone is said here
			began := time.Now()
			runRenderCase(t, py, c, withoutPublish(string(realState)))
			t.Logf("%.1f s of its own", time.Since(began).Seconds())
		})
	}
}

// runRenderCase is one case of runRenderCases.
func runRenderCase(t *testing.T, py []string, c renderCase, realState string) {
	t.Helper()
	pyDir := generatorTree(t, c, realState)
	if c.setup != nil {
		c.setup(t, py, pyDir)
	}
	goDir := t.TempDir()
	copyTreeForTest(t, pyDir, goDir)
	before := treeOf(t, pyDir)
	held := func(dir string, run func()) {
		if c.hold != nil {
			defer c.hold(t, dir)()
		}
		run()
	}
	var pyOut, pyErr string
	var pyCode int
	held(pyDir, func() { pyOut, pyErr, pyCode = pyVerb(t, py, pyDir, either(c.seed, "0").(string), c.argv...) })
	var goOut, goErr bytes.Buffer
	var goCode int
	held(goDir, func() { goCode = genCmds[c.argv[0]](goDir, c.argv[1:], &goOut, &goErr) })
	name := c.name + " (" + strings.Join(c.argv, " ") + ")"
	if goCode != pyCode || !sameOutput(goOut.String(), pyOut) && !sameFailures(goOut.String(), pyOut) {
		t.Errorf("%s:\n--- dgo (exit %d):\n%s--- reconcile.py (exit %d):\n%s--- dgo stderr:\n%s--- reconcile.py stderr:\n%s",
			name, goCode, goOut.String(), pyCode, pyOut, goErr.String(), pyErr)
		return
	}
	// what Python said before its traceback (an instance sync's REFUSED line, DGO-2511) dgo says too, word for word,
	// and then its one FATAL line in the traceback's place
	said, _, traceback := strings.Cut(pyErr, "Traceback (most recent call last):")
	switch {
	case c.dies != traceback:
		t.Errorf("%s: reconcile.py %s, the case says it %s:\n%s", name, map[bool]string{true: "raised", false: "did not raise"}[traceback],
			map[bool]string{true: "dies", false: "answers"}[c.dies], pyErr)
	case c.dies:
		rest, before := strings.CutPrefix(goErr.String(), said)
		if !before || !strings.HasPrefix(rest, "FATAL ") || strings.Count(rest, "\n") != 1 {
			t.Errorf("%s: reconcile.py raised; dgo must say what it said before it and stop with one FATAL line\n--- dgo stderr:\n%s--- reconcile.py stderr:\n%s",
				name, goErr.String(), pyErr)
		}
	case !sameOutput(goErr.String(), pyErr):
		t.Errorf("%s: stderr differs\n--- dgo:\n%s--- reconcile.py:\n%s", name, goErr.String(), pyErr)
	}
	pyTree, goTree := treeOf(t, pyDir), treeOf(t, goDir)
	var diffs []string
	for p, v := range pyTree {
		if goTree[p] != v {
			diffs = append(diffs, p)
		}
	}
	for p := range goTree {
		if _, ok := pyTree[p]; !ok {
			diffs = append(diffs, p)
		}
	}
	sort.Strings(diffs)
	for i, p := range diffs {
		if i == 5 {
			t.Errorf("%s: … %d more", name, len(diffs)-5)
			break
		}
		at := firstDiffAt(goTree[p], pyTree[p])
		t.Errorf("%s: %s differs at byte %d\n--- dgo:\n%s\n--- reconcile.py:\n%s", name, p, at, window(goTree[p], at), window(pyTree[p], at))
	}
	changed := 0 // written, added or removed
	for p, v := range pyTree {
		if before[p] != v {
			changed++
		}
	}
	for p := range before {
		if _, ok := pyTree[p]; !ok {
			changed++
		}
	}
	t.Logf("%s: exit %d, %d path(s) changed, the same in both trees", name, pyCode, changed)
}

func firstDiffAt(a, b string) int {
	n := min(len(a), len(b))
	for i := 0; i < n; i++ {
		if a[i] != b[i] {
			return i
		}
	}
	return n
}

func window(s string, at int) string {
	lo, hi := max(0, at-200), min(len(s), at+200)
	return s[lo:hi]
}

// ── the states that matter ─────────────────────────────────────────────────────────────────────────

// withApps is the checkout's state with each app's line made `{ state: <dispo> }` (added when it
// has none).
func withApps(t *testing.T, state, dispo string, ids ...string) string {
	t.Helper()
	for _, id := range ids {
		next, _, err := setDisposition(state, id, dispo, "test", true)
		if err != nil {
			t.Fatal(err)
		}
		state = next
	}
	return state
}

// everyApp is every app id of this checkout's catalog.
func everyApp(t *testing.T) []string {
	t.Helper()
	cat, err := LoadCatalog(repoRoot(t))
	if err != nil {
		t.Fatal(err)
	}
	return cat.Order
}

// withoutRemote is a state cut before its `remote:` block.
func withoutRemote(state string) string {
	if i := strings.Index(state, "\nremote:\n"); i >= 0 {
		return state[:i+1]
	}
	return state
}

// withoutPublish is a state less its `publish:` block. The names an office publishes are held to its own domain, and
// a case's .env is not that office's: on vps1, the one office that publishes, a render of the checkout's own state was
// refused — red where a test needs the render, green with nothing compared where both compilers refuse (DGO-3632).
func withoutPublish(state string) string {
	i := strings.Index(state, "\npublish:\n")
	if i < 0 {
		return state
	}
	rest := state[i+len("\npublish:\n"):]
	if end := regexp.MustCompile(`(?m)^[^\s#-]`).FindStringIndex(rest); end != nil {
		return state[:i+1] + rest[end[0]:]
	}
	return state[:i+1]
}

// linkedTo is a state with each app off and its entry naming the office it is used through (`linked:`,
// DGO-945), the value as written: ids and values in pairs.
func linkedTo(t *testing.T, state string, pairs ...string) string {
	t.Helper()
	for i := 0; i+1 < len(pairs); i += 2 {
		state = withApps(t, state, "disabled", pairs[i])
		line := regexp.MustCompile(`(?m)^(  ` + regexp.QuoteMeta(pairs[i]) + `:[ \t]*\{ state: disabled, by: test) \}`)
		next := line.ReplaceAllString(state, "${1}, linked: "+strings.ReplaceAll(pairs[i+1], "$", "$$")+" }")
		if next == state {
			t.Fatalf("no entry of %s to name its linked office in", pairs[i])
		}
		state = next
	}
	return state
}

// manifestJSON is a valid layer-3 manifest with more fields.
func manifestJSON(id, extra string) string {
	if extra != "" {
		extra = "," + extra
	}
	return fmt.Sprintf(`{"id":%q,"layer":3,"title":{"he":"בדיקה","en":"Test"},"kind":"service"%s}`, id, extra)
}

// zzProviders is two providers of one capability, a consumer of it, and this checkout's product
// default binding that capability to zz-p2 — the cases that reach the product's binding and the rule
// before it.
func zzProviders(t *testing.T) map[string]string {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(repoRoot(t), defaultName))
	if err != nil {
		t.Fatal(err)
	}
	def := string(raw)
	if strings.Contains(def, "\nproduct_bindings:\n") {
		def = strings.Replace(def, "\nproduct_bindings:\n", "\nproduct_bindings:\n  zz-cap: zz-p2\n", 1)
	} else {
		def += "product_bindings:\n  zz-cap: zz-p2\n"
	}
	files := map[string]string{defaultName: def, "apps/zz-c/app.json": manifestJSON("zz-c", `"use":[{"capability":"zz-cap"}]`)}
	for _, p := range []string{"zz-p1", "zz-p2"} {
		files["apps/"+p+"/app.json"] = manifestJSON(p, `"capabilities":[{"name":"zz-cap","type":"service","endpoint":"http://`+p+`:1"}],"compose":"docker-compose.yml"`)
		files["apps/"+p+"/docker-compose.yml"] = "services:\n  " + p + ":\n    image: x\n"
	}
	return files
}

const (
	envDomain = "BUSINESS_NAME=\"Bina Solutions Ltd.\"\r\n#@derived slug\r\nCOMPANY_SLUG=old\r\n" +
		"DEPLOYMENT_DOMAIN=${COMPANY_SLUG}.example.co.il\r\nCONSOLE_BASE_URL=console.${DEPLOYMENT_DOMAIN}\r\n" +
		"AUTH_PROTOCOL=https\r\nGIT_BASE_URL=git.${DEPLOYMENT_DOMAIN}\r\nBAD=\xff\xfe${MISSING:-fallback}\r\n"
	envLocalPort = "# a laptop office: the edge on :8080\nBUSINESS_NAME=Example\nexport X=1\nDEPLOYMENT_DOMAIN=localhost\n" +
		"CONSOLE_BASE_URL=http://console.localhost:8080\nAPP_MANAGEMENT_BASE_URL=apps.localhost:8080\n" +
		"GIT_BASE_URL='git.localhost:8080'\nPROJECT_PLN_BASE_URL=plane.console.localhost\nGIT_PROTOCOL=ftp\nSELF=${SELF}x\n"
	// DGO-2050: a linked office that gives this one ONE door, narrowed to /s/, and the publish: block that
	// opens it to the internet on this office's edge
	publishShapes = "remote:\n- office: hp-laptop\n  address: 10.79.9.2\n  link_port: 9004\n  label: HP\n  apps: []\n" +
		"  services:\n  - {app: esign, alias: esign-public, port: 8080, paths: [/s/], public: true}\npublish:\n" +
		"- {host: sign.staging.digital-office.co.il, door: esign-public.hp-laptop, paths: [/s/]}\n"
	// a remote block of every shape plan() accepts: two offices, one behind a door (link_port) with an
	// identity mapped both ways, one without; apps embedded and of their own host, with and without
	// the authority they answer under, an agent's second door, labels as text and as an object, a mark
	// the vocabularies know and one they do not
	remoteShapes = `remote:
- office: macbook
  label: {he: המקבוק, en: MacBook}
  link: macbook
  address: 10.79.3.2
  commit: abc123
  link_port: 9002
  mark: {color: Muted, animal: OWL}
  apps:
  - app: bina-ds
    alias: bina
    port: 3080
    agent_api_port: 3081
    name: בינה
    icon: bot
    group: ראשי
    order: 1
    module: {kind: external, path: /, id: bina}
    host: bina.localhost
    identity: {to: owner, from: [alice, bob]}
  - app: drive
    port: "8975"
    name_en: Drive
    title: {he: דרייב}
    order: 2.5
    module: {kind: embedded}
    identity: {to: owner, from: carol}
  - app: browser42
    alias: browser42
    port: 80
    agent_api_port: 8766
    name: דפדפן הלשכה
    icon: monitor
    group: עסק
    order: 260
    module: {kind: external, id: browser42}
    host: browser42.localhost
- office: vps9
  label: Staging
  address: " 10.79.9.2 "
  mark: {color: red, animal: deer}
  apps:
  - app: sites
    alias: Site
    port: 8979
    host: sites.localhost
    health: /ready
    desc: האתרים
`
	// remoteDoors: doors with no tile (DGO-945) — one beside a tile, and an office that gives a door
	// and no app at all; remoteBadDoors: every refusal a door can earn.
	remoteDoors = `remote:
- office: dell
  address: 10.79.5.2
  link_port: 9005
  apps:
  - app: ollama
    port: 11434
  services:
  - app: apitools
    alias: speech
    port: 8987
  - {app: Zz-Door, alias: " Hooks ", port: "5678"}
- office: vps1
  address: 10.79.4.2
  link_port: 9004
  apps: []
  services:
  - app: meet
    alias: recordings
    port: 8001
`
	remoteBadDoors = `remote:
- office: dell
  address: 10.79.5.2
  apps: [{app: ollama, port: 1}]
  services: speech
- office: vps1
  address: 10.79.4.2
  apps: [{app: project-pln, alias: plane, port: 80}]
  services:
  - nope
  - {app: Bad_, alias: x, port: 1}
  - {app: meet, alias: plane, port: 1}
  - {app: meet, alias: recordings, port: 70000}
  - {app: meet, alias: rec2, port: abc}
  - {app: meet, alias: rec3}
- office: mac
  address: 10.79.6.2
  apps: []
  services: []
`
	// zzDoor: an app whose capabilities include two offered to links — one of them on the port its
	// agent door would otherwise be read from — and one that is its agent door.
	zzDoor = `"routing":[{"host":"zd","port":8080,"service":"zd-web","module":{"alias":"zd","name":"דלת","icon":"x","group":"עסק","url":"http://zd-web:8080"}}],
		"capabilities":[{"name":"hooks","type":"protocol","endpoint":"http://zd-hooks:5678","link":true},
		{"name":" Speech ","type":"protocol","endpoint":"HTTP://ZD-ASR/","link":true},
		{"name":"bad","type":"protocol","endpoint":"http://zd-x:99999","link":true},
		{"name":"api","type":"service","endpoint":"http://zd-web:9090"}]`
	// zzInstCompose: a template app's compose of every shape an instance's copy rewrites (DGO-1920, instances.py):
	// a build and a bind relative to the app, its own volume plainly and behind a ${VAR:-…}, its own data/ home,
	// a list environment that names a sibling service, ports in three spellings, depends_on as a list, a
	// network_mode on a sibling, a named shared volume and a network.
	zzInstCompose = `services:
  zz-inst-web:
    build: ./web
    container_name: zz-inst-web-1
    hostname: zz-inst-web
    environment:
      - PEER=http://zz-inst-db:5432/x
      - PLAIN
    volumes:
      - zz_inst_data:/data
      - ./data:/srv
      - ../../data/zz-inst/state:/state
      - "${ZI_DATA:-zz_inst_data}:/more"
      - type: bind
        source: ./conf
        target: /conf
        read_only: true
    ports:
      - "8080:8080"
      - "127.0.0.1:9000:9000"
      - 7000
    depends_on: [zz-inst-db]
  zz-inst-db:
    image: postgres
    network_mode: "service:zz-inst-web"
    environment:
      HOST: zz-inst-web
      URL: http://zz-inst-web:8080
volumes:
  zz_inst_data: {}
  shared_vol: {name: shared}
networks:
  default: {name: office-net, external: true}
`
	zzInstManifest = `"multi_instance":true,"compose":"docker-compose.yml","cli":{"alias":"zi"},
		"data":{"volumes":["zz_inst_data"],"paths":["data/zz-inst/state"],"moved_from":{"data/zz-inst/state":"zz_inst_old","data/zz-inst/x":"external:hand"}},
		"routing":[{"host":"zi","port":8080,"service":"zz-inst-web","module":{"id":"zz-inst","alias":"zz-inst","name":"זי","icon":"x","group":"עסק","url":"http://zz-inst-web:8080/"}}]`
)

// zzInstances is the template apps of the instance cases: one that may be copied, and one for each reason a copy
// is refused — multi_instance false, its own traefik routers, a lifecycle hook, a mount .env chooses, a file
// that addresses its own service by name.
func zzInstances() map[string]string {
	compose := func(svc, more string) string { return "services:\n  " + svc + ":\n    image: x\n" + more }
	return map[string]string{
		"apps/zz-inst/app.json":           manifestJSON("zz-inst", zzInstManifest),
		"apps/zz-inst/docker-compose.yml": zzInstCompose,
		"apps/zz-once/app.json":           manifestJSON("zz-once", `"multi_instance":false,"compose":"docker-compose.yml"`),
		"apps/zz-once/docker-compose.yml": compose("zz-once", ""),
		"apps/zz-lab/app.json":            manifestJSON("zz-lab", `"multi_instance":true,"compose":"docker-compose.yml"`),
		"apps/zz-lab/docker-compose.yml":  compose("zz-lab", "    labels:\n      - traefik.http.routers.zz.rule=Host(`zz`)\n"),
		"apps/zz-hook/app.json":           manifestJSON("zz-hook", `"compose":"docker-compose.yml"`),
		"apps/zz-hook/docker-compose.yml": compose("zz-hook", ""),
		"apps/zz-hook/hooks/backup":       "#!/bin/sh\n",
		"apps/zz-env/app.json":            manifestJSON("zz-env", `"compose":"docker-compose.yml"`),
		"apps/zz-env/docker-compose.yml":  compose("zz-env", "    volumes:\n      - ${ZE_DIR}:/x\n"),
		"apps/zz-addr/app.json":           manifestJSON("zz-addr", `"compose":"docker-compose.yml"`),
		"apps/zz-addr/docker-compose.yml": compose("zz-addr-web", ""),
		"apps/zz-addr/Caddyfile":          "reverse_proxy zz-addr-web:8080\n",
		"apps/zz-addr/README.md":          "zz-addr-web:1 in a document is not an address\n",
	}
}

func withFiles(a, b map[string]string) map[string]string {
	out := map[string]string{}
	for k, v := range a {
		out[k] = v
	}
	for k, v := range b {
		out[k] = v
	}
	return out
}

func TestRenderMatchesPython(t *testing.T) {
	real, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	state := withoutPublish(string(real))
	all := withApps(t, state, "enabled", everyApp(t)...)
	render := []string{"render"}
	// DGO-2542: a NEW office starts from the product default, which names the parts of n8n, supabase and apitools
	// off — so the render includes copies of their composes without those services, the overlay that lets the sql
	// provider answer n8n-postgres, and parts.off
	defState, err := os.ReadFile(filepath.Join(repoRoot(t), "platform.state.default.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	// a line of the default replaced, and the case refused if it was not there: a default that drifted would leave
	// the case testing the plain default again, in silence
	defWith := func(swaps ...string) string {
		s := string(defState)
		for i := 0; i+1 < len(swaps); i += 2 {
			next := strings.Replace(s, swaps[i], swaps[i+1], 1)
			if next == s {
				t.Fatalf("platform.state.default.yaml has no %q to replace", swaps[i])
			}
			s = next
		}
		return s
	}
	// …and this checkout's own state, refused the same way: a binding the case rewrites has to be there to rewrite
	stateWith := func(swaps ...string) string {
		s := state
		for i := 0; i+1 < len(swaps); i += 2 {
			next := strings.Replace(s, swaps[i], swaps[i+1], 1)
			if next == s {
				t.Fatalf("this checkout's %s has no %q to replace", stateName, swaps[i])
			}
			s = next
		}
		return s
	}
	// the second worker needs the queue it takes its work from (DGO-4038), so an office takes both back
	tookBack := defWith("n8n-worker-2:     { enabled: false }", "n8n-worker-2:     { state: enabled, by: cli }",
		"n8n-queue:        { enabled: false }", "n8n-queue:        { state: enabled, by: cli }",
		"supabase-studio:  { enabled: false }", "supabase-studio:  { state: archived }")
	unnamed := regexp.MustCompile(`(?m)^  n8n-(postgres|queue|worker-2): .*\n`).ReplaceAllString(string(defState), "")
	if strings.Contains(unnamed, "\n  n8n-queue:") || len(unnamed) == len(defState) {
		t.Fatal("platform.state.default.yaml names n8n's parts in another shape")
	}
	choseOff := defWith("n8n-worker-2:     { enabled: false }", "n8n-worker-2:     { state: disabled, by: cli }")
	pgOff := defWith("n8n-postgres:     { enabled: false }", "n8n-postgres:     { state: disabled, by: cli }")
	cases := []renderCase{
		{name: "this checkout as committed: a remote: block with a linked office", argv: render},
		{name: "a new office: the product default, its parts named off (DGO-2542)", argv: render,
			state: string(defState), files: map[string]string{".env": "BUSINESS_NAME=Bina\n"}},
		{name: "a new office that took its second worker back, and a part named twice the old way", argv: render,
			state: tookBack, files: map[string]string{".env": "BUSINESS_NAME=Bina\n"}},
		// a running office whose state was made again from the product default (dgo-extend's converge): what its
		// previous compile ran by its own line stays on (n8n-postgres); what it did not run stays off (Studio); a
		// part its previous compile served that is an app now (apitools-asr, hear since DGO-3808) is no part to
		// keep, and both twins read it so; what the office chose off goes (the worker)
		{name: "a running office given the product default: the parts it ran stay, the one it chose off goes", argv: render,
			state: choseOff, files: map[string]string{".env": "BUSINESS_NAME=Bina\n",
				".generated/resolved.json":   `{"order": ["n8n", "supabase", "apitools"], "migrated": ["n8n", "supabase", "apitools", 7]}`,
				".generated/parts.off":       "supabase-studio\n",
				".generated/parts.served":    "apitools-asr\n",
				".generated/parts/stale.yml": "services: {}\n"}},
		// DGO-4038: n8n added today to an office whose state has no line for its parts starts at its smallest, as the
		// product default has it — the previous compile is known and did not run it
		{name: "an office that adds n8n later, its parts named nowhere: as a new office starts it", argv: render,
			state: unnamed, files: map[string]string{".env": "BUSINESS_NAME=Bina\n",
				".generated/resolved.json": `{"order": ["supabase"], "migrated": ["supabase"]}`}},
		// n8n's own Postgres holds n8n's database: it runs whatever the state says, so no line points n8n at an
		// empty one
		{name: "a part whose store holds data runs, chosen off or not", argv: render,
			state: pgOff, files: map[string]string{".env": "BUSINESS_NAME=Bina\n", "data/n8n/db/PG_VERSION": "17\n"}},
		{name: "a part that cannot be left out: PARTS REFUSED, before anything is written", argv: render,
			state: string(defState), files: map[string]string{".env": "BUSINESS_NAME=Bina\n"},
			setup: func(t *testing.T, _ []string, dir string) {
				p := filepath.Join(dir, "apps", "n8n", "docker-compose.yml")
				b, err := os.ReadFile(p)
				if err != nil {
					t.Fatal(err)
				}
				// n8n main made to need its own Postgres again: the part cannot be off without it
				text := strings.Replace(string(b), "    depends_on:\n      redis:\n        condition: service_healthy\n",
					"    depends_on:\n      n8n-postgres:\n        condition: service_healthy\n      redis:\n        condition: service_healthy\n", 1)
				if text == string(b) {
					t.Fatal("n8n main's depends_on was not found to change")
				}
				put(t, dir, "apps/n8n/docker-compose.yml", text)
			}},
		// DGO-2368: an office beside another stack on one engine gives the shared network a name of its own
		{name: "shared network: a name in .env — the overlay with the name and a label for every compiled service", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nBBOX_SHARED_NETWORK=first\nBBOX_SHARED_NETWORK=\"office-b.net_1\"   \r\n"}},
		{name: "shared network: the default written out — no overlay, and one an earlier render left is removed", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nBBOX_SHARED_NETWORK=traefik-network\n"},
			setup: func(t *testing.T, _ []string, dir string) {
				put(t, dir, ".generated/shared-network.override.yml", "networks: {}\n")
			}},
		{name: "shared network: a reference is no name — FATAL, as reconcile.py stops", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nOFFICE_NET=office-net\nBBOX_SHARED_NETWORK=${OFFICE_NET}\n"}},
		{name: "shared network: a space inside its quotes — FATAL, spelled as repr() spells it", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nBBOX_SHARED_NETWORK=\" beside it's \"\n"}},
		{name: "shared network: one of docker's own names — FATAL", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nBBOX_SHARED_NETWORK=host\n"}},
		{name: "shared network: a line that means to name it and is not read (export) — FATAL, never «no name»", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nexport BBOX_SHARED_NETWORK=office-net\n"}},
		{name: "shared network: a byte-order mark before the line that names it — FATAL, the line as repr() spells it", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": string(rune(0xFEFF)) + "BBOX_SHARED_NETWORK=office-net\nBUSINESS_NAME=Bina\n"}},
		{name: "shared network: the key in a comment and in another key's value — no name, no overlay", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\n# BBOX_SHARED_NETWORK=office-net\nNOTE=see BBOX_SHARED_NETWORK = in the docs\n"}},
		// DGO-2050: a linked office's door narrowed to /s/, opened to the internet on this office's edge
		{name: "a published door: zz-public.yaml beside zz-serve.yaml", argv: render,
			state: withoutRemote(state) + publishShapes,
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "a published door off this office's domain: PUBLISH PLAN REFUSED, as reconcile.py stops", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "sign.staging.digital-office.co.il", "sign.example.com", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "a published door on a name the office already routes (console): PUBLISH PLAN REFUSED", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "host: sign.staging", "host: console.staging", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "an exact door path beside a prefix: Path() || PathPrefix(), the asked paths sorted", argv: render,
			state: withoutRemote(state) + strings.Replace(strings.Replace(publishShapes,
				"paths: [/s/], public: true}", "paths: [/s/, /sign], public: true}", 1),
				"door: esign-public.hp-laptop, paths: [/s/]}", "door: esign-public.hp-laptop, paths: [/sign, /s/]}", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "a path outside the door's own: left out with a line, the render goes on", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes,
				"door: esign-public.hp-laptop, paths: [/s/]}", "door: esign-public.hp-laptop, paths: [/api/]}", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "a door no linked office gives: left out with a line, the render goes on", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "door: esign-public.hp-laptop", "door: nothere.hp-laptop", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "publish paths that are no list: PUBLISH PLAN REFUSED, spelled as repr() spells them", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes,
				"door: esign-public.hp-laptop, paths: [/s/]}", "door: esign-public.hp-laptop, paths: s}", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "a door its office did not narrow: left out with a line, the render goes on", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, ", paths: [/s/], public: true}", "}", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		{name: "a door its office did not open to the internet: left out with a line, the render goes on", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, ", public: true}", "}", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n"}},
		// DGO-2125: a further domain the office declares its own (PUBLISH_DOMAINS) — the company's name, not staging
		{name: "a published door under a further domain the office declares (PUBLISH_DOMAINS)", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "sign.staging.digital-office.co.il", "sign.bina-solutions.co.il", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n" +
				"PUBLISH_DOMAINS=\" .Bina-Solutions.co.il, x.example\"\n"}},
		{name: "a host that only ends like a declared domain: PUBLISH PLAN REFUSED, every domain named", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "sign.staging.digital-office.co.il", "sign.evilbina-solutions.co.il", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\nPUBLISH_DOMAINS=bina-solutions.co.il\n"}},
		{name: "a further domain that is no domain: PUBLISH PLAN REFUSED, each by name", argv: render,
			state: withoutRemote(state) + publishShapes,
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\n" +
				"PUBLISH_DOMAINS=bina-solutions.co.il:443,93.184.216.2 localhost\n"}},
		{name: "the office's own name under a further domain that is its parent: PUBLISH PLAN REFUSED", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "sign.staging.digital-office.co.il", "staging.digital-office.co.il", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=staging.digital-office.co.il\nPUBLISH_DOMAINS=digital-office.co.il\n"}},
		{name: "an office with no public domain publishes under no further one: PUBLISH PLAN REFUSED", argv: render,
			state: withoutRemote(state) + strings.Replace(publishShapes, "sign.staging.digital-office.co.il", "sign.bina-solutions.co.il", 1),
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_DOMAIN=localhost\nPUBLISH_DOMAINS=bina-solutions.co.il\n"}},
		{name: "the office's vault on a herd office, every declared document present (render_vault)", argv: render,
			files: map[string]string{".env": "BUSINESS_NAME=Bina\nDEPLOYMENT_NAME=bina\nDGO_OFFICE_ID=hp-laptop\n"},
			setup: func(t *testing.T, _ []string, dir string) { copyVaultSources(t, dir) }},
		// the vault's other branches (its second reader's list): no declaration, odd declarations, odd sources
		{name: "no vault declaration: a vault left from an earlier render is removed", argv: render,
			files: map[string]string{vaultManifestRel: removed},
			setup: func(t *testing.T, _ []string, dir string) {
				put(t, dir, ".generated/vault/Notes/mine.md", "x")
				put(t, dir, ".generated/vault/Office/old.md", "y")
			}},
		{name: "a vault declared oddly: a null row, generated as a str, a CRLF source, one not UTF-8, one missing", argv: render,
			files: map[string]string{
				vaultManifestRel: "version: 1\ngenerated: \"apps index\"\nnotes:\n  - null\n  - {to: Office/a.md}\n" +
					"  - {to: Office/b.md, from: docs/b.md, title: \"  B  \"}\n  - {to: Office/c.md, from: docs/c.md}\n" +
					"  - {to: Office/gone.md, from: docs/none.md}\n",
				"docs/b.md": "line one\r\nline two", "docs/c.md": "a bad \xff byte\n",
				".env": "BUSINESS_NAME=Bina\nDGO_OFFICE_ID=client-x\n"},
			setup: func(t *testing.T, _ []string, dir string) { put(t, dir, ".generated/vault/Old/stale.md", "z") }},
		{name: "a vault whose `generated` is a mapping, its diagrams odd: not JSON, a file named .json", argv: render,
			files: map[string]string{
				vaultManifestRel:                    "generated: {diagrams: 1, inventory: 1}\n",
				"apps/archify/diagrams/broken.json": "{not json",
				"apps/archify/diagrams/.json":       `{"diagram_type": "flow"}`,
				"apps/archify/diagrams/titled.json": `{"meta": {"title": "  T  "}, "diagram_type": ""}`}},
		{name: "an empty vault declaration: the start of a vault and its manifest", argv: render,
			files: map[string]string{vaultManifestRel: ""}},
		{name: "a vault declaration PyYAML refuses: no vault", argv: render,
			files: map[string]string{vaultManifestRel: "notes: [\n"}},
		{name: "a diagram that is a list: render stops, as reconcile.py does", argv: render, dies: true,
			files: map[string]string{"apps/archify/diagrams/list.json": "[1, 2]"}},
		{name: "a vault note whose `to` is a number: render stops after the vault's folder is made", argv: render, dies: true,
			files: map[string]string{vaultManifestRel: "generated: [index]\nnotes:\n  - {to: 5, from: AGENTS.md}\n"}},
		// the release lane's seven vault cases (its own twin, written beside this one; the coordinator's order,
		// DGO-1745: one twin is kept, and it answers every case either wrote)
		{name: "the vault on a herd office: the herd's documents too, an earlier render's stale notes taken out", argv: render,
			files: map[string]string{".env": "DEPLOYMENT_NAME= Bina \nDGO_OFFICE_ID=macbook\n",
				".generated/vault/Old/stale.md": "x\n", ".generated/vault/Apps/gone.md": "y\n",
				".generated/vault/.vault-manifest.json": "{}\n", ".generated/vault/Empty/.keep": "",
				"apps/archify/diagrams/.hidden.json":   `{"meta":{"title":"  hidden "},"diagram_type":" flow "}`,
				"apps/archify/diagrams/zz-broken.json": "{not json", "apps/archify/diagrams/zz-untitled.json": `{"meta":null}`},
			setup: func(t *testing.T, _ []string, dir string) { copyVaultSources(t, dir) }},
		{name: "a vault declared by hand: a source gone, one not UTF-8, a CRLF one, rows to skip, generated as one text", argv: render,
			state: withApps(t, state, "enabled", "zz-vault"),
			files: map[string]string{".env": "DGO_OFFICE_ID=a-client\n",
				vaultManifestRel: "version: 1\nnotes:\n" +
					"  - {to: \"Office/gone.md\", from: context/no-such-doc.md, title: \"  gone  \"}\n" +
					"  - {to: \"Office/latin.md\", from: zz/latin.md}\n  - {to: \"Office/crlf.md\", from: zz/crlf.md, title: crlf}\n" +
					"  - {to: \"\", from: x}\n  - null\n  - {to: \"Office/dir.md\", from: zz}\n  - {to: \"Office/num.md\", from: 2024, title: n}\n" +
					"herd_docs:\n  - {to: \"Herd/h.md\", from: zz/latin.md}\ngenerated: \"apps,inventory,index\"\n",
				"zz/latin.md": "caf\xe9 \xe2\x82\n\xf0\x9f\x98", "zz/crlf.md": "a\r\nb",
				// validate refuses an agent.context that is not there (enabled or not), so the brief exists: CRLF
				// and the spaces strip() takes
				"apps/zz-vault/NOPE.md": "  the brief\r\nline two\r\n\r\n",
				"apps/zz-vault/app.json": manifestJSON("zz-vault", `"agent":{"context":" NOPE.md "},
					"capabilities":[{"name":"zv","type":"service"},{"name":"zw","type":"service","endpoint":"http://zw:1"}],
					"routing":[{"host":"zv","port":80,"module":{"alias":"zv","embed":false}},{"host":"zw","port":81,"service":"zw","module":{"alias":"zw","name":"w","icon":"x","group":"עסק"}}]`)}},
		{name: "an empty vault declaration: an empty vault, and its manifest", argv: render,
			files: map[string]string{vaultManifestRel: "# nothing yet\n"}},
		{name: "no vault declaration: an earlier render's vault taken away whole", argv: render,
			files: map[string]string{vaultManifestRel: removed,
				".generated/vault/Office/x.md": "x\n", ".generated/vault/.vault-manifest.json": "{}\n"}},
		{name: "a vault declaration PyYAML refuses: no vault, the earlier one taken away", argv: render,
			files: map[string]string{vaultManifestRel: "notes: [\n", ".generated/vault/Office/x.md": "x\n"}},
		{name: "a vault declaration that is a list: no vault", argv: render,
			files: map[string]string{vaultManifestRel: "- to: x\n  from: y\n"}},
		{name: "a vault row that is no mapping: reconcile.py raises", argv: render, dies: true,
			files: map[string]string{vaultManifestRel: "notes: [just-a-name]\n"}},
		// the console's bar on a phone: an app that asks for it says `tab: true`, and the tile carries it — on an
		// embedded tile and a framed one; a false carries nothing. (A word or a number the manifest schema refuses —
		// «'routing'[1].module.tab must be boolean» — and then the whole render stops before any tile: with them in it
		// this case compared two refusals and no tile at all, measured 2026-11-20, DGO-2122. reconcile.py's `is True`
		// on such values is pinned in platform/manager/test_resolve.py instead.)
		{name: "tiles that ask for the phone bar: tab true on an embedded and a framed one, nothing for false (DGO-1800)", argv: render,
			state: withApps(t, state, "enabled", "zz-tab"),
			files: map[string]string{"apps/zz-tab/app.json": manifestJSON("zz-tab", `"routing":[`+
				`{"host":"zt","port":80,"module":{"id":"zt","alias":"zt","name":"t","icon":"x","group":"עסק","tab":true}},`+
				`{"host":"zu","port":81,"module":{"id":"zu","alias":"zu","name":"u","icon":"x","group":"עסק","external":true,"tab":true}},`+
				`{"host":"zw","port":83,"module":{"id":"zw","alias":"zw","name":"w","icon":"x","group":"עסק","tab":false}}]`)}},
		// the bar's raised middle button (DGO-1892): `tab: "center"` is carried as written, on an embedded and a framed tile
		{name: "a tile that asks for the bar's centre: tab \"center\" on an embedded and a framed one (DGO-1892)", argv: render,
			state: withApps(t, state, "enabled", "zz-tab"),
			files: map[string]string{"apps/zz-tab/app.json": manifestJSON("zz-tab", `"routing":[`+
				`{"host":"zt","port":80,"module":{"id":"zt","alias":"zt","name":"t","icon":"x","group":"עסק","tab":"center"}},`+
				`{"host":"zu","port":81,"module":{"id":"zu","alias":"zu","name":"u","icon":"x","group":"עסק","external":true,"tab":"center"}}]`)}},
		// the phone home's folder an app's tile stands in (DGO-4636): its name is carried on an embedded and a framed tile
		{name: "tiles that stand in a folder of the phone's home: its name on an embedded and a framed one (DGO-4636)", argv: render,
			state: withApps(t, state, "enabled", "zz-tab"),
			files: map[string]string{"apps/zz-tab/app.json": manifestJSON("zz-tab", `"routing":[`+
				`{"host":"zt","port":80,"module":{"id":"zt","alias":"zt","name":"t","icon":"x","group":"עסק","clipboard":"read","folder":"Our Apps","home":true}},`+
				`{"host":"zu","port":81,"module":{"id":"zu","alias":"zu","name":"u","icon":"x","group":"עסק","external":true,"folder":"Our Apps","home":true}}]`)}},
		// …and a LINKED office's tile of such an app (DGO-2122): its place read from THIS office's copy of the manifest
		// (serve.module_tab), on the module the tile opens only — a true, a false, a module id the app does not
		// declare, and a peer that names no module (the app's id then, which no module here is)
		{name: "linked tiles take the bar's place their app asks for here: true only, on the module the tile opens (DGO-2122)", argv: render,
			state: withoutRemote(state) + "remote:\n- office: hp-laptop\n  address: 10.79.9.2\n  label: HP\n  apps:\n" +
				"  - {app: zz-tab, alias: zt, port: 80, module: {kind: external, id: zt}}\n" +
				"  - {app: zz-tab, alias: zu, port: 81, module: {kind: embedded, id: zu}, host: zu.localhost}\n" +
				"  - {app: zz-tab, alias: zw, port: 83, module: {kind: external, id: zw}}\n" +
				"  - {app: zz-tab, alias: zq, port: 85, module: {kind: external, id: nosuch}}\n" +
				"  - {app: zz-tab, alias: zr, port: 86}\n",
			files: map[string]string{"apps/zz-tab/app.json": manifestJSON("zz-tab", `"routing":[`+
				`{"host":"zt","port":80,"module":{"id":"zt","alias":"zt","name":"t","icon":"x","group":"עסק","tab":true}},`+
				`{"host":"zu","port":81,"module":{"id":"zu","alias":"zu","name":"u","icon":"x","group":"עסק","external":true,"tab":true}},`+
				`{"host":"zw","port":83,"module":{"id":"zw","alias":"zw","name":"w","icon":"x","group":"עסק","tab":false}}]`)}},
		// a memory limit an .env sets too high (DGO-1797, package 7): the warning render prints on stderr — an .env
		// value raising a service above its app's declared 512m; a literal far past half of any machine (G30's, not
		// this), an int, a word and a reference with nothing set say nothing
		{name: "memory limits set too high: .env above the app's declaration, one past half the machine (DGO-1797)", argv: render,
			state: withApps(t, state, "enabled", "zz-ceil"),
			files: map[string]string{".env": "DEPLOYMENT_NAME=bina\nZZ_CEIL_MEM=\"2G\"\nZZ_CEIL_WORD=lots\n",
				"apps/zz-ceil/app.json": manifestJSON("zz-ceil", `"compose":"docker-compose.yml","resources":{"memory":"512m"}`),
				"apps/zz-ceil/docker-compose.yml": "services:\n" +
					"  zz-ceil:\n    image: x\n    deploy: {resources: {limits: {memory: \"${ZZ_CEIL_MEM:-256M}\"}}}\n" +
					"  zz-ceil-big:\n    image: x\n    deploy: {resources: {limits: {memory: 4096G}}}\n" +
					"  zz-ceil-int:\n    image: x\n    deploy: {resources: {limits: {memory: 1048576}}}\n" +
					"  zz-ceil-word:\n    image: x\n    deploy: {resources: {limits: {memory: \"${ZZ_CEIL_WORD:-1G}\"}}}\n" +
					"  zz-ceil-unset:\n    image: x\n    deploy: {resources: {limits: {memory: \"${ZZ_CEIL_NONE-1G}\"}}}\n"}},
		{name: "memory limits within what the app declares: an empty .env value takes the compose's default (DGO-1797)", argv: render,
			state: withApps(t, state, "enabled", "zz-ceil"),
			files: map[string]string{".env": "DEPLOYMENT_NAME=bina\nZZ_CEIL_MEM=\n",
				"apps/zz-ceil/app.json": manifestJSON("zz-ceil", `"compose":"docker-compose.yml","resources":{"memory":"512m"}`),
				"apps/zz-ceil/docker-compose.yml": "services:\n  zz-ceil:\n    image: x\n" +
					"    deploy: {resources: {limits: {memory: \"${ZZ_CEIL_MEM:-256M}\"}}}\n"}},
		// an .env value an app declares holds its resources for ever (DGO-1848): said for a value that starts with the
		// declared text (a quoted one too, and with no `unless`: no hint); nothing for one that does not, or for the
		// machine that says it is there for the app (a value with spaces around its 1)
		{name: "an .env value that holds an app's resources for ever: said, unless the machine is there for it (DGO-1848)", argv: render,
			state: withApps(t, withApps(t, state, "enabled", "zz-held"), "enabled", "zz-kept"),
			files: map[string]string{".env": "DEPLOYMENT_NAME=bina\nZZ_HELD_KEEP=\"-1\"\nZZ_KEPT_KEEP=-5m\nZZ_KEPT_DEDICATED= 1 \nZZ_SHORT=10m\n",
				"apps/zz-held/app.json": manifestJSON("zz-held", `"resources":{"memory":"1g","forever":[`+
					`{"env":"ZZ_HELD_KEEP","starts_with":"-","why":"a model stays loaded for ever","unless":"ZZ_HELD_DEDICATED"},`+
					`{"env":"ZZ_SHORT","starts_with":"-","why":"never said"},`+
					`{"env":"ZZ_HELD_KEEP","starts_with":"-1","why":"no unless: said with no hint"}]}`),
				"apps/zz-kept/app.json": manifestJSON("zz-kept", `"resources":{"forever":[`+
					`{"env":"ZZ_KEPT_KEEP","starts_with":"-","why":"held","unless":"ZZ_KEPT_DEDICATED"}]}`)}},
		{name: "a linked office's tiles with a null order and a word beside numbers: 900, and the whole render (DGO-627)", argv: render,
			state: withoutRemote(state) + strings.NewReplacer("order: 2.5", "order: null", "order: 260", "order: soon").Replace(remoteShapes)},
		{name: "every app enabled, a real domain, a CRLF .env with a stale slug and bytes that are not UTF-8", argv: render, state: all,
			files: map[string]string{".env": envDomain}},
		{name: "every app enabled on a .localhost edge with a port: framed hosts and their port twins", argv: render, state: all,
			files: map[string]string{".env": envLocalPort}},
		{name: "a moved office: its former names sent on; a non-name, a .localhost name, a repeat and a parent left out (DGO-2013)", argv: render, state: all,
			files: map[string]string{".env": envDomain + "DGO_FORMER_DOMAINS= Staging.Example.net., bad_name, x.localhost, staging.example.net,old-name.example.org,example.co.il\r\n"}},
		{name: "a moved office keeps the hosts it still declares at an old name out of the https fallback (DGO-2013)", argv: render, state: all,
			files: map[string]string{".env": envDomain + "DGO_FORMER_DOMAINS=staging.example.net\r\nDRIVE_BASE_URL=drive.staging.example.net\r\n" +
				"CHAT_BASE_URL=HTTPS://Chat.Staging.Example.net.:443/x\r\nDGO_LINK_HOST=link.staging.example.net\r\n" +
				"CONNECTIONS_PUBLIC_URL=https://connections.staging.example.net/x\r\nMAIL_FQDN=mail.staging.example.net\r\n" +
				"FROM_EMAIL=a@staging.example.net\r\nDUP_BASE_URL='drive.staging.example.net'\r\nOTHER_BASE_URL=https://x.example.org/\r\n" +
				"REF_BASE_URL=meet.${DEPLOYMENT_DOMAIN}\r\nOLD_BASE_URL=old.${DGO_FORMER_DOMAINS}\r\nTWICE_BASE_URL=a.staging.example.net\r\n" +
				"TWICE_BASE_URL=b.staging.example.net\r\nlower_BASE_URL=low.staging.example.net\r\n"}},
		// DGO-3211: vps1's http://knesset.cloud/ answered 200 in cleartext — an app on a domain of its own is sent to
		// https on port 80 by its exact hosts, and https-redirect is told them; the office's name, an address, a private
		// name, a former name, a name with its trailing dot and an entry with its own labels are not. This checkout's
		// state, not `all`: every app enabled stops the render (exit 1) before zz-https.yaml and the overlay are written,
		// so a case on it compares nothing of this (a mutant of either half passed there)
		{name: "an app published on a domain of its own: port 80 names its exact hosts, and the answering app is told them (DGO-3211)", argv: render,
			state: withoutRemote(state),
			files: map[string]string{".env": envDomain + "DGO_FORMER_DOMAINS=staging.example.net,bad_name\r\n" +
				"BS_GROUP_BASE_URL=bs.own-name.org\r\nAZARIA_GROUP_BASE_URL=HTTPS://Group.Own-Name.ORG:8443/x\r\n" +
				"AZARIA_BASE_URL=bs.own-name.org\r\nBINA_DS_BASE_URL=start.own-name.org.\r\nACCOUNTING_BASE_URL=93.184.216.2\r\n" +
				"ARCHIFY_BASE_URL=archify.office.internal\r\nFORGE_BASE_URL=forge.staging.example.net\r\n" +
				"DRIVE_BASE_URL=drive.own-name.org\r\nGIT_BASE_URL=gitold.example.co.il\r\n"}},
		{name: "the console on the LAN under its name: every shared app's lan form (DGO-1126)", argv: render,
			state: withApps(t, withoutRemote(state), "enabled", "lan-console") + remoteShapes,
			files: map[string]string{".env": envLocalPort + "LAN_ADDRESS=192.168.16.100\nLAN_PORT= 8081 \n"}},
		{name: "the console on the LAN under a name the office chose", argv: render,
			state: withApps(t, withoutRemote(state), "enabled", "lan-console") + remoteShapes,
			files: map[string]string{".env": envLocalPort + "LAN_ADDRESS=192.168.16.100\nLAN_DOMAIN=lan.office.example\n"}},
		{name: "--json: the diagnostics on stderr", argv: []string{"render", "--json", "--app", "ignored"}, state: withApps(t, withoutRemote(state), "enabled", "drive", "indox")},
		{name: "an app pulled in as a provider, a disabled app, bridged legacy capabilities", argv: render,
			state: withApps(t, withApps(t, state, "enabled", "drive", "mail", "indox", "project-pln"), "disabled", "git", "bina-ds")},
		{name: "a provider binding between two providers of one capability", argv: render,
			state: withApps(t, state, "enabled", "zz-users") + "bindings:\n  sql: { provider: zz-alt-db }\n",
			files: map[string]string{
				"apps/zz-alt-db/app.json":           manifestJSON("zz-alt-db", `"capabilities":[{"name":"sql","type":"service","endpoint":"http://zz-alt-db:5432"}],"compose":"docker-compose.yml"`),
				"apps/zz-alt-db/docker-compose.yml": "services:\n  zz-alt-db:\n    image: x\n",
				"apps/zz-users/app.json":            manifestJSON("zz-users", `"use":[{"capability":"sql"}]`),
			}},
		{name: "the product's binding decides between two providers the office runs neither of", argv: render,
			state: withApps(t, state, "enabled", "zz-c"), files: zzProviders(t)},
		{name: "the one provider the office runs decides before the product's binding", argv: render,
			state: withApps(t, state, "enabled", "zz-c", "zz-p1"), files: zzProviders(t)},
		{name: "a refused plan: the product's binding never starts a provider the office switched off", argv: render,
			state: withApps(t, withApps(t, state, "enabled", "zz-c"), "disabled", "zz-p2"), files: zzProviders(t)},
		{name: "nothing enabled: every list empty, every overlay absent", argv: render, state: "schema_version: 1\napps: {}\ninstances:\n"},
		{name: "the office in English (DGO-971): locale.json says so, in the same bytes", argv: render,
			state: "schema_version: 1\nlanguage: ' EN '\napps: {}\ninstances:\n"},
		{name: "an office: block, instances and the legacy serve: block", argv: render,
			state: strings.Replace(state, "\nremote:\n", "\noffice:\n  name: הלשכה\n  animal: elephant\n  hue: muted\nserve:\n", 1)},
		{name: "a remote block of every shape", argv: render, state: withoutRemote(state) + remoteShapes},
		{name: "the same without dgo-extend's identity.py: tiles without a mark", argv: render, state: withoutRemote(state) + remoteShapes,
			files: map[string]string{"apps/dgo-extend/identity.py": removed}},
		{name: "doors with no tile: an app's link capabilities, a door beside a tile, an office that gives only a door", argv: render,
			state: withApps(t, withoutRemote(state), "enabled", "zz-door") + remoteDoors,
			files: map[string]string{"apps/zz-door/app.json": manifestJSON("zz-door", zzDoor)}},
		{name: "SERVE PLAN REFUSED: doors that are not doors", argv: render, state: withoutRemote(state) + remoteBadDoors},
		{name: "on-demand apps (DGO-1270): their routers again on the waker, one wake service, a route with no sign-in", argv: render,
			state: withApps(t, state, "enabled", "cad", "app-management", "zz-od"),
			files: map[string]string{"apps/zz-od/app.json": manifestJSON("zz-od", `"routing":[{"host":"zod","port":80,"auth":"none","on_demand":{"idle":"45m"}}]`)}},
		{name: "ON DEMAND REFUSED: an idle window that is no duration", argv: render,
			state: withApps(t, state, "enabled", "app-management", "zz-od"),
			files: map[string]string{"apps/zz-od/app.json": manifestJSON("zz-od", `"routing":[{"host":"zod","port":80,"on_demand":{"idle":"2h\n"}}]`)}},
		{name: "on demand with no waker: nothing sleeps", argv: render,
			state: withApps(t, withApps(t, state, "enabled", "cad"), "disabled", "app-management")},
		{name: "a broker cutover: url_env, a routing service, blank_env out of order", argv: render,
			state: withApps(t, state, "enabled", "drive", "zz-broker"),
			files: map[string]string{"apps/zz-broker/app.json": manifestJSON("zz-broker", `"routing":[{"host":"zz","service":"zz-web","port":80,"auth":"none"}],
				"broker":{"url_env":"BROKER","blank_env":["Z_KEY","A_KEY","M KEY"],"entrypoint":["python","-m","app: run","--flag=#x"]},
				"observability":{"sentry_platform":"go","sentry_project":"zz-broker-project-with-a-long-name"}`)}},
		{name: "a tile that names no url: its door is the service and the port of its own route (DGO-4480)", argv: render,
			state: withApps(t, state, "enabled", "zz-nourl", "zz-nourl-two", "zz-nourl-door"),
			files: map[string]string{
				"apps/zz-nourl/app.json":      manifestJSON("zz-nourl", `"routing":[{"host":"zu","port":8080,"module":{"alias":"zu","name":"צו","icon":"x","group":"עסק"}}]`),
				"apps/zz-nourl-two/app.json":  manifestJSON("zz-nourl-two", `"routing":[{"host":"zv","port":81,"service":"zv-web","module":{"alias":"zv","name":"צב","icon":"x","group":"עסק","url_env":"ZV_URL"}}]`),
				"apps/zz-nourl-door/app.json": manifestJSON("zz-nourl-door", `"routing":[{"host":"zy","port":82,"module":{"alias":"zy","name":"צי","icon":"x","group":"עסק","tile":false}}]`)}},
		{name: "contributions, probes, owned providers and a connection read by two services", argv: render,
			state: withApps(t, state, "enabled", "zz-contrib", "n8n", "glitchtip"),
			files: map[string]string{"apps/zz-contrib/app.json": manifestJSON("zz-contrib", `"routing":[{"host":"zc","port":8080,"service":"zc-web",
				"module":{"alias":"zc","name":"צי","icon":"x","group":"עסק","url":"http://zc-web:8080","url_env":"ZC_URL","order":3}}],
				"connections":[{"id":"zc-token","required":true,"service":["zc-web","zc-runner"]},{"id":"zc-opt"}],
				"contributes":{"env":{"console":{"B":"2","A":"1"},"any-concurrency":{"X":"y"}},"volumes":{"n8n:n8n-worker":["./x:/x:ro"],"nope":["./y:/y"]},
				"connection_probes":{"zc-token":{"type":"tcp","port":1}},
				"connection_providers":[{"id":"zc-pass","_app":"first","kind":"password","fields":[{"name":"p","secret":true}]}]},
				"engine":{"id":"zc","profiles":[{"id":"main","display_name":"ראשי"}]},
				"capabilities":[{"name":"zc","type":"service","endpoint":"http://zc-web:8081/api","contract":"platform-service.v1","required_ops":["read"],"optional_ops":["write"]}],
				"agent":{"context":"AGENT.md","order":5}`),
				"apps/zz-contrib/AGENT.md": "# zc\n\nthe brief, with a trailing space \n\n"}},
		{name: "SERVE PLAN REFUSED: what is written before the refusal stays", argv: render,
			state: withoutRemote(state) + "remote:\n- office: macbook\n  address: 10.80.0.2\n  apps: [{app: x, port: 1}]\n- office: macbook\n  address: 10.79.1.2\n  apps: []\n- office: Q\n"},
		{name: "SERVE PLAN REFUSED: the address is this office's own (.dgo)", argv: render,
			state: withoutRemote(state) + "remote:\n- office: macbook\n  address: 10.79.3.2\n  apps: [{app: x, port: 1}]\n",
			files: map[string]string{".dgo/addressing.json": `{"self": "10.79.3.1", "pairs": [{"self": "10.79.3.2"}]}`}},
		{name: "SERVE PLAN REFUSED: remote: is not a list", argv: render, state: withoutRemote(state) + "remote: macbook\n"},
		{name: "a manifest with more after its object: json.loads' Extra data", argv: render,
			files: map[string]string{"apps/zz-extra/app.json": manifestJSON("zz-extra", "") + "\n{}"}},
		{name: "a manifest that is not JSON, in json.loads' words", argv: render,
			files: map[string]string{"apps/zz-broken/app.json": "{not json"}},
		{name: "a CRLF manifest that is not JSON: json.loads places the error in the text read_text gives it", argv: render,
			files: map[string]string{"apps/zz-crlf/app.json": "{\r\n  \"id\": \"zz-crlf\",\r\n  bad\r\n}\r\n"}},
		{name: "a manifest that is not UTF-8, of an app not even enabled: read_text raises before a byte is written", argv: render, dies: true,
			files: map[string]string{"apps/zz-latin/app.json": strings.Replace(manifestJSON("zz-latin", ""), "בדיקה", "caf\xe9", 1)}},
		{name: "a manifest that is a list: load_catalog's a[\"_dir\"] raises", argv: render, dies: true,
			files: map[string]string{"apps/zz-list/app.json": "[]"}},
		{name: "a manifest whose id is a mapping: str() of it, in its own key order", argv: render,
			files: map[string]string{"apps/zz-dictid/app.json": `{"id":{"b":1,"a":2.50},"layer":3}`}},
		{name: "a manifest whose layer is a mapping: str() of it, in its own key order", argv: render,
			files: map[string]string{"apps/zz-dictlayer/app.json": `{"id":"zz-dictlayer","layer":{"z":1,"y":[1.0, 1e16]}}`}},
		// past EVERY 3.12's limit, as writers_test's remote-set case nests (yamlish.maxJSONDepth says why): 5,000 was past
		// Windows' 3.12.10 (2,997) but not 3.12.3's or 3.12.14's (over 5,000, measured there), which decode it, and
		// load_catalog then raises TypeError on the list. Once the dies rule held dgo to what Python says before its
		// traceback (DGO-2511) — the instance sync's REFUSED line, which names the exception it caught (DGO-1920) —
		// the runner's 3.12 said something else there than dgo's «RecursionError» (run 45646669562, 2026-11-25; its
		// words were not printed then). Between the two limits the two answer differently, by design.
		{name: "a manifest nested past the recursion limit: json.loads raises", argv: render, dies: true,
			files: map[string]string{"apps/zz-deep/app.json": strings.Repeat("[", 30000) + strings.Repeat("]", 30000)}},
		{name: "a manifest holding an integer of 5000 digits: json.loads raises ValueError", argv: render, dies: true,
			files: map[string]string{"apps/zz-long/app.json": manifestJSON("zz-long", `"version":`+strings.Repeat("7", 5000))}},
		{name: "NaN and the infinities, which json.loads reads: validated, and written as Python writes them", argv: render,
			state: withApps(t, state, "enabled", "zz-nan"),
			files: map[string]string{
				"apps/zz-nan/app.json": manifestJSON("zz-nan", `"resources":{"cpus":NaN},"agent":{"context":"AGENT.md"},
					"capabilities":[{"name":"zn","type":"service","endpoint":"http://zn:1","limits":[Infinity,-Infinity,NaN,1e400,-0.0,1E5]}]`),
				"apps/zz-nan/AGENT.md": "# zn\n"}},
		{name: "NaN where the schema says integer: MANIFEST VALIDATION FAILED", argv: render,
			files: map[string]string{"apps/zz-nan/app.json": manifestJSON("zz-nan",
				`"routing":[{"host":"zn","port":80,"module":{"alias":"zn","name":"n","icon":"x","group":"עסק","order":NaN}}]`)}},
		{name: "MANIFEST VALIDATION FAILED", argv: render,
			files: map[string]string{"apps/zz-bad/app.json": manifestJSON("zz-bad", `"bogus":1,"routing":[{"host":"x","port":"80","auth":"SSO"}]`)}},
		{name: "RESOLVE FAILED: a capability no app provides", argv: render,
			state: withApps(t, state, "enabled", "zz-needy"),
			files: map[string]string{"apps/zz-needy/app.json": manifestJSON("zz-needy", `"use":[{"capability":"nothing-provides-this"}]`)}},
		{name: "a passthrough without its alias", argv: render, state: withApps(t, state, "enabled", "zz-pass"),
			files: map[string]string{"apps/zz-pass/app.json": manifestJSON("zz-pass", `"routing":[{"host":"zp","port":80,"module":{"name":"p","icon":"x","group":"עסק","passthrough":[{"path":"/ws","transport":"websocket"}]}}]`)}},
		{name: "a passthrough of an app that is not embedded", argv: render, state: withApps(t, state, "enabled", "zz-pass"),
			files: map[string]string{"apps/zz-pass/app.json": manifestJSON("zz-pass", `"routing":[{"host":"zp","port":80,"module":{"alias":"zp","embed":false,"passthrough":[{"path":"/ws","transport":"websocket"}]}}]`)}},
		{name: "a passthrough on a route outside the sign-in", argv: render, state: withApps(t, state, "enabled", "zz-pass"),
			files: map[string]string{"apps/zz-pass/app.json": manifestJSON("zz-pass", `"routing":[{"host":"zp","port":80,"auth":"none","module":{"alias":"zp","name":"p","icon":"x","group":"עסק","passthrough":[{"path":"/ws","transport":"websocket"}]}}]`)}},
		{name: "no console app: a passthrough has nowhere to go", argv: render,
			files: map[string]string{"platform-base/console/app.json": removed}},
		{name: "a passthrough at the console's root, carved out of its reserved paths", argv: render, state: withApps(t, state, "enabled", "zz-pass"),
			files: map[string]string{"apps/zz-pass/app.json": manifestJSON("zz-pass", `"routing":[{"host":"zp","port":80,"module":{"alias":"zp","name":"p","icon":"x","group":"עסק",
				"passthrough":[{"path":"/api","transport":"http","mount":"root","match":"prefix"},{"path":"/ws","transport":"websocket","strip_mount_prefix":false}]}}]`)}},
		{name: "two providers of one name: the blueprint is refused before it is written", argv: render,
			state: withApps(t, state, "enabled", "zz-one", "zz-two"),
			files: map[string]string{
				"apps/zz-one/app.json": manifestJSON("zz-one", `"routing":[{"host":"one","port":80,"auth":"sso","sso":{"slug":"one","default_host":"one.localhost","display_name":"Same","base_url_env":"ONE_URL"}}]`),
				"apps/zz-two/app.json": manifestJSON("zz-two", `"routing":[{"host":"two","port":80,"auth":"sso","sso":{"slug":"two","default_host":"two.localhost","display_name":"Same","base_url_env":"TWO_URL","local_twin":true}}]`),
			}},
		{name: "a route with a chain of its own: app middlewares on the entry, path-scoped sub-routes on both hosts (DGO-1594)", argv: render,
			state: withApps(t, withoutRemote(state), "enabled", "zz-chain"),
			files: map[string]string{".env": envLocalPort,
				"apps/zz-chain/app.json": manifestJSON("zz-chain", `"routing":[{"host":"zc","port":80,"auth":"sso",
				"sso":{"slug":"zc","display_name":"ZC","default_host":"zc.localhost","base_url_env":"ZC_BASE_URL","local_twin":true},
				"middlewares":["zz-embed","zz-second"],
				"sub_routes":[{"name":"push","path":"/rest/push","priority":200,"on":"host","middlewares":["zz-push"]},
				{"name":"frame-push","path":"/rest/push","priority":200,"on":"framed","middlewares":["zz-frame-push"]},
				{"name":"no-priority","path":"/quiet","on":"host"}],
				"module":{"alias":"zc","name":"צ","icon":"x","group":"עסק","embed":false,"external":true}}]`)}},
		// A refused declaration is a SENTENCE, not a traceback (`dies` is for the cases where Python
		// really raises): both twins must print the same one and change nothing.
		{name: "a declared middleware that names its own provider: refused, both twins, the same sentence", argv: render,
			state: withApps(t, withoutRemote(state), "enabled", "zz-mwref"),
			files: map[string]string{"apps/zz-mwref/app.json": manifestJSON("zz-mwref", `"routing":[{"host":"zm","port":80,"auth":"sso","middlewares":["zm-console@file"]}]`)}},
		{name: "a routing sub_route without its path: a sentence naming the field, never a traceback", argv: render,
			state: withApps(t, withoutRemote(state), "enabled", "zz-subpath"),
			files: map[string]string{"apps/zz-subpath/app.json": manifestJSON("zz-subpath", `"routing":[{"host":"zs","port":80,"auth":"sso","sub_routes":[{"name":"push"}]}]`)}},
		{name: "a routing entry without its host: reconcile.py raises", argv: render, state: withApps(t, state, "enabled", "zz-hostless"), dies: true,
			files: map[string]string{"apps/zz-hostless/app.json": manifestJSON("zz-hostless", `"routing":[{"port":80}]`)}},
		{name: "a contribution whose volumes are null: .extend(None) raises", argv: render, dies: true,
			state: withApps(t, state, "enabled", "zz-vols", "n8n"),
			files: map[string]string{"apps/zz-vols/app.json": manifestJSON("zz-vols", `"contributes":{"volumes":{"n8n":null}}`)}},
		agentIndexCase(t, state),
		{name: "a remote office's orders with a NaN among them: the tiles in sorted()'s order", argv: render,
			state: withoutRemote(state) + "remote:\n- office: macbook\n  address: 10.79.3.2\n  apps:\n  - {app: a, port: 1, order: 1}\n" +
				"  - {app: b, port: 2, order: .nan}\n  - {app: c, port: 3, order: 2}\n  - {app: d, port: 4, order: 0.5}\n"},
		{name: "orders that are a mapping and lists — each read as 900 (DGO-627) — and a description that is a mapping with typed keys: spelled as str() spells it", argv: render,
			state: "schema_version: 1\napps: {}\nremote:\n- office: macbook\n  address: 10.79.3.2\n  apps:\n" +
				"  - {app: a, port: 1, order: {1: x, 2.5: y, null: z, '3': w}, desc: {1: x, 2.5: y, null: z}}\n" +
				"  - {app: b, port: 2, order: [.nan, 1]}\n  - {app: c, port: 3, order: [{k: 1.0}, 1]}\n"},
		{name: "traefik's config directory is a file, nothing served or framed: unlink raises where the OS calls it no directory", argv: render,
			state: "schema_version: 1\napps: {}\ninstances:\n", dies: runtime.GOOS != "windows", // Windows answers "path not found", which missing_ok takes
			setup: func(t *testing.T, py []string, dir string) {
				os.RemoveAll(filepath.Join(dir, "platform-base", "traefik", "config"))
				put(t, dir, "platform-base/traefik/config", "a file\n")
			}},
		{name: "an archived file no one may read: copytree copies every other one, then raises", argv: render, dies: lockedOutHolds(t),
			setup: func(t *testing.T, py []string, dir string) { pyRender(t, py, dir) },
			hold: func(t *testing.T, dir string) func() {
				return lockedOut(t, filepath.Join(dir, ".generated", "registry", "agent-context.json"))
			}},
		{name: "a top-level file no one may read: the archive stops there, in the directory's own order", argv: render, dies: lockedOutHolds(t),
			setup: func(t *testing.T, py []string, dir string) { pyRender(t, py, dir) },
			hold: func(t *testing.T, dir string) func() {
				return lockedOut(t, filepath.Join(dir, ".generated", "glitchtip.projects.yml"))
			}},
		{name: "a generation numbered past 64 bits: the next one after it", argv: render,
			setup: func(t *testing.T, py []string, dir string) {
				put(t, dir, ".generated/generations/99999999999999999999/compose.yml", "old\n")
				put(t, dir, ".generated/compose.yml", "old\n")
			}},
		{name: "the state file is missing on a checkout that has compiled before", argv: render, state: noState,
			files: map[string]string{".generated/resolved.json": "{}"}},
		{name: "a first run: the state created from the product default", argv: render, state: noState},
		{name: "render again: the last render archived, nothing rewritten", argv: render,
			setup: func(t *testing.T, py []string, dir string) { pyRender(t, py, dir) }},
		{name: "a setgid directory and a read-only file in .generated/: archived with their modes (copystat's S_IMODE)", argv: render,
			setup: func(t *testing.T, py []string, dir string) {
				pyRender(t, py, dir)
				reg := filepath.Join(dir, ".generated", "registry")
				if err := os.Chmod(reg, 0o775|fs.ModeSetgid); err != nil { // the bits Windows has none of are ignored there
					t.Fatal(err)
				}
				if err := os.Chmod(filepath.Join(reg, "console.app_bases.json"), 0o444); err != nil {
					t.Fatal(err)
				}
			}},
		// The Dell, 2026-11-01 (DGO-1080): a compiled file another user left — root's, from a control plane
		// compiling in its container — whose bytes must change, is replaced. Windows refuses to remove a
		// read-only file, so both compilers stop there, as they did before.
		{name: "a compiled file this user may not write, whose bytes change: replaced", argv: render,
			dies: runtime.GOOS == "windows",
			setup: func(t *testing.T, py []string, dir string) {
				pyRender(t, py, dir)
				reg := filepath.Join(dir, ".generated", "registry", "console.app_bases.json")
				put(t, dir, ".generated/registry/console.app_bases.json", "stale\n")
				if err := os.Chmod(reg, 0o444); err != nil {
					t.Fatal(err)
				}
			}},
		{name: "an office no longer linked, overlays no longer needed: removed", argv: render,
			state: state,
			setup: func(t *testing.T, py []string, dir string) {
				pyRender(t, py, dir)
				put(t, dir, ".generated/connections.override.yml", "stale\n")
				put(t, dir, ".generated/registry/remote.gone.x.json", "{}\n")
				put(t, dir, ".generated/registry/remote..json", "{}\n")
				put(t, dir, ".generated/registry/remote.json", "{}\n")
				put(t, dir, stateName, withApps(t, withoutRemote(state), "disabled", "console", "app-management", "traefik", "authentik",
					"connections", "bina-ds", "computers", "git", "dgo-extend", "digital-assets"))
			}},
		// authentik is retired (DGO-3309): a state that still runs it, or binds identity to it, is refused by name —
		// forward-auth, the one identity provider left, would otherwise take that office over without its people
		{name: "a state that still enables the retired authentik: refused, the way named (DGO-3309)", argv: render,
			state: withApps(t, state, "enabled", "authentik")},
		{name: "a state that binds identity to the retired authentik: refused, the way named (DGO-3309)", argv: render,
			state: stateWith("\nbindings:\n  identity: forward-auth\n", "\nbindings:\n  identity: authentik\n  zz-retired-was: authentik\n")},
		{name: "twenty-two generations: the oldest pruned, the next numbered after the highest", argv: render,
			setup: func(t *testing.T, py []string, dir string) {
				for i := 1; i <= 22; i++ {
					put(t, dir, fmt.Sprintf(".generated/generations/%04d/compose.yml", i*3), "old\n")
				}
				put(t, dir, ".generated/generations/notes/x", "kept\n")
				put(t, dir, ".generated/plans/0001.yaml", "plan: '0001'\n")
			}},
		{name: "a CPU plan naming a service the compiled set no longer has", argv: render,
			setup: func(t *testing.T, py []string, dir string) {
				put(t, dir, ".generated/cpu-budget.yml", "services:\n  traefik-deployment:\n    deploy: {resources: {limits: {cpus: '0.5'}}}\n  plane-mq:\n    deploy: {resources: {limits: {cpus: '1'}}}\n")
			}},
		// an app's instances (DGO-1920): render syncs instances/ from `app_instances:` before it reads the catalog
		{name: "two instances of an app: their folders generated, every name, path, volume and port the copy's (DGO-1920)", argv: render,
			state: withoutRemote(state) + "app_instances:\n  zz-inst-3: {of: zz-inst, key: '3'}\n" +
				"  zz-inst-2:\n    of: zz-inst\n    key: '2'\n    title: {he: שני, en: Second}\n    env: {EXTRA: 1, FLAG: true}\n",
			files: zzInstances()},
		{name: "instances refused, each for its reason, a row that is no mapping, an orphan folder removed, an unmarked one kept", argv: render,
			state: withoutRemote(state) + "app_instances:\n" +
				"  traefik-2: {of: traefik, key: '2'}\n  zz-inst-x: {of: zz-inst, key: X}\n  zz-nope-2: {of: zz-nope, key: '2'}\n" +
				"  zz-inst-9: {of: zz-inst, key: '8'}\n  Bad_Id: {of: zz-inst, key: '2'}\n  zz-inst-n: {of: zz-inst}\n  zz-row: plain\n" +
				"  zz-once-2: {of: zz-once, key: '2'}\n  zz-lab-2: {of: zz-lab, key: '2'}\n  zz-hook-2: {of: zz-hook, key: '2'}\n" +
				"  zz-env-2: {of: zz-env, key: '2'}\n  zz-addr-2: {of: zz-addr, key: '2'}\n  zz-inst-7: {of: zz-inst, key: 7}\n",
			files: withFiles(zzInstances(), map[string]string{
				"instances/zz-gone-2/.instance": "{\"of\": \"zz-gone\", \"key\": \"2\"}\n",
				"instances/zz-gone-2/app.json":  manifestJSON("zz-gone-2", ""),
				"instances/zz-hand/app.json":    manifestJSON("zz-hand", ""),
			})},
		{name: "an instance whose app is a mapping: the whole sync said in one line, the render goes on", argv: render,
			state: withoutRemote(state) + "app_instances:\n  zz-inst-2: {of: {a: 1}, key: '2'}\n", files: zzInstances()},
		{name: "an instance written before with CRLF lines: read as Python reads it, not written again", argv: render,
			state: withoutRemote(state) + "app_instances:\n  zz-inst-2: {of: zz-inst, key: '2'}\n", files: zzInstances(),
			setup: func(t *testing.T, py []string, dir string) {
				pyRender(t, py, dir)
				p := filepath.Join(dir, "instances", "zz-inst-2", ".instance")
				raw, err := os.ReadFile(p)
				if err != nil {
					t.Fatal(err)
				}
				put(t, dir, "instances/zz-inst-2/.instance", strings.ReplaceAll(string(raw), "\n", "\r\n"))
			}},
	}
	runRenderCases(t, cases)
}

// agentIndexCase (DGO-2822): an app this office uses through a linked office is in the agent's index, titled with
// that office and with its link door as the endpoint — the named office's, never the first that gives it; a door
// with no tile and no link_port at the app's own port; nothing for an office that gives no door, a name
// linked_from refuses, or an app without a brief.
func agentIndexCase(t *testing.T, state string) renderCase {
	t.Helper()
	files := map[string]string{"apps/zz-nobrief/app.json": manifestJSON("zz-nobrief", "")}
	for i, id := range []string{"zz-far", "zz-door", "zz-unpub", "zz-badname"} {
		files["apps/"+id+"/app.json"] = manifestJSON(id, fmt.Sprintf(`"agent":{"context":"AGENT.md","order":%d},`+
			`"capabilities":[{"name":%q,"type":"service","interface":"zz.v1","endpoint":"http://%s-api:8970","required_ops":["send"],"optional_ops":["get"]}],`+
			`"routing":[{"host":%q,"port":80,"auth":"sso","module":{"alias":%q}}],"connections":[{"id":"%s-account"}]`, 3-i, id, id, id, id, id))
		files["apps/"+id+"/AGENT.md"] = "The " + id + " app: ONE command, `./dgo " + id + " send`.\n"
	}
	return renderCase{name: "the agent's index: the apps a linked office runs, with its office and its door", argv: []string{"render"},
		state: linkedTo(t, withoutRemote(state), "zz-far", "vps1", "zz-door", "' Dell '", "zz-unpub", "vps1",
			"zz-badname", "7", "zz-nobrief", "vps1") + `remote:
- office: examplef
  address: 10.79.8.2
  link_port: 9008
  apps:
  - {app: zz-far, alias: zz-farview, port: 8976}
  - {app: zz-unpub, alias: zz-unpub, port: 1}
- office: vps1
  address: 10.79.4.2
  link_port: 9003
  apps:
  - {app: zz-far, alias: zz-farview, port: 8976}
  - {app: zz-badname, alias: zz-badname, port: 2}
  - {app: zz-nobrief, alias: zz-nobrief, port: 3}
  services:
  - {app: zz-far, alias: zz-far, port: 8970}
- office: dell
  address: 10.79.5.2
  apps: []
  services:
  - {app: zz-door, alias: speech, port: 8987}
`, files: files}
}

// TestAgentIndexNamesTheLinkedOffice: agentIndexCase read for what it must say, so the oracle's case can never
// pass by both twins refusing it alike.
func TestAgentIndexNamesTheLinkedOffice(t *testing.T) {
	real, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	c := agentIndexCase(t, withoutPublish(string(real)))
	dir := generatorTree(t, c, withoutPublish(string(real)))
	var out, errb bytes.Buffer
	if code := genCmds["render"](dir, nil, &out, &errb); code != 0 {
		t.Fatalf("render: exit %d\n%s%s", code, out.String(), errb.String())
	}
	raw, err := os.ReadFile(filepath.Join(dir, ".generated", "registry", "agent-context.json"))
	if err != nil {
		t.Fatal(err)
	}
	var doc struct{ Apps []map[string]any }
	if err := json.Unmarshal(raw, &doc); err != nil {
		t.Fatal(err)
	}
	got := map[string]map[string]any{}
	for _, a := range doc.Apps {
		got[a["id"].(string)] = a
	}
	for id, want := range map[string][3]string{
		"zz-far":  {"בדיקה (דרך vps1)", "http://zz-farview.vps1:9003", "vps1"},
		"zz-door": {"בדיקה (דרך dell)", "http://speech.dell:8987", "dell"},
	} {
		a := got[id]
		if a == nil || a["title"] != want[0] || a["endpoint"] != want[1] || a["linked"] != want[2] {
			t.Errorf("%s: %v, want title %q, endpoint %q, linked %q", id, a, want[0], want[1], want[2])
		}
	}
	for _, id := range []string{"zz-unpub", "zz-badname", "zz-nobrief"} {
		if got[id] != nil {
			t.Errorf("%s is listed: %v", id, got[id])
		}
	}
	md, err := os.ReadFile(filepath.Join(dir, ".generated", "registry", "agent-context.md"))
	if err != nil {
		t.Fatal(err)
	}
	_, far, _ := strings.Cut(string(md), "## בדיקה (דרך vps1) — `zz-far` (layer 3)\n")
	far, _, _ = strings.Cut(far, "\n## ")
	for _, want := range []string{"- runs in the linked office `vps1`, not here: its door from this office → `http://zz-farview.vps1:9003`\n",
		"- capability `zz-far` · (service, zz.v1) · ops: `send`, `get?`\n"} {
		if !strings.Contains(far, want) {
			t.Errorf("zz-far's section has no %q:\n%s", want, far)
		}
	}
	for _, not := range []string{"http://zz-far-api:8970", "/a/zz-far/", "zz-far-account"} {
		if strings.Contains(far, not) {
			t.Errorf("zz-far's section names %q, an address of the office that runs it:\n%s", not, far)
		}
	}
	if !strings.Contains(string(md), "An app titled «(דרך <office>)» does NOT run here") {
		t.Error("the index does not say what «(דרך <office>)» means")
	}
}

// TestRenderLeavesLinksAsPythonDoes: a dangling link where an overlay no longer needed was
// (`exists()` follows it, so Python leaves it), and a generation that is a link among the oldest
// (`rmtree(ignore_errors=True)` refuses a link, so it stays). A host where this user may not make links
// (Windows without the privilege) cannot prove it: it skips there, and fails under DGO_ORACLE_REQUIRED=1
// rather than let a green run omit it. Linux and macOS always run it.
func TestRenderLeavesLinksAsPythonDoes(t *testing.T) {
	if err := os.Symlink("nowhere", filepath.Join(t.TempDir(), "probe")); err != nil {
		unprovable(t, fmt.Sprintf("this user may not make links here: %v", err))
	}
	link := func(t *testing.T, target, at string) {
		if err := os.MkdirAll(filepath.Dir(at), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(target, at); err != nil {
			t.Fatal(err)
		}
	}
	nothingServed := "schema_version: 1\napps: {}\ninstances:\n"
	runRenderCases(t, []renderCase{
		{name: "a dangling link in .generated/: archiving it raises, as copy2 follows the link", argv: []string{"render"},
			state: "schema_version: 1\napps: {}\n", dies: true,
			setup: func(t *testing.T, py []string, dir string) {
				link(t, "gone.yml", filepath.Join(dir, ".generated", "routing.override.yml"))
			}},
		{name: "a dangling link where traefik's zz-serve.yaml goes, nothing served: unlink takes the link", argv: []string{"render"},
			state: nothingServed,
			setup: func(t *testing.T, py []string, dir string) {
				link(t, "gone.yaml", filepath.Join(dir, "platform-base", "traefik", "config", "zz-serve.yaml"))
			}},
		{name: "a dangling link where traefik's zz-serve.yaml goes, a linked office served: written through the link", argv: []string{"render"},
			setup: func(t *testing.T, py []string, dir string) {
				link(t, "gone.yaml", filepath.Join(dir, "platform-base", "traefik", "config", "zz-serve.yaml"))
			}},
		{name: "the oldest generation is a link: rmtree leaves it", argv: []string{"render"},
			setup: func(t *testing.T, py []string, dir string) {
				put(t, dir, "elsewhere/compose.yml", "kept\n")
				link(t, filepath.Join("..", "..", "elsewhere"), filepath.Join(dir, ".generated", "generations", "0001"))
				for i := 2; i <= 21; i++ {
					put(t, dir, fmt.Sprintf(".generated/generations/%04d/compose.yml", i), "old\n")
				}
				put(t, dir, ".generated/compose.yml", "old\n")
			}},
	})
}

// TestRenderUnderOtherHashSeeds: which consumer and which capability a "pulled in as provider" line
// names depends on the order Python's set iteration meets the enabled apps in — so the oracle runs
// reconcile.py under other seeds too, and every file and every other line must still be dgo's.
func TestRenderUnderOtherHashSeeds(t *testing.T) {
	real, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	state := withApps(t, withoutRemote(withoutPublish(string(real))), "enabled", "drive", "mail", "indox", "project-pln", "my-docs", "apitools", "chat")
	var cases []renderCase
	for _, seed := range []string{"1", "7", "42"} {
		cases = append(cases, renderCase{name: "apps pulled in by three consumers, seed " + seed, argv: []string{"render"}, state: state, seed: seed},
			renderCase{name: "--json, seed " + seed, argv: []string{"render", "--json"}, state: state, seed: seed})
	}
	runRenderCases(t, cases)
}

func TestComposeFilesMatchesPython(t *testing.T) {
	cf := []string{"compose-files"}
	// more is handed its case's own t: the cases run as parallel subtests (runRenderCases), and a closure that
	// failed the PARENT from a subtest would panic the whole test binary (the second reader of DGO-2511)
	rendered := func(more func(t *testing.T, dir string)) func(*testing.T, []string, string) {
		return func(t *testing.T, py []string, dir string) {
			pyRender(t, py, dir)
			if more != nil {
				more(t, dir)
			}
		}
	}
	cases := []renderCase{
		{name: "not rendered", argv: cf},
		{name: "after a render", argv: []string{"compose-files", "--json"}, setup: rendered(nil)},
		// DGO-2368: the shared network's overlay is written by the list itself, from .env and the services compiled now
		{name: "shared network: named in .env after the render — the list writes the overlay and lists it after the compiled file", argv: cf,
			setup: rendered(func(t *testing.T, dir string) { put(t, dir, ".env", "BBOX_SHARED_NETWORK=office-net\n") })},
		{name: "shared network: an overlay on disk for another name and a service that is gone — written again", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".env", "BBOX_SHARED_NETWORK=office-net\n")
				put(t, dir, ".generated/shared-network.override.yml",
					"networks:\n  traefik-network:\n    external: true\n    name: \"old-name\"\nservices:\n  gone:\n    labels:\n      traefik.docker.network: \"old-name\"\n")
			})},
		{name: "shared network: a value that is no name — a file that is not there in the list, the reason on stderr", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".env", "BBOX_SHARED_NETWORK=${OFFICE_NET}\n")
				put(t, dir, ".generated/shared-network.override.yml", "networks:\n  traefik-network:\n    name: \"office-net\"\n")
			})},
		{name: "shared network: a line that is not read as an assignment — refused in the list as well", argv: cf,
			setup: rendered(func(t *testing.T, dir string) { put(t, dir, ".env", " BBOX_SHARED_NETWORK=office-net\n") })},
		{name: "shared network: an overlay left after the name is gone — removed, and not listed", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".generated/shared-network.override.yml", "networks:\n  traefik-network:\n    name: \"office-net\"\n")
			})},
		{name: "shared network: named, and the compiled set cannot be read — fails closed, a file that is not there", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".env", "BBOX_SHARED_NETWORK=office-net\n")
				put(t, dir, ".generated/routing.override.yml", "services: [\n")
			})},
		{name: "a CPU plan with a stale service: the effective one written", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  traefik-deployment:\n    deploy: {resources: {limits: {cpus: '0.5'}}}\n  gone:\n    cpus: 1\n")
		})},
		{name: "a CPU plan that keeps a service named 2: the key stays an int, the order as safe_dump leaves it (DGO-636)", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".generated/connections.override.yml", "services:\n  2: {}\n")
				put(t, dir, ".generated/cpu-budget.yml", "services:\n  traefik-deployment: {cpus: 1}\n  2: {cpus: 1}\n  gone: {cpus: 1}\n")
			})},
		{name: "a CPU plan whose every service exists: itself", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  traefik-deployment: {cpus: 1}\n  forward-auth: {cpus: 2}\n")
		})},
		{name: "an effective CPU plan that is not UTF-8: written again, as a missing one is (DGO-629)", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".generated/cpu-budget.yml", "services:\n  traefik: {cpus: 1}\n  gone: {cpus: 1}\n")
				put(t, dir, ".generated/cpu-budget.effective.yml", "old \xff\n")
			})},
		{name: "a CPU plan that is not YAML: the overlay as rendered", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services: [\n")
		})},
		{name: "a compiled set that cannot be read: the files as rendered", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/routing.override.yml", "services: [\n")
		})},
		// YAML that PyYAML refuses as well as this reader: failing open where reconcile.py does — the CPU
		// plan as rendered, as its stale service shows — and never stopping as if PyYAML had read it
		{name: "an overlay of two documents: PyYAML refuses it too, the CPU plan as rendered", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
			put(t, dir, ".generated/routing.override.yml", "services: {}\n---\nservices: {}\n")
		})},
		{name: "an overlay with a block scalar header PyYAML refuses (|12), the CPU plan as rendered", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
			put(t, dir, ".generated/routing.override.yml", "services:\n  zz:\n    command: |12\n      run\n")
		})},
		{name: "an overlay naming an alias it never anchored, the CPU plan as rendered", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
			put(t, dir, ".generated/routing.override.yml", "services:\n  zz: *nope\n")
		})},
		{name: "an overlay with a directive mid-document, the CPU plan as rendered", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
			put(t, dir, ".generated/routing.override.yml", "services: {}\n%x\n")
		})},
		{name: "an overlay that ends twice (... ...): PyYAML reads it, and so does dgo", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
			put(t, dir, ".generated/routing.override.yml", "services: {}\n...\n# done\n...\n")
		})},
		{name: "an overlay with compose's own !reset tag: safe_load has no constructor for it, the CPU plan as rendered", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
				put(t, dir, ".generated/routing.override.yml", "services:\n  zz:\n    ports: !reset []\n")
			})},
		{name: "an overlay whose value goes on in a line that starts with a dash: text, as PyYAML reads it", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
				put(t, dir, ".generated/routing.override.yml", "services:\n  zz:\n    command: run\n      - fast\n")
			})},
		{name: "an overlay whose value goes on past a comment: PyYAML refuses it, the CPU plan as rendered", argv: cf,
			setup: rendered(func(t *testing.T, dir string) {
				put(t, dir, ".generated/cpu-budget.yml", "services:\n  gone: {cpus: 1}\n")
				put(t, dir, ".generated/routing.override.yml", "services:\n  zz:\n    command: run # c\n      fast\n")
			})},
		{name: "includes as mappings, one that is not there", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/compose.yml", "include:\n- path: platform-base/traefik/docker-compose.yml\n- {path: nope.yml}\n- compose.yml\n")
		})},
		{name: "an include whose path is a list that says 'unsupported': a TypeError, failing open", argv: cf, setup: rendered(func(t *testing.T, dir string) {
			put(t, dir, ".generated/compose.yml", "include:\n- {path: [unsupported]}\n")
		})},
	}
	runRenderCases(t, cases)
}

func TestServePlanMatchesPython(t *testing.T) {
	real, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	state := string(real)
	sp := []string{"serve-plan"}
	cases := []renderCase{
		{name: "this checkout as committed", argv: sp},
		{name: "no remote block", argv: sp, state: withoutRemote(state)},
		{name: "a remote block of every shape", argv: sp, state: withoutRemote(state) + remoteShapes},
		{name: "the legacy serve: block", argv: sp, state: strings.Replace(state, "\nremote:\n", "\nremote: []\nserve:\n", 1)},
		{name: "without dgo-extend's identity.py", argv: sp, state: withoutRemote(state) + remoteShapes,
			files: map[string]string{"apps/dgo-extend/identity.py": removed}},
		{name: "refused, a sentence per reason", argv: sp,
			state: withoutRemote(state) + "remote:\n- office: macbook\n  address: 10.79.3.0\n  apps: [{app: x, port: 1}]\n- 5\n- office: vps\n  address: 10.79.4.2\n  label: 7\n  apps: [{app: y, port: 70000}, {app: z, port: 2, identity: {to: 'a b'}}, {app: w, port: 3, agent_api_port: 3}]\n"},
		{name: "remote: is a mapping", argv: sp, state: withoutRemote(state) + "remote: {office: x}\n"},
		{name: "a door's paths that are no /prefix/: refused, the list spelled as repr() spells it", argv: sp,
			state: withoutRemote(state) + "remote:\n- office: hp-laptop\n  address: 10.79.9.2\n  apps: []\n" +
				"  services:\n  - {app: esign, alias: esign-public, port: 8080, paths: [s, /s/../]}\n"},
		{name: "an office named by a mapping with typed keys: refused, spelled as repr() spells it", argv: sp,
			state: withoutRemote(state) + "remote:\n- office: {true: x, 1.5: y}\n  address: 10.79.3.2\n  apps: []\n"},
		{name: "a manifest that fails validation comes first", argv: sp,
			files: map[string]string{"apps/zz-bad/app.json": manifestJSON("zz-bad", `"bogus":1`)}},
	}
	runRenderCases(t, cases)
}

// TestServePlanOnRandomRemoteBlocks: the `remote:` block is another office's catalog, copied in — so
// serve-plan (the plan's refusals, every tile and row it builds) is asked of 240 seeded random blocks:
// offices, addresses, ports, identities, hosts, modules, orders, labels and marks drawn from pools of
// valid values — and, in every other block, invalid ones too — through reconcile.py's own main() in one
// process, and through dgo. Where Python raises, dgo must stop with one FATAL line (the oracle's rule).
func TestServePlanOnRandomRemoteBlocks(t *testing.T) {
	real, err := os.ReadFile(filepath.Join(officeRoot(t), stateName))
	if err != nil {
		t.Fatal(err)
	}
	dir := generatorTree(t, renderCase{files: map[string]string{".dgo/addressing.json": `{"self": "10.79.3.1"}`}}, string(real))
	base := withoutRemote(string(real))
	r := rand.New(rand.NewSource(20261015))
	hostile := false // this block may draw invalid values too
	// field is `"k": v, ` with v one of the valid values ("" leaves the key out) — or, in a hostile
	// block, now and then one of the invalid ones
	field := func(k string, valid, invalid []string) string {
		pool := valid
		if hostile && len(invalid) > 0 && r.Intn(6) == 0 {
			pool = invalid
		}
		if v := pool[r.Intn(len(pool))]; v != "" {
			return `"` + k + `": ` + v + `, `
		}
		return ""
	}
	vs := func(v ...string) []string { return v }
	app := func() string {
		return "{" + field("app", vs(`"indox"`, `"drive"`, `"sites"`, `"Mail "`, `"bina-ds"`), vs(`""`, `"x y"`, `5`)) +
			field("alias", vs("", `"bina"`, `"Docs "`, `"a-b"`, `null`), vs(`"-bad"`, `"a.b"`)) +
			field("port", vs(`8080`, `"8080"`, `3080`, `true`, `3.7`), vs(`"x"`, `0`, `70000`, `null`)) +
			field("agent_api_port", vs("", `""`, `3081`, `null`), vs(`8080`, `"z"`, `0`)) +
			field("identity", vs("", `{}`, `{"to": "owner"}`, `{"from": ["x", "y"]}`, `{"to": "owner", "from": "z"}`, `{"to": "owner", "from": ["", null]}`), vs(`{"to": "a b"}`, `"str"`, `{"to": "other"}`, `{"from": ["a:b"]}`)) +
			field("host", vs("", `"x.localhost"`, `"H.LOCALHOST"`, `"h.localhost:80"`), vs(`"Bad Host"`, `"h:x"`)) +
			field("module", vs("", `{}`, `{"kind": "external"}`, `{"path": "/x/", "id": "m"}`, `{"kind": "embedded", "path": ""}`), vs(`"str"`)) +
			field("order", vs("", `1`, `2.5`, `"first"`, `true`, `null`), nil) +
			field("name", vs("", `"שם"`, `""`, `7`), nil) + field("name_en", vs("", `"En"`), nil) +
			field("title", vs("", `{"he": "כותרת", "en": "Title"}`, `"x"`, `{"en": "T"}`), nil) +
			field("icon", vs("", `"bot"`), nil) + field("group", vs("", `"עסק"`), nil) +
			field("desc", vs("", `"תיאור"`), nil) + field("health", vs("", `"/ready"`), nil) + `"zz": 0}`
	}
	var calls []call
	var states []string
	for i := 0; i < 240; i++ {
		hostile = i%2 == 1
		var entries []string
		for _, office := range []string{`"macbook"`, `"vps1"`, `" Hp-Laptop "`}[:r.Intn(3)+1] {
			apps := "[" + app()
			for n := r.Intn(3); n > 0; n-- {
				apps += ", " + app()
			}
			apps += "]"
			if hostile && r.Intn(8) == 0 {
				apps = []string{`[]`, `"none"`, `null`}[r.Intn(3)]
			}
			entries = append(entries, "{"+field("office", vs(office), vs(`"Q"`, `""`, `"macbook"`))+
				field("address", vs(`"10.79.3.2"`, `" 10.79.4.2 "`, `"10.79.200.9"`), vs(`"10.79.3.1"`, `"10.79.0.0"`, `"10.79.3.255"`, `"10.80.1.2"`, `"fe80::1"`, `"10.079.3.2"`, `"garbage"`))+
				field("label", vs("", `""`, `"Label"`, `{"he": "ה"}`, `{"en": "E"}`), vs(`7`))+
				field("mark", vs("", `{"color": "lime", "animal": "deer"}`, `{"color": "Muted", "animal": "OWL"}`, `{"color": "red", "animal": "x"}`), nil)+
				field("link_port", vs("", `""`, `9002`, `"9002"`), vs(`0`, `"abc"`))+field("link", vs("", `"l"`), nil)+
				field("commit", vs("", `"c1"`), nil)+`"apps": `+apps+"}")
		}
		state := base + "remote: [" + strings.Join(entries, ", ") + "]\n"
		if i%40 == 0 {
			state = base + "remote: " + []string{`"x"`, `5`, `{}`, `[]`}[r.Intn(4)] + "\nserve: [" + strings.Join(entries, ", ") + "]\n"
		}
		states = append(states, state)
		calls = append(calls, call{argv: []string{"serve-plan"}, write: map[string]*string{stateName: &states[len(states)-1]}})
	}
	want := pythonAnswers(t, dir, calls)
	bad, refused, raised := 0, 0, 0
	for i := range calls {
		put(t, dir, stateName, states[i])
		var out, errb bytes.Buffer
		code := ServePlanCmd(dir, nil, &out, &errb)
		w := want[i]
		same := code == w.Code && out.String() == w.Stdout && errb.String() == w.Stderr
		// Python raised: the lines it printed BEFORE the Traceback (the state's info lines, validate's WARN — dell's
		// committed state says a legacy app id, DGO-3360) are dgo's to the byte, and then dgo stops on one FATAL line
		if pre, ok := beforeTraceback(w.Stderr); ok {
			raised++
			rest, had := strings.CutPrefix(errb.String(), pre)
			same = code == w.Code && out.String() == w.Stdout && had && strings.HasPrefix(rest, "FATAL ") && strings.Count(rest, "\n") == 1
		}
		if !same {
			if bad++; bad <= 5 {
				t.Errorf("block %d:\n%s\n--- dgo (exit %d):\n%s%s--- reconcile.py (exit %d):\n%s%s", i, states[i][len(base):], code, out.String(), errb.String(), w.Code, w.Stdout, w.Stderr)
			}
		}
		if w.Code != 0 {
			refused++
		}
	}
	t.Logf("%d of %d random remote blocks answered as reconcile.py answers them: %d planned, %d refused (%d where Python raises)",
		len(calls)-bad, len(calls), len(calls)-refused, refused, raised)
}

// beforeTraceback: whether Python's stderr holds a raise — a line that begins «Traceback» — and the lines it printed
// before it, which dgo must print as well.
func beforeTraceback(stderr string) (string, bool) {
	if strings.HasPrefix(stderr, "Traceback") {
		return "", true
	}
	if i := strings.Index(stderr, "\nTraceback"); i >= 0 {
		return stderr[:i+1], true
	}
	return "", false
}

// TestMarksAreDgoExtends holds the compiler's copy of the office-mark vocabulary to
// apps/dgo-extend/identity.py itself: the mark each name gets and each published mark's cleaning.
// TestCatalogStopsAtHalfASurrogatePair: json.loads keeps a lone \ud800 escape as half a character, which
// a Go string cannot hold — so every verb that loads the catalog stops and says so (the reader-gap
// rule), rather than answer from a text Python does not have.
func TestCatalogStopsAtHalfASurrogatePair(t *testing.T) {
	dir := t.TempDir()
	put(t, dir, "apps/zz-half/app.json", strings.Replace(manifestJSON("zz-half", ""), "בדיקה", `x\ud800`, 1))
	_, err := LoadCatalog(dir)
	if err == nil || !strings.HasPrefix(err.Error(), "FATAL "+filepath.Join("apps", "zz-half", "app.json")+": Unpaired surrogate escape") ||
		!strings.HasSuffix(err.Error(), "DGO_COMPILER=python answers") {
		t.Fatalf("LoadCatalog: %v", err)
	}
}

func TestMarksAreDgoExtends(t *testing.T) {
	py := python(t)
	root := repoRoot(t)
	names := []string{"hp", "HP ", "hp-laptop", "macbook", "vps", "vps1", "vps2", "staging", "office-7", "שלום", "", "a"}
	marks := []string{`{"color":"lime","animal":"deer"}`, `{"color":" Muted ","animal":"OWL"}`, `{"color":"red","animal":"deer"}`,
		`{"color":"sky"}`, `"lime"`, `{"color":5,"animal":"fox"}`, `null`, `{}`}
	const oracle = `import json, sys
sys.path.insert(0, sys.argv[1])
import identity
names, marks = json.load(sys.stdin)
print(json.dumps([[identity.clean_mark(json.loads(m)) or identity.mark_for(n) for m in marks] for n in names]))`
	cmd := exec.Command(py[0], append(py[1:], "-c", oracle, filepath.Join(root, "apps", "dgo-extend"))...)
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8", "PYTHONDONTWRITEBYTECODE=1")
	in, _ := json.Marshal([]any{names, marks})
	cmd.Stdin = bytes.NewReader(in)
	raw, err := cmd.Output()
	if err != nil {
		t.Fatalf("identity.py: %v", err)
	}
	var want [][]map[string]string
	if err := json.Unmarshal(raw, &want); err != nil {
		t.Fatal(err)
	}
	for i, n := range names {
		for j, m := range marks {
			v, err := yamlish.LoadJSON(m)
			if err != nil {
				t.Fatal(err)
			}
			got := officeMark(root, v, n)
			color, _ := got.Get("color")
			animal, _ := got.Get("animal")
			if color != want[i][j]["color"] || animal != want[i][j]["animal"] {
				t.Errorf("mark of %q with %s: dgo %v/%v, identity.py %v", n, m, color, animal, want[i][j])
			}
		}
	}
	t.Logf("%d names × %d published marks: the marks identity.py gives", len(names), len(marks))
}

// holdsNaN reports whether a value holds a NaN anywhere — the one value sorted() has no order for.
func holdsNaN(v any) bool {
	switch t := v.(type) {
	case float64:
		return math.IsNaN(t)
	case []any:
		for _, e := range t {
			if holdsNaN(e) {
				return true
			}
		}
	case *yamlish.Map:
		for _, k := range t.Keys() {
			if e, _ := t.Get(k); holdsNaN(e) {
				return true
			}
		}
	}
	return false
}

// TestSortIsCPythons holds pySortedBy — the order of the console's tiles, the office's apps and the
// agent's briefs — to sorted() itself on 600 seeded random key lists: numbers of every kind, NaN, text,
// lists (the (order, alias) keys), and the mixtures Python refuses with a TypeError. Lists holding a NaN
// stay under 64 keys (beyond, timsort merges, and NaN has no order to agree on); the others reach 90.
func TestSortIsCPythons(t *testing.T) {
	py := python(t)
	r := rand.New(rand.NewSource(7))
	number := func(nan bool) any {
		switch r.Intn(6) {
		case 0:
			return r.Intn(3) == 0
		case 1:
			return float64(r.Intn(7)) / 2
		case 2:
			if nan {
				return "NaN"
			}
		}
		return int64(r.Intn(9) - 2)
	}
	// a pair's first item: a number (NaN too, where binary insertion is the whole sort — json.loads, as
	// PyYAML, reads every NaN as one object, which tuple comparison finds equal to itself) or now and
	// then a mapping, which == compares and < refuses
	head := func(nan bool) any {
		if r.Intn(10) == 0 {
			return map[string]any{"k": number(false)}
		}
		return number(nan)
	}
	var lists [][]any
	for i := 0; i < 600; i++ {
		nan := i%3 == 0
		n := r.Intn(90)
		if nan {
			n = r.Intn(64)
		}
		keys := make([]any, n)
		var same any // now and then one head for every pair of a list: mappings equal to each other
		switch i % 12 {
		case 8:
			same = map[string]any{"k": 1}
		case 11:
			same = map[string]any{"k": "NaN"}
		}
		for j := range keys {
			switch i % 3 { // one kind of key per list: numbers (with NaN), text, (order, alias) pairs
			case 0:
				keys[j] = number(true)
			case 1:
				keys[j] = []string{"a", "b", "ab", "B", "", "é"}[r.Intn(6)]
			default:
				h := same
				if h == nil {
					h = head(n < 64)
				}
				keys[j] = []any{h, []string{"a", "b"}[r.Intn(2)]}
			}
		}
		switch i % 20 { // now and then one key Python cannot compare with the rest
		case 7:
			if n > 0 {
				keys[r.Intn(n)] = "text"
			}
		case 11:
			if n > 0 {
				keys[r.Intn(n)] = nil
			}
		}
		lists = append(lists, keys)
	}
	body, _ := json.Marshal(lists)
	text := strings.ReplaceAll(string(body), `"NaN"`, "NaN") // json.loads reads NaN as the float
	const oracle = `import json, sys
out = []
for keys in json.load(sys.stdin):
    keys = [tuple(k) if isinstance(k, list) else k for k in keys]
    try:
        out.append(sorted(range(len(keys)), key=lambda i: keys[i]))
    except TypeError:
        out.append(None)
print(json.dumps({"version": sys.version_info[:2], "orders": out}))`
	cmd := exec.Command(py[0], append(py[1:], "-c", oracle)...)
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8")
	cmd.Stdin = strings.NewReader(text)
	raw, err := cmd.Output()
	if err != nil {
		t.Fatal(err)
	}
	var answer struct {
		Version [2]int
		Orders  [][]int
	}
	if err := json.Unmarshal(raw, &answer); err != nil {
		t.Fatal(err)
	}
	want := answer.Orders
	// 3.13 counts a list's first run otherwise (gh-116554) — an order only a NaN key, which has none,
	// can tell apart; the port is of the sort through 3.12, so a newer oracle is asked the rest only
	nanAsked := answer.Version[0] == 3 && answer.Version[1] <= 12
	decoded, err := yamlish.LoadJSON(text)
	if err != nil {
		t.Fatal(err)
	}
	bad, refused, unasked := 0, 0, 0
	for i, keys := range decoded.([]any) {
		if !nanAsked && holdsNaN(keys) {
			unasked++
			continue
		}
		idx := make([]int, len(keys.([]any)))
		for j := range idx {
			idx[j] = j
		}
		ks := keys.([]any)
		got, err := pySortedBy(idx, func(j int) any { return ks[j] })
		if want[i] == nil {
			refused++
		}
		if (err != nil) != (want[i] == nil) || err == nil && fmt.Sprint(got) != fmt.Sprint(want[i]) {
			if bad++; bad <= 5 {
				t.Errorf("keys %v: dgo %v (%v), sorted() %v", ks, got, err, want[i])
			}
		}
	}
	t.Logf("%d of %d key lists ordered as sorted() %d.%d orders them (%d refused with its TypeError, %d holding NaN not asked)",
		len(lists)-bad-unasked, len(lists), answer.Version[0], answer.Version[1], refused, unasked)
}
