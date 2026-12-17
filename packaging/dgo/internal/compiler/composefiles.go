package compiler

import (
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"

	"github.com/bina-solution/digital-office/packaging/dgo/internal/pyval"
	"github.com/bina-solution/digital-office/packaging/dgo/internal/yamlish"
)

// ── compose-files: the one answer to "which -f files are the stack?" ───────────────────────────────
//
// compose_files(): the compiled compose.yml, then each overlay that exists — the routing labels, the
// reverse plane's aliases, the credential-broker cutovers (LAST of the three: it blanks what the apps'
// own files set), the bounded log of every container (DGO-1393), and the CPU plan cut to the services
// that still exist. It validates nothing and resolves nothing — it must answer while a manifest is broken — and
// it fails open as reconcile.py does: an overlay it cannot compute is the last one written.

// ComposeFilesCmd is `compose-files`: the -f list, one path a line, repo-relative with forward
// slashes — or, before any render, the one line that says to render.
func ComposeFilesCmd(repo string, args []string, stdout, stderr io.Writer) int {
	if _, code, done := parseArgs("compose-files", args, stdout, stderr); done {
		return code
	}
	if _, err := os.Stat(filepath.Join(repo, genDir, "compose.yml")); err != nil {
		fmt.Fprintln(stderr, "not rendered — run: python3 platform/manager/reconcile.py render")
		return 1
	}
	files, err := composeFiles(repo, stderr)
	if err != nil {
		return failed(err, stderr)
	}
	for _, f := range files {
		fmt.Fprintln(stdout, f)
	}
	return 0
}

// composeFiles is compose_files(): the canonical -f order; the overlays last. What it says on stderr is
// the shared network's refusal alone (sharedNetworkListed), as Python prints it.
func composeFiles(repo string, stderr io.Writer) ([]string, error) {
	gen := filepath.Join(repo, genDir)
	files := []string{genDir + "/compose.yml"}
	// the shared network's own name right after the compiled file, written now — or, where it cannot be
	// given, a file that exists nowhere and is named for the reason (DGO-2368)
	shared, err := sharedNetworkListed(repo, gen, stderr)
	if err != nil {
		return nil, err
	}
	if shared != "" {
		files = append(files, genDir+"/"+shared)
	}
	// the bounded log after the connections overlay, as compose_files() lists it (DGO-1393)
	// the names a part this office does not run leaves to another app after the reverse plane's (DGO-2542)
	for _, f := range []string{"routing.override.yml", "remote.override.yml", partsOverlayName, "connections.override.yml", "logging.override.yml"} {
		if !exists(filepath.Join(gen, f)) {
			continue
		}
		if f == "remote.override.yml" {
			files = append(files, aliasesWithAHost(repo)) // the reverse plane's aliases, without a host that is off
			continue
		}
		files = append(files, genDir+"/"+f)
	}
	if exists(filepath.Join(gen, "cpu-budget.yml")) {
		f, err := effectiveCPUBudget(repo)
		if err != nil {
			return nil, err
		}
		files = append(files, f)
	}
	return files, nil
}

// exists is Path.exists(): there — a directory too.
func exists(p string) bool { _, err := os.Stat(p); return err == nil }

// ── the shared network's own name (DGO-2368) ─────────────────────────────────────────────────────
//
// An office beside another stack on one engine must not join that stack's `traefik-network`: both answer
// to the same short aliases. Its .env names another docker NAME for the network (BBOX_SHARED_NETWORK); the
// key stays `traefik-network` in every compose file. One generated top-level overlay carries the name and,
// for every compiled service, the label that tells the edge which of the container's addresses to dial —
// the one place the name is written, so what was validated is what runs.

// sharedNetwork is SHARED_NETWORK, sharedOverlay is _SHARED_OVERLAY.
const sharedNetwork, sharedOverlay = "traefik-network", "shared-network.override.yml"

