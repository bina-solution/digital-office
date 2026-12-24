package compiler

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/bina-solution/digital-office/platform/golib/pyval"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

const (
	stateName   = "platform.state.yaml"
	defaultName = "platform.state.default.yaml"
	genDir      = ".generated"
)

// legacyAppIDs mirrors LEGACY_APP_IDS, in its order: renamed apps whose old id may still be in a state file. A
// list and not a map: Go ranges over a map in a random order, and the notes and the app order must be Python's.
var legacyAppIDs = []struct{ old, now string }{{"offices", "dgo-extend"}, {"openmontage", "kolnoa"}, {"bina-ds", "azaria"}}

// appHere: the checkout has this app's manifest, in either root of the catalog.
func appHere(repo, id string) bool {
	for _, root := range []string{"platform-base", "apps"} {
		if _, err := os.Stat(filepath.Join(repo, root, id, "app.json")); err == nil {
			return true
		}
	}
	return false
}

// partsBecameApps mirrors PARTS_BECAME_APPS, in its order: a part that became an app of its own (`apitools-asr` →
// `hear`, DGO-3808). A state that named the part keeps its word under the new id; one whose parent app is enabled
// and that names neither ran the part, and reads as running the app (`by: migration`, the parent's `linked:` kept).
var partsBecameApps = []struct{ part, parent, now string }{{"apitools-asr", "apitools", "hear"}}

// retiredAppIDs mirrors RETIRED_APP_IDS: apps that left the product with no app taking their id (DGO-3309). A
// state that still enables one, or binds a capability to it, is refused: the office still runs it, and the
// capability's one remaining provider would take it over silently.
var retiredAppIDs = map[string]string{"authentik": "retired (DGO-3309): forward-auth is the office's identity. An office that " +
	"still runs authentik moves its people on the version it runs now (scripts/identity-swap), then takes this one"}

// declaresLanguage is ensure_state's `re.search(r"(?m)^language[ \t]*:", restored)`.
var declaresLanguage = regexp.MustCompile(`(?m)^language[ \t]*:`)

// dispositions mirrors DISPOSITIONS, in its order (argparse lists them so as --state's choices).
var dispositions = []string{"enabled", "disabled", "archived"}

// State is platform.state.yaml as load_state() returns it.
type State struct {
	Doc  *yamlish.Map
	Apps *yamlish.Map // `apps:` (never nil; empty when absent)
	// appsNot is what `apps:` holds when it is set to something other than a mapping: load_state()
	// keeps it, and enabled_ids() dies on it (.items()) — so does EnabledIDs.
	appsNot any
}

