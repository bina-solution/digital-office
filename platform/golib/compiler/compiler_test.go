package compiler

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"testing"

	"github.com/bina-solution/digital-office/platform/golib/pyoracle"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// ── the oracle: reconcile.py on the real checkout ─────────────────────────────────────────────────

// unprovable skips a test that cannot ask the oracle here — or fails it where DGO_ORACLE_REQUIRED=1
// (CI) says that a green run must have asked it: a suite that skipped its proof is not a proof.
func unprovable(t *testing.T, why string) {
	t.Helper()
	if os.Getenv("DGO_ORACLE_REQUIRED") == "1" {
		t.Fatal(why + " (DGO_ORACLE_REQUIRED=1)")
	}
	t.Skip(why)
}

// repoRoot is the checkout above the test: the directory that holds the compiler and dgo, as
// main.go's findRoot finds it — not the office's state file, which a fresh clone may lack.
func repoRoot(t *testing.T) string {
	t.Helper()
	d, _ := os.Getwd()
	for {
		if isFile(filepath.Join(d, "platform", "manager", "reconcile.py")) && isFile(filepath.Join(d, "dgo")) {
			return d
		}
		parent := filepath.Dir(d)
		if parent == d {
			unprovable(t, "not inside a checkout (no platform/manager/reconcile.py + dgo above here)")
		}
		d = parent
	}
}

// officeRoot is the checkout, for a test that asks reconcile.py about the office's OWN state — which
// it would otherwise create from the default, writing into the checkout.
func officeRoot(t *testing.T) string {
	t.Helper()
	root := repoRoot(t)
	if !isFile(filepath.Join(root, stateName)) {
		unprovable(t, "this checkout has no platform.state.yaml of its own")
	}
	return root
}

func isFile(p string) bool { fi, err := os.Stat(p); return err == nil && !fi.IsDir() }

// python is the interpreter the oracle runs, with PyYAML: CPython 3.12 by its own name first (DGO-1108),
// then python3, python and the Windows launcher — and the test log says which one answered.
func python(t *testing.T) []string {
	t.Helper()
	for _, c := range pyoracle.Candidates {
		if _, err := exec.LookPath(c[0]); err != nil {
			continue
		}
		if exec.Command(c[0], append(c[1:], "-c", "import yaml")...).Run() == nil {
			t.Log(pyoracle.Pinned(c))
			return c
		}
	}
	unprovable(t, "no python with PyYAML on PATH")
	return nil
}

// TestEnabledAppsMatchesPython runs `reconcile.py enabled-apps` on this checkout and the Go verb on
// the same checkout: same stdout bytes, same exit code, same error lines (as a set — Python iterates
// a set to build its frontier, so its error ORDER is not stable across runs).
func TestEnabledAppsMatchesPython(t *testing.T) {
	py := python(t)
	root := officeRoot(t)
	cmd := exec.Command(py[0], append(py[1:], filepath.Join(root, "platform", "manager", "reconcile.py"), "enabled-apps")...)
	cmd.Dir = root
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8")
	var pyOut, pyErr bytes.Buffer
	cmd.Stdout, cmd.Stderr = &pyOut, &pyErr
	pyCode := 0
	if err := cmd.Run(); err != nil {
		if ee, ok := err.(*exec.ExitError); ok {
			pyCode = ee.ExitCode()
		} else {
			t.Fatalf("running reconcile.py: %v", err)
		}
	}
	// Python's text-mode stdout writes CRLF on Windows; the contract (and Linux) is LF.
	pyStdout := strings.ReplaceAll(pyOut.String(), "\r\n", "\n")
	pyStderr := strings.ReplaceAll(pyErr.String(), "\r\n", "\n")
	var goOut, goErr bytes.Buffer
	goCode := EnabledApps(root, &goOut, &goErr)
	if goCode != pyCode {
		t.Errorf("exit code: go %d, python %d\n--- go stderr ---\n%s\n--- python stderr ---\n%s", goCode, pyCode, goErr.String(), pyStderr)
	}
	if goOut.String() != pyStdout {
		t.Errorf("stdout differs\n--- go ---\n%s\n--- python ---\n%s", goOut.String(), pyStdout)
	}
	if e1, e2 := errorLines(goErr.String()), errorLines(pyStderr); strings.Join(e1, "\n") != strings.Join(e2, "\n") {
		t.Errorf("error lines differ\n--- go ---\n%s\n--- python ---\n%s", strings.Join(e1, "\n"), strings.Join(e2, "\n"))
	}
	t.Logf("%d enabled apps, identical to reconcile.py", strings.Count(goOut.String(), "\n"))
}

func errorLines(s string) []string {
	var out []string
	for _, l := range strings.Split(s, "\n") {
		if strings.HasPrefix(l, "  ERROR ") {
			out = append(out, l)
		}
	}
	sort.Strings(out)
	return out
}

