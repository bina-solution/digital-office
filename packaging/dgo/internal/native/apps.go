package native

import (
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
		Engines: map[string]string{"python": o.Python, "js": o.JS}, Logf: logf})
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

// appDoors adds to doors every app of the office that this core runs itself, from its manifest — no app is named
// here. One that cannot be opened is said in the log, and the rest of the office starts.
func appDoors(root string, r *run.Runner, doors map[string]http.Handler, logf func(string, ...any)) {
	cat, err := compiler.LoadCatalog(root)
	if err != nil {
		logf("the office's apps were not read, so none runs here: %v", err)
		return
	}
	ids := make([]string, 0, len(cat.Apps))
	for id := range cat.Apps {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		rt := runsHere(cat.Apps[id], r.Has)
		if rt == nil {
			continue
		}
		// at /a/<alias>/, where its tiles open it; an app with a door of its own (written in Go) keeps it
		at := []string{}
		for _, t := range cat.Apps[id].Tiles() {
			v, _ := t.Get("alias")
			if alias, isText := v.(string); isText && alias != "" && doors[alias] == nil {
				at = append(at, alias)
			}
		}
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
		d.stamp, d.off = stamp, !slices.Contains(enabledApps(d.root), d.app.ID)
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
