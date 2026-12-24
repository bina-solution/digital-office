package serve

import (
	"bytes"
	"net/http"
	"strings"

	"github.com/bina-solution/digital-office/platform/golib/compiler"
)

// An app this core runs itself (app.json `runtime`, platform/golib/run, DGO-4049) has no containers to bring up: its
// switch is its line in the office's state, and the app is up at its first request.

// either answers with the first of the two that takes the request.
func either(a, b func(*server, http.ResponseWriter, *http.Request) bool) func(*server, http.ResponseWriter, *http.Request) bool {
	return func(s *server, w http.ResponseWriter, r *http.Request) bool { return a(s, w, r) || b(s, w, r) }
}

// appHere is aid, when it names an app this core runs itself.
func (s *server) appHere(r *http.Request, verb string) (string, bool) {
	aid, ok := strings.CutPrefix(r.URL.Path, "/api/apps/")
	if aid, ok = strings.CutSuffix(aid, "/"+verb); s.here == nil || !ok || strings.Contains(aid, "/") {
		return "", false
	}
	cat, err := compiler.LoadCatalog(s.repo)
	if err != nil || cat.Apps[aid] == nil {
		return "", false
	}
	return aid, s.here(cat.Apps[aid])
}

func (s *server) enableHere(w http.ResponseWriter, r *http.Request) bool {
	if aid, ok := s.appHere(r, "enable"); ok && !plainSwitchOn(r) { // a move that brings the app's data, or a body not read
		reply(w, http.StatusConflict, object("ok", false, "id", aid, "error",
			"an app that runs without a container takes no data from another office yet; nothing was changed"))
		return true
	}
	return s.switchHere(w, r, "enable", "enabled")
}

func (s *server) disableHere(w http.ResponseWriter, r *http.Request) bool {
	return s.switchHere(w, r, "disable", "disabled")
}

func (s *server) switchHere(w http.ResponseWriter, r *http.Request, verb, to string) bool {
	aid, ok := s.appHere(r, verb)
	if !ok {
		return false
	}
	s.mirrorMu.Lock()
	defer s.mirrorMu.Unlock()
	var out, errs bytes.Buffer
	if compiler.SetStateCmd(s.repo, []string{"--app", aid, "--state", to, "--by", "owner", "--create"}, &out, &errs) != 0 {
		reply(w, http.StatusInternalServerError, object("ok", false, "id", aid, "error", strings.TrimSpace(errs.String())))
		return true
	}
	s.log.Printf("%s is %s", aid, to)
	reply(w, http.StatusOK, object("ok", true, "id", aid, "enabled", to == "enabled"))
	return true
}

// jobHere: a switch here ends with its own answer, so there is never a job to follow.
func (s *server) jobHere(w http.ResponseWriter, r *http.Request) bool {
	aid, ok := s.appHere(r, "job")
	if ok {
		reply(w, http.StatusOK, object("ok", true, "id", aid))
	}
	return ok
}
