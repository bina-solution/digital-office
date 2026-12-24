package compiler

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"syscall"

	"github.com/bina-solution/digital-office/platform/golib/pyval"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// ── an app's PARTS (DGO-2542): what a new office does not run, and a running office keeps ─────────────────
// reconcile.py's block, in its words. The owner's decision C (DGO-2520): a NEW office runs one n8n worker, not
// two; n8n on the platform's sql, not on a Postgres of its own; supabase without its Studio; no speech engine
// until Meet is on. An office that runs them keeps them. Each is a PART of its app: a named set of the app's OWN
// compose services, written in the state the way an app is (`n8n-worker-2: { enabled: false }`) and decided in
// this order:
//  1. on, when an app the plan runs uses a capability the part `serves`;
//  2. on, when a store of the part holds data — its folder has an entry or cannot be listed, or the app's
//     data-move wait file names a service of the part — so no line points n8n at an empty database;
//  3. off, when the office chose it off (a line with `state:` or `by:`, what `dgo apps disable` writes);
//  4. on, when the office's previous compile ran it by its own line (the app in resolved.json's `migrated`, the
//     part neither in parts.off nor in parts.served): a running office keeps what it runs against the product
//     default's `{ enabled: false }`;
//  5. else as the state names it;
//  6. as the product default names it, when the state does not and the previous compile did not run it: an app
//     added to an office, or back after it was switched off as a whole, starts at its smallest (n8n: one process,
//     DGO-4038; its push hands over what the queue left); and on, when there is no previous compile to ask — an
//     office from before the part keeps what it ran.
//
// An app with a part off is compiled from a COPY of its compose file without the part's services (cutServices,
// under .generated/parts/), and an app with every part on is included as it always was.

// partsDirName, partsOverlayName, partsOffName and partsServedName are PARTS_DIR_NAME, PARTS_OVERLAY_NAME,
// PARTS_OFF_NAME and PARTS_SERVED_NAME.
const partsDirName, partsOverlayName, partsOffName, partsServedName = "parts", "parts.override.yml", "parts.off", "parts.served"

var (
	serviceHead = regexp.MustCompile(`^  ([A-Za-z0-9._-]+):[ \t]*(#.*)?$`) // _SERVICE_HEAD
	servicesKey = regexp.MustCompile(`^services:[ \t]*(#.*)?$`)            // _SERVICES_KEY
	topKey      = regexp.MustCompile(`^[^ \t#]`)                           // _TOP_KEY
	partID      = regexp.MustCompile(`^[a-z][a-z0-9-]{1,30}$`)             // PART_ID, fullmatch
	endpointRe  = regexp.MustCompile(`^[a-z][a-z0-9+.-]*://([a-z0-9][a-z0-9.-]*)`)
)

// appParts is app_parts(a): the parts an app declares, each a mapping with a text `id`.
func appParts(doc *yamlish.Map) []*yamlish.Map {
	items, ok := get(doc, "parts").([]any)
	if !ok {
		return nil
	}
	var out []*yamlish.Map
	for _, x := range items {
		if p, isMap := x.(*yamlish.Map); isMap {
			if _, isText := get(p, "id").(string); isText {
				out = append(out, p)
			}
		}
	}
	return out
}

// partServices is part_services(p): the compose services a part names (its text entries).
func partServices(p *yamlish.Map) []string {
	items, ok := get(p, "services").([]any)
	if !ok {
		return nil
	}
	var out []string
	for _, x := range items {
		if s, isText := x.(string); isText {
			out = append(out, s)
		}
	}
	return out
}

// partStores is part_stores(p): the stores a part names (its text entries), `data/<app>/<store>`.
func partStores(p *yamlish.Map) []string {
	items, ok := get(p, "stores").([]any)
	if !ok {
		return nil
	}
	var out []string
	for _, x := range items {
		if s, isText := x.(string); isText {
			out = append(out, s)
		}
	}
	return out
}