// networkName is _NETWORK_NAME: what docker accepts as a network's name.
var networkName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]*$`)

// sharedNameMeant is _SHARED_NAME_MEANT: a .env line that means to assign BBOX_SHARED_NETWORK, however it
// is spelled — after a byte-order mark, after spaces, after `export`, with spaces before the `=`.
var sharedNameMeant = regexp.MustCompile("^" + string(rune(0xFEFF)) + "?[ \t]*(?:export[ \t]+)?BBOX_SHARED_NETWORK[ \t]*=")

// sharedNetworkName is shared_network_name(): the name .env gives the shared network, as written — "" for
// none, or for the default written out. The name itself or nothing: a reference, a comment after it, a
// space inside quotes or one of docker's own three stops the render, because a fallback would join the
// very network the office was told to avoid. So does a line that means to name it and is not one the
// reader takes (`export KEY=…`, a space before the key or around the `=`): compose's own reader takes
// some of those, and here it would read as "no name".
func sharedNetworkName(repo string, env *dotenv) (string, error) {
	if path := envPath(repo); isRegular(path) {
		text, err := readEnvText(path)
		if err != nil {
			return "", died(".env: %v", err)
		}
		for _, ln := range strings.Split(text, "\n") {
			if !strings.Contains(ln, "BBOX_SHARED_NETWORK") || !sharedNameMeant.MatchString(ln) {
				continue
			}
			if k, _, ok := envAssignment(ln); !ok || k != "BBOX_SHARED_NETWORK" {
				return "", &exit{"FATAL .env: the line " + pyval.Repr(ln) + " is not read as an assignment — write " +
					"`BBOX_SHARED_NETWORK=<name>` from the first column, with no `export` and no " +
					"space around the `=`"}
			}
		}
	}
	raw := env.vals["BBOX_SHARED_NETWORK"]
	if raw == "" || raw == sharedNetwork {
		return "", nil
	}
	if !networkName.MatchString(raw) || raw == "bridge" || raw == "host" || raw == "none" {
		return "", &exit{"FATAL .env: BBOX_SHARED_NETWORK=" + pyval.Repr(raw) + " is not a docker network name written on its own " +
			"(letters, digits, `_`, `.`, `-`, a letter or a digit first; no reference, no comment " +
			"after it, and not bridge, host or none)"}
	}
	return raw, nil
}

// sharedNetworkOverlay is shared_network_overlay(name, services): the network's name and the label of
// every service, as one overlay — "" for no name.
func sharedNetworkOverlay(name string, services []string) string {
	if name == "" {
		return ""
	}
	lines := []string{"# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.",
		"# This office's .env names its shared network (BBOX_SHARED_NETWORK): it lives beside another",
		"# stack on this engine, whose own `traefik-network` it must not join.",
		"networks:", "  " + sharedNetwork + ":", "    external: true", `    name: "` + name + `"`}
	if len(services) > 0 {
		sort.Strings(services)
		lines = append(lines, "services:")
		for _, svc := range services {
			lines = append(lines, "  "+svc+":", "    labels:", `      traefik.docker.network: "`+name+`"`,
				"    environment:", `      BBOX_SHARED_NETWORK: "`+name+`"`)
		}
	}
	return strings.Join(lines, "\n") + "\n"
}

// serviceNames is the compiled set as a list, for the overlay to sort.
func serviceNames(compiled map[string]bool) []string {
	names := make([]string, 0, len(compiled))
	for svc := range compiled {
		names = append(names, svc)
	}
	return names
}

// renderSharedNetwork is render_shared_network(): the overlay written for an office that names its
// network, removed for one that names none. The compiled set is read only where there is a name to give;
// what cannot be read stops the render, as renderLogging's does.
func renderSharedNetwork(repo, gen string, env *dotenv) error {
	name, err := sharedNetworkName(repo, env)
	if err != nil {
		return err
	}
	out := filepath.Join(gen, sharedOverlay)
	if name == "" {
		return unlink(out)
	}
	compiled, err := compiledServices(repo)
	if err != nil {
		return err
	}
	return write(out, sharedNetworkOverlay(name, serviceNames(compiled)))
}

// sharedNetworkListed is _shared_network_listed(): what compose is handed for the shared network, decided
// now — "" for an office that names none (and an overlay an earlier name left is removed), else the
// overlay, WRITTEN HERE from .env's name and the services compiled at this moment (unchanged bytes are
// not rewritten). It fails closed: where the name cannot be given — the value is no name, the compiled
// set cannot be read — the answer is a file that exists nowhere, named for the reason, and the reason is
// said on stderr. Never an exit: scripts/lib.sh compose_args reads the verb's stdout alone, and an exit
// there is a compose with no -f at all.
func sharedNetworkListed(repo, gen string, stderr io.Writer) (string, error) {
	env, err := readDotenv(repo)
	if err != nil {
		return "", err
	}
	name, err := sharedNetworkName(repo, env)
	if err != nil {
		var x *exit
		if !errors.As(err, &x) {
			return "", err
		}
		fmt.Fprintln(stderr, x.msg)
		return "REFUSED-BBOX_SHARED_NETWORK-in-env-is-no-docker-network-name.yml", nil
	}
	out := filepath.Join(gen, sharedOverlay)
	if name == "" {
		_ = unlink(out) // one that cannot be removed is left: it is not listed, so compose does not read it
		return "", nil
	}
	compiled, err := compiledServices(repo)
	if err != nil {
		if isGap(err) {
			return "", err
		}
		fmt.Fprintln(stderr, "FATAL .env names the shared network "+pyval.Repr(name)+" (BBOX_SHARED_NETWORK) but the compiled services "+
			"cannot be read — run: python3 platform/manager/reconcile.py render")
		return "REFUSED-shared-network-services-cannot-be-read-run-reconcile-render.yml", nil
	}
	if err := write(out, sharedNetworkOverlay(name, serviceNames(compiled))); err != nil {
		fmt.Fprintln(stderr, "FATAL .env names the shared network "+pyval.Repr(name)+" (BBOX_SHARED_NETWORK) but .generated/"+
			sharedOverlay+" cannot be written — render again as the user that owns .generated/")
		return "REFUSED-shared-network-overlay-cannot-be-written-render-again.yml", nil
	}
	return sharedOverlay, nil
}

// gapError is a document the YAML reader refuses by its design where PyYAML reads it — an anchor, a
// merge key, a tag, an integer past 64 bits. dgo cannot know what reconcile.py would answer from it,
// so it stops and says so, rather than fail open into an answer of its own (a different -f list).
type gapError struct {
	file string
	err  error
}

func (g *gapError) Error() string {
	return "FATAL " + g.file + ": " + g.err.Error() + " — dgo cannot read what reconcile.py reads here; DGO_COMPILER=python answers"
}

func isGap(err error) bool { var g *gapError; return errors.As(err, &g) }

// readYAML is yaml.safe_load(text) of the named file: the document, or why not — PyYAML's refusal too,
// or a gapError where only the reader refuses (yamlish.OutsideSubset: the reader's own verdict, held to
// PyYAML's corner by corner).
func readYAML(file, text string) (any, error) {
	v, err := yamlish.Unmarshal([]byte(text))
	if yamlish.OutsideSubset(err) {
		return nil, &gapError{file, err}
	}
	return v, err
}

// loadYAML is yaml.safe_load(path.read_text()).
func loadYAML(path string) (any, error) {
	text, err := readText(path)
	if err != nil {
		return nil, err
	}
	return readYAML(path, text)
}

// ── the bounded log of every container (DGO-1393) ───────────────────────────────────────────────────

// logDriver, logMaxSize and logMaxFiles are LOG_DRIVER, LOG_MAX_SIZE and LOG_MAX_FILES: 10 MB × 3 files a container.
const logDriver, logMaxSize, logMaxFiles = "json-file", "10m", "3"

// loggingOverlay is logging_overlay(services): the `logging:` of the containers that have none, as one
// overlay, by name — "" for none.
func loggingOverlay(services []string) string {
	if len(services) == 0 {
		return ""
	}
	sort.Strings(services)
	lines := []string{"# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.",
		"# A bounded log for every container (DGO-1393): max-size x max-file per service.", "services:"}
	for _, name := range services {
		lines = append(lines, "  "+name+":", "    logging:", "      driver: "+logDriver, "      options:",
			`        max-size: "`+logMaxSize+`"`, `        max-file: "`+logMaxFiles+`"`)
	}
	return strings.Join(lines, "\n") + "\n"
}

// servicesWithoutLogging is _services_without_logging(): every service of the composes compose.yml includes
// whose own block has no `logging:` — never the overlays, which re-declare a service with labels alone. A
// compose.yml or an included compose that cannot be read, or that PyYAML refuses, is left out, as Python
// leaves it; one that is not UTF-8 stops (read_text's UnicodeDecodeError is not caught there), and one only
// this reader cannot read is its gap.
func servicesWithoutLogging(repo string) (map[string]bool, error) {
	missing := map[string]bool{}
	stops := func(err error) bool { var d *dies; return isGap(err) || errors.As(err, &d) }
	v, err := loadYAML(filepath.Join(repo, genDir, "compose.yml"))
	if stops(err) {
		return nil, err
	}
	compiled, _ := v.(*yamlish.Map) // `or {}`
	if err != nil || compiled == nil {
		return missing, nil
	}
	includes, err := list(get(compiled, "include"), "compose.yml: include")
	if err != nil {
		return nil, err
	}
	for _, inc := range includes {
		rel := inc // `inc if isinstance(inc, str) else inc.get("path", "")`, joined to the checkout
		if _, isText := inc.(string); !isText {
			m, err := asDict(inc, "compose.yml: include")
			if err != nil {
				return nil, err
			}
			rel = getOr(m, "path", "")
		}
		name, isText := rel.(string)
		if !isText {
			return nil, died("compose.yml: include path %s: TypeError: not a path", pyval.Repr(rel))
		}
		p := joinPath(repo, name)
		if !isRegular(p) {
			continue
		}
		doc, err := loadYAML(p)
		if stops(err) {
			return nil, err
		}
		if err != nil {
			continue // a compose another session is writing right now: left out, never the render stopped
		}
		// A truthy document or `services` that is not a mapping raises in Python (`.get`, `.items()`); here it
		// is skipped, and compiledServices — called next, on the same file — stops on it before a byte is
		// written, so the two end alike.
		m, _ := doc.(*yamlish.Map)
		svcs, _ := get(m, "services").(*yamlish.Map)
		if svcs == nil {
			continue
		}
		for _, k := range svcs.Keys() {
			if _, isText := svcs.TypedKey(k).(string); !isText {
				// Python sorts and writes the TYPED names (9 before 80, `True:`, `None:`) and raises on a
				// number beside a name: not modelled — said as this reader's gap, never a guess
				return nil, &gapError{name, fmt.Errorf("unsupported: a service named %s, not by a string", k)}
			}
			if body, ok := get(svcs, k).(*yamlish.Map); !ok || !truthy(get(body, "logging")) {
				missing[k] = true
			}
		}
	}
	return missing, nil
}

// renderLogging is render_logging(): .generated/logging.override.yml for the compiled services whose own
// compose gives them no `logging:`, removed when there are none. Python's twin came with DGO-1393 (batch 33,
// hp-dgo) and no Go side; until this, dgo's render and compose-files left the overlay out.
func renderLogging(repo, gen string) error {
	missing, err := servicesWithoutLogging(repo)
	if err != nil {
		return err
	}
	compiled, err := compiledServices(repo)
	if err != nil {
		return err
	}
	var names []string
	for name := range missing {
		if compiled[name] {
			names = append(names, name)
		}
	}
	return writeOrRemove(filepath.Join(gen, "logging.override.yml"), loggingOverlay(names))
}

// compiledServices is _compiled_services(): every service the compiled set declares — the services of
// .generated/compose.yml, of each file it includes, and of the routing and connections overlays. An
// error is where Python raises: compose-files' overlays fail open on it, render (renderLogging) stops.
func compiledServices(repo string) (map[string]bool, error) {
	gen := filepath.Join(repo, genDir)
	have := map[string]bool{}
	addServices := func(v any, where string) error {
		doc, err := dict(v, where)
		if err != nil {
			return err
		}
		svcs, err := dict(get(doc, "services"), where+": services")
		if err != nil {
			return err
		}
		for _, k := range svcs.Keys() {
			have[k] = true
		}
		return nil
	}
	v, err := loadYAML(filepath.Join(gen, "compose.yml"))
	if err != nil {
		return nil, err
	}
	if err := addServices(v, "compose.yml"); err != nil {
		return nil, err
	}
	compiled, _ := dict(v, "compose.yml")
	includes, err := list(get(compiled, "include"), "compose.yml: include")
	if err != nil {
		return nil, err
	}
	for _, inc := range includes {
		rel := inc // `inc if isinstance(inc, str) else inc.get("path", "")`, joined to the checkout
		if _, isText := inc.(string); !isText {
			m, err := asDict(inc, "compose.yml: include")
			if err != nil {
				return nil, err
			}
			rel = getOr(m, "path", "")
		}
		name, isText := rel.(string)
		if !isText {
			return nil, died("compose.yml: include path %s: TypeError: not a path", pyval.Repr(rel))
		}
		p := joinPath(repo, name)
		if !isRegular(p) {
			continue
		}
		doc, err := loadYAML(p)
		if err != nil {
			return nil, err
		}
		if err := addServices(doc, name); err != nil {
			return nil, err
		}
	}
	for _, extra := range []string{"routing.override.yml", "connections.override.yml"} {
		p := filepath.Join(gen, extra)
		if !exists(p) {
			continue
		}
		doc, err := loadYAML(p)
		if err != nil {
			return nil, err
		}
		if err := addServices(doc, extra); err != nil {
			return nil, err
		}
	}
	return have, nil
}

// aliasesWithAHost is _aliases_with_a_host() (d80cad149, DGO-3024): the reverse plane's alias overlay as
// compose is given it — itself, or, where it names a service the compiled set does not define (dgo-net, when
// dgo-extend is off: compose refuses the WHOLE project over it), remote.override.with-host.yml without those
// (written only on change). Anything that cannot be read on the way is the overlay as rendered.
func aliasesWithAHost(repo string) string {
	gen := filepath.Join(repo, genDir)
	const src, out = genDir + "/remote.override.yml", genDir + "/remote.override.with-host.yml"
	v, err := loadYAML(filepath.Join(gen, "remote.override.yml"))
	if err != nil {
		return src
	}
	overlay, err := dict(v, "remote.override.yml")
	if err != nil {
		return src
	}
	services, err := dict(get(overlay, "services"), "remote.override.yml: services")
	if err != nil {
		return src
	}
	have := serviceNamesByText(repo)
	kept := yamlish.NewMap()
	var dropped []string
	for _, k := range services.Keys() {
		if have[pyval.Str(services.TypedKey(k))] { // `str(k) in have`: a key YAML typed as a number is that service
			kept.SetFrom(services, k)
		} else {
			dropped = append(dropped, k)
		}
	}
	if len(dropped) == 0 {
		return src
	}
	sort.Strings(dropped)
	doc, err := yamlish.Marshal(ordered("services", kept), yamlish.Options{SortKeys: true})
	if err != nil {
		return src
	}
	body := "# GENERATED by reconcile.compose_files() from remote.override.yml — do not edit.\n" +
		"# Dropped — the app that carries the tunnel is off, so these have no host: " + strings.Join(dropped, ", ") + "\n" + string(doc)
	if err := write(filepath.Join(gen, "remote.override.with-host.yml"), body); err != nil {
		return src
	}
	return out
}

// serviceNamesByText is _service_names_by_text(): the service names the compiled set's included files
// define, read as TEXT (`^  <name>:`) — what compose keys on, and fast enough for every `dc` call. A compiled
// file or an include that cannot be read as a path is no names at all, as Python's one `except` returns.
var serviceLine = regexp.MustCompile(`^  ([A-Za-z0-9][A-Za-z0-9._-]*):`)

func serviceNamesByText(repo string) map[string]bool {
	names := map[string]bool{}
	v, err := loadYAML(filepath.Join(repo, genDir, "compose.yml"))
	if err != nil {
		return names
	}
	compiled, err := dict(v, "compose.yml")
	if err != nil {
		return names
	}
	includes, err := list(get(compiled, "include"), "compose.yml: include")
	if err != nil {
		return names
	}
	var files []string
	for _, inc := range includes {
		rel := inc // `inc if isinstance(inc, str) else inc.get("path", "")`, joined to the checkout
		if _, isText := inc.(string); !isText {
			m, err := asDict(inc, "compose.yml: include")
			if err != nil {
				return names
			}
			rel = getOr(m, "path", "")
		}
		name, isText := rel.(string)
		if !isText {
			return names
		}
		files = append(files, joinPath(repo, name))
	}
	// …and the routing/connections overlays, which define services of their own, as compiledServices reads them
	files = append(files, filepath.Join(repo, genDir, "routing.override.yml"), filepath.Join(repo, genDir, "connections.override.yml"))
	for _, p := range files {
		b, err := os.ReadFile(p) // read_text(errors="replace"): a name is ASCII, a bad byte never matches
		if err != nil {
			continue
		}
		for _, ln := range strings.Split(string(b), "\n") {
			if m := serviceLine.FindStringSubmatch(ln); m != nil {
				names[m[1]] = true
			}
		}
	}
	return names
}

// effectiveCPUBudget is _effective_cpu_budget(): the CPU overlay as compose is given it — itself, or,
// where it budgets services the compiled set no longer declares, cpu-budget.effective.yml without them
// (written only on change). Unreadable inputs are the overlay as rendered. The services the compiled set
// declares are read as the alias overlay reads them, by serviceNamesByText (a9b42eda7): a full parse of every
// included file cost 4.2 s on every `dc` call, and an included file PyYAML refuses no longer hides the rest.
func effectiveCPUBudget(repo string) (string, error) {
	gen := filepath.Join(repo, genDir)
	const src, out = genDir + "/cpu-budget.yml", genDir + "/cpu-budget.effective.yml"
	v, err := loadYAML(filepath.Join(gen, "cpu-budget.yml"))
	if err != nil {
		if isGap(err) {
			return "", err
		}
		return src, nil
	}
	compiled := serviceNamesByText(repo)
	overlay, err := dict(v, "cpu-budget.yml")
	if err != nil {
		return src, nil
	}
	services, err := dict(get(overlay, "services"), "cpu-budget.yml: services")
	if err != nil {
		return src, nil
	}
	kept := yamlish.NewMap()
	var dropped []string
	for _, k := range services.Keys() {
		if compiled[pyval.Str(services.TypedKey(k))] {
			kept.SetFrom(services, k) // a service named `2:` stays the int 2, as PyYAML writes it (DGO-636)
		} else {
			dropped = append(dropped, k)
		}
	}
	if len(dropped) == 0 {
		return src, nil
	}
	sort.Strings(dropped)
	doc, err := yamlish.Marshal(ordered("services", kept), yamlish.Options{SortKeys: true})
	if err != nil {
		return "", err
	}
	body := "# GENERATED by reconcile.compose_files() from cpu-budget.yml — do not edit.\n" +
		"# Dropped — no such service in the compiled set any more: " + strings.Join(dropped, ", ") + "\n" + string(doc)
	// write: only on change, bytes against bytes — a file that is not UTF-8 is simply different, and is
	// written again as a missing one is (DGO-629: read_text's UnicodeDecodeError stopped every dc call)
	if err := write(filepath.Join(gen, "cpu-budget.effective.yml"), body); err != nil {
		return src, nil
	}
	return out, nil
}
