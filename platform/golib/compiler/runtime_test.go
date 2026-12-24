package compiler

import (
	"bytes"
	"reflect"
	"testing"
)

// what an app may say of how it starts without a container (DGO-4049), good and bad, one app each
var runtimeCases = map[string]string{
	"page":     `"runtime":{"engine":"static","entry":"core","pages":["/expr/"]}`,
	"program":  `"runtime":{"engine":"python","entry":"core/app.py","port":9020,"env":{"APP_DATA":"{data}"}}`,
	"core":     `"runtime":{"engine":"go"}`,
	"absolute": `"runtime":{"engine":"python","entry":"/etc/passwd","port":1}`,
	"climbs":   `"runtime":{"engine":"js","entry":"core/../../x","port":1}`,
	"missing":  `"runtime":{"engine":"js","entry":"core/none.mjs","port":1}`,
	"noentry":  `"runtime":{"engine":"static"}`,
	"emptied":  `"runtime":{"engine":"static","entry":""}`,
	"noport":   `"runtime":{"engine":"python","entry":"core/app.py"}`,
	"noengine": `"runtime":{"entry":"core/app.py","port":1}`,
	"ruby":     `"runtime":{"engine":"ruby","entry":"core/app.py","port":1}`,
	"typed":    `"runtime":{"engine":"python","entry":7,"port":"80"}`,
	"text":     `"runtime":"python"`,
	"number":   `"runtime":{"engine":"python","entry":"core/app.py","port":1,"env":{"MAX":20,"ON":true,"NAME":"ok"}}`,
}

func runtimeFiles() map[string]string {
	files := map[string]string{}
	for id, said := range runtimeCases {
		files["apps/"+id+"/app.json"] = manifest(id, 3, said)
		files["apps/"+id+"/core/app.py"] = ""
	}
	return files
}

// TestRuntimeMatchesPython: the two compilers refuse the same `runtime` in the same words.
func TestRuntimeMatchesPython(t *testing.T) {
	python(t)
	repo := pyFixture(t, runtimeFiles(), stateHead)
	var out, errs bytes.Buffer
	code := ValidateVerb(repo, &out, &errs)
	want := pythonAnswers(t, repo, []call{{argv: []string{"validate"}}})[0]
	if code != want.Code || out.String() != want.Stdout {
		t.Fatalf("go (%d):\n%s\npython (%d):\n%s%s", code, out.String(), want.Code, want.Stdout, want.Stderr)
	}
	t.Log(out.String())
}

// TestRuntimeIsReadOnlyWhenItHolds: what the core starts is what validate() takes, and nothing else.
func TestRuntimeIsReadOnlyWhenItHolds(t *testing.T) {
	cat, err := LoadCatalog(fixture(t, runtimeFiles(), stateHead))
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]*Runtime{
		"page":    {Engine: "static", Entry: "core", Env: map[string]string{}, Pages: []string{"/expr/"}},
		"program": {Engine: "python", Entry: "core/app.py", Port: 9020, Env: map[string]string{"APP_DATA": "{data}"}},
		"core":    {Engine: "go", Env: map[string]string{}},
	}
	for id := range runtimeCases {
		got := cat.Apps[id].Runtime()
		if w := want[id]; w != nil && !reflect.DeepEqual(got, w) {
			t.Errorf("%s: %+v, want %+v", id, got, w)
		} else if w == nil && got != nil && id != "ruby" && id != "noengine" { // an engine nobody has: Runner.Has says no
			t.Errorf("%s was taken: %+v", id, got)
		}
	}
}
