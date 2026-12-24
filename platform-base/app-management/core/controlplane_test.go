package serve

import (
	"os"
	"testing"
)

// DGO-2484: DGO_CONTROL_PLANE wins when it is SET, even empty (lib.sh's rule); the former name is read only when the
// new one is not set at all — a shell from before the move (until cli-108).
func TestControlPlaneNames(t *testing.T) {
	set := func(k string, v *string) {
		old, had := os.LookupEnv(k)
		t.Cleanup(func() {
			if had {
				os.Setenv(k, old)
			} else {
				os.Unsetenv(k)
			}
		})
		if v == nil {
			os.Unsetenv(k)
		} else {
			os.Setenv(k, *v)
		}
	}
	s := func(v string) *string { return &v }
	for _, c := range []struct {
		name      string
		dgo, bbox *string
		want      string
	}{
		{"neither name", nil, nil, ""},
		{"the new name", s("container"), nil, "container"},
		{"the former name alone, a shell before the move", nil, s("container"), "container"},
		{"the new name wins", s("native"), s("container"), "native"},
		{"the new name set empty wins over an inherited former one", s(""), s("container"), ""},
	} {
		set("DGO_CONTROL_PLANE", c.dgo)
		set("BBOX_CONTROL_PLANE", c.bbox) // until cli-108
		if got := controlPlane(); got != c.want {
			t.Errorf("%s: got %q, want %q", c.name, got, c.want)
		}
	}
}
