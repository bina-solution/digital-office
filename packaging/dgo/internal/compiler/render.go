package compiler

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math/big"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"time"

	"github.com/bina-solution/digital-office/packaging/dgo/internal/pyval"
	"github.com/bina-solution/digital-office/packaging/dgo/internal/yamlish"
)

// ── `render`: the office's configuration, compiled from the catalog and the state ─────────────────
//
// reconcile.py's render(cat, order, state), file for file and in its order, because the order is part
// of the answer: a refusal half way (SERVE PLAN REFUSED, a passthrough without its alias, a blueprint
// whose identities collide) leaves exactly the files written before it, as Python leaves them. What it
// writes: .env's derived slug (sync_identity), an archived generation of the last render, and under
// .generated/ compose.yml and its overlays (routing, connections, remote), glitchtip's projects, the
// registries the base apps mount, the agent's context and resolved.json — plus the two files it writes
// into apps' own config directories, traefik's zz-serve.yaml.
// Every file is written by write(): unchanged bytes are not rewritten, because something watches each.

// exit is where reconcile.py stops with a message (sys.exit / raise SystemExit): the message on stderr
// as Python prints it, and exit 1 — a refusal, worded for the operator, not a crash.
type exit struct{ msg string }

func (e *exit) Error() string { return e.msg }

// RenderCmd is `render [--json]`: main()'s path for it — the catalog, the state, validate, resolve
// (its diagnostics on stdout, or on stderr with --json; a hard one is RESOLVE FAILED), render, and the
// two lines that say what was rendered and which -f files are now the stack.
func RenderCmd(repo string, args []string, stdout, stderr io.Writer) int {
	a, code, done := parseArgs("render", args, stdout, stderr)
	if done {
		return code
	}
	// instances/ before the catalog that reads it, as reconcile.py's sync_instances (DGO-1920; instances.go)
	if err := syncInstances(repo, stderr); err != nil {
		return stopped(err, stderr)
	}
	cat, st, _, code := loadAndValidate(repo, stdout, stderr)
	if code != 0 {
		return code
	}
	order, diags, err := Resolve(repo, cat, st, nil)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	diagOut := stdout
	if a.JSON { // --json makes stdout a document, so every note moves to stderr
		diagOut = stderr
	}
	hard := 0
	for _, d := range diags {
		if d.Level == "error" {
			hard++
			fmt.Fprintln(diagOut, "  ERROR "+d.Msg)
		} else {
			fmt.Fprintln(diagOut, "  info  "+d.Msg)
		}
	}
	if hard > 0 {
		fmt.Fprintf(diagOut, "RESOLVE FAILED — %d error(s)\n", hard)
		return 1
	}
	migrated, err := render(repo, cat, order, st, stderr)
	if err != nil {
		return stopped(err, stderr)
	}
	fmt.Fprintf(stdout, "rendered .generated/compose.yml — %d app(s) from apps/ + platform-base/\n", len(migrated))
	files, err := composeFiles(repo, stderr)
	if err != nil {
		return stopped(err, stderr)
	}
	fmt.Fprintln(stdout, "  compose files: -f "+strings.Join(files, " -f "))
	return 0
}

// stopped answers an error the way reconcile.py stops: a SystemExit's message as it is, anything
// else one FATAL line; exit 1 either way.
func stopped(err error, stderr io.Writer) int {
	var x *exit
	if errors.As(err, &x) {
		fmt.Fprintln(stderr, x.msg)
		return 1
	}
	return failed(err, stderr)
}

