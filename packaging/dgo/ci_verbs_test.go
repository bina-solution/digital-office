package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"github.com/bina-solution/digital-office/packaging/dgo/internal/ci"
)

// The CI's word (internal/ci, DGO-2582) is answered in-process on every OS, before the WSL hand-off: it reads git.
func TestCiIsNativeOnEveryOS(t *testing.T) {
	root := checkout(t)
	for _, goos := range []string{"linux", "darwin", "windows"} {
		inv, err := plan(root, []string{"ci", "affected", "--json"}, goos)
		if err != nil || inv.native == nil || inv.argv != nil {
			t.Fatalf("%s: dgo ci must be native, got %+v %v", goos, inv, err)
		}
	}
	if !strings.Contains(help(root), "dgo ci affected") {
		t.Error("dgo's help names the ci verb")
	}
}

// The native verbs are nobody else's in the real checkout: not a verb the bash dgo answers, and not a hook of the
// CI app (apps/ci, DGO-3855) — which owns every OTHER `dgo ci` verb (ci.Owns), so the two never answer one word.
func TestCiIsNobodyElsesWord(t *testing.T) {
	wd, _ := os.Getwd()
	root, err := findRoot(wd)
	if err != nil {
		t.Skip("not inside the checkout")
	}
	raw, err := os.ReadFile(filepath.Join(root, "dgo")) // the command's file (bbox is its alias since cli-102)
	if err != nil {
		t.Fatal(err)
	}
	if aid, dir := appOf(root, "ci"); aid != "" {
		for _, v := range appVerbs(dir) { // a hook's verb as resolveHook reads it: graph.py is the verb graph
			if ci.Owns(v) {
				t.Errorf("the app %s's hook %q would be shadowed by dgo's native ci verb", aid, v)
			}
		}
	}
	if loc := regexp.MustCompile(`(?m)^\s*(?:[a-z0-9-]+\|)*ci(?:\|[a-z0-9-]+)*\)`).FindIndex(raw); loc != nil {
		t.Errorf("dgo ci would shadow dgo's own verb: %q", strings.TrimSpace(string(raw[loc[0]:loc[1]])))
	}
}

// A verb the native ci does not own is handed on as an app's hook (the CI app's `dgo ci pull`), never refused by it.
func TestCiAppVerbsAreHandedOn(t *testing.T) {
	root := checkout(t)
	app := filepath.Join(root, "apps", "ci")
	if err := os.MkdirAll(filepath.Join(app, "hooks"), 0o755); err != nil {
		t.Fatal(err)
	}
	for f, body := range map[string]string{"app.json": `{"id":"ci"}`, "hooks/pull": "x"} {
		if err := os.WriteFile(filepath.Join(app, f), []byte(body), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	for _, goos := range []string{"linux", "darwin", "windows"} {
		inv, err := plan(root, []string{"ci", "pull"}, goos)
		if err != nil || inv.native != nil || len(inv.argv) == 0 {
			t.Errorf("%s: dgo ci pull is the CI app's hook, handed on — not answered natively, not refused: %+v %v",
				goos, inv, err)
		}
		if inv, err := plan(root, []string{"ci"}, goos); err != nil || inv.native == nil {
			t.Errorf("%s: a bare dgo ci is the native usage: %+v %v", goos, inv, err)
		}
	}
}
