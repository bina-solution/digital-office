package compiler

import (
	"path/filepath"
	"regexp"
	"sort"

	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// HERD_NAME and WG_PUBLIC_KEY, as reconcile.py spells them (fullmatch: anchored here).
var (
	herdName    = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]*$`)
	wgPublicKey = regexp.MustCompile(`^[A-Za-z0-9+/]{43}=$`)
	// CLIENT_DOOR: a client's link door — an office's doors are labels on its one address (link., console.)
	clientDoor = regexp.MustCompile(`^https://link\.([a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+)/?$`)
	// CONSOLE_HOST: an office of the herd's own console on the internet (`console:` of its `offices:` line, DGO-4754)
	officeConsole = regexp.MustCompile(`^[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+$`)
	herdTiers     = map[string]bool{"base": true, "extra": true, "other": true} // HERD_TIERS (DGO-4045)
)

// herdOffices is herd_offices() (DGO-1800): computers' registry of the herd — {"offices": {id: {"wg_public_key",
// "aliases", "tier"}}, "keys": every office's key, sorted, "consoles": {an office's id or alias: its own
// console's host, from its `offices:` line's console (DGO-4754) or its `clients:` line's door}} (DGO-4559). An office is the herd's by its WireGuard key, never by a name
// (herd.yaml: a client's machine may be called `portable`). herd.yaml read as YAML, as safe_load reads it; a file
// that cannot be read gives no office, and an office without a well-formed key is none of the herd's. A reader
// gap (yamlish refusing what PyYAML reads) is said, not answered differently.
func herdOffices(repo string) (*yamlish.Map, error) {
	doc, err := loadYAML(filepath.Join(repo, "apps", "computers", "herd.yaml"))
	if isGap(err) {
		return nil, err
	}
	out := yamlish.NewMap()
	consoles := yamlish.NewMap()
	keySet := map[string]bool{}
	if m, ok := doc.(*yamlish.Map); ok && err == nil {
		if offices, ok := get(m, "offices").(*yamlish.Map); ok {
			for _, oid := range offices.Keys() {
				o, _ := get(offices, oid).(*yamlish.Map)
				key, _ := get(o, "wg_public_key").(string)
				_, isString := offices.TypedKey(oid).(string) // `7:` is no id: isinstance(oid, str)
				if o == nil || !isString || !herdName.MatchString(oid) || !wgPublicKey.MatchString(key) {
					continue
				}
				named := []any{}
				seen := map[string]bool{}
				if list, ok := get(o, "aliases").([]any); ok {
					for _, a := range list {
						if s, ok := a.(string); ok && herdName.MatchString(s) && !seen[s] {
							seen[s] = true
							named = append(named, s)
						}
					}
				}
				entry := yamlish.NewMap()
				entry.Set("wg_public_key", key)
				entry.Set("aliases", named)
				tier, _ := get(o, "tier").(string)
				if !herdTiers[tier] {
					tier = "other"
				}
				entry.Set("tier", tier)
				out.Set(oid, entry)
				keySet[key] = true
				if host, _ := get(o, "console").(string); officeConsole.MatchString(host) {
					for _, n := range append([]any{oid}, named...) {
						if _, said := consoles.Get(n.(string)); !said {
							consoles.Set(n.(string), host)
						}
					}
				}
			}
		}
	}
	keys := make([]string, 0, len(keySet))
	for k := range keySet {
		keys = append(keys, k)
	}
	sort.Strings(keys) // sorted(): every key is ASCII base64, so bytes and code points agree
	flat := make([]any, 0, len(keys))
	for _, k := range keys {
		flat = append(flat, k)
	}
	if m, ok := doc.(*yamlish.Map); ok && err == nil {
		if clients, ok := get(m, "clients").(*yamlish.Map); ok {
			for _, cid := range clients.Keys() {
				c, _ := get(clients, cid).(*yamlish.Map)
				door, _ := get(c, "door").(string)
				hit := clientDoor.FindStringSubmatch(door)
				if _, isString := clients.TypedKey(cid).(string); c == nil || hit == nil || !isString {
					continue
				}
				names := []any{cid}
				if list, ok := get(c, "aliases").([]any); ok {
					names = append(names, list...)
				}
				for _, n := range names {
					s, ok := n.(string)
					if !ok || !herdName.MatchString(s) {
						continue
					}
					_, ours := out.Get(s)
					if _, said := consoles.Get(s); ours || said {
						continue
					}
					consoles.Set(s, "console."+hit[1])
				}
			}
		}
	}
	res := yamlish.NewMap()
	res.Set("offices", out)
	res.Set("keys", flat)
	res.Set("consoles", consoles)
	return res, nil
}