// render is render(cat, order, state): every file, in reconcile.py's order; the apps whose compose
// file is included.
func render(repo string, cat *Catalog, order []string, st *State, stderr io.Writer) ([]string, error) {
	gen := filepath.Join(repo, genDir)
	if err := mkdir(gen); err != nil {
		return nil, err
	}
	// FIRST: compose reads .env right after this, and every host below interpolates its slug
	if err := syncIdentity(repo, stderr); err != nil {
		return nil, err
	}
	env, err := readDotenv(repo)
	if err != nil {
		return nil, err
	}
	// a shared network's name that is no name stops the render here, before a generation is spent on it
	// and before half the office's files are rewritten around the one that cannot be (DGO-2368)
	if _, err := sharedNetworkName(repo, env); err != nil {
		return nil, err
	}
	// the parts this office does not run (DGO-2542), planned before anything is written — the previous compile
	// it reads (rule 4) is still in .generated/ — and a part that cannot be left out stops the render here, as a
	// refused serve plan does
	cat, cuts, overlay, off, partsServed, err := renderParts(repo, cat, order, st)
	if err != nil {
		return nil, err
	}
	if err := archiveGeneration(gen); err != nil {
		return nil, err
	}
	var includes, migrated []string
	for _, aid := range order {
		app := cat.Apps[aid]
		doc := app.doc
		comp := get(doc, "compose")
		if !truthy(comp) {
			continue
		}
		rel, err := checkoutPath(repo, app.Dir, comp, aid+": compose")
		if err != nil {
			return nil, err
		}
		if _, cut := cuts[aid]; cut {
			// the app without its off parts: a copy whose relative paths resolve from the app's own folder
			dir, err := checkoutPath(repo, app.Dir, ".", aid+": compose")
			if err != nil {
				return nil, err
			}
			rel = "path: " + genDir + "/" + partsDirName + "/" + aid + ".yml\n  project_directory: " + dir
		}
		includes, migrated = append(includes, rel), append(migrated, aid)
	}
	if err := writeParts(repo, cat, order, cuts, overlay, off, partsServed); err != nil {
		return nil, err
	}
	lines := []string{
		"# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.",
		"# Source of truth: apps/*/app.json + platform.state.yaml",
		fmt.Sprintf("# migrated apps (%d): %s", len(migrated), either(strings.Join(migrated, ", "), "(none yet)")),
		"",
		"include:",
		"# shared external network (root compose.yml) — required by every service",
		"- compose.yml",
	}
	for _, inc := range includes {
		lines = append(lines, "- "+inc)
	}
	if err := write(filepath.Join(gen, "compose.yml"), strings.Join(lines, "\n")+"\n"); err != nil {
		return nil, err
	}
	// The overlays: written when they say something, removed when they no longer do — a stale one would
	// keep a route, or a cutover wrapping a command that no longer exists.
	routing, err := renderRouting(repo, cat, order, env)
	if err != nil {
		return nil, err
	}
	if err := writeOrRemove(filepath.Join(gen, "routing.override.yml"), routing); err != nil {
		return nil, err
	}
	broker, err := renderBroker(cat, order)
	if err != nil {
		return nil, err
	}
	if err := writeOrRemove(filepath.Join(gen, "connections.override.yml"), broker); err != nil {
		return nil, err
	}
	if err := renderLogging(repo, gen); err != nil { // every container's log bounded, once (DGO-1393)
		return nil, err
	}
	if err := renderSharedNetwork(repo, gen, env); err != nil { // an office beside another stack (DGO-2368)
		return nil, err
	}
	if err := renderGlitchtip(gen, cat, order); err != nil {
		return nil, err
	}
	served, refusals, err := servedOf(repo, st)
	if err != nil {
		return nil, err
	}
	if len(refusals) > 0 {
		return nil, &exit{"SERVE PLAN REFUSED:\n  - " + strings.Join(refusals, "\n  - ")}
	}
	// a linked office's door opened to the internet on this office's edge (DGO-2050), planned before anything is
	// written: this office's own malformed publish: stops the render, a door the serving office closed is a line
	pub, prefusals, pdropped := publishPlan(st, served, env.domain(), cat, publishDomains(env.value(publishDomainsEnv)))
	if len(prefusals) > 0 {
		return nil, &exit{"PUBLISH PLAN REFUSED:\n  - " + strings.Join(prefusals, "\n  - ")}
	}
	for _, line := range pdropped {
		fmt.Fprintln(stderr, "  PUBLISH  "+line)
	}
	framed, err := framedHosts(cat, order, env)
	if err != nil {
		return nil, err
	}
	if err := renderServe(repo, gen, cat, served, framed, env, order); err != nil {
		return nil, err
	}
	if err := renderPublishedFile(repo, pub); err != nil { // its own file, so the remote routes keep their bytes
		return nil, err
	}
	httpsRedirect := false
	for _, aid := range order {
		if aid == "https-redirect" {
			httpsRedirect = true
		}
	}
	if err := renderHTTPSRedirect(repo, cat, order, env, httpsRedirect, stderr); err != nil {
		return nil, err
	}
	if err := renderRegistries(repo, gen, cat, order, served, framed, env, st); err != nil {
		return nil, err
	}
	// who may read an agent's action token from the vault (DGO-1152), as reconcile.py writes it
	readers, err := agentTokenReaders(repo, cat, order)
	if err != nil {
		return nil, err
	}
	if err := write(filepath.Join(gen, "registry", "agent-token-readers.json"), yamlish.IndentJSON(readers)+"\n"); err != nil {
		return nil, err
	}
	// which linked offices are the owner's own herd (DGO-1800): computers mounts registry/ read-only
	herd, err := herdOffices(repo)
	if err != nil {
		return nil, err
	}
	if err := write(filepath.Join(gen, "registry", "herd.offices.json"), yamlish.IndentJSON(herd)+"\n"); err != nil {
		return nil, err
	}
	// every enabled app's operations, declared once (DGO-1244), as reconcile.py writes them
	if err := write(filepath.Join(gen, "registry", "ops.json"), yamlish.IndentJSON(opsRegistry(cat, order))+"\n"); err != nil {
		return nil, err
	}
	if err := renderAgentContext(repo, gen, cat, order, served, st, env); err != nil {
		return nil, err
	}
	if err := renderVault(repo, gen, cat, order, env); err != nil { // after the agent context, as render_vault is
		return nil, err
	}
	if err := renderHostDevices(gen, cat); err != nil { // the host's devices, for a set-state in a container
		return nil, err
	}
	// a memory limit this machine cannot give (DGO-1797): said on stderr, where reconcile.py prints it
	warnings, err := ceilingWarnings(repo, cat, order, env)
	if err != nil {
		return nil, err
	}
	// …and an .env value an app declares holds its resources for ever (DGO-1848), after them, as reconcile.py
	forever, err := foreverWarnings(cat, order, env)
	if err != nil {
		return nil, err
	}
	warnings = append(warnings, forever...)
	for _, line := range warnings {
		fmt.Fprintln(stderr, line)
	}
	instances := getOr(st.Doc, "instances", yamlish.NewMap())
	if err := write(filepath.Join(gen, "resolved.json"), yamlish.IndentJSON(ordered(
		"order", strs(order...), "migrated", strs(migrated...), "instances", instances))); err != nil {
		return nil, err
	}
	return migrated, nil
}