// previousCompile is previous_compile(): what the office's previous compile left in .generated/, read before this
// one writes there — the apps it compiled with a compose file (resolved.json's `migrated`; nil when there is no
// previous compile, or it cannot be read), the parts it did not run (parts.off) and those it ran only for what
// they serve (parts.served).
func previousCompile(repo string) (apps, off, served map[string]bool) {
	gen := filepath.Join(repo, genDir)
	if text, err := readText(filepath.Join(gen, "resolved.json")); err == nil {
		var doc any
		if json.Unmarshal([]byte(text), &doc) == nil {
			if m, isMap := doc.(map[string]any); isMap {
				if mig, isList := m["migrated"].([]any); isList {
					apps = map[string]bool{}
					for _, a := range mig {
						if s, isText := a.(string); isText {
							apps[s] = true
						}
					}
				}
			}
		}
	}
	ids := func(name string) map[string]bool {
		out := map[string]bool{}
		if text, err := readText(filepath.Join(gen, name)); err == nil {
			for _, f := range strings.FieldsFunc(text, pyval.IsSpace) { // str.split()
				out[f] = true
			}
		}
		return out
	}
	return apps, ids(partsOffName), ids(partsServedName)
}

// storeHoldsData is store_holds_data(rel): whether a store — a folder under the checkout — holds data: it has an
// entry, or it is there and cannot be listed (a database's own folder, mode 700; an I/O error counts too). Not
// there, or not a folder, is no.
func storeHoldsData(repo, rel string) bool {
	p := joinPath(repo, rel)
	// asked before it is opened: opening a FIFO would wait for a writer, where os.scandir says NotADirectoryError
	fi, err := os.Stat(p)
	if err != nil {
		return !errors.Is(err, fs.ErrNotExist) && !errors.Is(err, syscall.ENOTDIR)
	}
	if !fi.IsDir() {
		return false
	}
	f, err := os.Open(p)
	if err != nil {
		return !errors.Is(err, fs.ErrNotExist) && !errors.Is(err, syscall.ENOTDIR)
	}
	defer f.Close()
	names, err := f.Readdirnames(1)
	if len(names) > 0 {
		return true
	}
	return !errors.Is(err, io.EOF) && !errors.Is(err, syscall.ENOTDIR)
}

// waitsOnVolume is waits_on_volume(aid, services): whether the app's data-move wait file (datahome's
// data/.moves/wait/<app>.yml) names one of these services; a file that is there and cannot be read counts.
func waitsOnVolume(repo, aid string, services []string) bool {
	text, err := readText(filepath.Join(repo, "data", ".moves", "wait", aid+".yml"))
	if errors.Is(err, fs.ErrNotExist) {
		return false
	}
	if err != nil {
		return true
	}
	names, inServices := map[string]bool{}, false
	for _, line := range strings.Split(text, "\n") {
		bare := strings.TrimSuffix(line, "\r")
		if topKey.MatchString(bare) {
			inServices = servicesKey.MatchString(bare)
		} else if inServices {
			if m := serviceHead.FindStringSubmatch(bare); m != nil {
				names[m[1]] = true
			}
		}
	}
	for _, s := range services {
		if names[s] {
			return true
		}
	}
	return false
}

// runningParts is running_parts(cat, state, order): the parts of the apps in order that this office runs, those it
// does not, and those of the running ones it runs only because an app the plan runs uses what they serve — in the
// order of order and of each app's `parts`, by the rules in the block above.
func runningParts(repo string, cat *Catalog, st *State, order []string) ([]string, []string, []string, error) {
	used := map[string]bool{}
	for _, aid := range order {
		uses, err := usesOf(cat.Apps[aid])
		if err != nil {
			return nil, nil, nil, err
		}
		for _, u := range uses {
			if pyEqual(pyGet(u, "strength", "requires"), "conflicts") {
				continue
			}
			if c, isText := u["capability"].(string); isText {
				used[c] = true
			}
		}
	}
	ranApps, ranOff, ranServed := previousCompile(repo)
	freshOff := map[string]bool{}
	if ranApps != nil {
		freshOff = defaultOff(repo)
	}
	var running, off, served []string
	for _, aid := range order {
		for _, p := range appParts(cat.Apps[aid].doc) {
			pid := get(p, "id").(string)
			serves, err := list(get(p, "serves"), aid+": parts.serves")
			if err != nil {
				return nil, nil, nil, err
			}
			byServes := false
			for _, s := range serves {
				if c, isText := s.(string); isText && used[c] {
					byServes = true
				}
			}
			holds := false
			if stores := partStores(p); len(stores) > 0 {
				for _, s := range stores {
					if storeHoldsData(repo, s) {
						holds = true
						break
					}
				}
				holds = holds || waitsOnVolume(repo, aid, partServices(p))
			}
			entry, named := st.Apps.Get(pid)
			if st.appsNot != nil {
				named = false
			}
			chosen, said := false, !freshOff[pid]
			if named {
				if m, isMap := entry.(*yamlish.Map); isMap {
					_, hasState := m.Get("state")
					_, hasBy := m.Get("by")
					chosen = hasState || hasBy
				}
				d, err := Disposition(entry)
				if err != nil {
					return nil, nil, nil, died("%s: apps.%s: %v", stateName, pid, err)
				}
				said = d == "enabled"
			}
			ran := ranApps != nil && ranApps[aid] && !ranOff[pid] && !ranServed[pid]
			own := said || (!chosen && ran)
			switch {
			case own || holds:
				running = append(running, pid)
			case byServes:
				running, served = append(running, pid), append(served, pid)
			default:
				off = append(off, pid)
			}
		}
	}
	return running, off, served, nil
}

