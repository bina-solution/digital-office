package compiler

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net"
	"path/filepath"
	"regexp"
	"slices"
	"sort"
	"strconv"
	"strings"

	"github.com/bina-solution/digital-office/platform/golib/pyval"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// ── the reverse plane: the apps of linked offices, shown and routed HERE (platform/manager/serve.py) ─
//
// planRemote (remote.go) accepts the `remote:` block; what follows turns its entries into the four
// things this office serves them through — the traefik file (render), the network aliases of the
// link proxy (render_aliases), the console's tiles (module_entries) and the sign-in hosts
// (sso_hosts) — and the `serve-plan` verb that prints them. Every name, port and header below is
// serve.py's, byte for byte: the oracle diffs the files they land in.

const (
	signedInPath = "/.dgo/signed-in" // SIGNED_IN_PATH: answered by this office, never forwarded
	enterPath    = "/.dgo/enter"     // ENTER_PATH: this office's sign-in, then the console again
	// REMOTE_SIGN_IN: the sign-in in front of every form that reaches a linked office's app (DGO-1755)
	remoteSignIn = "authentik-admins@file"
	// PUBLISH_DOMAINS_ENV: the further domains an office declares its own for `publish:` (DGO-2125)
	publishDomainsEnv = "PUBLISH_DOMAINS"
)

// domainSplitRE is publish_domains' separator: commas and the whitespace both languages agree on.
var domainSplitRE = regexp.MustCompile(`[\t\n\f\r ,]+`)

// ownHost is OWN_HOST: what every tile framed on a nested host names — every remote tile, a proxied one
// too (DGO-2628) — the question and the way in.
var ownHost = [][2]string{{"signed_in", signedInPath}, {"enter", enterPath}}

// servedOf is serve.plan(state, cat) through source(): the `remote:` block when it declares anything,
// else the legacy `serve:` one; nothing to plan is no entries, and a block that is not a list one
// refusal.
func servedOf(repo string, st *State) ([]remoteEntry, []string, error) {
	name := "remote"
	raw, _ := st.Doc.Get("remote")
	if noBlock(raw) {
		name = "serve"
		raw, _ = st.Doc.Get("serve")
	}
	if noBlock(raw) {
		return nil, nil, nil
	}
	block, ok := raw.([]any)
	if !ok {
		return nil, []string{fmt.Sprintf("%s: חייב להיות רשימה של לשכות מרוחקות (office/address/apps), לא %s", name, pyTypeName(raw))}, nil
	}
	return planRemote(repo, name, block)
}

// noBlock is `v in (None, [], {})`.
func noBlock(v any) bool {
	switch t := v.(type) {
	case nil:
		return true
	case []any:
		return len(t) == 0
	case *yamlish.Map:
		return t.Len() == 0
	}
	return false
}

// consoleHost is `(console_routes[0].get("host") if console_routes else "") or "console"`, and the
// console's first route ({} when it has none).
func consoleHost(cat *Catalog) (string, *yamlish.Map, error) {
	first := yamlish.NewMap()
	if console := cat.Apps["console"]; console != nil {
		var err error
		if first, err = firstRouting(console.doc, "console"); err != nil {
			return "", nil, err
		}
	}
	return pyval.Str(either(get(first, "host"), "console")), first, nil
}

// ── the office's mark: apps/dgo-extend/identity.py's vocabulary ─────────────────────────────────────

// The mark a linked office is drawn with — a palette family's NAME and a glyph's NAME — is dgo-extend's
// (identity.py: DERIVED_HUES, OFFICE_HUES, OFFICE_ANIMALS, HUES_ALIAS, NAMED_MARKS, HANDLE_ALIASES); serve.py imports
// it from the app, and a checkout without the app draws no mark. A compiled binary cannot import a
// Python module, so this is its copy, held to the app's own file by TestMarksAreDgoExtends.
var (
	derivedHues    = []string{"grey", "lime", "sky", "olive", "plum", "blue", "violet"} // what a name with no choice is hashed over
	officeHueNames = append(derivedHues[:len(derivedHues):len(derivedHues)], chosenHues...)
	chosenHues     = []string{"teal", "sea", "forest", "sage", "sand", "honey", "terracotta", "clay", "coral", "rose", "lavender", "slate"} // DGO-1889: only by choice
	officeAnimals  = []string{"elephant", "deer", "eagle", "owl", "fox", "horse", "raven", "hare", "lion", "swan"}
	hueAliases     = map[string]string{"muted": "grey"}
	namedMarks     = map[string][2]string{"hp": {"grey", "elephant"}, "macbook": {"lime", "deer"}, "vps": {"sky", "eagle"}}
	handleAliases  = map[string]string{"hp-laptop": "hp", "vps1": "vps"}
)

