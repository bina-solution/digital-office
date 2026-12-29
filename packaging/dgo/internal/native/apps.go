package native

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"sync"

	"github.com/bina-solution/digital-office/platform/golib/compiler"
	"github.com/bina-solution/digital-office/platform/golib/run"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// AppsDir and RunDir, in the core's own directory: each app's data at apps/<id>, and the sockets of those that run.
const AppsDir, RunDir = "apps", "run"

// newRunner is what runs the office's apps without a container (platform/golib/run, DGO-4049), with the engines this
// core was given.
func newRunner(o Options, logf func(string, ...any)) (*run.Runner, error) {
	return run.New(run.Config{Dir: filepath.Join(o.Dir, RunDir), Data: filepath.Join(o.Dir, AppsDir),
		Engines: o.engines(), Logf: logf})
}

func (o Options) engines() map[string]string {
	return map[string]string{"python": o.Python, "js": o.JS}
}

// List writes the apps of root that this core runs itself, with the engines it was given: «<folder> <id>», one a line,
// as `dgo enabled-apps` writes the office's. What packs an office for a phone (packaging/android/native/office-root.sh)
// asks here which apps' code to carry, and keeps no list of its own.
func List(root string, o Options, w io.Writer) error {
	cat, err := compiler.LoadCatalog(root)
	if err != nil {
		return err
	}
	has := run.Config{Engines: o.engines()}.Has
	var lines []string
	for id, app := range cat.Apps {
		if runsHere(app, has) == nil || len(opensAt(app)) == 0 {
			continue
		}
		dir, err := filepath.Rel(root, app.Dir)
		if err != nil {
			return err
		}
		lines = append(lines, filepath.ToSlash(filepath.Dir(dir))+" "+id)
	}
	sort.Strings(lines)
	for _, l := range lines {
		if _, err := fmt.Fprintln(w, l); err != nil {
			return err
		}
	}
	return nil
}

// Cards writes every app of root as a phone may name it without running it: «<folder> <id> <manifest>», one a line, the
// manifest holding what the app is called, what it is for, its version and its icon. Its hosts, accounts and settings
// say nothing there, and some name a business.
func Cards(root string, w io.Writer) error {
	cat, err := compiler.LoadCatalog(root)
	if err != nil {
		return err
	}
	ids := make([]string, 0, len(cat.Apps))
	for id := range cat.Apps {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		app, card := cat.Apps[id], map[string]any{}
		for _, k := range []string{"id", "title", "summary", "layer", "kind", "version", "compose"} {
			if v, has := app.Raw[k]; has {
				card[k] = v
			}
		}
		for _, t := range app.Tiles() {
			if icon, _ := t.Get("icon"); icon != nil {
				card["routing"] = []any{map[string]any{"module": map[string]any{"icon": icon}}}
				break
			}
		}
		b, err := json.Marshal(card)
		if err != nil {
			return err
		}
		dir, err := filepath.Rel(root, app.Dir)
		if err != nil {
			return err
		}
		if _, err := fmt.Fprintf(w, "%s %s %s\n", filepath.ToSlash(filepath.Dir(dir)), id, b); err != nil {
			return err
		}
	}
	return nil
}

// runsHere is an app's `runtime` when this core can run it, else nil: the app is then the machine's, as its `compose`
// says, or nobody's.
func runsHere(app *compiler.App, has func(string) bool) *compiler.Runtime {
	if app == nil || has == nil {
		return nil
	}
	if rt := app.Runtime(); rt != nil && rt.Engine != "go" && has(rt.Engine) {
		return rt
	}
	return nil
}

// opensAt is where the app's tiles open it, at /a/<alias>/.
func opensAt(app *compiler.App) []string {
	at := []string{}
	for _, t := range app.Tiles() {
		v, _ := t.Get("alias")
		if alias, isText := v.(string); isText && alias != "" {
			at = append(at, alias)
		}
	}
	return at
}

// mine is runsHere for this office as it stands. An app that keeps data and ran in the phone's machine (its line in the
// state is `by: machine`) stays the machine's: from here it would open empty, with the owner's data left there unsaid.
func mine(app *compiler.App, by any, has func(string) bool) *compiler.Runtime {
	rt := runsHere(app, has)
	if rt == nil || by != "machine" || noMachine() {
		return rt
	}
	if data, _ := app.Raw["data"].(map[string]any); data != nil {
		paths, _ := data["paths"].([]any)
		volumes, _ := data["volumes"].([]any)
		if len(paths)+len(volumes) > 0 {
			return nil
		}
	}
	return rt
}

// appDoors adds to doors every app of the office that this core runs itself, from its manifest — no app is named
// here. One that cannot be opened is said in the log, and the rest of the office starts.
func appDoors(root string, r *run.Runner, doors map[string]http.Handler, logf func(string, ...any)) {
	cat, err := compiler.LoadCatalog(root)
	if err != nil {
		logf("the office's apps were not read, so none runs here: %v", err)
		return
	}
	by := switchedBy(root)
	ids := make([]string, 0, len(cat.Apps))
	for id := range cat.Apps {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		rt := mine(cat.Apps[id], by[id], r.Has)
		if rt == nil {
			continue
		}
		// at /a/<alias>/, where its tiles open it; an app with a door of its own (written in Go) keeps it
		at := slices.DeleteFunc(opensAt(cat.Apps[id]), func(alias string) bool { return doors[alias] != nil })
		if len(at) == 0 {
			continue
		}
		door, err := r.Door(run.App{ID: id, Dir: cat.Apps[id].Dir, Engine: rt.Engine, Entry: rt.Entry, Port: rt.Port,
			Env: rt.Env, Pages: rt.Pages})
		if err != nil {
			logf("an app does not run here: %v", err)
			continue
		}
		for _, alias := range at {
			doors[alias] = &appDoor{app: cat.Apps[id], root: root, door: door, runner: r}
		}
		logf("%s runs here (%s), without a container", id, rt.Engine)
	}
}

// appDoor is an app that runs here behind the office's own switch: switched off on «אפליקציות» it answers nothing,
// its tile is gone (console.Off) and its process ends — at once, with no start of the core between.
type appDoor struct {
	app    *compiler.App
	root   string
	door   http.Handler
	runner *run.Runner
	mu     sync.Mutex
	stamp  string
	off    bool
}

// Off says the office switched the app off, as its state file says now.
func (d *appDoor) Off() bool {
	stamp := stateStamp(d.root)
	d.mu.Lock()
	defer d.mu.Unlock()
	if stamp == "" || stamp != d.stamp {
		was := d.off
		d.stamp, d.off = stamp, !slices.Contains(enabledApps(d.root), d.app.ID) ||
			mine(d.app, switchedBy(d.root)[d.app.ID], d.runner.Has) == nil
		if d.off && !was {
			go d.runner.Stop(d.app.ID, "the office switched it off")
		}
	}
	return d.off
}

// Tiles is the app's tiles, for a rail whose registry was rendered while it was off.
func (d *appDoor) Tiles() []*yamlish.Map { return d.app.Tiles() }

func (d *appDoor) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if d.Off() {
		http.NotFound(w, r)
		return
	}
	d.door.ServeHTTP(w, r)
}

// stateStamp changes when the office's state file does: its size and time, or "" when it is not there.
func stateStamp(root string) string {
	st, err := os.Stat(filepath.Join(root, "platform.state.yaml"))
	if err != nil {
		return ""
	}
	return strconv.FormatInt(st.Size(), 10) + " " + st.ModTime().String()
}
