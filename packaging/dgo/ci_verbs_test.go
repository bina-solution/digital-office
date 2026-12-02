package main

import (
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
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

// The word is nobody else's in the real checkout: not an app id, not a cli.alias, not a verb bbox answers.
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
		t.Errorf("dgo ci would shadow the app %s (%s)", aid, dir)
	}
	if loc := regexp.MustCompile(`(?m)^\s*(?:[a-z0-9-]+\|)*ci(?:\|[a-z0-9-]+)*\)`).FindIndex(raw); loc != nil {
		t.Errorf("dgo ci would shadow bbox's own verb: %q", strings.TrimSpace(string(raw[loc[0]:loc[1]])))
	}
}