// officeMark is _mark(value, office): the mark the office published when it is one the vocabularies
// know (clean_mark), else the one its name gets (mark_for) — nil where dgo-extend is not installed.
func officeMark(repo string, value any, office string) *yamlish.Map {
	if !isRegular(filepath.Join(repo, "apps", "dgo-extend", "identity.py")) {
		return nil
	}
	if m, ok := value.(*yamlish.Map); ok {
		color := pyLower(pyval.Strip(pyval.Str(either(get(m, "color"), ""))))
		if alias, ok := hueAliases[color]; ok {
			color = alias
		}
		animal := pyLower(pyval.Strip(pyval.Str(either(get(m, "animal"), ""))))
		if contains(officeHueNames, color) && contains(officeAnimals, animal) {
			return ordered("color", color, "animal", animal)
		}
	}
	name := pyLower(pyval.Strip(office))
	pair, named := namedMarks[name]
	if !named {
		pair, named = namedMarks[handleAliases[name]]
	}
	if !named { // a hash of the name picks from what the owner's three offices do not wear
		var free []string
		for _, h := range derivedHues {
			taken := false
			for _, p := range namedMarks {
				taken = taken || p[0] == h
			}
			if !taken {
				free = append(free, h)
			}
		}
		sum := sha256.Sum256([]byte(name))
		digest, _ := strconv.ParseUint(hex.EncodeToString(sum[:4]), 16, 64)
		n := uint64(len(free))
		pair = [2]string{free[digest%n], officeAnimals[(digest/n)%uint64(len(officeAnimals))]}
	}
	return ordered("color", pair[0], "animal", pair[1])
}

// ── what the entries are rendered into ──────────────────────────────────────────────────────────────

// throughConsole is through_console(app): may it be framed through this console's own origin? Only an
// app embedded at home that names the authority it answers under.
func throughConsole(a remoteApp) bool { return a.moduleKind != "external" && a.host != "" }

// tileless is _tileless(): the app's own manifest, in THIS office's catalog, declares every routed
// module `tile: false` (DGO-890) — a door that draws no tile here, nor on a linked office's console.
func tileless(cat *Catalog, appID string) bool {
	a := cat.Apps[appID]
	if a == nil {
		return false
	}
	routes, err := dicts(get(a.doc, "routing"), appID+": routing")
	if err != nil {
		return false
	}
	n := 0
	for _, r := range routes {
		m, ok := get(r, "module").(*yamlish.Map)
		if !ok || m.Len() == 0 {
			continue
		}
		n++
		if getOr(m, "tile", true) != false {
			return false
		}
	}
	return n > 0
}

// handoffsPath is serve.handoffs_path(): the path the app's own manifest — THIS office's copy, as
// tileless reads it — declares for its hand-offs (DGO-1336), or "".
func handoffsPath(cat *Catalog, appID string) string {
	a := cat.Apps[appID]
	if a == nil {
		return ""
	}
	return handoffsPathOf(a.doc)
}

// moduleTab is serve.module_tab(): does the module a linked tile opens ask for a place in the phone's bar
// (`routing[].module.tab: true`, DGO-1800) — in THIS office's copy of the app's manifest, as tileless reads it?
// Only a true counts, and only on the routed module whose id (or, naming none, the app's) is the tile's module
// id — a peer that sends none is matched by the app's id, so a module named otherwise gets no place from it, never
// a wrong one. A routing that is no list of mappings asks for nothing (DGO-2122: the MacBook's bar had one app,
// its documents and files being linked copies).
func moduleTab(cat *Catalog, appID, moduleID string) bool {
	a := cat.Apps[appID]
	if a == nil {
		return false
	}
	routes, err := dicts(get(a.doc, "routing"), appID+": routing")
	if err != nil {
		return false
	}
	want := moduleID
	if want == "" {
		want = appID
	}
	for _, r := range routes {
		m, ok := get(r, "module").(*yamlish.Map)
		if !ok || m.Len() == 0 {
			continue
		}
		if getOr(m, "tab", nil) == true && pyval.Str(either(get(m, "id"), appID)) == want {
			return true
		}
	}
	return false
}