// ── synthetic catalogs: every resolver rule, one case each ────────────────────────────────────────

// fixture writes manifests ("apps/x/app.json" → body) and a state file into a fresh repo that
// carries the REAL manifest schema, so every fixture is validated the way the office's are.
func fixture(t *testing.T, manifests map[string]string, state string) string {
	t.Helper()
	repo := t.TempDir()
	schema, err := os.ReadFile(filepath.Join(repoRoot(t), "platform", "schema", "app.schema.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repo, "platform", "schema"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(repo, "platform", "schema", "app.schema.json"), schema, 0o644); err != nil {
		t.Fatal(err)
	}
	// «מכולות» (DGO-1723): every app that declares compose requires the container runtime, so a fixture with
	// such an app carries its provider as the office's catalog does — unless the test names that manifest
	// itself, with "" for a catalog that has none (the refusal's own test)
	if _, named := manifests[runtimeManifest]; !named && strings.Contains(fmt.Sprint(manifests), `"compose":"`) {
		all := map[string]string{runtimeManifest: manifest("containers", 1, `"capabilities":[{"name":"container-runtime","type":"protocol"}]`)}
		for rel, body := range manifests {
			all[rel] = body
		}
		manifests = all
	}
	for rel, body := range manifests {
		if rel == runtimeManifest && body == "" {
			continue
		}
		full := filepath.Join(repo, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(full), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(full, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if state != "" {
		if err := os.WriteFile(filepath.Join(repo, "platform.state.yaml"), []byte(state), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return repo
}

// runtimeManifest is where «מכולות», the container runtime's one provider, lives (platform-base/containers).
const runtimeManifest = "platform-base/containers/app.json"

// manifest is a VALID minimal manifest (id, layer, a Hebrew title, kind service) plus extra JSON.
func manifest(id string, layer int, extra string) string {
	if extra != "" {
		extra = "," + extra
	}
	return fmt.Sprintf(`{"id":%q,"layer":%d,"title":{"he":"x"},"kind":"service"%s}`, id, layer, extra)
}

const stateHead = "schema_version: 1\napps:\n"

func run(t *testing.T, repo string) (string, string, int) {
	t.Helper()
	var out, errb bytes.Buffer
	code := EnabledApps(repo, &out, &errb)
	return out.String(), errb.String(), code
}

func TestPullsInProviderAndOrdersIt(t *testing.T) {
	repo := fixture(t, map[string]string{
		"apps/a/app.json":          manifest("a", 3, `"use":[{"capability":"db"}]`),
		"platform-base/p/app.json": manifest("p", 1, `"capabilities":[{"name":"db"}]`),
	}, stateHead+"  a: { enabled: true }\n")
	out, errb, code := run(t, repo)
	if code != 0 || out != "platform-base p\napps a\n" {
		t.Fatalf("code %d out %q err %q", code, out, errb)
	}
}

// TestAContainerAppPullsInTheRuntime: uses_of's rule (DGO-1723, native-plan.md D2) — an app that declares
// `compose` requires the container runtime, whose provider is pulled in and ordered first; the provider
// itself, and an app that declares its own use of it (a `wants` here), are read as written.
func TestAContainerAppPullsInTheRuntime(t *testing.T) {
	provider := manifest("containers", 1, `"capabilities":[{"name":"container-runtime"}]`)
	repo := fixture(t, map[string]string{
		"apps/a/app.json":                   manifest("a", 3, `"compose":"docker-compose.yml"`),
		"apps/a/docker-compose.yml":         "services: {}\n",
		"apps/b/app.json":                   manifest("b", 3, ""),
		"platform-base/containers/app.json": provider,
	}, stateHead+"  a: { enabled: true }\n  b: { enabled: true }\n")
	out, errb, code := run(t, repo)
	if code != 0 || out != "platform-base containers\napps a\napps b\n" {
		t.Fatalf("code %d out %q err %q", code, out, errb)
	}

	// two runtimes, each with a compose of its own and both on: neither requires the runtime (were they read as
	// requiring it, each would have two eligible providers and no rule to choose); a's own `wants` pulls nothing
	repo = fixture(t, map[string]string{
		"apps/a/app.json":                    manifest("a", 3, `"compose":"docker-compose.yml","use":[{"capability":"container-runtime","strength":"wants"}]`),
		"apps/a/docker-compose.yml":          "services: {}\n",
		"platform-base/containers/app.json":  manifest("containers", 1, `"capabilities":[{"name":"container-runtime"}],"compose":"c.yml"`),
		"platform-base/containers/c.yml":     "services: {}\n",
		"platform-base/containers2/app.json": manifest("containers2", 1, `"capabilities":[{"name":"container-runtime"}],"compose":"c.yml"`),
		"platform-base/containers2/c.yml":    "services: {}\n",
	}, stateHead+"  a: { enabled: true }\n  containers: { enabled: true }\n  containers2: { enabled: true }\n")
	if out, errb, code := run(t, repo); code != 0 || strings.Count(out, "\n") != 3 || strings.Contains(errb, "eligible providers") {
		t.Fatalf("the providers and a declared use are read as written: code %d out %q err %q", code, out, errb)
	}
	// an office that names «מכולות» off is read as written; one that does not name it runs it (ON_UNLESS_SAID)
	repo = fixture(t, map[string]string{
		"apps/b/app.json":                   manifest("b", 3, ""),
		"platform-base/containers/app.json": provider,
	}, stateHead+"  b: { enabled: true }\n  containers: { enabled: false }\n")
	if out, errb, code := run(t, repo); code != 0 || out != "apps b\n" {
		t.Fatalf("containers named off: code %d out %q err %q", code, out, errb)
	}
	repo = fixture(t, map[string]string{
		"apps/b/app.json":                   manifest("b", 3, ""),
		"platform-base/containers/app.json": provider,
	}, stateHead+"  b: { enabled: true }\n")
	// (b runs no container, so nothing orders it after the runtime: sorted, b first)
	if out, errb, code := run(t, repo); code != 0 || out != "apps b\nplatform-base containers\n" {
		t.Fatalf("containers not named: code %d out %q err %q", code, out, errb)
	}
	// «עדכונים» likewise (DGO-3844 step 3): every office runs its Updates door unless its state names it off
	updatesApp := manifest("updates", 1, "")
	repo = fixture(t, map[string]string{
		"apps/b/app.json":                manifest("b", 3, ""),
		"platform-base/updates/app.json": updatesApp,
	}, stateHead+"  b: { enabled: true }\n")
	if out, errb, code := run(t, repo); code != 0 || out != "apps b\nplatform-base updates\n" {
		t.Fatalf("updates not named: code %d out %q err %q", code, out, errb)
	}
	repo = fixture(t, map[string]string{
		"apps/b/app.json":                manifest("b", 3, ""),
		"platform-base/updates/app.json": updatesApp,
	}, stateHead+"  b: { enabled: true }\n  updates: { enabled: false }\n")
	if out, errb, code := run(t, repo); code != 0 || out != "apps b\n" {
		t.Fatalf("updates named off: code %d out %q err %q", code, out, errb)
	}

	repo = fixture(t, map[string]string{
		"apps/a/app.json":           manifest("a", 3, `"compose":"docker-compose.yml"`),
		"apps/a/docker-compose.yml": "services: {}\n",
		runtimeManifest:             "",
	}, stateHead+"  a: { enabled: true }\n")
	if _, errb, code := run(t, repo); code == 0 || !strings.Contains(errb, "a: requires capability 'container-runtime' — no provider in catalog") {
		t.Fatalf("no runtime in the catalog is an error: code %d err %q", code, errb)
	}
}

func TestWeakDependencyWantsButDoesNotOrder(t *testing.T) {
	repo := fixture(t, map[string]string{
		"apps/a/app.json":          manifest("a", 3, `"use":[{"capability":"db","dependency":"weak"}]`),
		"platform-base/p/app.json": manifest("p", 1, `"capabilities":[{"name":"db"}]`),
	}, stateHead+"  a: { enabled: true }\n")
	out, _, code := run(t, repo)
	if code != 0 || out != "apps a\nplatform-base p\n" {
		t.Fatalf("code %d out %q", code, out)
	}
}

func TestOpsNegotiationRefusesAProviderMissingAnOp(t *testing.T) {
	repo := fixture(t, map[string]string{
		"apps/a/app.json":          manifest("a", 3, `"use":[{"capability":"db","ops":["write"]}]`),
		"platform-base/p/app.json": manifest("p", 1, `"capabilities":[{"name":"db","required_ops":["read"]}]`),
	}, stateHead+"  a: { enabled: true }\n")
	_, errb, code := run(t, repo)
	if code != 1 || !strings.Contains(errb, "  ERROR a: provider 'p' lacks ops ['write'] for 'db'") {
		t.Fatalf("code %d err %q", code, errb)
	}
}

func TestProviderSelectionBindingDefaultAmbiguity(t *testing.T) {
	two := map[string]string{
		"apps/a/app.json":           manifest("a", 3, `"use":[{"capability":"db"}]`),
		"platform-base/p1/app.json": manifest("p1", 1, `"capabilities":[{"name":"db"}]`),
		"platform-base/p2/app.json": manifest("p2", 1, `"capabilities":[{"name":"db"}]`),
	}
	// no rule → a plan failure naming every candidate
	_, errb, code := run(t, fixture(t, two, stateHead+"  a: { enabled: true }\n"))
	if code != 1 || !strings.Contains(errb, "capability 'db' has 2 eligible providers (p1, p2) and no rule to choose") {
		t.Fatalf("ambiguity: code %d err %q", code, errb)
	}
	// a binding in the state file wins
	out, _, code := run(t, fixture(t, two, stateHead+"  a: { enabled: true }\nbindings:\n  db: { provider: p2 }\n"))
	if code != 0 || out != "platform-base p2\napps a\n" {
		t.Fatalf("binding: code %d out %q", code, out)
	}
	// a binding to a non-provider is an error
	_, errb, code = run(t, fixture(t, two, stateHead+"  a: { enabled: true }\nbindings:\n  db: p9\n"))
	if code != 1 || !strings.Contains(errb, "db: platform.state.yaml binds 'p9', which is not an eligible provider (p1, p2)") {
		t.Fatalf("bad binding: code %d err %q", code, errb)
	}
	// the consumer's default_provider is the second rule
	two["apps/a/app.json"] = manifest("a", 3, `"use":[{"capability":"db","default_provider":"p1"}]`)
	out, _, code = run(t, fixture(t, two, stateHead+"  a: { enabled: true }\n"))
	if code != 0 || out != "platform-base p1\napps a\n" {
		t.Fatalf("default_provider: code %d out %q", code, out)
	}
}

// The product's binding (platform.state.default.yaml `product_bindings:`) decides for an office whose
// own state binds nothing — one upgraded from before the second provider existed — and the plan says
// which rule chose. The office's binding, the consumer's default_provider and the one provider the
// office runs all win over it; and it never starts a provider the office switched off.
func TestProductDefaultBindingDecidesWhatTheOfficeLeftOpen(t *testing.T) {
	files := func(consumer string) map[string]string {
		return map[string]string{
			"apps/a/app.json":             manifest("a", 3, consumer),
			"platform-base/p1/app.json":   manifest("p1", 1, `"capabilities":[{"name":"db"}]`),
			"platform-base/p2/app.json":   manifest("p2", 1, `"capabilities":[{"name":"db"}]`),
			"platform.state.default.yaml": stateHead + "  a: { enabled: true }\nproduct_bindings:\n  db: p2\n",
		}
	}
	// said reports whether the resolver's notes for this repo hold msg
	said := func(repo, msg string) bool {
		t.Helper()
		cat, err := LoadCatalog(repo)
		if err != nil {
			t.Fatal(err)
		}
		st, err := LoadState(repo, io.Discard, io.Discard)
		if err != nil {
			t.Fatal(err)
		}
		_, diags, err := Resolve(repo, cat, st, nil)
		if err != nil {
			t.Fatal(err)
		}
		for _, d := range diags {
			if d.Level == "info" && d.Msg == msg {
				return true
			}
		}
		return false
	}
	plain := `"use":[{"capability":"db"}]`
	// an old state with no binding → the product's, and the plan's note says which rule chose
	repo := fixture(t, files(plain), stateHead+"  a: { enabled: true }\n")
	out, errb, code := run(t, repo)
	if code != 0 || out != "platform-base p2\napps a\n" {
		t.Fatalf("product binding: code %d out %q err %q", code, out, errb)
	}
	if !said(repo, "db: bound to 'p2' by platform.state.default.yaml (this office's platform.state.yaml binds none)") {
		t.Fatalf("product binding: the note is missing")
	}
	// the one provider the office runs wins, and says so
	repo = fixture(t, files(plain), stateHead+"  a: { enabled: true }\n  p1: { enabled: true }\n")
	if out, _, code = run(t, repo); code != 0 || strings.Contains(out, "p2") || !strings.Contains(out, "platform-base p1\n") {
		t.Fatalf("the one it runs over product: code %d out %q", code, out)
	}
	if !said(repo, "db: 'p1' is the one eligible provider this office runs") {
		t.Fatalf("the one it runs: the note is missing")
	}
	// a provider that names the capability twice is still one provider
	twice := files(plain)
	twice["platform-base/p1/app.json"] = manifest("p1", 1, `"capabilities":[{"name":"db"},{"name":"db"}]`)
	if !said(fixture(t, twice, stateHead+"  a: { enabled: true }\n  p1: { enabled: true }\n"), "db: 'p1' is the one eligible provider this office runs") {
		t.Fatalf("a capability named twice: the note is missing")
	}
	// running both, the product's choice decides between them
	if !said(fixture(t, files(plain), stateHead+"  a: { enabled: true }\n  p1: { enabled: true }\n  p2: { enabled: true }\n"),
		"db: bound to 'p2' by platform.state.default.yaml (this office's platform.state.yaml binds none)") {
		t.Fatalf("running both: the product's note is missing")
	}
	// the product never starts a provider the office switched off: running neither, it is refused
	_, errb, code = run(t, fixture(t, files(plain), stateHead+"  a: { enabled: true }\n  p2: { enabled: false }\n"))
	if code != 1 || !strings.Contains(errb, "capability 'db' has 2 eligible providers (p1, p2) and no rule to choose") {
		t.Fatalf("switched-off product provider: code %d err %q", code, errb)
	}
	// an office binding that cannot be met is refused, never replaced by the product's
	_, errb, code = run(t, fixture(t, files(plain), stateHead+"  a: { enabled: true }\nbindings:\n  db: p9\n"))
	if code != 1 || !strings.Contains(errb, "db: platform.state.yaml binds 'p9', which is not an eligible provider (p1, p2)") {
		t.Fatalf("unmeetable office binding: code %d err %q", code, errb)
	}
	// the office's own binding wins
	out, _, code = run(t, fixture(t, files(plain), stateHead+"  a: { enabled: true }\nbindings:\n  db: { provider: p1 }\n"))
	if code != 0 || out != "platform-base p1\napps a\n" {
		t.Fatalf("office binding over product: code %d out %q", code, out)
	}
	// the consumer's default_provider wins
	out, _, code = run(t, fixture(t, files(`"use":[{"capability":"db","default_provider":"p1"}]`), stateHead+"  a: { enabled: true }\n"))
	if code != 0 || out != "platform-base p1\napps a\n" {
		t.Fatalf("default_provider over product: code %d out %q", code, out)
	}
	// a product binding that names no eligible provider decides nothing: the ambiguity is refused
	bad := files(plain)
	bad["platform.state.default.yaml"] = stateHead + "  a: { enabled: true }\nproduct_bindings:\n  db: p9\n"
	_, errb, code = run(t, fixture(t, bad, stateHead+"  a: { enabled: true }\n"))
	if code != 1 || !strings.Contains(errb, "capability 'db' has 2 eligible providers (p1, p2) and no rule to choose") {
		t.Fatalf("bad product binding: code %d err %q", code, errb)
	}
}

func TestConflictNamesBoth(t *testing.T) {
	repo := fixture(t, map[string]string{
		"apps/a/app.json":          manifest("a", 3, `"use":[{"capability":"db","strength":"conflicts"}]`),
		"platform-base/p/app.json": manifest("p", 1, `"capabilities":[{"name":"db"}]`),
	}, stateHead+"  a: { enabled: true }\n  p: { enabled: true }\n")
	_, errb, code := run(t, repo)
	if code != 1 || !strings.Contains(errb, "  ERROR conflict: 'a' and 'p' cannot both be enabled (a declares conflicts with 'db') — disable one in platform.state.yaml") {
		t.Fatalf("code %d err %q", code, errb)
	}
}

func TestCycleIsNamed(t *testing.T) {
	repo := fixture(t, map[string]string{
		"apps/a/app.json": manifest("a", 3, `"use":[{"capability":"cb"}],"capabilities":[{"name":"ca"}]`),
		"apps/b/app.json": manifest("b", 3, `"use":[{"capability":"ca"}],"capabilities":[{"name":"cb"}]`),
	}, stateHead+"  a: { enabled: true }\n")
	_, errb, code := run(t, repo)
	if code != 1 || !strings.Contains(errb, "  ERROR dependency CYCLE: a -> b -> a (break it with dependency:'weak')") {
		t.Fatalf("code %d err %q", code, errb)
	}
}

func TestMissingCapabilityAndTheLegacyBridge(t *testing.T) {
	files := map[string]string{"apps/a/app.json": manifest("a", 3, `"use":[{"capability":"mail"}]`)}
	_, errb, code := run(t, fixture(t, files, stateHead+"  a: { enabled: true }\n"))
	if code != 1 || !strings.Contains(errb, "  ERROR a: requires capability 'mail' — no provider in catalog and not declared in platform/legacy-capabilities.yaml") {
		t.Fatalf("missing: code %d err %q", code, errb)
	}
	files["platform/legacy-capabilities.yaml"] = "mail: mailserver\n"
	out, errb, code := run(t, fixture(t, files, stateHead+"  a: { enabled: true }\n"))
	if code != 0 || out != "apps a\n" || strings.Contains(errb, "ERROR") {
		t.Fatalf("bridged: code %d out %q err %q", code, out, errb)
	}
}

func TestDispositionShapes(t *testing.T) {
	cases := []struct {
		yaml, want string
	}{
		{"x:", "disabled"},
		{"x: {}", "disabled"},
		{"x: { enabled: true }", "enabled"},
		{"x: { enabled: false }", "disabled"},
		{"x: { state: enabled, by: cli }", "enabled"},
		{"x: { state: ' Archived ' }", "archived"},
		{"x: { state: bogus, enabled: true }", "enabled"},
		{"x: { enabled: 'false' }", "enabled"}, // Python truth: a non-empty string is true
		{"x: { enabled: 0 }", "disabled"},
		{"x: yes", "disabled"}, // not a mapping: no `state`, no `enabled`
		{"x: { state: '', enabled: true }", "enabled"},
		{"x: { state: \"\\x1cenabled\" }", "enabled"}, // str.strip() takes \x1c-\x1f too
		{"x: { state: yes }", ""},                     // .strip() of a bool: where Python raises
		{"x: { state: [enabled] }", ""},
	}
	for _, c := range cases {
		v, err := yamlish.Unmarshal([]byte(c.yaml))
		if err != nil {
			t.Fatal(err)
		}
		e, _ := v.(*yamlish.Map).Get("x")
		got, err := Disposition(e)
		if got != c.want || (err != nil) != (c.want == "") {
			t.Errorf("%s: disposition %q (%v), want %q", c.yaml, got, err, c.want)
		}
	}
}

func TestLegacyAppIDIsNormalised(t *testing.T) {
	repo := fixture(t, map[string]string{"apps/dgo-extend/app.json": manifest("dgo-extend", 3, "")},
		stateHead+"  offices: { enabled: true }\n")
	out, errb, code := run(t, repo)
	if code != 0 || out != "apps dgo-extend\n" || !strings.Contains(errb, "legacy app id 'offices' is 'dgo-extend' now") {
		t.Fatalf("code %d out %q err %q", code, out, errb)
	}
}

// TestPartThatBecameAnAppRunsWhereThePartRan is test_a_part_that_became_an_app_runs_where_the_part_ran (DGO-3808):
// apitools' part `apitools-asr` is the app hear, read by load_state() and LoadState the same way.
func TestPartThatBecameAnAppRunsWhereThePartRan(t *testing.T) {
	cases := []struct{ body, want, note string }{
		{"  apitools: { state: enabled, linked: dell }\n", `{"by":"migration","linked":"dell","state":"enabled"}`,
			"apitools ran its part 'apitools-asr', which is the app 'hear' now"},
		{"  apitools: { state: enabled }\n  apitools-asr: { state: disabled, by: cli }\n", `{"by":"cli","state":"disabled"}`,
			"'apitools-asr' was a part of apitools and is the app 'hear' now"},
		{"  apitools: { state: enabled }\n  hear: { state: disabled, linked: dell }\n", `{"linked":"dell","state":"disabled"}`, ""},
		{"  apitools: { state: disabled }\n", "", ""},
		{"  apitools: { state: 5 }\n", "", ""},
	}
	for _, c := range cases {
		repo := fixture(t, map[string]string{}, stateHead+c.body)
		var out, errb bytes.Buffer
		st, err := LoadState(repo, &out, &errb)
		if err != nil {
			t.Fatalf("%q: %v", c.body, err)
		}
		got := ""
		if e, has := st.Apps.Get("hear"); has {
			got = yamlish.CanonicalJSON(e)
		}
		if _, still := st.Apps.Get("apitools-asr"); got != c.want || still {
			t.Errorf("%q: hear %s (the part's line kept: %v), want %s", c.body, got, still, c.want)
		}
		if (c.note == "") != !strings.Contains(errb.String(), "apitools-asr") || !strings.Contains(errb.String(), c.note) {
			t.Errorf("%q: notes %q, want %q", c.body, errb.String(), c.note)
		}
	}
}

func TestStateRefusals(t *testing.T) {
	files := map[string]string{"apps/a/app.json": manifest("a", 3, "")}
	_, errb, code := run(t, fixture(t, files, "schema_version: 2\napps: {}\n"))
	if code != 1 || !strings.Contains(errb, "FATAL platform.state.yaml schema_version 2 unsupported (expected 1)") {
		t.Fatalf("schema: code %d err %q", code, errb)
	}
	// missing on a checkout that has compiled before → refused (a temp dir is no git repo, so no ORIG_HEAD)
	repo := fixture(t, files, "")
	os.Mkdir(filepath.Join(repo, ".generated"), 0o755)
	_, errb, code = run(t, repo)
	if code != 1 || !strings.Contains(errb, "FATAL platform.state.yaml is missing on a checkout that has compiled before") {
		t.Fatalf("compiled-before: code %d err %q", code, errb)
	}
	// a real first run → created from the tracked default, said on stdout
	repo = fixture(t, files, "")
	os.WriteFile(filepath.Join(repo, "platform.state.default.yaml"), []byte(stateHead+"  a: { enabled: true }\n"), 0o644)
	out, _, code := run(t, repo)
	if code != 0 || !strings.HasPrefix(out, "  info  platform.state.yaml: created from platform.state.default.yaml (this checkout's first run)\n") || !strings.HasSuffix(out, "apps a\n") {
		t.Fatalf("first run: code %d out %q", code, out)
	}
	if _, err := os.Stat(filepath.Join(repo, "platform.state.yaml")); err != nil {
		t.Fatal("the state file must have been created")
	}
}

func TestCatalogRefusals(t *testing.T) {
	// the manifest's path as Python's relative_to prints it: in this OS's separators
	app, base := filepath.Join("apps", "a", "app.json"), filepath.Join("platform-base", "a", "app.json")
	_, errb, code := run(t, fixture(t, map[string]string{"apps/a/app.json": manifest("b", 3, "")}, stateHead))
	if code != 1 || !strings.Contains(errb, "FATAL "+app+": id 'b' != directory 'a'") {
		t.Fatalf("id: code %d err %q", code, errb)
	}
	_, errb, code = run(t, fixture(t, map[string]string{"platform-base/a/app.json": manifest("a", 3, "")}, stateHead))
	if code != 1 || !strings.Contains(errb, "FATAL "+base+": layer 3 manifest is in platform-base/, which holds layer(s) 1, 2 — move it to apps/") {
		t.Fatalf("layer: code %d err %q", code, errb)
	}
	_, errb, code = run(t, fixture(t, map[string]string{"apps/a/app.json": "{not json"}, stateHead))
	if code != 1 || !strings.Contains(errb, "FATAL "+app+": invalid JSON") {
		t.Fatalf("json: code %d err %q", code, errb)
	}
}

// TestResolvePullsThePort80AnswerInOnAServerOffice — the Python twin's rule (DGO-1595). Measured
// 2026-11-09: platform-base/https-redirect shipped, was merged into the stable batch, and NOTHING
// enabled it, so vps1 (a server office: DEPLOYMENT_DOMAIN with a dot, no resolver override) still
// answered `http://meet.staging…/` with 200 and its zz-https.yaml carried only the hsts middleware.
// The answering app is the EDGE's property on a public office, so the compiler seeds it — the same
// decision, and the same sentence, as resolve() in platform/manager/reconcile.py.
func TestResolvePullsThePort80AnswerInOnAServerOffice(t *testing.T) {
	resolve := func(t *testing.T, env, state string, roots []string) ([]string, []Diag) {
		t.Helper()
		repo := fixture(t, map[string]string{
			"apps/a/app.json":                       manifest("a", 3, ""),
			"platform-base/https-redirect/app.json": manifest("https-redirect", 2, ""),
			".env":                                  env,
		}, state)
		cat, err := LoadCatalog(repo)
		if err != nil {
			t.Fatal(err)
		}
		st, err := LoadState(repo, io.Discard, io.Discard)
		if err != nil {
			t.Fatal(err)
		}
		order, diags, err := Resolve(repo, cat, st, roots)
		if err != nil {
			t.Fatal(err)
		}
		return order, diags
	}
	has := func(order []string, id string) bool {
		for _, o := range order {
			if o == id {
				return true
			}
		}
		return false
	}
	server := "DEPLOYMENT_DOMAIN=office.example.com\n"
	state := stateHead + "  a: { enabled: true }\n" // no https-redirect line: the case that shipped

	order, diags := resolve(t, server, state, nil)
	if !has(order, "https-redirect") {
		t.Fatalf("a server office must compile the port-80 answer in, got %v", order)
	}
	said := false
	for _, d := range diags {
		if d.Level == "info" && d.Msg == "https-redirect: pulled in as the port-80 answer of a server office" {
			said = true
		}
	}
	if !said {
		t.Fatal("the pull-in must be in the plan, not silent")
	}

	if order, _ := resolve(t, server+"HTTPS_REDIRECT=off\n", state, nil); has(order, "https-redirect") {
		t.Fatal("HTTPS_REDIRECT=off is the owner's deliberate closing")
	}
	if order, _ := resolve(t, "DEPLOYMENT_DOMAIN=localhost\n", state, nil); has(order, "https-redirect") {
		t.Fatal("a .localhost office has no certificate, and port 80 IS the office there")
	}
	if order, _ := resolve(t, server, state, []string{"a"}); has(order, "https-redirect") {
		t.Fatal("a roots lane (--for a) asks about the graph, not about the edge")
	}
	declared := stateHead + "  a: { enabled: true }\n  https-redirect: { state: enabled, by: cli }\n"
	order, diags = resolve(t, server, declared, nil)
	n := 0
	for _, o := range order {
		if o == "https-redirect" {
			n++
		}
	}
	if n != 1 {
		t.Fatalf("an office that already declares it must not be pulled twice, got %d", n)
	}
	for _, d := range diags {
		if d.Msg == "https-redirect: pulled in as the port-80 answer of a server office" {
			t.Fatal("a state line the office wrote is not a pull-in")
		}
	}
}

// TestResolveLeavesAProviderUsedFromALinkedOffice — the Python twin's rule (DGO-4754), with the cases and the sentence of
// test_a_provider_used_from_a_linked_office_is_not_pulled_in.
func TestResolveLeavesAProviderUsedFromALinkedOffice(t *testing.T) {
	const said = "db: 'sql' for web is used from the linked office 'hp-laptop'"
	for _, c := range []struct {
		db    string
		order int
		says  bool
	}{
		{"{ state: disabled, linked: hp-laptop }", 1, true},
		{"{ state: disabled }", 2, false},
		{"{ state: enabled, linked: hp-laptop }", 2, false},
	} {
		repo := fixture(t, map[string]string{
			"apps/db/app.json":  manifest("db", 3, `"capabilities":[{"name":"sql","type":"protocol"}]`),
			"apps/web/app.json": manifest("web", 3, `"use":[{"capability":"sql"}]`),
		}, stateHead+"  web: { state: enabled }\n  db: "+c.db+"\n")
		cat, err := LoadCatalog(repo)
		if err != nil {
			t.Fatal(err)
		}
		st, err := LoadState(repo, io.Discard, io.Discard)
		if err != nil {
			t.Fatal(err)
		}
		order, diags, err := Resolve(repo, cat, st, nil)
		if err != nil {
			t.Fatal(err)
		}
		heard := false
		for _, d := range diags {
			heard = heard || d.Level == "info" && d.Msg == said
		}
		if len(order) != c.order || heard != c.says {
			t.Fatalf("db %s: got %v, said %v", c.db, order, heard)
		}
	}
}

// TestResolvePullsInAPartThatBecameAnApp — the Python twin's rule (DGO-3808), with the cases and sentences of
// test_resolve_pulls_in_a_part_that_became_an_app_where_the_part_ran: hear runs where apitools' transcriber part
// ran. Apitools pulled in by INDOX brings hear when the state names no hear; a hear line that is off stays on while
// Meet uses `speech`; archived stays out, an off line nobody uses stays off, and no apitools brings nothing.
func TestResolvePullsInAPartThatBecameAnApp(t *testing.T) {
	resolve := func(t *testing.T, state string) ([]string, []Diag) {
		t.Helper()
		repo := fixture(t, map[string]string{
			"apps/apitools/app.json": manifest("apitools", 3, `"capabilities":[{"name":"ocr","type":"protocol"}]`),
			"apps/hear/app.json":     manifest("hear", 3, `"capabilities":[{"name":"speech","type":"protocol"}]`),
			"apps/indox/app.json":    manifest("indox", 3, `"use":[{"capability":"ocr"}]`),
			"apps/meet/app.json":     manifest("meet", 3, `"use":[{"capability":"speech","strength":"wants"}]`),
		}, stateHead+state)
		cat, err := LoadCatalog(repo)
		if err != nil {
			t.Fatal(err)
		}
		st, err := LoadState(repo, io.Discard, io.Discard)
		if err != nil {
			t.Fatal(err)
		}
		order, diags, err := Resolve(repo, cat, st, nil)
		if err != nil {
			t.Fatal(err)
		}
		return order, diags
	}
	has := func(order []string, id string) bool {
		for _, o := range order {
			if o == id {
				return true
			}
		}
		return false
	}
	said := func(diags []Diag, msg string) bool {
		for _, d := range diags {
			if d.Level == "info" && d.Msg == msg {
				return true
			}
		}
		return false
	}

	order, diags := resolve(t, "  indox: { state: enabled }\n")
	if !has(order, "apitools") || !has(order, "hear") {
		t.Fatalf("apitools pulled in by INDOX ran its transcriber part, so hear runs: got %v", order)
	}
	if !said(diags, "hear: pulled in — its part 'apitools-asr' ran wherever apitools runs, and this office names no 'hear'") {
		t.Fatalf("the pull-in must be in the plan, not silent: %v", diags)
	}

	order, diags = resolve(t, "  apitools: { state: enabled }\n  meet: { state: enabled }\n  hear: { state: disabled, by: cli }\n")
	if !has(order, "hear") || !said(diags, "hear: pulled in — meet uses what it serves, as it did as apitools's part 'apitools-asr'") {
		t.Fatalf("an off hear line stays on while Meet uses speech: got %v %v", order, diags)
	}
	if order, _ := resolve(t, "  apitools: { state: enabled }\n  hear: { state: disabled }\n"); has(order, "hear") {
		t.Fatal("off, and nothing of the plan uses speech: hear stays off")
	}
	if order, _ := resolve(t, "  apitools: { state: enabled }\n  meet: { state: enabled }\n  hear: { state: archived }\n"); has(order, "hear") {
		t.Fatal("archived is the office's last word")
	}
	if order, _ := resolve(t, "  meet: { state: enabled }\n"); has(order, "apitools") || has(order, "hear") {
		t.Fatalf("no apitools here: its part never ran, got %v", order)
	}
}