// defaultOff is _default_off(): the ids the product default switches off (platform.state.default.yaml), or none when it
// cannot be read.
func defaultOff(repo string) map[string]bool {
	out := map[string]bool{}
	text, err := readText(filepath.Join(repo, defaultName))
	if err != nil {
		return out
	}
	v, err := yamlish.Unmarshal([]byte(text))
	if err != nil {
		return out
	}
	doc, _ := v.(*yamlish.Map)
	apps, _ := get(doc, "apps").(*yamlish.Map)
	if apps == nil {
		return out
	}
	for _, id := range apps.Keys() {
		d, err := Disposition(get(apps, id))
		out[id] = err == nil && d != "enabled"
	}
	return out
}

// partsServe is the services verb's `any(p.get("serves") for aid in order for p in app_parts(cat[aid]))`: whether a
// part of an app in order serves anything.
func partsServe(cat *Catalog, order []string) bool {
	for _, aid := range order {
		for _, p := range appParts(cat.Apps[aid].doc) {
			if truthy(get(p, "serves")) {
				return true
			}
		}
	}
	return false
}

// partsOffServices is parts_off_services(cat, order, off): of each app in order, the services of its parts
// that are off — the apps in order, as the dict's insertion order.
func partsOffServices(cat *Catalog, order, off []string) ([]string, map[string][]string) {
	var apps []string
	out := map[string][]string{}
	for _, aid := range order {
		var drop []string
		for _, p := range appParts(cat.Apps[aid].doc) {
			if contains(off, get(p, "id").(string)) {
				drop = append(drop, partServices(p)...)
			}
		}
		if len(drop) > 0 {
			apps, out[aid] = append(apps, aid), drop
		}
	}
	return apps, out
}

// offServiceList is the flat list `[s for d in parts_off_services(…).values() for s in d]`.
func offServiceList(apps []string, offmap map[string][]string) []string {
	var out []string
	for _, aid := range apps {
		out = append(out, offmap[aid]...)
	}
	return out
}

// cutServices is cut_services(text, drop): the compose TEXT without the blocks of the services named in drop,
// and the names it cut — a cut, not a YAML round trip, so what is kept keeps every byte.
func cutServices(text string, drop map[string]bool) (string, []string) {
	ends := strings.HasSuffix(text, "\n")
	lines := strings.Split(text, "\n")
	if ends {
		lines = lines[:len(lines)-1]
	}
	var kept, cut []string
	inServices, skipping := false, false
	for _, line := range lines {
		bare := strings.TrimSuffix(line, "\r")
		if topKey.MatchString(bare) {
			inServices, skipping = servicesKey.MatchString(bare), false
		} else if inServices {
			if m := serviceHead.FindStringSubmatch(bare); m != nil {
				skipping = drop[m[1]]
				if skipping {
					cut = append(cut, m[1])
				}
			}
		}
		if !skipping {
			kept = append(kept, line)
		}
	}
	out := strings.Join(kept, "\n")
	if ends && len(kept) > 0 {
		out += "\n"
	}
	return out, cut
}

// serviceRefs is _service_refs(svc): the services one compose service needs to exist — its depends_on, and
// `network_mode: service:<x>`.
func serviceRefs(svc any) []string {
	m, ok := svc.(*yamlish.Map)
	if !ok {
		return nil
	}
	var names []string
	switch deps := get(m, "depends_on").(type) {
	case []any:
		for _, d := range deps {
			if s, isText := d.(string); isText {
				names = append(names, s)
			}
		}
	case *yamlish.Map:
		names = append(names, deps.Keys()...)
	}
	if mode, isText := get(m, "network_mode").(string); isText && strings.HasPrefix(mode, "service:") {
		names = append(names, strings.TrimPrefix(mode, "service:"))
	}
	return names
}