// moduleEntries is module_entries(): the console tile of each remote app, one per (office, alias) —
// external, namespaced `<alias>.<office>`, marked with its office. The office's label and mark are the
// entry's own objects, as in Python, so the registry writes them once and refers to them after. An app
// this office's catalog declares tileless draws none.
func moduleEntries(served []remoteEntry, cat *Catalog) []any {
	var out []any
	for _, e := range served {
		for _, a := range e.apps {
			if tileless(cat, a.app) {
				continue
			}
			tile := a.alias + "." + e.office
			// …with the ENGLISH pair (DGO-3003) right after `desc`, where module_entries() puts it: the peer's
			// `title.en`, and its English description when the catalog carries one — else its own Hebrew words,
			// never a translation invented here. Appended after `embed` instead, the tile's keys came out in
			// another order than Python's (TestServePlanOnRandomRemoteBlocks: 73 of 240 blocks).
			t := ordered("id", tile, "name", a.name, "icon", a.icon, "group", a.group,
				"desc", strings.Trim(a.desc+" · "+pyval.Str(get(e.label, "he")), " ·"),
				"name_en", either(a.nameEn, a.name),
				"desc_en", strings.Trim(either(a.descEn, a.desc).(string)+" · "+pyval.Str(either(get(e.label, "en"), get(e.label, "he"))), " ·"),
				"order", a.order, "external", true, "host", tile, "embed", "/a/"+a.alias+"/")
			// every tile names the question and the way in, a tile with a proxy too (module_entries: on a real
			// domain the shell frames the nested host, the proxy notwithstanding)
			for _, kv := range ownHost {
				t.Set(kv[0], kv[1])
			}
			if throughConsole(a) {
				from := make([]any, len(e.identFrom))
				for i, u := range e.identFrom {
					from[i] = u
				}
				t.Set("proxy", "/a/"+tile+"/")
				t.Set("door", ordered("base", fmt.Sprintf("http://%s:%d", tile, door(e, a)), "host", a.host,
					"user", either(e.identTo, ""), "from", from))
			}
			var mark any
			if e.mark != nil {
				mark = e.mark
			}
			t.Set("office", e.office)
			t.Set("label", e.label)
			t.Set("remote", ordered("office", e.office, "label", e.label, "link", either(e.link, e.office),
				"address", e.address, "commit", e.commit, "mark", mark,
				// the office's own language (DGO-3003), "" when it publishes none — the console frames
				// this app in THAT office's language. Python's key order is commit, mark, language.
				"language", e.language, "port", a.port, "api_port", a.apiPort,
				"alias", a.alias, "module_id", a.moduleID))
			// the people it is waiting for (DGO-1336), asked on its agent door through the link — read from
			// THIS office's copy of the manifest, as serve.handoffs_path
			if h := handoffsPath(cat, a.app); h != "" && truthy(a.apiPort) {
				t.Set("handoffs", "http://"+tile+":"+pyval.Str(a.apiPort)+h)
			}
			// …and its place in the phone's bar, when the app's own manifest asks for one (DGO-2122)
			if moduleTab(cat, a.app, a.moduleID) {
				t.Set("tab", true)
			}
			out = append(out, t)
		}
	}
	return out
}

// door is `int(entry.get("link_port") or 0) or app["port"]`: the link's door when the office
// published one, else the app's own port.
func door(e remoteEntry, a remoteApp) int64 {
	if e.linkPort != 0 {
		return e.linkPort
	}
	return a.port
}

// ownOrigins is own_origins(): every Origin a page on host sends — each scheme it can arrive by, and
// the port it reached this edge on when that is not the scheme's own.
func ownOrigins(host string, entryPoints []string, port string) []any {
	var schemes []string
	// `lan` is plain HTTP like `web` (apps/lan-console: the office's console on its local network)
	if contains(entryPoints, "web") || contains(entryPoints, "lan") {
		schemes = append(schemes, "http")
	}
	if contains(entryPoints, "websecure") {
		schemes = append(schemes, "https")
	}
	ports := []string{""}
	if port != "" {
		ports = append(ports, ":"+port)
	}
	var out []any
	for _, p := range ports {
		for _, s := range schemes {
			out = append(out, s+"://"+host+p)
		}
	}
	return out
}

// strs is a list of text as a YAML/JSON list.
func strs(xs ...string) []any {
	out := make([]any, len(xs))
	for i, x := range xs {
		out[i] = x
	}
	return out
}