// LoadState is load_state(): ensure the file exists (the three answers of ensure_state, in order),
// refuse a schema_version that is not 1 (by Python's ==, so 1.0 and true are 1), normalise a legacy
// app id. Info lines go where Python's print() sends them: the restore notices to stdout, the
// legacy-id notice to stderr.
func LoadState(repo string, stdout, stderr io.Writer) (*State, error) {
	path := filepath.Join(repo, stateName)
	if err := ensureState(repo, path, stdout); err != nil {
		return nil, err
	}
	v, err := ReadState(repo)
	if err != nil {
		return nil, fmt.Errorf("FATAL %s: %v", stateName, err)
	}
	doc, err := mapping(v, stateName)
	if err != nil {
		return nil, err
	}
	sv, _ := doc.Get("schema_version")
	if !pyEqual(sv, int64(1)) {
		return nil, fmt.Errorf("FATAL platform.state.yaml schema_version %s unsupported (expected 1)", pyval.Str(sv))
	}
	apps := yamlish.NewMap()
	av, _ := doc.Get("apps")
	if m, ok := av.(*yamlish.Map); ok {
		apps = m
	} else if truthy(av) {
		// Kept as it is, as load_state() keeps it — which first asks it, as a container, whether it
		// holds a legacy id: a number or a bool is no container, and a list or a text that holds one
		// has no way to rename it.
		for _, id := range legacyAppIDs {
			old, now := id.old, id.now
			has, ok := holds(av, old)
			if !ok {
				return nil, died("%s: apps is %s, not a mapping", stateName, pyval.Repr(av))
			}
			if hasNew, _ := holds(av, now); has && !hasNew {
				return nil, died("%s: apps is %s, not a mapping", stateName, pyval.Repr(av))
			}
		}
		return &State{Doc: doc, Apps: apps, appsNot: av}, nil
	}
	// The one state that is never an office's own (DGO-3095, d1de0ad72): an apps block equal to the product
	// default's is named on every read, as load_state() names it — the 12-07 night the office compiled the
	// product's 16 apps as its own without a word.
	if apps.Len() > 0 && defaultApps(repo) == yamlish.CanonicalJSON(apps) {
		fmt.Fprintf(stderr, "  info  %s: its apps block is byte-identical to %s's — this is the PRODUCT's app set, not this office's own\n", stateName, defaultName)
	}
	for _, id := range legacyAppIDs {
		old, now := id.old, id.now
		if !appHere(repo, now) && appHere(repo, old) {
			continue // renamed_app_ids(): a take of chosen apps lands the core before the app
		}
		if e, has := apps.Get(old); has {
			if _, hasNew := apps.Get(now); !hasNew {
				apps.Set(now, e)
				apps.Delete(old)
				fmt.Fprintf(stderr, "  info  platform.state.yaml: legacy app id '%s' is '%s' now — run apps/%s/hooks/migrate to rewrite the file\n", old, now, now)
			}
		}
	}
	for _, pb := range partsBecameApps {
		if _, has := apps.Get(pb.now); has {
			continue
		}
		if e, has := apps.Get(pb.part); has {
			// the part's calls went where its app's did: the parent's `linked:` is the new app's, unless its own says
			pe, _ := apps.Get(pb.parent)
			if m, isMap := e.(*yamlish.Map); isMap && linkedFrom(pe) != "" && linkedFrom(m) == "" {
				c := yamlish.NewMap()
				for _, k := range m.Keys() {
					v, _ := m.Get(k)
					c.Set(k, v)
				}
				c.Set("linked", linkedFrom(pe))
				e = c
			}
			apps.Set(pb.now, e)
			apps.Delete(pb.part)
			fmt.Fprintf(stderr, "  info  platform.state.yaml: '%s' was a part of %s and is the app '%s' now — run apps/%s/hooks/migrate to rewrite the file\n", pb.part, pb.parent, pb.now, pb.now)
			continue
		}
		pe, _ := apps.Get(pb.parent)
		// a `state:` that is not text is where Python's disposition() raises: load_state() lets it pass, and
		// enabled_ids() names it as it always did
		if d, err := Disposition(pe); err != nil || d != "enabled" {
			continue
		}
		entry := yamlish.NewMap()
		entry.Set("state", "enabled")
		entry.Set("by", "migration")
		if office := linkedFrom(pe); office != "" {
			entry.Set("linked", office)
		}
		apps.Set(pb.now, entry)
		fmt.Fprintf(stderr, "  info  platform.state.yaml: %s ran its part '%s', which is the app '%s' now — read as enabled; run apps/%s/hooks/migrate to write it\n", pb.parent, pb.part, pb.now, pb.now)
	}
	return &State{Doc: doc, Apps: apps}, nil
}

// defaultApps is _default_apps(): the product default's apps block in its canonical spelling, or "" — a
// file that is missing, unreadable or not YAML, or no apps mapping in it, never matches anything.
func defaultApps(repo string) string {
	text, err := readText(filepath.Join(repo, defaultName))
	if err != nil {
		return ""
	}
	v, err := yamlish.Unmarshal([]byte(text))
	if err != nil {
		return ""
	}
	doc, ok := v.(*yamlish.Map)
	if !ok {
		return ""
	}
	av, _ := doc.Get("apps")
	apps, ok := av.(*yamlish.Map)
	if !ok || apps.Len() == 0 {
		return ""
	}
	return yamlish.CanonicalJSON(apps)
}

