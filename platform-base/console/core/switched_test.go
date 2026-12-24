package console

import (
	"net/http"
	"strings"
	"testing"

	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

type switchDoor struct {
	http.Handler
	off   bool
	tiles []*yamlish.Map
}

func (d switchDoor) Off() bool             { return d.off }
func (d switchDoor) Tiles() []*yamlish.Map { return d.tiles }

// TestTilesFollowTheSwitch: the registry is as the phone's root was built, and the rail is as the office's switches are.
func TestTilesFollowTheSwitch(t *testing.T) {
	tile := func(id string) *yamlish.Map {
		m := yamlish.NewMap()
		m.Set("id", id)
		m.Set("embed", "/a/"+id+"/")
		return m
	}
	s := &Server{doors: map[string]http.Handler{
		"was-on":  switchDoor{off: true, tiles: []*yamlish.Map{tile("was-on")}},
		"was-off": switchDoor{tiles: []*yamlish.Map{tile("was-off")}},
		"stays":   switchDoor{tiles: []*yamlish.Map{tile("stays")}},
		"never":   switchDoor{off: true, tiles: []*yamlish.Map{tile("never")}},
		"own":     http.NotFoundHandler(),
	}}
	var got []string
	for _, m := range s.switchedOn([]*yamlish.Map{tile("was-on"), tile("stays"), tile("own"), tile("container")}) {
		id, _ := get(m, "id").(string)
		got = append(got, id)
	}
	if strings.Join(got, " ") != "stays own container was-off" {
		t.Errorf("the rail: %v", got)
	}
}