// serveRender is serve.render(): traefik's file-provider config for every remote app — two routers
// per host (the `.localhost` one and, on a domain, the TLS one with its http twin that redirects),
// the identity the serving office sees, the Host and Origin its app expects — and, for a host whose
// sign-in a frame cannot show (a remote app of its own host, or one of this office's framed apps), the
// question and the way in, answered here. "" when there is nothing to route. lanDomain/lanPort: the
// console's NAME on the office's local network (DGO-1126), one more form per app on the `lan` entry,
// signed in by that entry's own outpost (`lan-auth@docker`).
func serveRender(served []remoteEntry, cat *Catalog, domain, consolePort string, framed map[string]string, lanDomain, lanPort string) (string, error) {
	if len(served) == 0 && len(framed) == 0 {
		return "", nil
	}
	cHost, console, err := consoleHost(cat)
	if err != nil {
		return "", err
	}
	domain = pyval.Strip(either(domain, "localhost").(string))
	routers, services, middlewares := yamlish.NewMap(), yamlish.NewMap(), yamlish.NewMap()
	const (
		asksMW  = "dgo-remote-console-asks"
		answers = "dgo-remote-console-answers"
		returns = "dgo-remote-console-returns"
		httpsMW = "dgo-remote-https"
	)
	asked := false
	headers := func(k, v string) *yamlish.Map {
		return ordered("headers", ordered("customRequestHeaders", ordered(k, v)))
	}
	tls := func(r *yamlish.Map, entryPoints []string) {
		if contains(entryPoints, "websecure") {
			r.Set("tls", ordered("certResolver", "myresolver"))
		}
	}
	lanDomain = pyval.Strip(lanDomain)
	// doorOf: the sign-in in front of a form — the LAN entry's own outpost there, authentik's elsewhere
	doorOf := func(entryPoints []string) string {
		if len(entryPoints) == 1 && entryPoints[0] == "lan" {
			return "lan-auth@docker"
		}
		return "authentik@file"
	}
	// remoteDoorOf: the sign-in in front of a form that REACHES a linked office's app — its admins' (DGO-1755):
	// the door rewrites the caller to the far office's mapped user, so an app of a linked office is the office's
	// admins' alone, as the console's own /a/<alias>.<office>/ door holds it (serve.py remote_door_of)
	remoteDoorOf := func(entryPoints []string) string {
		if len(entryPoints) == 1 && entryPoints[0] == "lan" {
			return "lan-auth-admins@docker"
		}
		return remoteSignIn
	}
	ownHostRouters := func(name, host string, entryPoints []string) {
		auth := doorOf(entryPoints)
		for _, h := range []struct {
			tail, path string
			chain      []any
		}{
			{"signed-in", "Path(`" + signedInPath + "`)", strs(asksMW, auth, answers)},
			{"enter", "PathPrefix(`" + enterPath + "`)", strs(auth, returns)},
		} {
			r := ordered("rule", "Host(`"+host+"`) && "+h.path, "entryPoints", strs(entryPoints...),
				"service", answers, "middlewares", h.chain)
			tls(r, entryPoints)
			routers.Set(name+"-"+h.tail, r)
		}
		asked = true
	}
	for _, e := range served {
		mwName := "dgo-remote-" + e.office + "-identity"
		if e.identTo != nil {
			mw := headers("X-authentik-username", e.identTo.(string))
			if len(e.identFrom) > 0 {
				h, _ := mw.Get("headers")
				c, _ := h.(*yamlish.Map).Get("customRequestHeaders")
				c.(*yamlish.Map).Set("X-DGO-From", strings.Join(e.identFrom, ","))
			}
			middlewares.Set(mwName, mw)
		}
		for _, a := range e.apps {
			tile := a.alias + "." + e.office
			svc := "dgo-remote-" + e.office + "-" + a.alias
			services.Set(svc, ordered("loadBalancer", ordered(
				"servers", []any{ordered("url", fmt.Sprintf("http://%s:%d", tile, door(e, a)))},
				"passHostHeader", true)))
			baseMW := []string{remoteSignIn}
			if e.identTo != nil {
				baseMW = append(baseMW, mwName)
			}
			ownMW := ""
			if a.host != "" {
				hostMW := svc + "-host"
				middlewares.Set(hostMW, headers("Host", a.host))
				baseMW = append(baseMW, hostMW)
				ownMW = svc + "-own-origin"
				middlewares.Set(ownMW, headers("Origin", "http://"+a.host))
			}
			type form struct {
				name, host  string
				entryPoints []string
				port        string
			}
			forms := []form{{svc + "-console-local", tile + "." + cHost + ".localhost", []string{"web"}, ""}}
			if domain == "localhost" {
				forms[0].port = consolePort
			} else {
				forms = append(forms, form{svc + "-console", tile + "." + cHost + "." + domain, []string{"web", "websecure"}, ""})
			}
			if lanDomain != "" {
				forms = append(forms, form{svc + "-console-lan", tile + "." + cHost + "." + lanDomain, []string{"lan"}, lanPort})
			}
			for _, f := range forms {
				chain := make([]string, len(baseMW))
				for i, m := range baseMW {
					if m == remoteSignIn {
						m = remoteDoorOf(f.entryPoints)
					}
					chain[i] = m
				}
				router := func(rule string, chain []string) *yamlish.Map {
					r := ordered("rule", rule, "entryPoints", strs(f.entryPoints...), "service", svc, "middlewares", strs(chain...))
					tls(r, f.entryPoints)
					return r
				}
				routers.Set(f.name, router("Host(`"+f.host+"`)", chain))
				if contains(f.entryPoints, "websecure") {
					routers.Set(f.name+"-http", ordered("rule", "Host(`"+f.host+"`)", "entryPoints", strs("web"),
						"service", "noop@internal", "middlewares", strs(httpsMW)))
					middlewares.Set(httpsMW, ordered("redirectScheme", ordered("scheme", "https", "permanent", true)))
				}
				if ownMW != "" {
					var own []string
					for _, o := range ownOrigins(f.host, f.entryPoints, f.port) {
						own = append(own, "Header(`Origin`, `"+o.(string)+"`)")
					}
					routers.Set(f.name+"-own-origin", router("Host(`"+f.host+"`) && ("+strings.Join(own, " || ")+")",
						append(append([]string(nil), chain...), ownMW)))
				}
				// the question and the way in for EVERY nested host (moduleEntries)
				ownHostRouters(f.name, f.host, f.entryPoints)
			}
		}
	}
	names := make([]string, 0, len(framed))
	for n := range framed {
		names = append(names, n)
	}
	sort.Strings(names)
	for _, n := range names {
		ownHostRouters(n, framed[n], []string{"web"})
	}
	if asked {
		consoles := []string{cHost + ".localhost"}
		port := consolePort
		if domain != "localhost" {
			consoles, port = append(consoles, cHost+"."+domain), ""
		}
		origins := ownOrigins(consoles[0], []string{"web"}, port)
		for _, wide := range consoles[1:] {
			origins = append(origins, ownOrigins(wide, []string{"web", "websecure"}, "")...)
		}
		if lanDomain != "" {
			consoles = append(consoles, cHost+"."+lanDomain)
			origins = append(origins, ownOrigins(consoles[len(consoles)-1], []string{"lan"}, lanPort)...)
		}
		middlewares.Set(asksMW, ordered("headers", ordered("accessControlAllowOriginList", origins,
			"accessControlAllowCredentials", true)))
		escaped := make([]string, len(consoles))
		for i, c := range consoles {
			escaped[i] = pyReEscape(c)
		}
		middlewares.Set(returns, ordered("redirectRegex", ordered(
			"regex", "^(https?://)[^/]+\\.("+strings.Join(escaped, "|")+")((?::[0-9]+)?)"+pyReEscape(enterPath)+"(.*)$",
			"replacement", "${1}${2}${3}/#${4}")))
		consolePortOf, err := pyInt(either(get(console, "port"), int64(8000)))
		if err != nil {
			return "", raisedAt("console: routing[0].port", err)
		}
		middlewares.Set(answers, ordered("replacePath", ordered("path", "/healthz")))
		services.Set(answers, ordered("loadBalancer", ordered("servers", []any{ordered("url",
			"http://"+pyval.Str(either(get(console, "service"), "console"))+":"+consolePortOf.Text)})))
	}
	http := yamlish.NewMap()
	if middlewares.Len() > 0 {
		http.Set("middlewares", middlewares)
	}
	http.Set("routers", routers)
	http.Set("services", services)
	body, err := yamlish.Marshal(ordered("http", http), yamlish.Options{Width: 1000})
	if err != nil {
		return "", err
	}
	return "# GENERATED by platform/manager/serve.py from platform.state.yaml `remote:` — DO NOT EDIT.\n" +
		"# The apps of another office, shown HERE under this office's SSO: one router per app on\n" +
		"# <alias>.<office>.<console host>.<domain>, forwarding to the link proxy's network alias.\n" +
		"# A FILE and not labels because traefik refuses an external server URL in a docker label.\n" + string(body), nil
}

