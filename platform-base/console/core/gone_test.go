package console

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// TestAPhoneWithNoMachineOffersOnlyWhatItAnswers: the core office's rail as the compiler writes it for a phone
// — seven tiles, three of them («התראות», «מחשבים», «סודות») apps that run in containers. On an APK that
// carries no machine (Config.Gone) those three could only open the page that says the app is not on this
// phone, so the rail leaves them out; the apps this process answers, the control plane's screen and the
// console's own view stay. On every other office — Gone unset, or answering false — the rail is the
// compiler's, tile for tile: the machine that is still to come is woken by its tiles.
func TestAPhoneWithNoMachineOffersOnlyWhatItAnswers(t *testing.T) {
	static, vars := shell(t)
	rail := ""
	for _, tile := range [][2]string{{"alerts", "/a/alerts/"}, {"apps", "/a/app-management/"},
		{"computers", "/a/computers/"}, {"connections", "/a/connections/"}, {"dgo-extend", "/a/dgo-extend/"},
		{"phone", "/a/phone/"}, {"settings", ""}} {
		rail += "- id: " + tile[0] + "\n  name: " + tile[0] + "\n  order: 1\n"
		if tile[1] != "" {
			rail += "  embed: " + tile[1] + "\n"
		} else {
			rail += "  view: settings\n"
		}
	}
	if err := os.WriteFile(filepath.Join(vars["GENERATED_REGISTRY"], "console.modules.yaml"), []byte(rail), 0o644); err != nil {
		t.Fatal(err)
	}
	here := http.HandlerFunc(func(http.ResponseWriter, *http.Request) {})
	doors := map[string]http.Handler{"dgo-extend": here, "phone": here}
	ids := func(c Config, plane bool) string {
		t.Helper()
		c.Static, c.Lookup, c.Doors = static, env(vars), doors
		s, _ := counted(t, c)
		if plane {
			s.door = here
		}
		mods, ok := s.modules(httptest.NewRequest("GET", "/api/modules", nil))
		if !ok {
			t.Fatal("the rail did not read")
		}
		var out []string
		for _, m := range mods {
			id, _ := get(m, "id").(string)
			out = append(out, id)
		}
		return strings.Join(out, " ")
	}
	whole := "alerts apps computers connections dgo-extend phone settings"
	no, yes := func() bool { return false }, func() bool { return true }
	for _, c := range []struct {
		name  string
		gone  func() bool
		plane bool
		want  string
	}{
		{"an office with an engine", nil, true, whole},
		{"a phone whose machine is still to come", no, true, whole},
		{"a phone with no machine", yes, true, "apps dgo-extend phone settings"},
		{"a phone with no machine and no control plane", yes, false, "dgo-extend phone settings"},
	} {
		if got := ids(Config{Gone: c.gone}, c.plane); got != c.want {
			t.Errorf("%s: the rail is %q, want %q", c.name, got, c.want)
		}
	}
}