// holds is `x in c` for a value that is not a mapping: a list's items, a text's substrings; ok is
// false where Python raises (a number or a bool is no container).
func holds(c any, x string) (has, ok bool) {
	switch t := c.(type) {
	case []any:
		for _, e := range t {
			if pyEqual(e, x) {
				return true, true
			}
		}
		return false, true
	case string:
		return strings.Contains(t, x), true
	}
	return false, false
}

// ReadState is the state file as reconcile.py's readers parse it — yaml.safe_load(read_text()) —
// without load_state()'s first-run creation, schema check and legacy rename: what office_block()
// and remote_block() read, and what LoadState reads after ensure_state(). The text is readText's, the
// one reader of the file the writers read too. A file that cannot be read is an *fs.PathError
// (Python's OSError, which office_block() answers with {}); text that is not UTF-8 is not one: it is
// Python's UnicodeDecodeError, which no caller catches, in its own words.
func ReadState(repo string) (any, error) {
	text, err := readText(statePath(repo))
	var d *dies
	if errors.As(err, &d) {
		return nil, errors.New("UnicodeDecodeError: " + d.codec)
	}
	if err != nil {
		return nil, err
	}
	return yamlish.Unmarshal([]byte(text))
}

// mapping is `value or {}` where the value is then read as a mapping (.get, .items): empty is {}, a
// mapping is itself, and anything else is where Python raises.
func mapping(v any, what string) (*yamlish.Map, error) {
	if !truthy(v) {
		return yamlish.NewMap(), nil
	}
	if m, ok := v.(*yamlish.Map); ok {
		return m, nil
	}
	return nil, died("%s is %s, not a mapping", what, pyval.Repr(v))
}

// ensureState mirrors ensure_state(): 1. the file is there; 2. missing but ORIG_HEAD carried it;
// 3. a real first run → the tracked default — refused on a checkout that has compiled before.
func ensureState(repo, path string, stdout io.Writer) error {
	if _, err := os.Stat(path); err == nil {
		return nil
	}
	var restored []byte
	said := fmt.Sprintf("  info  %s: restored from the commit this checkout was on (ORIG_HEAD)\n", stateName)
	if out, err := exec.Command("git", "-C", repo, "rev-parse", "--verify", "--quiet", "ORIG_HEAD").Output(); err == nil && strings.TrimSpace(string(out)) != "" {
		show, err := exec.Command("git", "-C", repo, "show", strings.TrimSpace(string(out))+":"+stateName).Output()
		if err == nil && strings.TrimSpace(string(show)) != "" {
			restored = show
		}
	}
	if restored == nil {
		if st, err := os.Stat(filepath.Join(repo, genDir)); err == nil && st.IsDir() {
			return fmt.Errorf("FATAL %s is missing on a checkout that has compiled before (%s/ is here) — refusing to start it from %s. Restore this office's own %s, or remove %s/ to install the product default on purpose.",
				stateName, genDir, defaultName, stateName, genDir)
		}
		def, err := os.ReadFile(filepath.Join(repo, defaultName))
		if err != nil {
			return fmt.Errorf("FATAL %s is missing and there is no %s to create it from", stateName, defaultName)
		}
		restored = def
		said = fmt.Sprintf("  info  %s: created from %s (this checkout's first run)\n", stateName, defaultName)
		// DGO-3007 «ברירת מחדל לפי המכונה»: a NEW office takes its machine's language, written into its own state
		// here, once (ensure_state's twin); an office that exists keeps its language whatever the shell says.
		// asked of the text as Python's read_text() hands it over: every \r\n and lone \r already a \n
		text := strings.ReplaceAll(strings.ReplaceAll(string(restored), "\r\n", "\n"), "\r", "\n")
		if machine := machineLanguage(); machine != "" && !declaresLanguage.MatchString(text) {
			if text != "" && !strings.HasSuffix(text, "\n") {
				text += "\n"
			}
			restored = []byte(text + "language: " + machine + "\n")
			said = strings.TrimSuffix(said, "\n") + ", in the machine's language: " + machine + "\n"
		}
	}
	// under the state lock, as reconcile.py's ensure_state() since DGO-616 (its _state_lock): data/.locks/
	// platform.state is made and held, the file is looked at again — another first run may have created it
	// while this one looked: never replace it, nor say so — and only then said and written. A lock that
	// cannot be had stops nothing and, as on Python's side, says nothing here.
	lock := lockState(repo)
	defer lock.release()
	if _, err := os.Stat(path); err == nil {
		return nil
	}
	fmt.Fprint(stdout, said)
	// written as Python writes text it read in text mode: every \r\n and lone \r is a \n — and with the
	// mode Python's open() gives a new file, 0666 less the umask, as every other writer here: a fixed 0644
	// read 0664 against reconcile.py's for a user whose umask is 002 (DGO-1038)
	text := strings.ReplaceAll(strings.ReplaceAll(string(restored), "\r\n", "\n"), "\r", "\n")
	return os.WriteFile(path, []byte(text), 0o666)
}

