package compiler

import (
	"fmt"
	"os"
	"strings"

	"github.com/bina-solution/digital-office/platform/golib/pyval"
	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// Runtime is app.json's `runtime`: how an app starts where nothing runs containers
// (context/dgo/app-folder-standard.md §2, DGO-4049).
type Runtime struct {
	Engine, Entry string
	Port          int
	Env           map[string]string
	Pages         []string
}

// Runtime is the app's `runtime`, or nil when it declares none, or one validate() refuses.
func (a *App) Runtime() *Runtime {
	m, isMap := get(a.doc, "runtime").(*yamlish.Map)
	if !isMap || len(runtimeErrors(a)) > 0 {
		return nil
	}
	out := &Runtime{Env: map[string]string{}}
	out.Engine, _ = get(m, "engine").(string)
	out.Entry, _ = get(m, "entry").(string)
	if n, isInt := get(m, "port").(int64); isInt {
		out.Port = int(n)
	}
	if env, isMap := get(m, "env").(*yamlish.Map); isMap {
		for _, k := range env.Keys() {
			out.Env[k], _ = get(env, k).(string)
		}
	}
	pages, _ := get(m, "pages").([]any)
	for _, p := range pages {
		if s, isText := p.(string); isText && s != "" {
			out.Pages = append(out.Pages, s)
		}
	}
	return out
}

// Tiles is the app's own tiles inside the console, as the office's registry holds them once it is rendered: for a core
// that switches an app on with no render between. One on a host of its own is left out: the edge has no such host.
func (a *App) Tiles() []*yamlish.Map {
	made, err := appTiles(a.ID, a.doc, nil, &dotenv{}, yamlish.NewMap())
	if err != nil {
		return nil
	}
	var out []*yamlish.Map
	for _, t := range made {
		if get(t.entry, "external") == nil {
			out = append(out, t.entry)
		}
	}
	return out
}

// runtimeErrors mirrors runtime_errors(aid, a): what the schema cannot say of a `runtime` — its entry is in the
// app's own folder, and an engine that runs a program is told the port that program listens on. A wrong type or
// an engine nobody has is the type check's to say.
func runtimeErrors(a *App) []string {
	m, isMap := get(a.doc, "runtime").(*yamlish.Map)
	if !isMap || get(m, "engine") == "go" {
		return nil
	}
	var errs []string
	entry := get(m, "entry")
	if s, isText := entry.(string); !isText || s == "" || strings.HasPrefix(s, "/") || hasDotDot(s) {
		errs = append(errs, fmt.Sprintf("%s: runtime.entry must be a path INSIDE the app's folder, got %s", a.ID, pyval.Repr(entry)))
	} else if _, err := os.Stat(joinPath(a.Dir, s)); err != nil {
		errs = append(errs, fmt.Sprintf("%s: runtime.entry '%s' not found", a.ID, s))
	}
	if get(m, "engine") != "static" && !truthy(get(m, "port")) {
		errs = append(errs, fmt.Sprintf("%s: runtime.port must say which port the entry listens on", a.ID))
	}
	if env, isMap := get(m, "env").(*yamlish.Map); isMap {
		for _, k := range env.Keys() {
			if _, isText := get(env, k).(string); !isText {
				errs = append(errs, fmt.Sprintf("%s: runtime.env.%s must be text, got %s", a.ID, k, pyval.Repr(get(env, k))))
			}
		}
	}
	return errs
}