// serverOffice is server_office(): a public name AND a certificate to answer it with (DGO-1595). A
// laptop office is `DEPLOYMENT_DOMAIN=localhost`, where no certificate can be issued and port 80 IS
// the office, so nothing may redirect it. `.env` naming `TRAEFIK_CERTRESOLVER=` (present, empty) is
// the deliberate "no ACME here"; an ABSENT line leaves compose's `myresolver` default in force.
func serverOffice(env *dotenv) bool {
	if env == nil {
		return false
	}
	if !strings.Contains(env.domain(), ".") {
		return false
	}
	return !env.present("TRAEFIK_CERTRESOLVER") || env.value("TRAEFIK_CERTRESOLVER") != ""
}

var domainName = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$`)

// formerDomains is former_domains(): the names this office HAD (`DGO_FORMER_DOMAINS`, comma-separated)
// — what zz-https.yaml sends on (DGO-2013). Only real domain names, never `localhost`, never the
// office's CURRENT name and never a name the current one sits under (the routers match every host under
// a former name, so either would redirect the office's own hosts to themselves, a loop); a value that is
// not a name is said and left out.
func formerDomains(env *dotenv, stderr io.Writer) []string {
	current := strings.Trim(pyval.Strip(pyLower(env.value("DEPLOYMENT_DOMAIN"))), ".")
	var out []string
	for _, part := range strings.Split(env.value("DGO_FORMER_DOMAINS"), ",") {
		d := strings.Trim(pyval.Strip(pyLower(part)), ".")
		if d == "" || contains(out, d) {
			continue
		}
		if d == current || strings.HasSuffix(current, "."+d) || !domainName.MatchString(d) || strings.HasSuffix(d, ".localhost") {
			fmt.Fprintf(stderr, "  [https] DGO_FORMER_DOMAINS: '%s' is not a former name of this office — left out\n", d)
			continue
		}
		out = append(out, d)
	}
	return out
}

var (
	hostKey   = regexp.MustCompile(`^[A-Z0-9_]+_BASE_URL$`)
	urlScheme = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9+.-]*://`)
)

// formerKeptHosts is former_kept_hosts(): the hosts this office still DECLARES under a former name — each
// `*_BASE_URL` key (what an app's router is rendered from) whose value is a host there. That router still serves
// it at the old name (whatever its priority: drive's UI sits at 1, below the fallback's 2), so the https fallback
// leaves it alone; a `*_URL` or `*_HOST` routes nothing by itself and stays under the fallback. Sorted, lower
// case, each once.
func formerKeptHosts(env *dotenv, former []string) []string {
	if len(former) == 0 || env == nil {
		return nil
	}
	seen := map[string]bool{}
	var out []string
	for k := range env.vals {
		if !hostKey.MatchString(k) {
			continue
		}
		host := urlScheme.ReplaceAllString(pyval.Strip(env.value(k)), "")
		host = strings.SplitN(host, "/", 2)[0]
		host = strings.TrimRight(pyLower(pyval.Strip(strings.SplitN(host, ":", 2)[0])), ".")
		if !domainName.MatchString(host) || seen[host] {
			continue
		}
		for _, d := range former {
			if host == d || strings.HasSuffix(host, "."+d) {
				seen[host] = true
				out = append(out, host)
				break
			}
		}
	}
	sort.Strings(out)
	return out
}

// port80Redirect is port80_redirect(): a server office, the answering app in the compiled set, and the owner has
// not closed it (`HTTPS_REDIRECT=off`) — port 80 answers 308 (DGO-1595).
func port80Redirect(env *dotenv, order []string) bool {
	return serverOffice(env) && contains(order, "https-redirect") &&
		strings.TrimSpace(pyLower(env.value("HTTPS_REDIRECT"))) != "off"
}

// privateSuffixes is _PRIVATE_SUFFIXES: names under these are nobody's on the internet (RFC 6761, RFC 8375,
// ICANN's `.internal`), so no certificate is issued for one.
var privateSuffixes = []string{"localhost", "local", "internal", "invalid", "test", "example", "home.arpa"}