// partsCompose is parts_compose(app, drop): the app's compose file without the services in drop — checked:
// every one of them cut, every other one still there, and nothing kept that needs one of them.
func partsCompose(repo string, app *App, drop []string) (string, []string, error) {
	aid := app.ID
	rel, err := checkoutPath(repo, app.Dir, app.Raw["compose"], aid+": compose")
	if err != nil {
		return "", nil, err
	}
	src, err := readText(joinPath(app.Dir, app.Raw["compose"].(string)))
	if err != nil {
		return "", nil, died("%s: %v", rel, err)
	}
	dropSet := map[string]bool{}
	for _, s := range drop {
		dropSet[s] = true
	}
	text, cut := cutServices(src, dropSet)
	var errs []string
	var missed []string
	for _, s := range drop {
		if !contains(cut, s) {
			missed = append(missed, s)
		}
	}
	if len(missed) > 0 {
		errs = append(errs, fmt.Sprintf("%s: a part's service is not a block of its own in %s (`  <name>:` on a line of its own under services:) — cannot leave out: %s", aid, rel, strings.Join(missed, ", ")))
	}
	doc, yerr := readYAML(rel, text)
	if isGap(yerr) {
		return "", nil, yerr // the reader's own limit, never a refusal PyYAML would not make
	}
	if yerr != nil {
		return text, append(errs, fmt.Sprintf("%s: %s without %s is not YAML: %v", aid, rel, strings.Join(drop, ", "), yerr)), nil
	}
	var svcs *yamlish.Map
	if d, isMap := doc.(*yamlish.Map); isMap {
		svcs, _ = get(d, "services").(*yamlish.Map)
	}
	all, err := composeServices(repo, app)
	if err != nil {
		return "", nil, err
	}
	var lost []string
	for _, s := range all {
		if dropSet[s] {
			continue
		}
		if svcs == nil {
			lost = append(lost, s)
		} else if _, has := svcs.Get(s); !has {
			lost = append(lost, s)
		}
	}
	if len(lost) > 0 {
		errs = append(errs, fmt.Sprintf("%s: leaving out %s would take %s with it — write each service of %s as a block of its own (`  <name>:` on a line of its own)", aid, strings.Join(drop, ", "), strings.Join(lost, ", "), rel))
	}
	if svcs != nil {
		for _, name := range svcs.Keys() {
			v, _ := svcs.Get(name)
			for _, need := range serviceRefs(v) {
				if dropSet[need] {
					errs = append(errs, fmt.Sprintf("%s: %s needs %s, which a part this office does not run — switch the part on, or let %s do without it", aid, name, need, name))
				}
			}
		}
	}
	return text, errs, nil
}

// withoutOffParts is without_off_parts(cat, offmap): the catalog a render reads — an app with a part off loses
// the routes of that part's services, and carries the services it does not run (partsOff), so no overlay gives
// one of them a volume or a variable.
func withoutOffParts(cat *Catalog, offApps []string, offmap map[string][]string) *Catalog {
	if len(offApps) == 0 {
		return cat
	}
	view := &Catalog{Order: cat.Order, Apps: make(map[string]*App, len(cat.Apps))}
	for k, v := range cat.Apps {
		view.Apps[k] = v
	}
	for _, aid := range offApps {
		drop := offmap[aid]
		a := *cat.Apps[aid]
		a.partsOff = append([]string(nil), drop...)
		if routes, isList := get(a.doc, "routing").([]any); isList {
			doc := yamlish.NewMap()
			for _, k := range a.doc.Keys() {
				doc.SetFrom(a.doc, k)
			}
			var kept []any
			for _, r := range routes {
				if m, isMap := r.(*yamlish.Map); isMap {
					if s, isText := get(m, "service").(string); isText && contains(drop, s) {
						continue
					}
				}
				kept = append(kept, r)
			}
			if kept == nil {
				kept = []any{}
			}
			doc.Set("routing", kept)
			a.doc = doc
			raw := make(map[string]any, len(a.Raw))
			for k, v := range a.Raw {
				raw[k] = v
			}
			if rr, isList := raw["routing"].([]any); isList {
				var rkept []any
				for _, r := range rr {
					if m, isMap := r.(map[string]any); isMap {
						if s, isText := m["service"].(string); isText && contains(drop, s) {
							continue
						}
					}
					rkept = append(rkept, r)
				}
				if rkept == nil {
					rkept = []any{}
				}
				raw["routing"] = rkept
			}
			a.Raw = raw
		}
		view.Apps[aid] = &a
	}
	return view
}