// tileAliases is the sorted set of `<alias>.<office>` of every remote app.
func tileAliases(served []remoteEntry) []string {
	var out []string
	for _, e := range served {
		for _, a := range e.apps {
			if t := a.alias + "." + e.office; !contains(out, t) {
				out = append(out, t)
			}
		}
	}
	sort.Strings(out)
	return out
}

// renderAliases is serve.render_aliases(): the compose overlay that puts every `<alias>.<office>` on
// the link proxy's network — the name each router forwards to — or "" when no office is shown here.
func renderAliases(served []remoteEntry) (string, error) {
	// every app's, and every door's with no tile (DGO-945): an alias is all a door is on this side
	aliases := tileAliases(served)
	for _, e := range served {
		for _, d := range e.doors {
			if t := d.alias + "." + e.office; !contains(aliases, t) {
				aliases = append(aliases, t)
			}
		}
	}
	sort.Strings(aliases)
	if len(aliases) == 0 {
		return "", nil
	}
	body, err := yamlish.Marshal(ordered("services", ordered("dgo-net", ordered("networks",
		ordered("traefik-network", ordered("aliases", strs(aliases...)))))), yamlish.Options{Width: 1000})
	if err != nil {
		return "", err
	}
	return "# GENERATED by platform/manager/serve.py from platform.state.yaml `remote:` — DO NOT EDIT.\n" +
		"# One network alias per remote app on the link proxy's namespace (dgo-net): this is what\n" +
		"# makes `http://<alias>.<office>:<port>` resolve inside the office network, for the edge\n" +
		"# and for every agent. Applied by `dc up -d`, i.e. when the remote app set changes.\n" + string(body), nil
}

// publishedDoor is one door serve.publish_plan() opens to the internet on this office's edge (DGO-2050).
type publishedDoor struct {
	name, host, office, alias, app, url string
	paths                               []string
}

// publishDomains is serve.publish_domains: PUBLISH_DOMAINS split on commas and spaces, lower-case, a leading dot
// dropped, each once, in its order. A malformed name is kept as written, for publishPlan to refuse by name.
func publishDomains(raw string) []string {
	var out []string
	for _, d := range domainSplitRE.Split(raw, -1) {
		d = strings.TrimLeft(pyLower(pyval.Strip(d)), ".")
		if d != "" && !slices.Contains(out, d) {
			out = append(out, d)
		}
	}
	return out
}