var digitsOnly = regexp.MustCompile(`^[0-9]+$`)

// ownNameHosts is own_name_hosts(): the hosts an enabled app publishes on a name of ITS OWN — outside the office's
// DEPLOYMENT_DOMAIN and its former names — which port 80 sends to https like the office's own (DGO-3211: vps1's
// `http://knesset.cloud/` answered 200 in cleartext). Read from the routing entries the compiler writes routers for,
// with the value each one's Host() is rendered from here; never an address or a name under a private suffix. Exact
// hosts, sorted, each once.
func ownNameHosts(cat *Catalog, order []string, env *dotenv) ([]string, error) {
	covered := []string{}
	if office := strings.Trim(pyval.Strip(pyLower(env.value("DEPLOYMENT_DOMAIN"))), "."); office != "" {
		covered = append(covered, office)
	}
	covered = append(append(covered, formerDomains(env, io.Discard)...), privateSuffixes...)
	seen := map[string]bool{}
	var out []string
	for _, aid := range order {
		app := cat.Apps[aid]
		if app == nil {
			continue
		}
		items, err := each(either(get(app.doc, "routing"), []any{}), aid+": routing")
		if err != nil {
			return nil, err
		}
		routes, err := asDicts(items, aid+": routing")
		if err != nil {
			return nil, err
		}
		for _, r := range routes {
			if !truthy(getOr(r, "emit_labels", true)) || pyEqual(get(r, "publish"), "domain") {
				continue
			}
			host := pyLower(pyval.Strip(env.value(pyval.Str(either(get(r, "url_env"), baseURLEnv(aid))))))
			if _, after, ok := strings.Cut(host, "//"); ok {
				host = after
			}
			host, _, _ = strings.Cut(host, "/")
			host, _, _ = strings.Cut(host, ":")
			if !domainName.MatchString(host) || digitsOnly.MatchString(host[strings.LastIndex(host, ".")+1:]) {
				continue // not a name, or an address
			}
			under := false
			for _, d := range covered {
				if host == d || strings.HasSuffix(host, "."+d) {
					under = true
					break
				}
			}
			if !under && !seen[host] {
				seen[host] = true
				out = append(out, host)
			}
		}
	}
	sort.Strings(out)
	return out, nil
}