// Disposition mirrors disposition(): the declared disposition of one `apps.<id>` entry — the
// `{state: enabled|disabled|archived}` form, or the legacy `{enabled: bool}` form, else disabled. A
// `state` set to something that is not text is where Python's .strip() raises.
func Disposition(entry any) (string, error) {
	m, isMap := entry.(*yamlish.Map)
	if !truthy(entry) || !isMap {
		return "disabled", nil
	}
	if sv, _ := m.Get("state"); truthy(sv) {
		s, ok := sv.(string)
		if !ok {
			return "", fmt.Errorf("state %s is not text", pyval.Repr(sv))
		}
		if st, ok := namesDisposition(s); ok {
			return st, nil
		}
	}
	if ev, ok := m.Get("enabled"); ok && truthy(ev) {
		return "enabled", nil
	}
	return "disabled", nil
}

// namesDisposition is disposition()'s `state.strip().lower() in DISPOSITIONS`, as Python answers it:
// str.strip() is pyval.Strip and str.lower() is pyLower — İ lowers to i and U+0307, never to the ASCII
// i, and the Kelvin sign's k is in no disposition (TestDispositionIsPythons asks Python).
func namesDisposition(s string) (string, bool) {
	s = pyLower(pyval.Strip(s))
	return s, contains(dispositions, s)
}

// EnabledIDs mirrors enabled_ids(): the apps the platform should RUN — in the state, in the
// catalog, disposition enabled — and each of OnUnlessSaid that the catalog has and the state does not
// name. Archived is deliberately not running.
func EnabledIDs(st *State, cat *Catalog) (map[string]bool, error) {
	if st.appsNot != nil {
		return nil, died("%s: apps is %s, not a mapping", stateName, pyval.Repr(st.appsNot))
	}
	out := map[string]bool{}
	for _, aid := range st.Apps.Keys() {
		// a key YAML did not type as text (`true:`, `null:`) is True or None to Python, never an app id in the
		// catalog — even where an app of that spelling exists (DGO-612's second reader: required-by, which does
		// not validate, answered ["true"] here and [] there)
		if _, isText := st.Apps.TypedKey(aid).(string); !isText {
			continue
		}
		if _, inCat := cat.Apps[aid]; !inCat {
			continue
		}
		e, _ := st.Apps.Get(aid)
		d, err := Disposition(e)
		if err != nil {
			return nil, died("%s: apps.%s: %v", stateName, aid, err)
		}
		if d == "enabled" {
			out[aid] = true
		}
	}
	for _, aid := range OnUnlessSaid {
		_, inCat := cat.Apps[aid]
		if _, said := st.Apps.Get(aid); inCat && !said {
			out[aid] = true
		}
	}
	return out, nil
}

// OnUnlessSaid mirrors ON_UNLESS_SAID: apps an office runs unless its state says otherwise — «מכולות»
// (DGO-1723), the engine every office's own containers run on already, and «עדכונים» (DGO-3844), how every
// office updates. An office that names one is read as written.
var OnUnlessSaid = []string{"containers", "updates"}