// aDomain is serve._a_domain: a further domain is a dotted name — no port, no path, no trailing dot, never an
// address.
func aDomain(d string) bool {
	if !authorityRE.MatchString(d) || strings.Contains(d, ":") || !strings.Contains(d, ".") || strings.HasSuffix(d, ".") {
		return false
	}
	return net.ParseIP(d) == nil
}

// publishPlan is serve.publish_plan(state, served, domain, cat, more): the `publish:` block checked against the
// doors linked offices give this one. It returns the doors this office opens, the refusals of its OWN malformed
// declaration (they stop the render) and the doors left out because the serving office decided otherwise
// (lines, never a stop), each in Python's words and order. Only a door its serving office narrowed to paths
// and opened to the internet (`public: true`) is ever published. A host lies under this office's domain or under
// a further one it declares its own (`more`, PUBLISH_DOMAINS, DGO-2125); its routed names are checked on its own.
func publishPlan(st *State, served []remoteEntry, domain string, cat *Catalog, more []string) ([]publishedDoor, []string, []string) {
	raw, _ := st.Doc.Get("publish")
	if noBlock(raw) {
		return nil, nil, nil
	}
	block, ok := raw.([]any)
	if !ok {
		return nil, []string{fmt.Sprintf("publish: חייב להיות רשימה של דלתות מפורסמות (host, door, paths), לא %s", pyTypeName(raw))}, nil
	}
	domain = pyLower(pyval.Strip(domain))
	type doorOf struct {
		e remoteEntry
		d remoteDoor
	}
	doors := map[string]doorOf{}
	for _, e := range served {
		for _, d := range e.doors {
			doors[d.alias+"."+e.office] = doorOf{e, d}
		}
	}
	// the names this office's own apps are routed under: a door published on one would take its paths from that app
	routed := map[string]bool{}
	if cat != nil {
		for _, a := range cat.Apps {
			if a == nil || a.doc == nil {
				continue
			}
			list, _ := get(a.doc, "routing").([]any)
			for _, r := range list {
				if rm, ok := r.(*yamlish.Map); ok {
					if h := get(rm, "host"); truthy(h) {
						routed[pyLower(pyval.Strip(pyval.Str(h)))] = true
					}
				}
			}
		}
	}
	var out []publishedDoor
	var errs, dropped []string
	hosts, taken, names := map[string]bool{}, map[string]bool{}, map[string]bool{}
	// the further domains this office declares its own, each refused by name when it is no domain
	var further []string
	for _, d := range more {
		d = pyLower(pyval.Strip(d))
		if !aDomain(d) {
			errs = append(errs, fmt.Sprintf("%s: %s אינו דומיין (שם עם נקודה, בלי פורט, בלי נתיב ובלא כתובת)", publishDomainsEnv, pyval.Repr(d)))
		} else if d != domain && !slices.Contains(further, d) {
			further = append(further, d)
		}
	}
	// an office with no public domain publishes nothing, whatever further domains it names: it has no edge
	var mine []string
	if domain != "" && domain != "localhost" {
		mine = append([]string{domain}, further...)
	}
	for i, rawItem := range block {
		where := fmt.Sprintf("publish[%d]", i)
		item, ok := rawItem.(*yamlish.Map)
		if !ok {
			errs = append(errs, where+": חייב להיות אובייקט עם host, door ו-paths")
			continue
		}
		hostRaw := get(item, "host")
		host := pyLower(pyval.Strip(pyval.Str(orEmpty(hostRaw))))
		if !authorityRE.MatchString(host) || strings.Contains(host, ":") || !strings.Contains(host, ".") {
			errs = append(errs, fmt.Sprintf("%s.host %s אינו שם מארח (בלי פורט ובלי נתיב)", where, pyval.Repr(hostRaw)))
			continue
		}
		under := ""
		for _, d := range mine {
			if strings.HasSuffix(host, "."+d) {
				under = d
				break
			}
		}
		if under == "" {
			named := strings.Join(mine, ", ")
			if named == "" {
				named = domain
			}
			if named == "" {
				named = "אין לה דומיין"
			}
			errs = append(errs, fmt.Sprintf("%s.host %s: אינו תחת הדומיין של הלשכה הזו (%s) — רק לשכה עם דומיין ציבורי מפרסמת, ורק תחתיו", where, host, named))
			continue
		}
		if host == domain { // under a further domain that is its parent: still the office's own name
			errs = append(errs, fmt.Sprintf("%s.host %s: הוא שם הלשכה עצמה, לא שם תחתיו — שם משנה, למשל sign.%s", where, host, domain))
			continue
		}
		first := host[:len(host)-len(under)-1]
		if i := strings.LastIndex(first, "."); i >= 0 {
			first = first[i+1:]
		}
		if under == domain && routed[first] {
			errs = append(errs, fmt.Sprintf("%s.host %s: %s.%s כבר מנותב ליישום של הלשכה הזו — שם אחר, למשל sign", where, host, first, domain))
			continue
		}
		if hosts[host] {
			errs = append(errs, fmt.Sprintf("%s.host %s: מפורסם פעמיים", where, host))
			continue
		}
		doorRaw := get(item, "door")
		door := pyLower(pyval.Strip(pyval.Str(orEmpty(doorRaw))))
		if !strings.Contains(door, ".") {
			errs = append(errs, fmt.Sprintf("%s.door %s: <כינוי הדלת>.<הלשכה שנותנת אותה>, למשל esign-public.hp-laptop", where, pyval.Repr(doorRaw)))
			continue
		}
		if taken[door] {
			errs = append(errs, fmt.Sprintf("%s.door %s: מפורסמת פעמיים — דלת אחת, שם מארח אחד", where, door))
			continue
		}
		// office `a-b` + alias `c` and office `a` + alias `b-c` would be ONE router: refused, never replaced
		alias, office, _ := strings.Cut(door, ".")
		name := "dgo-public-" + office + "-" + alias
		if names[name] || names[name+"-http"] {
			errs = append(errs, fmt.Sprintf("%s.door %s: שם הנתב %s מתנגש בנתב של דלת אחרת שמתפרסמת כאן — כינוי או לשכה אחרים", where, door, name))
			continue
		}
		pathsRaw := get(item, "paths")
		list, isList := pathsRaw.([]any)
		good := isList && len(list) > 0
		var paths []string
		for _, p := range list {
			if !doorPath(p) || p.(string) == "/" {
				good = false
				break
			}
			if s := p.(string); !contains(paths, s) {
				paths = append(paths, s)
			}
		}
		if !good {
			errs = append(errs, fmt.Sprintf("%s.paths %s: רשימה של נתיבים מוחלטים, בלי . ו-.., ולא / (היישום כולו) — למשל /s/", where, pyval.Repr(pathsRaw)))
			continue
		}
		sort.Strings(paths)
		hosts[host] = true
		taken[door] = true
		names[name], names[name+"-http"] = true, true
		// …and what the SERVING office decides: a door it gives, narrows and opens to the internet, or none
		hit, found := doors[door]
		if !found {
			dropped = append(dropped, fmt.Sprintf("%s: %s — אין דלת כזו בין הדלתות שלשכות מקושרות נותנות ללשכה הזו כרגע; לא מתפרסם", where, door))
			continue
		}
		given := hit.d.paths
		if len(given) == 0 {
			dropped = append(dropped, fmt.Sprintf("%s: %s — הלשכה %s לא צמצמה את הדלת לנתיבים; לא מתפרסם", where, door, hit.e.office))
			continue
		}
		if !hit.d.public {
			dropped = append(dropped, fmt.Sprintf("%s: %s — הלשכה %s לא פתחה את הדלת לאינטרנט (public: true ב-serve.services שלה); לא מתפרסם", where, door, hit.e.office))
			continue
		}
		var outside []string
		for _, p := range paths {
			inside := false
			for _, g := range given {
				if p == g || (strings.HasSuffix(g, "/") && strings.HasPrefix(p, g)) {
					inside = true
					break
				}
			}
			if !inside {
				outside = append(outside, p)
			}
		}
		if len(outside) > 0 {
			dropped = append(dropped, fmt.Sprintf("%s: %s — מחוץ לנתיבים שהלשכה %s פתחה בדלת (%s); לא מתפרסם", where, strings.Join(outside, ", "), hit.e.office, strings.Join(given, ", ")))
			continue
		}
		port := hit.e.linkPort
		if port == 0 {
			port = hit.d.port
		}
		out = append(out, publishedDoor{name: name, host: host,
			office: hit.e.office, alias: hit.d.alias, app: hit.d.app,
			url: fmt.Sprintf("http://%s:%d", door, port), paths: paths})
	}
	return out, errs, dropped
}