// renderHTTPSRedirect is render_https_redirect(): traefik's `zz-https.yaml` — the `hsts` middleware
// on every office (so no router references one that does not exist; traefik drops such a router
// whole) and, on a server office, the port-80 router whose forwardAuth answer IS the 308 traefik
// cannot produce (redirectScheme/redirectRegex/the entrypoint redirection all answer 301 or 302).
// A moved office's former names (DGO-2013) go through the same service: `web` at 1000001 to https on
// the SAME name (the move is websecure's), `websecure` at 2 (below every router an app writes for a host, so a door still
// served at an old name wins), never on a host the office still declares there (formerKeptHosts), with
// `tls: {}` — the old names' certificates are the stored ones, which traefik renews routed or not.
// An app's own domain (DGO-3211) gets `dgo-port80-own`: the same answer on the exact hosts ownNameHosts names.
func renderHTTPSRedirect(repo string, cat *Catalog, order []string, env *dotenv, enabled bool, stderr io.Writer) error {
	dest := filepath.Join(repo, "platform-base", "traefik", "config", "zz-https.yaml")
	lines := []string{
		"# GENERATED by platform/manager/reconcile.py — DO NOT EDIT. Gitignored; see gate G9.",
		"#",
		"# The edge's answer on port 80 (a server office: 308 to https, never cleartext) and the HSTS",
		"# every certificate pins (DGO-1595). The `hsts` middleware is defined on every office so no",
		"# router can reference a middleware that does not exist; the router below exists only where a",
		"# certificate does. Measured, do not 'simplify': traefik v3 has no 308, so the redirect is a",
		"# forwardAuth to platform-base/https-redirect, whose answer traefik copies verbatim.",
		"http:",
		"  middlewares:",
		"    hsts:",
		"      headers:",
		"        stsSeconds: 31536000",
		"        stsIncludeSubdomains: true",
	}
	answering := serverOffice(env) && enabled
	redirect := answering && strings.TrimSpace(pyLower(env.value("HTTPS_REDIRECT"))) != "off"
	var former, own []string
	if answering {
		former = formerDomains(env, stderr)
	}
	if redirect {
		var err error
		if own, err = ownNameHosts(cat, order, env); err != nil {
			return err
		}
	}
	if redirect || len(former) > 0 {
		lines = append(lines,
			"    port80-https:",
			"      forwardAuth:",
			"        address: http://https-redirect:8079",
			"        trustForwardHeader: false   # traefik REBUILDS X-Forwarded-*, so the Location is the",
			"                                    # host it actually received, never one a client wrote",
			"  routers:",
		)
	}
	if redirect {
		// pyReEscape, not regexp.QuoteMeta: Python writes this file with `re.escape`, and the two
		// differ on `-` (Python escapes it, Go does not) — a domain with a hyphen rendered two
		// different files and TestRenderMatchesPython caught it (DGO-1595).
		domain := pyReEscape(strings.TrimSpace(env.domain()))
		lines = append(lines,
			"    dgo-port80:",
			"      rule: HostRegexp(`^(?:.+\\.)?"+domain+"$`) && PathPrefix(`/`) && !PathPrefix(`/.well-known/acme-challenge/`)",
			"      entryPoints:",
			"      - web",
			"      priority: 1000000",
			"      middlewares:",
			"      - port80-https",
			"      service: dgo-port80",
		)
	}
	if len(own) > 0 {
		// an app's own domain (DGO-3211): the same answer, on the exact hosts the office routes there
		hosts := make([]string, len(own))
		for i, h := range own {
			hosts[i] = "Host(`" + h + "`)"
		}
		lines = append(lines,
			"    dgo-port80-own:",
			"      rule: ("+strings.Join(hosts, " || ")+") && PathPrefix(`/`) && !PathPrefix(`/.well-known/acme-challenge/`)",
			"      entryPoints:",
			"      - web",
			"      priority: 1000000",
			"      middlewares:",
			"      - port80-https",
			"      service: dgo-port80",
		)
	}
	if len(former) > 0 {
		escaped := make([]string, len(former))
		for i, d := range former {
			escaped[i] = pyReEscape(d)
		}
		names := strings.Join(escaped, "|")
		// a host still declared at its old name is its own router's, whatever that router's priority
		keep := ""
		if kept := formerKeptHosts(env, former); len(kept) > 0 {
			hosts := make([]string, len(kept))
			for i, h := range kept {
				hosts[i] = "Host(`" + h + "`)"
			}
			keep = " && !(" + strings.Join(hosts, " || ") + ")"
		}
		lines = append(lines,
			"    dgo-former-http:",
			"      rule: HostRegexp(`^(?:.+\\.)?(?:"+names+")$`) && PathPrefix(`/`) && !PathPrefix(`/.well-known/acme-challenge/`)",
			"      entryPoints:",
			"      - web",
			"      priority: 1000001",
			"      middlewares:",
			"      - port80-https",
			"      service: dgo-port80",
			"    dgo-former:",
			"      rule: HostRegexp(`^(?:.+\\.)?(?:"+names+")$`)"+keep,
			"      entryPoints:",
			"      - websecure",
			"      priority: 2",
			"      middlewares:",
			"      - hsts",
			"      - port80-https",
			"      service: dgo-port80",
			"      tls: {}",
		)
	}
	if redirect || len(former) > 0 {
		lines = append(lines,
			"  services:",
			"    dgo-port80:",
			"      loadBalancer:",
			"        servers:",
			"        - url: http://https-redirect:8079",
		)
	}
	return write(dest, strings.Join(lines, "\n")+"\n") // left alone when it says the same: traefik watches it (DGO-628)
}

// renderServe is render_serve(): the reverse plane's traefik file (into traefik's own config
// directory: its file provider is the one place an external server URL is accepted) and the link
// proxy's network aliases — written, or removed, on every render, so an office un-declared loses its
// routes in the same breath as its tiles. `framed` rides along: this office's own framed hosts take
// the same two routers a remote app of its own host does.
func renderServe(repo, gen string, cat *Catalog, served []remoteEntry, framed map[string]string, env *dotenv, order []string) error {
	dest := filepath.Join(repo, "platform-base", "traefik", "config", "zz-serve.yaml")
	aliases := filepath.Join(gen, "remote.override.yml")
	routers := map[string]string{}
	for aid, host := range framed {
		routers[aid+"-frame"] = host
	}
	lanDomain, lanPort := env.lanName(order)
	doc, err := serveRender(served, cat, env.domain(), env.consolePort(), routers, lanDomain, lanPort)
	if err != nil {
		return err
	}
	if doc == "" {
		if err := unlink(dest); err != nil {
			return err
		}
		return unlink(aliases)
	}
	if err := write(dest, doc); err != nil { // traefik's file provider reloads on any write (DGO-628)
		return err
	}
	overlay, err := renderAliases(served)
	if err != nil {
		return err
	}
	if overlay == "" {
		return unlink(aliases)
	}
	return write(aliases, overlay)
}

