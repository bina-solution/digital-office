package compiler

import (
	"fmt"
	"math"
	"math/big"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strings"
	"unicode/utf8"

	"github.com/bina-solution/digital-office/platform/golib/pyval"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// ── .generated/registry/: the lists base apps read but must not author ────────────────────────────
//
// render_registries() and render_agent_context(): the console's tiles and proxy table, this office's
// own app list (what a linked office pulls as its catalog), one record per app of a linked office,
// connections' consumers, probes and owned providers, and the agent's brief of every enabled app —
// each derived from the manifests, so an app uninstalled is gone from every list in the same render.

// moduleURL is reconcile.py's module_url: what the tile declares, or the service and the port of the same route, so
// a tile is never written without its door (DGO-4480).
func moduleURL(aid string, r, m *yamlish.Map) any {
	if u := get(m, "url"); truthy(u) {
		return u
	}
	port := get(r, "port")
	if !truthy(port) {
		return nil
	}
	return "http://" + pyval.Str(either(get(r, "service"), aid)) + ":" + pyval.Str(port)
}

// appBase is reconcile.py's app_base: one entry of console.app_bases.json — where the console's door sends
// /a/<alias>/, and `people: admins` for an admins' app, which the door refuses to anyone else (DGO-1755).
func appBase(m *yamlish.Map, url any, doc *yamlish.Map) *yamlish.Map {
	e := ordered("env", get(m, "url_env"), "default", url)
	if appAdmins(doc) {
		e.Set("people", "admins")
	}
	return e
}

// setTileEn is tile_en() in reconcile.py (DGO-3003): a tile's ENGLISH pair — `name_en` from the app's
// `title.en`, `desc_en` from its `summary.en`. An app that declares no English keeps its Hebrew name: a
// tile with a name beats a blank row, and the manifest's own word is the fallback rather than a table
// here (context/dgo/platform-language.md). A second tile of an app says its own, `module.name_en`/`desc_en` (DGO-3313).
func setTileEn(e *yamlish.Map, doc, m *yamlish.Map, nameHe string) {
	title, _ := get(doc, "title").(*yamlish.Map)
	summary, _ := get(doc, "summary").(*yamlish.Map)
	e.Set("name_en", pyval.Str(either(either(get(m, "name_en"), get(title, "en")), nameHe)))
	e.Set("desc_en", pyval.Str(either(either(get(m, "desc_en"), get(summary, "en")), "")))
}

// tile is one entry of the console's registry, with the order it is sorted by.
type tile struct {
	order any
	entry *yamlish.Map
}

// appTiles is one app's tiles, from its manifest, and the addresses of its screens put into bases.
func appTiles(aid string, doc *yamlish.Map, framed map[string]string, env *dotenv, bases *yamlish.Map) ([]tile, error) {
	var tiles []tile
	routes, err := dicts(get(doc, "routing"), aid+": routing")
	if err != nil {
		return nil, err
	}
	for _, r := range routes {
		m, err := dict(get(r, "module"), aid+": routing.module")
		if err != nil {
			return nil, err
		}
		alias := get(m, "alias")
		embedded := truthy(alias) && getOr(m, "embed", true) != false
		// `tile: false` (DGO-890) = a door without a tile: the /a/<alias>/ base stays (machine's power
		// API is what the console's power card calls), the launcher shows nothing — as reconcile.py
		if getOr(m, "tile", true) == false {
			if url := moduleURL(aid, r, m); embedded && truthy(url) {
				bases.Set(pyval.Str(alias), appBase(m, url, doc))
			}
			continue
		}
		external := truthy(get(m, "external")) && truthy(get(r, "host"))
		if !external && !embedded {
			continue // a routing entry with no tile (labels only) is not one
		}
		var fields [3]any // a tile's name, icon and group: indexed, so a missing one stops the render
		for i, k := range []string{"name", "icon", "group"} {
			if fields[i], err = index(m, k, aid+": routing.module"); err != nil {
				return nil, err
			}
		}
		var e *yamlish.Map
		if external {
			// framed on its own host, embedded or not: on `.localhost` no `url` — the shell derives the
			// address from its own location, which one file cannot carry for every browser
			e = ordered("id", getOr(m, "id", aid), "name", fields[0], "icon", fields[1], "group", fields[2],
				"desc", getOr(m, "desc", ""), "order", getOr(m, "order", int64(999)), "external", true,
				"host", get(r, "host"), "alias", alias)
			setTileEn(e, doc, m, pyval.Str(fields[0]))
			// …except on a REAL domain: one https origin for every browser, and the app sits BESIDE the
			// console, so the nested host the shell would derive is routed by nothing (DGO-1274)
			if domain := env.domain(); domain != "localhost" {
				if own := externalOrigin(aid, r, m, env, pyval.Str(get(r, "host"))+"."+domain); own != "" {
					e.Set("url", own)
				}
			}
			if embedded {
				e.Set("embed", "/a/"+pyval.Str(alias)+"/")
			}
			if _, ok := framed[aid]; ok { // a nested host: the edge says whether the browser is signed in there
				for _, kv := range ownHost {
					e.Set(kv[0], kv[1])
				}
			}
		} else {
			e = ordered("id", getOr(m, "id", aid), "name", fields[0], "icon", fields[1], "group", fields[2],
				"embed", "/a/"+pyval.Str(alias)+"/", "desc", getOr(m, "desc", ""), "order", getOr(m, "order", int64(999)), "alias", alias)
			// `service` before the English pair, as reconcile.py builds the tile (e["service"], then
			// e.update(tile_en(...))): the other way round, a tile like drive's came out in another order
			if truthy(get(m, "service")) {
				e.Set("service", get(m, "service"))
			}
			setTileEn(e, doc, m, pyval.Str(fields[0]))
		}
		// `tab: true`: the app asks for a place in the console's bar on a phone — declared by the app, never
		// named by the console (DGO-1800); only a true bool, as reconcile.py's `is True`. `tab: "center"`: the
		// bar's raised middle button, the office's main action (DGO-1892) — carried as written, as reconcile.py
		if t := get(m, "tab"); t == true || t == "center" {
			e.Set("tab", t)
		}
		// a desktop app the office streams may read the person's paste through its frame (`clipboard: "read"`),
		// and one that draws its own window bar says where its caption and its –▢✕ are (`frame`, a mapping,
		// carried as written) — DGO-3149, after `tab` and before `handoffs`, as reconcile.py sets them
		if get(m, "clipboard") == "read" {
			e.Set("clipboard", "read")
		}
		// the phone home's folder its tile stands in (`folder`, a name — DGO-4636), as reconcile.py
		if f := get(m, "folder"); truthy(f) {
			e.Set("folder", pyval.Str(f))
		}
		// the business's own app: its tile stands on the phone's home itself (`home: true`), as reconcile.py
		if get(m, "home") == true {
			e.Set("home", true)
		}
		if fr, ok := get(m, "frame").(*yamlish.Map); ok {
			e.Set("frame", fr)
		}
		// the people the app is waiting for (DGO-1336): the console server's address, as reconcile.py
		if h, err := handoffsAddress(aid, doc, r); err != nil {
			return nil, err
		} else if h != "" {
			e.Set("handoffs", h)
		}
		tiles = append(tiles, tile{getOr(m, "order", int64(999)), e})
		if url := moduleURL(aid, r, m); embedded && truthy(url) {
			bases.Set(pyval.Str(alias), appBase(m, url, doc))
		}
	}
	return tiles, nil
}

// renderRegistries is render_registries(cat, order, served, state), file by file in its order.
func renderRegistries(repo, gen string, cat *Catalog, order []string, served []remoteEntry, framed map[string]string, env *dotenv, st *State) error {
	reg := filepath.Join(gen, "registry")
	if err := mkdir(reg); err != nil {
		return err
	}
	var tiles []tile
	bases := yamlish.NewMap()
	for _, aid := range order {
		own, err := appTiles(aid, cat.Apps[aid].doc, framed, env, bases)
		if err != nil {
			return err
		}
		tiles = append(tiles, own...)
	}
	// the reverse plane's tiles: namespaced by their office, never suppressed by a local alias
	for _, t := range moduleEntries(served, cat) {
		m := t.(*yamlish.Map)
		tiles = append(tiles, tile{getOr(m, "order", int64(900)), m})
	}
	tiles, err := pySortedBy(tiles, func(t tile) any { return t.order })
	if err != nil {
		return died("console.modules: %v", err)
	}
	modules := make([]any, len(tiles))
	for i, t := range tiles {
		modules[i] = t.entry
	}
	body, err := yamlish.Marshal(modules, yamlish.Options{})
	if err != nil {
		return died("console.modules.yaml: %v", err)
	}
	if err := write(filepath.Join(reg, "console.modules.yaml"),
		"# GENERATED by platform/manager/reconcile.py from each app's routing[].module — DO NOT EDIT.\n"+string(body)); err != nil {
		return err
	}
	if err := write(filepath.Join(reg, "console.app_bases.json"), yamlish.IndentJSON(bases)+"\n"); err != nil {
		return err
	}
	// the language artifact (DGO-971): the ONE file every UI reads its language from
	var doc *yamlish.Map
	if st != nil {
		doc = st.Doc
	}
	if err := write(filepath.Join(reg, "locale.json"), yamlish.IndentJSON(localeDoc(doc))+"\n"); err != nil {
		return err
	}
	if err := writeOfficeMark(repo, reg); err != nil {
		return err
	}

	// the remote-office plane: this office's own apps (what a peer pulls as its catalog), and one
	// record per app a peer gives this one
	own, err := officeApps(cat, order)
	if err != nil {
		return err
	}
	if err := write(filepath.Join(reg, "office.apps.json"), yamlish.IndentJSON(own)+"\n"); err != nil {
		return err
	}
	if err := renderRemoteEntries(reg, served); err != nil {
		return err
	}

	// connections: what each SERVICE requires (the broker identifies a caller by its service), merged
	// by service; the probes apps contribute; the catalog entries apps own
	byService := yamlish.NewMap()
	for _, aid := range order {
		doc := cat.Apps[aid].doc
		reqs, err := dicts(get(doc, "connections"), aid+": connections")
		if err != nil {
			return err
		}
		if len(reqs) == 0 {
			continue
		}
		defaultSvc, err := routedService(doc, aid, aid)
		if err != nil {
			return err
		}
		for _, c := range reqs {
			declared := either(get(c, "service"), defaultSvc)
			services, isList := declared.([]any)
			if !isList {
				services = []any{declared}
			}
			for _, svc := range services {
				key, ok := pyKey(svc)
				if !ok {
					return died("%s: connections[].service %s: TypeError: unhashable type", aid, pyval.Repr(svc))
				}
				id, err := index(c, "id", aid+": connections")
				if err != nil {
					return err
				}
				cur, _ := byService.Get(key)
				pair, _ := cur.([2]any)
				if pair[0] == nil {
					pair[0] = svc
				}
				have, _ := pair[1].([]any)
				pair[1] = append(have, ordered("id", id, "required", truthy(get(c, "required"))))
				byService.Set(key, pair)
			}
		}
	}
	consumers := []any{}
	for _, k := range byService.Keys() {
		v, _ := byService.Get(k)
		pair := v.([2]any)
		consumers = append(consumers, ordered("service", pair[0], "requires", pair[1]))
	}
	probes := yamlish.NewMap()
	for _, aid := range order {
		doc := cat.Apps[aid].doc
		contrib, err := dict(get(doc, "contributes"), aid+": contributes")
		if err != nil {
			return err
		}
		p, err := dict(get(contrib, "connection_probes"), aid+": contributes.connection_probes")
		if err != nil {
			return err
		}
		for _, k := range p.Keys() {
			probes.SetFrom(p, k)
		}
	}
	owned := []any{}
	for _, aid := range order {
		doc := cat.Apps[aid].doc
		contrib, _ := dict(get(doc, "contributes"), aid+": contributes")
		provs, err := dicts(get(contrib, "connection_providers"), aid+": contributes.connection_providers")
		if err != nil {
			return err
		}
		for _, p := range provs {
			entry := yamlish.NewMap() // {**p, "_app": aid}
			for _, k := range p.Keys() {
				entry.SetFrom(p, k)
			}
			entry.Set("_app", aid)
			owned = append(owned, entry)
		}
	}
	providers, err := yamlish.Marshal(owned, yamlish.Options{})
	if err != nil {
		return died("connections.providers.yaml: %v", err)
	}
	if err := write(filepath.Join(reg, "connections.providers.yaml"),
		"# GENERATED by platform/manager/reconcile.py from each app's\n"+
			"# contributes.connection_providers — DO NOT EDIT.\n"+string(providers)); err != nil {
		return err
	}
	if err := write(filepath.Join(reg, "connections.probes.json"), yamlish.IndentJSON(probes)+"\n"); err != nil {
		return err
	}
	consumed, err := yamlish.Marshal(consumers, yamlish.Options{})
	if err != nil {
		return died("connections.consumers.yaml: %v", err)
	}
	return write(filepath.Join(reg, "connections.consumers.yaml"),
		"# GENERATED by platform/manager/reconcile.py from each app's connections[] — DO NOT EDIT.\n"+string(consumed))
}

// agentDoor matches the port of a capability endpoint: `:<2–5 digits>` before a slash or the end.
var agentDoor = regexp.MustCompile(`:(\p{Nd}{2,5})(?:/|\n?$)`)

// officeApps is _office_apps(cat, order): the compiled registry row of every enabled app that has a
// tile — what a linked office's catalog is a projection of — sorted by (order, alias).
func officeApps(cat *Catalog, order []string) (*yamlish.Map, error) {
	type row struct {
		order any
		alias string
		m     *yamlish.Map
	}
	var rows []row
	var doors []*yamlish.Map
	for _, aid := range order {
		man := cat.Apps[aid].doc
		routes, err := dicts(get(man, "routing"), aid+": routing")
		if err != nil {
			return nil, err
		}
		title, err := dict(get(man, "title"), aid+": title")
		if err != nil {
			return nil, err
		}
		summary, err := dict(get(man, "summary"), aid+": summary")
		if err != nil {
			return nil, err
		}
		for _, r := range routes {
			m, err := dict(get(r, "module"), aid+": routing.module")
			if err != nil {
				return nil, err
			}
			alias := pyLower(pyval.Strip(pyval.Str(either(get(m, "alias"), ""))))
			if alias == "" {
				continue // a routing entry with no tile is not an app
			}
			port, err := pyInt(get(r, "port"))
			if err != nil {
				if isNotInt(err) {
					continue
				}
				return nil, err
			}
			kind := "embedded"
			if ownHostOnly(m) {
				kind = "external"
			}
			o := ordered("app", aid, "alias", alias,
				"name", pyval.Str(either(either(get(m, "name"), get(title, "he")), aid)),
				"name_en", pyval.Str(either(either(get(m, "name_en"), get(title, "en")), aid)),
				"icon", pyval.Str(either(get(m, "icon"), "external")),
				"group", pyval.Str(either(get(m, "group"), "מרוחק")),
				"desc", pyval.Str(either(get(m, "desc"), "")),
				// the row's ENGLISH description (DGO-3003), where _office_apps() puts it: a peer that reads
				// English draws this app from `summary.en` without falling back to Hebrew
				"desc_en", pyval.Str(either(either(get(m, "desc_en"), get(summary, "en")), "")),
				"order", getOr(m, "order", int64(999)),
				"port", portValue(port),
				"module", ordered("kind", kind, "id", pyval.Str(either(get(m, "id"), aid)), "alias", alias, "path", "/a/"+alias+"/"),
				"health", "/healthz",
				"service", pyval.Str(either(get(r, "service"), aid)))
			if getOr(m, "tile", true) == false {
				o.Set("tile", false) // its screen lives in another app (machine's in computers, DGO-890): a door, never a tile
			}
			if door, err := agentAPIPort(man, port); err != nil {
				return nil, err
			} else if door != 0 {
				o.Set("agent_api_port", door)
				if svc := agentAPIService(man); svc != "" && svc != pyval.Str(either(get(r, "service"), aid)) {
					o.Set("agent_api_service", svc)
				}
			}
			s, err := dict(get(r, "sso"), aid+": routing.sso")
			if err != nil {
				return nil, err
			}
			if authority := pyLower(pyval.Strip(pyval.Str(either(get(s, "default_host"), "")))); authority != "" {
				o.Set("host", authority)
			} else if truthy(get(r, "host")) {
				o.Set("host", pyval.Str(get(r, "host"))+".localhost")
			}
			rows = append(rows, row{getOr(m, "order", int64(999)), alias, o})
		}
		more, err := linkRows(aid, man)
		if err != nil {
			return nil, err
		}
		doors = append(doors, more...)
	}
	rows, err := pySortedBy(rows, func(r row) any { return []any{r.order, r.alias} })
	if err != nil {
		return nil, died("office.apps.json: %v", err)
	}
	apps := make([]any, len(rows))
	for i, r := range rows {
		apps[i] = r.m
	}
	out := ordered("generated_by", "platform/manager/reconcile.py",
		"source", "apps/*/app.json + platform-base/*/app.json (enabled only)", "apps", apps)
	// The doors with no tile (DGO-945): a list of their own, by alias, and only when there is one.
	if len(doors) > 0 {
		slices.SortStableFunc(doors, func(a, b *yamlish.Map) int {
			return strings.Compare(get(a, "alias").(string), get(b, "alias").(string))
		})
		list := make([]any, len(doors))
		for i, d := range doors {
			list[i] = d
		}
		out.Set("services", list)
	}
	return out, nil
}

// linkEndpoint is _endpoint_parts()'s pattern: `http://<service>[:<port>][/]` and nothing else.
var linkEndpoint = regexp.MustCompile(`^https?://([a-z0-9][a-z0-9-]*)(?::(\p{Nd}{1,5}))?/?\z`)

// linkRows is _link_rows(aid, man): a door with no tile per capability the app offers to linked
// offices (`link: true`, DGO-945) — {app, alias: the capability's name, port, service, health}.
func linkRows(aid string, man *yamlish.Map) ([]*yamlish.Map, error) {
	caps, err := dicts(get(man, "capabilities"), "capabilities")
	if err != nil {
		return nil, err
	}
	var rows []*yamlish.Map
	for _, c := range caps {
		if !truthy(get(c, "link")) {
			continue
		}
		m := linkEndpoint.FindStringSubmatch(pyLower(pyval.Strip(pyval.Str(either(get(c, "endpoint"), "")))))
		alias := pyLower(pyval.Strip(pyval.Str(either(get(c, "name"), ""))))
		if m == nil || alias == "" {
			continue
		}
		port := int64(80)
		if m[2] != "" {
			p, _ := pyval.Int(m[2])
			if !p.InRange(1, 65535) {
				continue
			}
			port = p.N
		}
		rows = append(rows, ordered("app", aid, "alias", alias, "port", port, "service", m[1], "health", "/healthz"))
	}
	return rows, nil
}

// portValue is an int() answer as JSON writes it.
func portValue(p pyval.Integer) any {
	if p.Fits {
		return p.N
	}
	return yamlish.BigInt(p.Text)
}

// isNotInt says int() refused the value as a TypeError or a ValueError — what _office_apps catches.
func isNotInt(err error) bool { return err == errNotInt }

// ownHostOnly is _own_host_only(module): may a peer frame this app only on a host of its own? When it
// is framed on its own host at home, not framed at all, or embedded only because this edge answers
// paths of the console's origin for it.
//
// …UNLESS THE APP SAYS IT CAN BE MOUNTED UNDER A PATH (`path_mount`, DGO-553). The console is the case
// this exists for: `embed: false` because one office has one console and it is the one you look at —
// yet that whole shell is exactly what a linked office's «המרכז» tile is for, and the Python compiler
// has answered false for it since the feature landed. This function is the port's mirror of
// `platform/manager/reconcile.py::_own_host_only`, and without the clause the port would render the
// console as own-host-only: the tile of a linked office would carry no `door`, and the full-console
// half of DGO-553 would stop working the day an office moves to the native compiler — silently.
// It overrides only the `embed: false` half, exactly as the Python rule does (`external` and
// `passthrough` were measured failing under a path: 2026-10-05, 2026-10-09).
func ownHostOnly(m *yamlish.Map) bool {
	if truthy(get(m, "path_mount")) && !truthy(get(m, "external")) && !truthy(get(m, "passthrough")) {
		return false
	}
	return truthy(get(m, "external")) || getOr(m, "embed", true) == false || truthy(get(m, "passthrough"))
}

// agentAPIPort is _agent_door(): the port the manifest STATES (`agent_api_port`), else the port of the
// app's first capability endpoint that is not the UI's own, or 0. A stated value is taken only as
// Python's `isinstance(v, int) and not isinstance(v, bool)` takes it — not as int() would: a bool, a
// float or a string states no door (DGO-1018; the twin used to ignore the statement and derive 8931
// for browser42, whose door is its task runner's 8766).
func agentAPIPort(man *yamlish.Map, ui pyval.Integer) (int64, error) {
	if declared := get(man, "agent_api_port"); declared != nil {
		var p pyval.Integer
		switch t := declared.(type) {
		case int64:
			p = pyval.IntegerOf(t)
		case yamlish.BigInt:
			p = pyval.Integer{Text: string(t)}
		default:
			return 0, nil
		}
		if !p.InRange(1, 65535) {
			return 0, nil
		}
		return p.N, nil
	}
	caps, err := dicts(get(man, "capabilities"), "capabilities")
	if err != nil {
		return 0, err
	}
	for _, c := range caps {
		if truthy(get(c, "link")) {
			continue // a door of its own (linkRows), never the app's agent API as well
		}
		endpoint := pyval.Str(either(get(c, "endpoint"), ""))
		m := agentDoor.FindStringSubmatch(endpoint)
		if m == nil {
			continue
		}
		p, _ := pyval.Int(m[1])
		if p.Text != ui.Text && p.InRange(1, 65535) {
			return p.N, nil
		}
	}
	return 0, nil
}

// serviceName is SERVICE_NAME: a service name a link may deliver to (the link's own SERVICE_RE).
var serviceName = regexp.MustCompile(`^[a-z][a-z0-9-]{1,62}$`)

// agentAPIService is _agent_service(): the compose service that ANSWERS the agent door, or "" — the
// UI's own then. The app STATES it (`agent_api_service`); it is never inferred from an endpoint, which
// would hand a linked office an API with no authentication of its own (mail's mailapi). `localhost` is
// never a delivery target (DGO-1018).
func agentAPIService(man *yamlish.Map) string {
	stated := pyLower(pyval.Strip(pyval.Str(either(get(man, "agent_api_service"), ""))))
	if serviceName.MatchString(stated) && stated != "localhost" {
		return stated
	}
	return ""
}

// handoffsPattern is serve.HANDOFFS_PATH: the path an app lists its hand-offs at (the schema's pattern).
var handoffsPattern = regexp.MustCompile(`^/[A-Za-z0-9/_.-]*$`)

// handoffsPathOf is serve.handoffs_path() on one manifest: where the app lists the people it is waiting
// for (`handoffs`, DGO-1336), or "".
func handoffsPathOf(man *yamlish.Map) string {
	if s, ok := get(man, "handoffs").(string); ok && handoffsPattern.MatchString(s) {
		return s
	}
	return ""
}

// handoffsAddress is handoffs_address(): where THIS office's console asks the app which people it is
// waiting for (DGO-1336) — its declared path on its agent door, answered by `agent_api_service` (else the
// route's own service) on `agent_api_port` — or "". The console never names the app (G9).
func handoffsAddress(aid string, man, r *yamlish.Map) (string, error) {
	path := handoffsPathOf(man)
	if path == "" {
		return "", nil
	}
	ui := pyval.IntegerOf(0)
	if p, ok := get(r, "port").(int64); ok {
		ui = pyval.IntegerOf(p)
	}
	port, err := agentAPIPort(man, ui)
	if err != nil || port == 0 {
		return "", err
	}
	service := agentAPIService(man)
	if service == "" {
		service = pyval.Str(either(get(r, "service"), aid))
	}
	return fmt.Sprintf("http://%s:%d%s", service, port, path), nil
}

// remoteRecords is remote_records(served): {"remote.<office>.<alias>.json": record} — the one per-app
// record of a remote app, in the plan's order.
func remoteRecords(served []remoteEntry) ([]string, map[string]*yamlish.Map) {
	var names []string
	records := map[string]*yamlish.Map{}
	for _, e := range served {
		for _, a := range e.apps {
			tile := a.alias + "." + e.office
			name := "remote." + e.office + "." + a.alias + ".json"
			if _, again := records[name]; !again {
				names = append(names, name)
			}
			records[name] = ordered("id", tile, "app", a.app, "alias", a.alias, "name", a.name,
				"name_en", either(a.nameEn, a.name), "icon", a.icon, "group", a.group, "desc", a.desc,
				"desc_en", either(a.descEn, a.desc),
				"order", a.order, "module", ordered("kind", "external", "host", tile, "path", either(a.modulePath, "/")),
				"health", either(a.health, "/healthz"), "port", a.port, "link_port", e.linkPort,
				"agent_api_port", a.apiPort,
				// HOW TO REACH IT (DGO-553) — the door's base and the authority that office's app
				// answers under. The console has them in its tile either way; a per-app record that
				// leaves them out makes every OTHER reader of this file reconstruct them (the
				// computers app merging a linked office's machines, the CLI, an agent asking "where
				// is bina.macbook"), and a second derivation is what drifts. Without it
				// `remote.apps()` skips every peer record and the shared fleet is silently empty —
				// half of DGO-553 (ב), with nothing anywhere saying why. reconcile.py's record carries
				// it too since 2026-11-10: this side had it alone after batch 33, and the render
				// oracle found the two apart.
				"door", ordered("base", fmt.Sprintf("http://%s:%d", tile, door(e, a)), "host", either(a.host, ""),
					"user", either(e.identTo, "")),
				"remote", ordered("office", e.office, "label", e.label, "link", e.link, "address", e.address, "commit", e.commit,
					// the office's own language (DGO-3003), "" when it publishes none
					"language", e.language))
		}
	}
	return names, records
}

// renderRemoteEntries is render_remote_entries(): one record per remote app, and no stale one left —
// removed by name, never by sweeping a directory the other registries share.
func renderRemoteEntries(reg string, served []remoteEntry) error {
	names, records := remoteRecords(served)
	for _, n := range names {
		if err := write(filepath.Join(reg, n), yamlish.IndentJSON(records[n])+"\n"); err != nil {
			return err
		}
	}
	entries, _ := dirEntries(reg) // reg.glob() swallows what reading the directory raises: no file then
	for _, e := range entries {
		if _, current := records[e.Name()]; current || !remoteRecordName(e.Name()) {
			continue
		}
		if err := unlink(filepath.Join(reg, e.Name())); err != nil {
			return err
		}
	}
	return nil
}

// pathlibIgnoresCase: pathlib's glob matches case-insensitively on Windows, and only there.
var pathlibIgnoresCase = runtime.GOOS == "windows"

// remoteRecordName is a name `remote.*.json` matches — and on Windows, where pathlib's glob ignores
// case, in any case.
func remoteRecordName(name string) bool {
	if pathlibIgnoresCase {
		name = strings.ToLower(name)
	}
	return strings.HasPrefix(name, "remote.") && strings.HasSuffix(name, ".json") && len(name) >= len("remote..json")
}

// linkedName is the office name linked_from() accepts.
var linkedName = regexp.MustCompile(`^[a-z][a-z0-9-]{1,30}$`)

// linkedFrom is linked_from(entry) (DGO-945): the linked office the entry names (`linked:`), "" when none.
func linkedFrom(entry any) string {
	m, ok := entry.(*yamlish.Map)
	if !ok {
		return ""
	}
	v := pyLower(pyval.Strip(pyval.Str(orEmpty(get(m, "linked")))))
	if !linkedName.MatchString(v) {
		return ""
	}
	return v
}

// cutBrief is render_agent_context()'s cut (DGO-3265): a brief over maxBriefBytes is injected cut at the budget —
// never a part of a character (Python's decode("utf-8", "ignore") of the cut bytes), its tail's spaces stripped —
// with a line naming the whole file; validate() only warned of it.
func cutBrief(text, aid, rel string) string {
	if len(text) <= maxBriefBytes {
		return text
	}
	b := text[:maxBriefBytes]
	for len(b) > 0 && !utf8.ValidString(b) {
		b = b[:len(b)-1]
	}
	return strings.TrimRightFunc(b, pyval.IsSpace) +
		fmt.Sprintf("\n\n[… cut at the %d-byte budget — the rest is in apps/%s/%s]", maxBriefBytes, aid, rel)
}

// asciiLower is s.translate(ASCII_LOWER): A–Z to a–z and nothing else — the one case fold both twins make alike.
func asciiLower(s string) string {
	return strings.Map(func(r rune) rune {
		if 'A' <= r && r <= 'Z' {
			return r + ('a' - 'A')
		}
		return r
	}, s)
}

// whereYouRun is where_you_run() (DGO-3636, msg 5735: «המחשב הלבן זה המחשב שאתה רץ עליו»): which office and machine
// the agent runs on — this office's id (DGO_OFFICE_ID), the herd's office it is in apps/computers/herd.yaml (its id or
// an alias, ASCII letters in any case, and no other herd in DGO_HERD: the rule .env.ex declares and herd_enable_guard
// applies, the WireGuard key being in dgo-extend's volume), every name people call that machine (its labels, its id,
// its aliases) and the index's section that says so. A herd file that cannot be read names no office; a reader gap is
// said, as herdOffices says it.
func whereYouRun(repo string, env *dotenv) (*yamlish.Map, error) {
	me := pyval.Strip(env.value("DGO_OFFICE_ID"))
	doc, err := loadYAML(filepath.Join(repo, "apps", "computers", "herd.yaml"))
	if isGap(err) {
		return nil, err
	}
	m, _ := doc.(*yamlish.Map)
	if err != nil {
		m = nil
	}
	herd := ""
	if s, ok := get(m, "herd").(string); ok {
		herd = pyval.Strip(s)
	}
	declared := pyval.Strip(env.value("DGO_HERD"))
	other := me != "" && declared != "" && herd != "" && asciiLower(declared) != asciiLower(herd)
	offices, _ := get(m, "offices").(*yamlish.Map)
	found, labels, names := "", []string{}, []string{}
	if me != "" && !other && offices != nil {
		for _, oid := range offices.Keys() {
			o, isMap := get(offices, oid).(*yamlish.Map)
			_, isString := offices.TypedKey(oid).(string) // `7:` is no id: isinstance(oid, str)
			if !isString || !herdName.MatchString(oid) || !isMap {
				continue
			}
			ids := []string{oid}
			if list, ok := get(o, "aliases").([]any); ok {
				for _, a := range list {
					if s, ok := a.(string); ok && herdName.MatchString(s) {
						ids = append(ids, s)
					}
				}
			}
			if !slices.Contains(ids, asciiLower(me)) {
				continue
			}
			said := []any{get(o, "label")}
			if label, ok := said[0].(*yamlish.Map); ok {
				said = []any{get(label, "he"), get(label, "en")}
			}
			for _, s := range said {
				if s, ok := s.(string); ok && pyval.Strip(s) != "" && !slices.Contains(labels, pyval.Strip(s)) {
					labels = append(labels, pyval.Strip(s))
				}
			}
			for _, n := range append(slices.Clone(labels), ids...) {
				if !slices.Contains(names, n) {
					names = append(names, n)
				}
			}
			found = oid
			break
		}
	}
	lines := []string{"## איפה אתה רץ — where you run", ""}
	switch {
	case me == "":
		lines = append(lines, "- This office declares no herd id (`DGO_OFFICE_ID` in .env is empty), so which machine you run on"+
			" is not known here — do not guess it.")
	case other:
		lines = append(lines, "- This office's herd id is `"+me+"` (`DGO_OFFICE_ID` in .env), and it declares the herd «"+declared+"»"+
			" (`DGO_HERD`), not apps/computers/herd.yaml's «"+herd+"»: it is none of that file's offices, so no"+
			" other name for this machine is known here.")
	case found == "":
		lines = append(lines, "- This office's herd id is `"+me+"` (`DGO_OFFICE_ID` in .env). It is not one of the herd's offices"+
			" in apps/computers/herd.yaml, so no other name for this machine is known here.")
	default:
		named := ""
		if len(labels) > 0 {
			named = ", named «" + labels[0] + "»"
			if len(labels) > 1 {
				named += " (" + labels[1] + ")"
			}
		}
		lines = append(lines, "- This office's herd id is `"+me+"` (`DGO_OFFICE_ID` in .env): the herd's office `"+found+"` in"+
			" apps/computers/herd.yaml"+named+".",
			"- The names people call this machine: "+strings.Join(names, " · ")+" — whoever says one of them means the"+
				" machine you run on.")
	}
	var herdOffice any // None where no office is this one
	if found != "" {
		herdOffice = found
	}
	said := make([]any, len(names))
	for i, n := range names {
		said[i] = n
	}
	return ordered("office", me, "herd_office", herdOffice, "names", said, "text", strings.Join(lines, "\n")), nil
}

// renderAgentContext is render_agent_context(): the brief of every enabled app that declares one, and of
// every app this office uses through a linked office that publishes it (DGO-2822: its title says that
// office, its endpoint is the link door), in (agent.order, id) order, with what its manifest says
// mechanically printed from the manifest — one Markdown file the agent reads every session, and the same
// as JSON; and, before the apps, which office and machine the agent runs on (whereYouRun, DGO-3636).
func renderAgentContext(repo, gen string, cat *Catalog, order []string, served []remoteEntry, st *State, env *dotenv) error {
	reg := filepath.Join(gen, "registry")
	if err := mkdir(reg); err != nil {
		return err
	}
	type pick struct{ aid, office, door string } // office and door: "" for an app that runs here
	type brief struct {
		order        any
		aid          string
		doc          *yamlish.Map
		rel, text    string
		office, door string
	}
	// {(office, app): that office's first door to it}, in the plan's order: its tiles, then its link doors
	doors := map[[2]string]string{}
	opened := func(office, app, alias string, port int64) {
		if _, again := doors[[2]string{office, app}]; !again {
			doors[[2]string{office, app}] = fmt.Sprintf("http://%s.%s:%d", alias, office, port)
		}
	}
	for _, e := range served {
		for _, a := range e.apps {
			opened(e.office, a.app, a.alias, door(e, a))
		}
		for _, d := range e.doors {
			opened(e.office, d.app, d.alias, door(e, remoteApp{port: d.port}))
		}
	}
	var picks []pick
	for _, aid := range order {
		picks = append(picks, pick{aid: aid})
	}
	ids := make([]string, 0, len(cat.Apps))
	for aid := range cat.Apps {
		ids = append(ids, aid)
	}
	slices.Sort(ids)
	for _, aid := range ids {
		office := linkedFrom(get(st.Apps, aid))
		if d, gives := doors[[2]string{office, aid}]; gives && !slices.Contains(order, aid) {
			picks = append(picks, pick{aid, office, d})
		}
	}
	var rows []brief
	for _, p := range picks {
		aid := p.aid
		app := cat.Apps[aid]
		doc := app.doc
		agent, err := dict(get(doc, "agent"), aid+": agent")
		if err != nil {
			return err
		}
		rel, err := asText(either(get(agent, "context"), ""), aid+": agent.context")
		if err != nil {
			return err
		}
		if rel = pyval.Strip(rel); rel == "" {
			continue
		}
		body, err := readText(joinPath(app.Dir, rel))
		if derr, isDecode := err.(*dies); isDecode {
			return derr // not UTF-8 is no OSError: reconcile.py raises
		}
		if err != nil {
			body = "!!! This app declares agent.context '" + rel + "' but the file is unreadable. " +
				"Run `python3 platform/manager/reconcile.py validate` before trusting anything " +
				"here — the app is installed and the agent has NOT been told how to operate it."
		} else {
			body = cutBrief(pyval.Strip(body), aid, rel)
		}
		rows = append(rows, brief{getOr(agent, "order", int64(100)), aid, doc, rel, pyval.Strip(body), p.office, p.door})
	}
	sorted, err := pySortedBy(rows, func(r brief) any { return []any{r.order, r.aid} })
	if err != nil {
		return died("agent-context: %v", err)
	}
	names := make([]string, len(sorted))
	far := false
	for i, r := range sorted {
		names[i] = "`" + r.aid + "`"
		far = far || r.office != ""
	}
	listed := "(none)"
	if len(names) > 0 {
		listed = strings.Join(names, ", ")
	}
	lines := []string{
		"# יישומי הלשכה — מה מותקן ואיך מתפעלים כל אחד",
		"",
		"<!-- GENERATED by platform/manager/reconcile.py from every ENABLED app's `agent` block.",
		"     DO NOT EDIT — edit the app's own brief (apps/<id>/AGENT.md, named in its app.json).",
		"     Regenerate with: python3 platform/manager/reconcile.py render -->",
		"",
		"This is the deployment's own answer to \"what is installed, and how do I drive it\": one",
		"section per ENABLED app, written by the app itself. It is compiled from app.json +",
		"platform.state.yaml, so an app that is not listed here is NOT installed — do not invent it,",
		"and do not carry instructions for one from an earlier session.",
	}
	if far {
		lines = append(lines,
			"An app titled «(דרך <office>)» does NOT run here: it runs in that linked office of the company",
			"(`linked:` in platform.state.yaml), and this office uses it through the door its section names.")
	}
	lines = append(lines,
		"",
		"How to use an app (the pattern every app follows):",
		"- Its capability is declared in app.json: name, interface (e.g. `drive.v1`), its in-network",
		"  endpoint on `traefik-network` (e.g. `http://drive:8975`) and the ops it must serve. Call the",
		"  ops over HTTP at that endpoint — never reach into another app's volume, database or files.",
		"- `GET <endpoint>/manifest` is the LIVE contract of a service app: protocols it can connect,",
		"  its ops, its capabilities and its current state. When this file and `/manifest` disagree,",
		"  `/manifest` is right.",
		"- `GET <endpoint>/connections` lists the ACCOUNTS (instances) it holds, and",
		"  `POST <endpoint>/connections/select` chooses the active one. Accounts themselves live in the",
		"  credential plane (`connections`, `http://connections:8990`), never in the app's own config.",
		"- The owner-facing UI is at `/a/<alias>/` on the console host; its connect wizard is built",
		"  from `GET <endpoint>/providers`.",
		"- Anything that needs a machine OUTSIDE the platform (the host, a remote server) goes through",
		"  the `computers` app; anything needing a SECRET goes through the account the app already",
		"  holds — never ask the owner to paste a key into a command line.",
		"",
		fmt.Sprintf("%d app(s) with a brief: %s", len(sorted), listed),
		"",
	)
	// which office and machine the agent runs on (DGO-3636), before the apps: the index said what is installed, never where
	where, err := whereYouRun(repo, env)
	if err != nil {
		return err
	}
	lines = append(lines, strings.Split(pyval.Str(get(where, "text")), "\n")...)
	apps := []any{}
	for _, r := range sorted {
		title, err := dict(get(r.doc, "title"), r.aid+": title")
		if err != nil {
			return err
		}
		titled := get(title, "he") // one used through a linked office says that office
		if r.office != "" {
			titled = pyval.Str(either(titled, r.aid)) + " (דרך " + r.office + ")"
		}
		lines = append(lines, "", "## "+pyval.Str(either(titled, r.aid))+" — `"+r.aid+"` (layer "+pyval.Str(get(r.doc, "layer"))+")")
		var endpoint any
		if r.office != "" {
			// its own addresses, UI and secrets are the serving office's: only its door is this office's
			lines = append(lines, "- runs in the linked office `"+r.office+"`, not here: its door from this office → `"+r.door+"`")
			endpoint = r.door
		}
		caps, err := dicts(get(r.doc, "capabilities"), r.aid+": capabilities")
		if err != nil {
			return err
		}
		for _, c := range caps {
			bits := []string{"capability `" + pyval.Str(get(c, "name")) + "`"}
			if truthy(get(c, "type")) {
				kind := "(" + pyval.Str(get(c, "type"))
				if truthy(get(c, "interface")) {
					kind += ", " + pyval.Str(get(c, "interface"))
				}
				bits = append(bits, kind+")")
			}
			if e := get(c, "endpoint"); truthy(e) && r.office == "" {
				bits = append(bits, "→ `"+pyval.Str(e)+"`")
				if endpoint == nil {
					endpoint = e
				}
			}
			var ops []string
			req, err := list(get(c, "required_ops"), r.aid+": capabilities.required_ops")
			if err != nil {
				return err
			}
			for _, o := range req {
				ops = append(ops, "`"+pyval.Str(o)+"`")
			}
			opt, err := list(get(c, "optional_ops"), r.aid+": capabilities.optional_ops")
			if err != nil {
				return err
			}
			for _, o := range opt {
				ops = append(ops, "`"+pyval.Str(o)+"?`")
			}
			if len(ops) > 0 {
				bits = append(bits, "ops: "+strings.Join(ops, ", "))
			}
			lines = append(lines, "- "+strings.Join(bits, " · "))
		}
		if r.office == "" {
			routes, err := dicts(get(r.doc, "routing"), r.aid+": routing")
			if err != nil {
				return err
			}
			for _, rt := range routes {
				m, err := dict(get(rt, "module"), r.aid+": routing.module")
				if err != nil {
					return err
				}
				if truthy(get(m, "alias")) && getOr(m, "embed", true) != false {
					lines = append(lines, "- UI: `/a/"+pyval.Str(get(m, "alias"))+"/` on the console host")
				}
			}
			conns, err := dicts(get(r.doc, "connections"), r.aid+": connections")
			if err != nil {
				return err
			}
			var reqs []string
			for _, c := range conns {
				if id := get(c, "id"); truthy(id) {
					reqs = append(reqs, "`"+pyval.Str(id)+"`")
				}
			}
			if len(reqs) > 0 {
				lines = append(lines, "- secrets/connections it requires: "+strings.Join(reqs, ", "))
			}
		}
		lines = append(lines, "", r.text)
		capList := either(get(r.doc, "capabilities"), []any{})
		row := []any{"id", r.aid, "title", titled, "layer", get(r.doc, "layer"), "file", r.rel,
			"capabilities", capList, "endpoint", endpoint, "brief", r.text}
		if r.office != "" {
			row = append(row, "linked", r.office)
		}
		apps = append(apps, ordered(row...))
	}
	if err := write(filepath.Join(reg, "agent-context.md"), strings.Join(lines, "\n")+"\n"); err != nil {
		return err
	}
	return write(filepath.Join(reg, "agent-context.json"), yamlish.IndentJSON(ordered(
		"generated_by", "platform/manager/reconcile.py", "where", where, "apps", apps))+"\n")
}

// ── sorted(), as Python compares ────────────────────────────────────────────────────────────────────

// pySortedBy is sorted(items, key=key) as CPython's listsort does it, through 3.12, for a list shorter
// than 64: the natural run at its start (reversed when strictly descending), then binary insertion of
// the rest, keys compared as Python compares them — numbers by value (a bool is a number), text by code
// point, lists item by item — and the TypeError where two cannot be (text beside a number, None, a
// mapping). A longer list timsort merges, and 3.13 counts the first run otherwise: both give the same
// order wherever `<` is a strict weak order — that is, unless a key is NaN (a remote office's `order`,
// never this office's own).
func pySortedBy[T any](items []T, key func(T) any) ([]T, error) {
	n := len(items)
	keys, idx := make([]any, n), make([]int, n)
	for i, it := range items {
		keys[i], idx[i] = key(it), i
	}
	var failed error
	less := func(a, b int) bool { // IFLT: a comparison that raises ends the sort
		if failed != nil {
			return false
		}
		lt, err := pyLess(keys[a], keys[b])
		failed = err
		return lt
	}
	if n > 1 {
		run := 2 // count_run
		if less(idx[1], idx[0]) {
			for run < n && less(idx[run], idx[run-1]) {
				run++
			}
			slices.Reverse(idx[:run])
		} else {
			for run < n && failed == nil && !less(idx[run], idx[run-1]) {
				run++
			}
		}
		for i := run; i < n && failed == nil; i++ { // binarysort: after every key it is not less than
			pivot, l, r := idx[i], 0, i
			for l < r {
				if p := l + (r-l)/2; less(pivot, idx[p]) {
					r = p
				} else {
					l = p + 1
				}
			}
			copy(idx[l+1:i+1], idx[l:i])
			idx[l] = pivot
		}
	}
	if failed != nil {
		return nil, failed
	}
	out := make([]T, n)
	for i, j := range idx {
		out[i] = items[j]
	}
	return out, nil
}

// pyLess is `a < b` as Python answers it for the values a manifest or a state file holds.
func pyLess(a, b any) (bool, error) {
	if x, ok := toNumber(a); ok {
		if y, ok := toNumber(b); ok {
			return x.less(y), nil
		}
	}
	switch x := a.(type) {
	case string:
		if y, ok := b.(string); ok {
			return x < y, nil
		}
	case []any:
		if y, ok := b.([]any); ok {
			for i := 0; i < len(x) && i < len(y); i++ {
				if pyEqualDeep(x[i], y[i]) {
					continue
				}
				return pyLess(x[i], y[i])
			}
			return len(x) < len(y), nil
		}
	}
	return false, fmt.Errorf("TypeError: '<' not supported between instances of '%s' and '%s'", pyTypeName(b), pyTypeName(a))
}

// pyNumber is a number as Python orders it: exactly (an integer past 64 bits, a float as the fraction
// it is), an infinity by its sign, and NaN — which is neither less nor more than anything.
type pyNumber struct {
	exact *big.Rat
	inf   int // -1 or +1 for an infinity
	nan   bool
}

// toNumber reads a number (a bool is one); false for anything else.
func toNumber(v any) (pyNumber, bool) {
	switch t := v.(type) {
	case bool:
		if t {
			return pyNumber{exact: big.NewRat(1, 1)}, true
		}
		return pyNumber{exact: new(big.Rat)}, true
	case int64:
		return pyNumber{exact: new(big.Rat).SetInt64(t)}, true
	case yamlish.BigInt:
		r, ok := new(big.Rat).SetString(string(t))
		return pyNumber{exact: r}, ok
	case float64:
		switch {
		case math.IsNaN(t):
			return pyNumber{nan: true}, true
		case math.IsInf(t, 0):
			return pyNumber{inf: int(math.Copysign(1, t))}, true
		}
		return pyNumber{exact: new(big.Rat).SetFloat64(t)}, true
	}
	return pyNumber{}, false
}

func (x pyNumber) less(y pyNumber) bool {
	switch {
	case x.nan || y.nan:
		return false
	case x.inf != 0 || y.inf != 0:
		return x.inf < y.inf
	}
	return x.exact.Cmp(y.exact) < 0
}

// pyEqualDeep is == between two items of the lists a sort compares, as PyObject_RichCompareBool asks
// it: identity first — and every `.nan` PyYAML reads is one float object (SafeConstructor.nan_value),
// so NaN equals NaN here, where `<` alone would not; lists item by item; mappings key by key (1, 1.0
// and true one key, as a dict holds them); scalars as pyEqual compares them.
func pyEqualDeep(a, b any) bool {
	if fa, ok := a.(float64); ok && math.IsNaN(fa) {
		fb, ok := b.(float64)
		return ok && math.IsNaN(fb)
	}
	switch x := a.(type) {
	case []any:
		y, ok := b.([]any)
		if !ok || len(x) != len(y) {
			return false
		}
		for i := range x {
			if !pyEqualDeep(x[i], y[i]) {
				return false
			}
		}
		return true
	case *yamlish.Map:
		y, ok := b.(*yamlish.Map)
		if !ok || x.Len() != y.Len() {
			return false
		}
		values := map[string]any{}
		for _, k := range y.Keys() {
			key, _ := pyKey(y.TypedKey(k))
			values[key], _ = y.Get(k)
		}
		for _, k := range x.Keys() {
			key, _ := pyKey(x.TypedKey(k))
			yv, has := values[key]
			xv, _ := x.Get(k)
			if !has || !pyEqualDeep(xv, yv) {
				return false
			}
		}
		return true
	}
	switch b.(type) {
	case []any, *yamlish.Map:
		return false
	}
	return pyEqual(a, b)
}
