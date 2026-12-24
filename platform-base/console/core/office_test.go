package console

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The plane says the wizard never ran: `/` is the wizard — until the office is in use without it (Config.InUse), and
// again once it is not: a phone that left the last office it joined is a new phone.
func TestAnOfficeInUseIsNotAskedToInstall(t *testing.T) {
	static, vars := shell(t)
	if err := os.WriteFile(filepath.Join(static, "install.html"), []byte("<!doctype html><title>the wizard</title>"), 0o644); err != nil {
		t.Fatal(err)
	}
	plane := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.WriteString(w, `{"installed": false, "office": {}}`)
	}))
	t.Cleanup(plane.Close)
	vars["APP_MANAGEMENT_URL"] = plane.URL
	joined := false
	s, _ := counted(t, Config{Static: static, Lookup: env(vars), InUse: func() bool { return joined }})
	for _, want := range []bool{true, false, true} {
		joined = !want
		w := httptest.NewRecorder()
		s.ServeHTTP(w, httptest.NewRequest("GET", "/", nil))
		if got := strings.Contains(w.Body.String(), "the wizard"); w.Code != http.StatusOK || got != want {
			t.Fatalf("joined %v: %d, the wizard %v", joined, w.Code, got)
		}
	}
}