// endpointHost is _endpoint_host(endpoint): `postgres://supabase-db:5432` → `supabase-db`; "" when it names none.
func endpointHost(endpoint any) string {
	s, _ := endpoint.(string)
	if m := endpointRe.FindStringSubmatch(pyLower(pyval.Strip(s))); m != nil {
		return m[1]
	}
	return ""
}

// edgeLabels is _edge_labels(svc): a compose service's own traefik routes (`traefik.http.*`), a list or a map.
func edgeLabels(svc *yamlish.Map) map[string]string {
	out := map[string]string{}
	take := func(k, v string) {
		if strings.HasPrefix(k, "traefik.http.") {
			out[k] = v
		}
	}
	switch labels := get(svc, "labels").(type) {
	case []any:
		for _, x := range labels {
			if s, isText := x.(string); isText {
				k, v, _ := strings.Cut(s, "=")
				take(k, v)
			}
		}
	case *yamlish.Map:
		for _, k := range labels.Keys() {
			v, _ := labels.Get(k)
			if s, isText := v.(string); isText {
				take(k, s)
			}
		}
	}
	return out
}

// partsOverlay is parts_overlay(cat, order, off): the names an off part leaves to another service — its
// `when_off.alias` (another app's) and its `when_off.answers` (the app's own, DGO-4038) — as one overlay, or the
// refusals.
func partsOverlay(repo string, cat *Catalog, order, off []string) (string, []string, error) {
	svcs := map[string]map[string]bool{}
	envs, labels := map[string]map[string]string{}, map[string]map[string]string{}
	var svcOrder []string
	var errs []string
	for _, aid := range order {
		for _, p := range appParts(cat.Apps[aid].doc) {
			wo, _ := get(p, "when_off").(*yamlish.Map)
			alias, isMap := get(wo, "alias").(*yamlish.Map)
			if ans, does := get(wo, "answers").(*yamlish.Map); does && contains(off, get(p, "id").(string)) {
				keeps, _ := get(ans, "service").(string)
				gone, _ := get(ans, "for").(string)
				services, err := composeServiceMap(repo, cat.Apps[aid])
				if err != nil {
					return "", nil, err
				}
				if _, seen := svcs[keeps]; !seen {
					svcs[keeps] = map[string]bool{}
					svcOrder = append(svcOrder, keeps)
				}
				svcs[keeps][gone] = true
				if envs[keeps] == nil {
					envs[keeps], labels[keeps] = map[string]string{}, map[string]string{}
				}
				if env, isEnv := get(ans, "env").(*yamlish.Map); isEnv {
					for _, k := range env.Keys() {
						if v, isText := get(env, k).(string); isText {
							envs[keeps][k] = v
						}
					}
				}
				old, _ := get(services, gone).(*yamlish.Map)
				for k, v := range edgeLabels(old) {
					labels[keeps][k] = v
				}
			}
			if !contains(off, get(p, "id").(string)) || !isMap {
				continue
			}
			host, capv := get(alias, "host"), get(alias, "capability")
			var provs []string
			for _, x := range order {
				items, _ := get(cat.Apps[x].doc, "capabilities").([]any)
				for _, c := range items {
					if cm, isMap := c.(*yamlish.Map); isMap && pyEqual(get(cm, "name"), capv) {
						provs = append(provs, x)
					}
				}
			}
			if len(provs) != 1 {
				named := strings.Join(provs, ", ")
				if named == "" {
					named = "none"
				}
				errs = append(errs, fmt.Sprintf("%s: part %s is off and its name %s goes to the provider of '%s' — this office runs %d (%s)",
					aid, get(p, "id").(string), pyval.Repr(host), pyval.Str(capv), len(provs), named))
				continue
			}
			prov := cat.Apps[provs[0]]
			var endpoint any = ""
			items, _ := get(prov.doc, "capabilities").([]any)
			for _, c := range items {
				if cm, isMap := c.(*yamlish.Map); isMap && pyEqual(get(cm, "name"), capv) {
					endpoint = get(cm, "endpoint")
					break
				}
			}
			want := endpointHost(endpoint)
			var services *yamlish.Map
			if truthy(prov.Raw["compose"]) {
				// a provider's compose that cannot be read stops here with its own error, as yaml.safe_load raises
				m, err := composeServiceMap(repo, prov)
				if err != nil {
					return "", nil, err
				}
				services = m
			}
			found, foundHave := "", []string(nil)
			if services != nil {
				names := services.Keys()
				sort.Strings(names) // sorted(…items()): ids are ASCII, so bytes order as code points do
				for _, name := range names {
					v, _ := services.Get(name)
					svc, _ := v.(*yamlish.Map)
					nets, _ := get(svc, "networks").(*yamlish.Map)
					shared, _ := get(nets, "traefik-network").(*yamlish.Map)
					var have []string
					if al, isList := get(shared, "aliases").([]any); isList {
						for _, x := range al {
							if s, isText := x.(string); isText {
								have = append(have, s)
							}
						}
					}
					hn, _ := get(svc, "hostname").(string)
					if want != "" && (name == want || hn == want || contains(have, want)) {
						found, foundHave = name, have
						break
					}
				}
			}
			if found == "" {
				what := want
				if what == "" {
					what = pyval.Str(endpoint)
				}
				errs = append(errs, fmt.Sprintf("%s: part %s is off and its name %s goes to %s, whose compose has no service answering '%s' on traefik-network",
					aid, get(p, "id").(string), pyval.Repr(host), provs[0], what))
				continue
			}
			names, seen := svcs[found]
			if !seen {
				names = map[string]bool{}
				for _, h := range foundHave {
					names[h] = true
				}
				svcs[found] = names
				svcOrder = append(svcOrder, found)
			}
			if h, isText := host.(string); isText {
				names[h] = true
			}
		}
	}
	if len(errs) > 0 || len(svcs) == 0 {
		return "", errs, nil
	}
	services := yamlish.NewMap()
	for _, name := range svcOrder {
		var aliases []string
		for h := range svcs[name] {
			aliases = append(aliases, h)
		}
		sort.Strings(aliases)
		svc := ordered("networks", ordered("traefik-network", ordered("aliases", strs(aliases...))))
		for key, vals := range map[string]map[string]string{"environment": envs[name], "labels": labels[name]} {
			if len(vals) == 0 {
				continue
			}
			m := yamlish.NewMap() // SortKeys orders it, as safe_dump does
			for k, v := range vals {
				m.Set(k, v)
			}
			svc.Set(key, m)
		}
		services.Set(name, svc)
	}
	body, err := yamlish.Marshal(ordered("services", services), yamlish.Options{SortKeys: true})
	if err != nil {
		return "", nil, err
	}
	return partsOverlayHeader + string(body), nil, nil
}

