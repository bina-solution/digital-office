package console

import (
	"testing"

	"github.com/bina-solution/digital-office/packaging/dgo/internal/yamlish"
)

// TestPlaceIsAppPysRule: the tile's `place` (DGO-3612) — the phone's «יישומים» screen draws its places
// from it, so here, door and office are decided the way app.py's _place decides them, and the oracle
// (TestJSONRoutesMatchFlask) holds the whole answer to Flask's.
func TestPlaceIsAppPysRule(t *testing.T) {
	remote := func(kv ...any) *yamlish.Map {
		m := yamlish.NewMap()
		m.Set("id", "x")
		r := yamlish.NewMap()
		for i := 0; i+1 < len(kv); i += 2 {
			r.Set(kv[i].(string), kv[i+1])
		}
		m.Set("remote", r)
		return m
	}
	local := yamlish.NewMap()
	local.Set("id", "drive")
	odd := yamlish.NewMap()
	odd.Set("remote", "macbook") // a `remote` that is not a mapping names no office
	null := yamlish.NewMap()
	null.Set("remote", nil)

	for _, c := range []struct {
		name string
		m    *yamlish.Map
		want string
	}{
		{"no remote", local, "here"},
		{"remote not a mapping", odd, "here"},
		{"remote null", null, "here"},
		{"an app of a linked office", remote("office", "macbook", "module_id", "drive"), "office"},
		{"a remote with no module_id", remote("office", "macbook"), "office"},
		{"a whole office behind one tile", remote("office", "vps1", "module_id", "console"), "door"},
		{"module_id not a string", remote("office", "vps1", "module_id", int64(1)), "office"},
	} {
		if got := place(c.m); got != c.want {
			t.Errorf("%s: place = %q, want %q", c.name, got, c.want)
		}
	}
}