// renderPublished is serve.render_published(): "" when nothing is published, else per published door:
//   - a `websecure` router on its host and paths, with its own certificate, HSTS, the headers (framed only by
//     its own pages, no Referer), a rate per client, and in-flight caps per client and per host;
//   - a `web` twin that redirects to https;
//   - a service at the door's network alias that never forwards the client's Host.
func renderPublished(pub []publishedDoor) (string, error) {
	if len(pub) == 0 {
		return "", nil
	}
	middlewares := ordered(
		"dgo-public-headers", ordered("headers", ordered("customFrameOptionsValue", "SAMEORIGIN", "contentTypeNosniff", true,
			"referrerPolicy", "no-referrer")),
		"dgo-public-rate", ordered("rateLimit", ordered("average", int64(30), "period", "1m", "burst", int64(20))),
		"dgo-public-inflight-ip", ordered("inFlightReq", ordered("amount", int64(5),
			"sourceCriterion", ordered("ipStrategy", ordered("depth", int64(0))))),
		"dgo-public-inflight", ordered("inFlightReq", ordered("amount", int64(20),
			"sourceCriterion", ordered("requestHost", true))),
		"dgo-public-https", ordered("redirectScheme", ordered("scheme", "https", "permanent", true)))
	routers, services := yamlish.NewMap(), yamlish.NewMap()
	for _, p := range pub {
		// a path that ends in `/` is a prefix at the serving door, any other an exact path: the edge says the same
		matchers := make([]string, 0, len(p.paths))
		for _, x := range p.paths {
			if strings.HasSuffix(x, "/") {
				matchers = append(matchers, "PathPrefix(`"+x+"`)")
			} else {
				matchers = append(matchers, "Path(`"+x+"`)")
			}
		}
		routers.Set(p.name, ordered(
			"rule", "Host(`"+p.host+"`) && ("+strings.Join(matchers, " || ")+")",
			"entryPoints", strs("websecure"), "service", p.name,
			"middlewares", strs("hsts@file", "dgo-public-headers", "dgo-public-rate", "dgo-public-inflight-ip",
				"dgo-public-inflight"),
			"tls", ordered("certResolver", "myresolver")))
		routers.Set(p.name+"-http", ordered(
			"rule", "Host(`"+p.host+"`)", "entryPoints", strs("web"),
			"service", "noop@internal", "middlewares", strs("dgo-public-https")))
		services.Set(p.name, ordered("loadBalancer", ordered(
			"servers", []any{ordered("url", p.url)}, "passHostHeader", false)))
	}
	body, err := yamlish.Marshal(ordered("http", ordered("middlewares", middlewares, "routers", routers,
		"services", services)), yamlish.Options{Width: 1000})
	if err != nil {
		return "", err
	}
	return "# GENERATED by platform/manager/serve.py from platform.state.yaml `publish:` — DO NOT EDIT.\n" +
		"# A linked office's DOOR, opened to the internet on this office's edge (DGO-2050): only the paths\n" +
		"# that office narrowed it to, no sign-in (the token in the path is the credential), a rate per client.\n" +
		string(body), nil
}