const partsOverlayHeader = "# GENERATED by platform/manager/reconcile.py — DO NOT EDIT.\n" +
	"# What a part this office does not run leaves to another service (app.json parts[].when_off): `alias`, the name\n" +
	"# another app's provider answers (DGO-2542); `answers`, the work the app's own service does instead (DGO-4038).\n"

// renderParts is render()'s parts step, planned before anything is written (the previous compile rule 4 reads is
// still in .generated/): the copies of the apps compiled without a part (aid → text), the overlay, the off parts,
// the parts on only for what they serve, and the catalog the rest of the render reads — or the refusal, `PARTS
// REFUSED:` and a line each, as reconcile.py stops.
func renderParts(repo string, cat *Catalog, order []string, st *State) (*Catalog, map[string]string, string, []string, []string, error) {
	_, off, served, err := runningParts(repo, cat, st, order)
	if err != nil {
		return nil, nil, "", nil, nil, err
	}
	offApps, offmap := partsOffServices(cat, order, off)
	cuts := map[string]string{}
	var perrs []string
	for _, aid := range offApps {
		if !truthy(cat.Apps[aid].Raw["compose"]) {
			continue
		}
		text, errs, err := partsCompose(repo, cat.Apps[aid], offmap[aid])
		if err != nil {
			return nil, nil, "", nil, nil, err
		}
		cuts[aid] = text
		perrs = append(perrs, errs...)
	}
	overlay, oerrs, err := partsOverlay(repo, cat, order, off)
	if err != nil {
		return nil, nil, "", nil, nil, err
	}
	if all := append(perrs, oerrs...); len(all) > 0 {
		return nil, nil, "", nil, nil, &exit{"PARTS REFUSED:\n  - " + strings.Join(all, "\n  - ")}
	}
	return withoutOffParts(cat, offApps, offmap), cuts, overlay, off, served, nil
}