// renderGlitchtip is render_glitchtip(): the GlitchTip projects, one per enabled app that declares
// `observability`, sorted by name — derived, so a base app never names its consumers.
func renderGlitchtip(gen string, cat *Catalog, order []string) error {
	type project struct{ name, platform string }
	var projects []project
	for _, aid := range order {
		doc := cat.Apps[aid].doc
		o := get(doc, "observability")
		if !truthy(o) {
			continue
		}
		om, err := asDict(o, aid+": observability")
		if err != nil {
			return err
		}
		platform, err := index(om, "sentry_platform", aid+": observability")
		if err != nil {
			return err
		}
		projects = append(projects, project{pyval.Str(getOr(om, "sentry_project", aid)), pyval.Str(platform)})
	}
	sort.SliceStable(projects, func(i, j int) bool { return projects[i].name < projects[j].name })
	var b strings.Builder
	b.WriteString("# GENERATED by platform/manager/reconcile.py from each app's observability{} — DO NOT EDIT.\n" +
		"# Source of truth: apps/*/app.json + platform-base/*/app.json\nprojects:\n")
	for _, p := range projects {
		fmt.Fprintf(&b, "  - { name: %s platform: %s }\n", pyLjust(p.name+",", 20), p.platform)
	}
	return write(filepath.Join(gen, "glitchtip.projects.yml"), b.String())
}

const brokerHeader = "# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.\n" +
	"# Credential-broker cutovers, compiled from each app.json's `broker` block. Each app\n" +
	"# below runs with its secrets BLANK in the environment; they are leased at boot from\n" +
	"# connections, which identifies the container over the docker socket and grants only\n" +
	"# what that app's own connections[] declares. Every grant is logged\n" +
	"# (GET /api/broker/audit). Apps without a `broker` block are untouched.\n" +
	"#\n" +
	"# Host paths are repo-root-relative: every consumer invokes compose with\n" +
	"# --project-directory <repo> (scripts/dc / dcx), so relative binds resolve there.\n"

// renderBroker is render_broker(cat, order): for each app in order that declares a `broker` block,
// its service wrapped in the connections injector — the secrets it names blank in the environment,
// connections healthy first, the injector mounted read-only — or "" when no app declares one (render
// then removes the file).
func renderBroker(cat *Catalog, order []string) (string, error) {
	svcs := yamlish.NewMap()
	for _, aid := range order {
		doc := cat.Apps[aid].doc
		b := get(doc, "broker")
		if !truthy(b) {
			continue
		}
		bm, err := asDict(b, aid+": broker")
		if err != nil {
			return "", err
		}
		named := get(bm, "service") // the broker's own service, else the app's first route's (read only then)
		if !truthy(named) {
			if named, err = routedService(doc, aid, aid); err != nil {
				return "", err
			}
		}
		svc := pyval.Str(named)
		env := []any{pyval.Str(getOr(bm, "url_env", "CONN_URL")) + "=http://connections:8990", "CONN_SERVICE=" + svc}
		blank, err := list(get(bm, "blank_env"), aid+": broker.blank_env")
		if err != nil {
			return "", err
		}
		names := make([]string, len(blank))
		for i, k := range blank {
			if names[i], err = asText(k, aid+": broker.blank_env"); err != nil {
				return "", err
			}
		}
		sort.Strings(names)
		for _, k := range names {
			env = append(env, k+"=")
		}
		entrypoint, err := index(bm, "entrypoint", aid+": broker")
		if err != nil {
			return "", err
		}
		ep, err := each(entrypoint, aid+": broker.entrypoint") // `list(b["entrypoint"])`
		if err != nil {
			return "", err
		}
		svcs.Set(svc, ordered(
			"depends_on", ordered("connections", ordered("condition", "service_healthy")),
			"volumes", strs("./platform-base/connections/inject.sh:/inject.sh:ro"),
			"environment", env,
			"entrypoint", append([]any{}, ep...)))
	}
	if svcs.Len() == 0 {
		return "", nil
	}
	body, err := yamlish.Marshal(ordered("services", svcs), yamlish.Options{SortKeys: true})
	if err != nil {
		return "", err
	}
	return brokerHeader + string(body), nil
}

// ── generations: every render archives the one before it ──────────────────────────────────────────

const keepGenerations = 20

// partialStale is how old a staging copy is when it is a killed render's; genNumberTries, the numbers
// tried when renders beside this one took the next ones (PARTIAL_STALE_S, GEN_NUMBER_TRIES).
const (
	partialStale   = time.Hour
	genNumberTries = 8
)