// renderPublishedFile is reconcile.render_published(): platform-base/traefik/config/zz-public.yaml, beside
// zz-serve.yaml, written — or removed — on every render.
func renderPublishedFile(repo string, pub []publishedDoor) error {
	dest := filepath.Join(repo, "platform-base", "traefik", "config", "zz-public.yaml")
	doc, err := renderPublished(pub)
	if err != nil {
		return err
	}
	if doc == "" {
		return unlink(dest)
	}
	return write(dest, doc) // left alone when it says the same: the file provider reloads on any write
}

// describe is serve.describe(): a flat, printable row per remote app — what serve-plan prints.
func describe(served []remoteEntry, cat *Catalog) ([]any, error) {
	cHost, _, err := consoleHost(cat)
	if err != nil {
		return nil, err
	}
	var rows []any
	for _, e := range served {
		for _, a := range e.apps {
			nested := a.alias + "." + e.office + "." + cHost
			rows = append(rows, ordered("office", e.office, "address", e.address, "app", a.app, "alias", a.alias,
				"host", nested+".<DEPLOYMENT_DOMAIN>", "local_host", nested+".localhost",
				"target", fmt.Sprintf("http://%s.%s:%d", a.alias, e.office, a.port), "tile", a.alias+"."+e.office,
				"identity_to", get(a.identity, "to"), "identity_from", get(a.identity, "from")))
		}
	}
	return rows, nil
}

// ServePlanCmd is `serve-plan`: what the `remote:` block routes — each app's hosts and target, the
// console's tiles, the network aliases, and where the two files go — as one JSON document; the plan's
// refusals on stderr and exit 1 instead, as `validate` refuses.
func ServePlanCmd(repo string, args []string, stdout, stderr io.Writer) int {
	if _, code, done := parseArgs("serve-plan", args, stdout, stderr); done {
		return code
	}
	cat, st, _, code := loadAndValidate(repo, stdout, stderr)
	if code != 0 {
		return code
	}
	served, errs, err := servedOf(repo, st)
	if err != nil {
		return failed(err, stderr)
	}
	for _, e := range errs {
		fmt.Fprintln(stderr, "  - "+e)
	}
	if len(errs) > 0 {
		return 1
	}
	rows, err := describe(served, cat)
	if err != nil {
		return failed(err, stderr)
	}
	fmt.Fprintln(stdout, yamlish.IndentJSON(ordered("remote", orEmptyList(rows), "tiles", orEmptyList(moduleEntries(served, cat)),
		"aliases", strs(tileAliases(served)...), "traefik", "platform-base/traefik/config/zz-serve.yaml",
		"aliases_file", ".generated/remote.override.yml")))
	return 0
}

// orEmptyList is a list that is [] rather than nil when it holds nothing.
func orEmptyList(xs []any) []any {
	if xs == nil {
		return []any{}
	}
	return xs
}