// writeParts is render()'s writing of them: each copy under .generated/parts/ (and none left of an app that has
// no part off any more), the overlay, parts.off and parts.served — each written when it says something, removed
// when not.
func writeParts(repo string, cat *Catalog, order []string, cuts map[string]string, overlay string, off, served []string) error {
	gen := filepath.Join(repo, genDir)
	dir := filepath.Join(gen, partsDirName)
	for _, aid := range order {
		text, cut := cuts[aid]
		if !cut {
			continue
		}
		if err := mkdir(dir); err != nil {
			return err
		}
		app := cat.Apps[aid]
		src, err := checkoutPath(repo, app.Dir, app.Raw["compose"], aid+": compose")
		if err != nil {
			return err
		}
		var mine []string
		for _, p := range appParts(app.doc) {
			if id := get(p, "id").(string); contains(off, id) {
				mine = append(mine, id)
			}
		}
		head := fmt.Sprintf("# GENERATED by platform/manager/reconcile.py — DO NOT EDIT: %s without the parts this office does not run (%s).\n",
			src, strings.Join(mine, ", "))
		if err := write(filepath.Join(dir, aid+".yml"), head+text); err != nil {
			return err
		}
	}
	if entries, err := os.ReadDir(dir); err == nil {
		var names []string
		for _, e := range entries {
			names = append(names, e.Name())
		}
		sort.Strings(names)
		for _, n := range names {
			stem, isYml := strings.CutSuffix(n, ".yml")
			if _, kept := cuts[stem]; isYml && !kept {
				if err := unlink(filepath.Join(dir, n)); err != nil {
					return err
				}
			}
		}
	}
	if err := writeOrRemove(filepath.Join(gen, partsOverlayName), overlay); err != nil {
		return err
	}
	idLines := func(ids []string) string {
		var lines strings.Builder
		for _, p := range ids {
			lines.WriteString(p + "\n")
		}
		return lines.String()
	}
	if err := writeOrRemove(filepath.Join(gen, partsOffName), idLines(off)); err != nil {
		return err
	}
	return writeOrRemove(filepath.Join(gen, partsServedName), idLines(served))
}