// archiveGeneration is archive_generation(): what .generated/ holds now (all but generations/) copied
// into the next generation, in the directory's own order — a directory as shutil.copytree, anything
// else as shutil.copy2, the first that fails ending the render, as its exception does — and only the
// newest twenty kept. An empty .generated/ archives nothing.
func archiveGeneration(gen string) error {
	entries, err := dirEntries(gen)
	if err != nil {
		return died("%s: %v", genDir, err)
	}
	var live []string
	for _, e := range entries {
		if e.Name() != "generations" {
			live = append(live, e.Name())
		}
	}
	if len(live) == 0 {
		return nil
	}
	gensDir := filepath.Join(gen, "generations")
	n := big.NewInt(1) // int(the newest's name) + 1, as many digits as that takes, %04d
	if gens := generationDirs(gensDir); len(gens) > 0 {
		n, _ = new(big.Int).SetString(gens[len(gens)-1], 10)
		n.Add(n, big.NewInt(1))
	}
	numbered := func() string { s := n.String(); return strings.Repeat("0", max(0, 4-len(s))) + s }
	// The copy is made under `.NNNN.<pid>.partial`, a name no reader counts (all keep ASCII digits only),
	// and renamed onto NNNN once whole; a copy that fails is removed, and its error ends the render. A
	// numbered folder holding part of .generated/ was taken as whole by `generations`, `rollback` and
	// app-update.sh's undo hint (DGO-2617, as archive_generation()). Renders take no lock: a staging copy
	// is swept only an hour old (a killed render's), and a number a render beside this one took meanwhile
	// makes this one take the next free number.
	if err := os.MkdirAll(gensDir, 0o777); err != nil {
		return died("%s: %v", gensDir, err)
	}
	if left, err := filepath.Glob(filepath.Join(gensDir, ".*.partial")); err == nil {
		for _, l := range left { // a killed render's; one that cannot go stays, unread
			if fi, err := os.Stat(l); err == nil && fi.ModTime().Before(time.Now().Add(-partialStale)) {
				os.RemoveAll(l)
			}
		}
	}
	part := filepath.Join(gensDir, fmt.Sprintf(".%s.%d.partial", numbered(), os.Getpid()))
	os.RemoveAll(part) // this name is a dead render's: a container restarts on the same pid
	if err := os.Mkdir(part, 0o777); err != nil {
		return died("%s: %v", part, err)
	}
	for _, name := range live {
		if err := copyEntry(filepath.Join(gen, name), filepath.Join(part, name)); err != nil {
			os.RemoveAll(part)
			return died("archiving %s: %v", name, err)
		}
	}
	renamed := false
	for try := 0; try < genNumberTries && !renamed; try++ {
		dst := filepath.Join(gensDir, numbered())
		if _, err := os.Lstat(dst); err != nil {
			if err := os.Rename(part, dst); err == nil {
				renamed = true
				break
			} else if _, err2 := os.Lstat(dst); err2 != nil {
				os.RemoveAll(part)
				return died("%s: %v", dst, err)
			}
		}
		n.Add(n, big.NewInt(1))
	}
	if !renamed {
		os.RemoveAll(part)
		return died("%s: no free generation number after %d tries", gensDir, genNumberTries)
	}
	gens := generationDirs(gensDir)
	for _, old := range gens[:max(0, len(gens)-keepGenerations)] {
		// rmtree(ignore_errors=True): whatever cannot go stays — a generation that is a link, too. One
		// difference, on Windows only: a read-only file there rmtree leaves, and RemoveAll removes. A
		// walk that left it made Defender take dgo.exe for ransomware (Filecoder, a false positive).
		if fi, err := os.Lstat(filepath.Join(gensDir, old)); err == nil && fi.Mode()&os.ModeSymlink == 0 {
			os.RemoveAll(filepath.Join(gensDir, old))
		}
	}
	return nil
}

// copyEntry is `(shutil.copytree if src.is_dir() else shutil.copy2)(src, dst)`: is_dir() follows a link.
func copyEntry(src, dst string) error {
	if fi, err := os.Stat(src); err == nil && fi.IsDir() {
		return copytree(src, dst)
	}
	return copy2(src, dst)
}

// copytree is shutil.copytree(src, dst): the directory listed, then made; each entry copied as
// copyEntry copies it, one that fails noted and passed over — every other one is still copied, which
// is what an archive that fails holds; then the directory's own times and mode; then the failures, if
// any, as one error (shutil.Error).
func copytree(src, dst string) error {
	entries, err := dirEntries(src)
	if err != nil {
		return err
	}
	if err := os.Mkdir(dst, 0o777); err != nil {
		return err
	}
	var failed []string
	for _, e := range entries {
		if err := copyEntry(filepath.Join(src, e.Name()), filepath.Join(dst, e.Name())); err != nil {
			failed = append(failed, err.Error())
		}
	}
	// a directory's times may fail to copy on Windows, which copytree lets pass
	if err := copystat(src, dst); err != nil && runtime.GOOS != "windows" {
		failed = append(failed, err.Error())
	}
	if len(failed) > 0 {
		return errors.New(strings.Join(failed, "; "))
	}
	return nil
}

// copy2 is shutil.copy2(src, dst): the bytes (a link followed), then copystat — and, as copyfile
// refuses it, never a named pipe, whose read would wait for a writer.
func copy2(src, dst string) error {
	if fi, err := os.Stat(src); err == nil && fi.Mode()&fs.ModeNamedPipe != 0 {
		return fmt.Errorf("`%s` is a named pipe", src)
	}
	data, err := os.ReadFile(src)
	if err != nil {
		return err
	}
	if err := os.WriteFile(dst, data, 0o666); err != nil {
		return err
	}
	return copystat(src, dst)
}

