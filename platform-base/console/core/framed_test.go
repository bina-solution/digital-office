package console

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// the pages both are asked about: the shapes the rule names, and every page the office's apps serve
func framedPages(t *testing.T) []string {
	pages := []string{
		`<!doctype html><html><head><title>x</title></head><a href="/x">`,
		`<!DOCTYPE html><HTML lang="he"><HEAD><link href='/app.css'><script src="//cdn/x.js"></script>`,
		`<html dir=rtl><title>t</title><form action="/save"><a href="/a/drive/">d</a><a href="/#/m/mail">m</a><a href="/">home</a>`,
		`<html lang="he"><body data-href="/q"><img src="/a/b.png"><img src="/ab.png">`,
		`<meta charset="utf-8"><p>no head`, `plain text`, `<head><base href="/own/"></head>`, `<title>İK</title>`, ``, `<a href="/`,
	}
	for _, glob := range []string{"apps/*/static/*.html", "apps/*/*/static/*.html", "platform-base/*/static/*.html"} {
		found, _ := filepath.Glob(filepath.Join("..", "..", "..", filepath.FromSlash(glob)))
		for _, f := range found {
			if b, err := os.ReadFile(f); err == nil {
				pages = append(pages, string(b))
			}
		}
	}
	return pages
}

// TestAPageIsFramedAsOnAComputer: the same page, changed the same way as the computers' console changes it.
func TestAPageIsFramedAsOnAComputer(t *testing.T) {
	py, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("no python3 here")
	}
	app := filepath.Join("..", "app.py")
	if _, err := os.Stat(app); err != nil {
		t.Skip("not inside a checkout")
	}
	pages := framedPages(t)
	in, _ := json.Marshal(pages)
	cmd := exec.Command(py, "-c", `
import ast, json, sys
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
ns = {}
for f in tree.body:
    if isinstance(f, ast.FunctionDef) and f.name in ("_rewrite_abs", "_inject_base"):
        exec(compile(ast.Module([f], []), "app.py", "exec"), ns)
json.dump([ns["_inject_base"](ns["_rewrite_abs"](p, "sums"), "/a/sums/") for p in json.load(sys.stdin)], sys.stdout)`, app)
	cmd.Stdin = bytes.NewReader(in)
	cmd.Env = append(os.Environ(), "PYTHONUTF8=1")
	out, err := cmd.Output()
	if err != nil {
		t.Fatal(err)
	}
	var want []string
	if err := json.Unmarshal(out, &want); err != nil {
		t.Fatal(err)
	}
	for i, p := range pages {
		if got := injectBase(rewriteAbs(p, "/a/sums/"), "/a/sums/"); got != want[i] {
			t.Errorf("page %d (%.60q) is framed another way than on a computer", i, p)
		}
	}
	t.Logf("%d pages, the same", len(pages))
}

// TestFramedAnswers: a page is changed and whole, and everything else passes as it is.
func TestFramedAnswers(t *testing.T) {
	for _, c := range []struct{ kind, cache, body, want, wantCache string }{
		{"text/html; charset=utf-8", "max-age=60", `<head></head>`, `<head><base href="/a/x/"></head>`, "no-cache, no-store, must-revalidate"},
		{"text/javascript", "", `f("/x")`, `f("/x")`, "no-cache"},
		{"text/css", "immutable", `a{}`, `a{}`, "immutable"},
		{"application/json", "", `{"href":"/x"}`, `{"href":"/x"}`, ""},
		{"", "", `<!doctype html><head>`, `<!doctype html><head><base href="/a/x/">`, "no-cache, no-store, must-revalidate"},
	} {
		w := httptest.NewRecorder()
		f := &framed{ResponseWriter: w, base: "/a/x/"}
		if c.kind != "" {
			f.Header().Set("Content-Type", c.kind)
		}
		if c.cache != "" {
			f.Header().Set("Cache-Control", c.cache)
		}
		f.Header().Set("Content-Length", "13")
		cut := len(c.body) / 2
		if c.kind == "" { // the kind is read from the first bytes written, as net/http reads it
			cut = len(c.body)
		}
		_, _ = f.Write([]byte(c.body[:cut]))
		_, _ = f.Write([]byte(c.body[cut:]))
		f.done()
		if w.Code != http.StatusOK || w.Body.String() != c.want || w.Header().Get("Cache-Control") != c.wantCache {
			t.Errorf("%s: %d %q (%q)", c.kind, w.Code, w.Body.String(), w.Header().Get("Cache-Control"))
		}
	}
}