// checkParts is _check_parts(aid, a, spec, errs): what the structural walk cannot say of an app's `parts`.
func checkParts(repo, aid string, a *App, spec map[string]any, errs *[]string) error {
	parts, ok := a.Raw["parts"].([]any)
	if !ok {
		return nil
	}
	if len(parts) > 0 && !truthy(a.Raw["compose"]) {
		*errs = append(*errs, fmt.Sprintf("%s: parts are services of the app's own compose file, and %s declares none", aid, aid))
		return nil
	}
	declared := map[string]bool{}
	if comp, isText := a.Raw["compose"].(string); isText {
		if fi, err := os.Stat(joinPath(a.Dir, comp)); err == nil && fi.Mode().IsRegular() { // Path.is_file()
			names, err := composeServices(repo, a)
			if err != nil {
				return err
			}
			for _, n := range names {
				declared[n] = true
			}
		}
	}
	provides := map[string]bool{}
	if caps, isList := a.Raw["capabilities"].([]any); isList {
		for _, c := range caps {
			if cm, isMap := c.(map[string]any); isMap {
				if n, isText := cm["name"].(string); isText {
					provides[n] = true
				}
			}
		}
	}
	requires := map[string]bool{}
	if uses, isList := a.Raw["use"].([]any); isList {
		for _, u := range uses {
			if um, isMap := u.(map[string]any); isMap {
				if c, isText := um["capability"].(string); isText {
					if s, isText := pyGet(um, "strength", "requires").(string); isText && hard[s] {
						requires[c] = true
					}
				}
			}
		}
	}
	kept := map[string]bool{} // the app's data.paths: a part's store is one of them
	if data, isMap := a.Raw["data"].(map[string]any); isMap {
		if paths, isList := data["paths"].([]any); isList {
			for _, x := range paths {
				if s, isText := x.(string); isText {
					kept[s] = true
				}
			}
		}
	}
	required := strList(spec["required"])
	props, _ := spec["properties"].(map[string]any)
	owner := map[string]int{}
	for i, x := range parts {
		p, isMap := x.(map[string]any)
		if !isMap {
			continue
		}
		for _, miss := range required {
			if _, has := p[miss]; !has {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] has no '%s'", aid, i, miss))
			}
		}
		var extras []string
		for k := range p {
			if _, known := props[k]; !known {
				extras = append(extras, k)
			}
		}
		sort.Strings(extras)
		for _, k := range extras {
			*errs = append(*errs, fmt.Sprintf("%s: parts[%d] has the key '%s', which a part does not have", aid, i, k))
		}
		if pid, isText := p["id"].(string); isText {
			if !partID.MatchString(pid) {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] id %s is not an id the state can name (a-z, 0-9, -)", aid, i, pyval.Repr(pid)))
			} else if yamlNonTextIDs[pid] {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] id '%s' is a word YAML does not read as text — the state could never name it", aid, i, pid))
			}
		}
		svcs, isList := p["services"].([]any)
		if isList && len(svcs) == 0 {
			*errs = append(*errs, fmt.Sprintf("%s: parts[%d] names no service — a part is the services it leaves out", aid, i))
		}
		for _, sv := range svcs {
			s, isText := sv.(string)
			if !isText {
				continue
			}
			if !declared[s] {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] names the service '%s', which %s's compose does not declare", aid, i, s, aid))
			} else if j, taken := owner[s]; taken {
				*errs = append(*errs, fmt.Sprintf("%s: the service '%s' is in two parts (parts[%d] and parts[%d])", aid, s, j, i))
			} else {
				owner[s] = i
			}
		}
		if serves, isList := p["serves"].([]any); isList {
			for _, c := range serves {
				if s, isText := c.(string); isText && !provides[s] {
					*errs = append(*errs, fmt.Sprintf("%s: parts[%d] serves '%s', which %s does not provide", aid, i, s, aid))
				}
			}
		}
		if stores, isList := p["stores"].([]any); isList {
			for _, sv := range stores {
				if s, isText := sv.(string); isText && !kept[s] {
					*errs = append(*errs, fmt.Sprintf("%s: parts[%d] stores '%s', which %s's data.paths does not list — a part's store is one of its app's own", aid, i, s, aid))
				}
			}
		}
		wo, _ := p["when_off"].(map[string]any)
		if alias, isMap := wo["alias"].(map[string]any); isMap {
			if h, isText := alias["host"].(string); !isText || h == "" {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] when_off.alias has no host — the name another app answers", aid, i))
			}
			capv := alias["capability"]
			if c, isText := capv.(string); !isText || !requires[c] {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] when_off.alias leaves its name to %s, which %s does not require", aid, i, pyval.Repr(capv), aid))
			}
		}
	}
	for i, x := range parts { // after every part has said its services: `owner` is whole
		p, isMap := x.(map[string]any)
		if !isMap {
			continue
		}
		wo, _ := p["when_off"].(map[string]any)
		ans, isMap := wo["answers"].(map[string]any)
		if !isMap {
			continue
		}
		s, isText := ans["service"].(string)
		if _, taken := owner[s]; !isText || !declared[s] || taken {
			*errs = append(*errs, fmt.Sprintf("%s: parts[%d] when_off.answers names %s — not a service %s runs whatever its parts are", aid, i, pyval.Repr(ans["service"]), aid))
		}
		f, isText := ans["for"].(string)
		mine := false
		svcs, _ := p["services"].([]any)
		for _, sv := range svcs {
			n, named := sv.(string)
			mine = mine || (isText && named && n == f)
		}
		if !mine {
			*errs = append(*errs, fmt.Sprintf("%s: parts[%d] when_off.answers is for %s, which is not a service of the part", aid, i, pyval.Repr(ans["for"])))
		}
		env, _ := ans["env"].(map[string]any)
		var keys []string
		for k := range env {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			if _, isText := env[k].(string); !isText {
				*errs = append(*errs, fmt.Sprintf("%s: parts[%d] when_off.answers env %s is not text", aid, i, k))
			}
		}
	}
	return nil
}