// copystat is shutil.copystat(src, dst): the source's times — its modification time here, which is
// what a later look compares — then its mode bits, S_IMODE's twelve (setgid on a directory included),
// in that order: a read-only copy still takes its times.
func copystat(src, dst string) error {
	fi, err := os.Stat(src)
	if err != nil {
		return err
	}
	if err := os.Chtimes(dst, fi.ModTime(), fi.ModTime()); err != nil {
		return err
	}
	return os.Chmod(dst, fi.Mode()&(fs.ModePerm|fs.ModeSetuid|fs.ModeSetgid|fs.ModeSticky))
}

// dirEntries is os.listdir / os.scandir: a directory's entries in the directory's own order — the order
// Python acts in, which decides what is left where it stops half way — or the error, and then none.
func dirEntries(dir string) ([]os.DirEntry, error) {
	f, err := os.Open(dir)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	entries, err := f.ReadDir(-1)
	if err != nil {
		return nil, err
	}
	return entries, nil
}

// ── writing, as reconcile.py writes ────────────────────────────────────────────────────────────────

// write is write(path, text): the text's bytes, as they are on every OS — and nothing at all when the
// file already holds them, because a watcher cannot tell a rewrite from a change (every writer goes
// through here; the edge's three files wrote past it, every render, until DGO-628). A compiled file
// another user wrote, in a directory this one owns, is replaced rather than refused (a control plane
// compiling as root inside its container; the Dell, 2026-11-01, DGO-1080). Only on that failure: a
// rename on every write would leave a single-file mount on the old inode.
func write(path, text string) error {
	if old, err := os.ReadFile(path); err == nil && bytes.Equal(old, []byte(text)) {
		return nil
	}
	err := os.WriteFile(path, []byte(text), 0o666)
	if err != nil && denied(err) {
		if os.Remove(path) == nil {
			err = os.WriteFile(path, []byte(text), 0o666)
		}
	}
	if err != nil {
		return died("%v", err)
	}
	return nil
}

// writeOrRemove writes an overlay that says something and removes one that no longer does
// (`elif path.exists(): path.unlink()`).
func writeOrRemove(path, text string) error {
	if text != "" {
		return write(path, text)
	}
	if !exists(path) { // exists() follows a link: a dangling one is left where it is
		return nil
	}
	return unlink(path)
}

// unlink is Path.unlink(missing_ok=True): a file — or a link, dangling or not — removed; nothing there
// is nothing to do; a directory is where unlink raises (os.Remove would take an empty one). Only
// FileNotFoundError is "nothing there": a path through a file (ENOTDIR on Linux; Windows says the
// path is not found) or one this user may not search raises, as os.unlink does.
func unlink(path string) error {
	fi, err := os.Lstat(path)
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if err != nil {
		return died("%v", err)
	}
	if fi.IsDir() {
		return died("%s: IsADirectoryError: it is a directory", path)
	}
	if err := os.Remove(path); err != nil {
		return died("%v", err)
	}
	return nil
}

// mkdir is Path.mkdir(exist_ok=True) — parents included, as every directory it is asked for here has
// its parent already.
func mkdir(dir string) error {
	if err := os.MkdirAll(dir, 0o777); err != nil {
		return died("%v", err)
	}
	return nil
}

// checkoutPath is `(a["_dir"] / rel).relative_to(REPO).as_posix()`: a path the manifest names, joined
// to its directory and written relative to the checkout with forward slashes — lexically, as pathlib
// does (no link followed, "." dropped, ".." kept); outside the checkout, where Python raises.
func checkoutPath(repo, dir string, rel any, where string) (string, error) {
	name, err := asText(rel, where)
	if err != nil {
		return "", err
	}
	full, root := pathParts(joinPath(dir, name)), pathParts(repo)
	if len(full) < len(root) {
		return "", died("%s: ValueError: %s is not in the subpath of %s", where, pyval.Repr(name), pyval.Repr(repo))
	}
	for i := range root {
		if !samePart(full[i], root[i]) {
			return "", died("%s: ValueError: %s is not in the subpath of %s", where, pyval.Repr(name), pyval.Repr(repo))
		}
	}
	return strings.Join(full[len(root):], "/"), nil
}

// pathParts are a path's parts as pathlib holds them: split at every separator (either slash on
// Windows), the empty and "." parts dropped, the drive or root kept as the first part.
func pathParts(p string) []string {
	vol := filepath.VolumeName(p)
	rest := p[len(vol):]
	var parts []string
	if vol != "" || strings.HasPrefix(rest, "/") || strings.HasPrefix(rest, string(filepath.Separator)) {
		parts = append(parts, vol+"/")
	}
	for _, part := range strings.FieldsFunc(rest, func(r rune) bool { return r == '/' || r == filepath.Separator }) {
		if part != "." {
			parts = append(parts, part)
		}
	}
	return parts
}

// samePart compares two parts as PurePath does: by case on Windows' paths, exactly elsewhere.
func samePart(a, b string) bool {
	if runtime.GOOS == "windows" {
		return strings.EqualFold(a, b)
	}
	return a == b
}
