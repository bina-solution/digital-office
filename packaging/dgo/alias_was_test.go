package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// cli-103 (DGO-2484): dgo-extend's alias `dgo` became `link`, and the old token is still answered for one release
// with the fallback it had then (`cli.was`) — `dgo link status` is the link hook's status, «dgo dgo status» is
// still hooks/state's, and «dgo dgo link status» still the link hook's. An alias an app has NOW wins over another
// app's former one.
func TestFormerAliasAnswersAsItDid(t *testing.T) {
	root := t.TempDir()
	app := func(id, manifest string, hooks ...string) {
		d := filepath.Join(root, "apps", id)
		if err := os.MkdirAll(filepath.Join(d, "hooks"), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(d, "app.json"), []byte(manifest), 0o644); err != nil {
			t.Fatal(err)
		}
		for _, h := range hooks {
			if err := os.WriteFile(filepath.Join(d, "hooks", h), []byte("#!/usr/bin/env bash\n"), 0o755); err != nil {
				t.Fatal(err)
			}
		}
	}
	app("dgo-extend", `{"id": "dgo-extend", "cli": {"alias": "link", "fallback": "link",
		"was": {"alias": "dgo", "fallback": "state"}}}`, "link", "state", "identity")
	app("other", `{"id": "other", "cli": {"alias": "old", "was": {"alias": "older"}}}`, "go")
	app("taker", `{"id": "taker", "cli": {"alias": "older"}}`, "go")

	for _, c := range []struct {
		args       []string
		hook, rest string
	}{
		{[]string{"link", "status"}, "dgo-extend/hooks/link", "status"},
		{[]string{"link"}, "dgo-extend/hooks/link", ""},
		{[]string{"link", "identity", "mint"}, "dgo-extend/hooks/identity", "mint"},
		{[]string{"dgo", "status"}, "dgo-extend/hooks/state", "status"},
		{[]string{"dgo"}, "dgo-extend/hooks/state", ""},
		{[]string{"dgo", "link", "status"}, "dgo-extend/hooks/link", "status"},
		{[]string{"dgo-extend", "status"}, "dgo-extend/hooks/link", "status"},
		{[]string{"older", "go"}, "taker/hooks/go", ""}, // alias now beats another app's former one
	} {
		inv, err := plan(root, c.args, "linux")
		if err != nil {
			t.Errorf("dgo %s: %v", strings.Join(c.args, " "), err)
			continue
		}
		got := filepath.ToSlash(strings.Join(inv.argv, " "))
		if !strings.Contains(got, c.hook) || (c.rest != "" && !strings.HasSuffix(got, " "+c.rest)) {
			t.Errorf("dgo %s ran %q (%s), want %s %s", strings.Join(c.args, " "), got, inv.why, c.hook, c.rest)
		}
	}
}

// The real checkout: dgo-extend answers to `link`, and to `dgo` only as its former alias.
func TestDgoExtendIsLink(t *testing.T) {
	wd, _ := os.Getwd()
	root, err := findRoot(wd)
	if err != nil {
		t.Skip("not inside the checkout")
	}
	if aid, _ := appOf(root, "link"); aid != "dgo-extend" {
		t.Errorf("dgo link resolves to %q, want dgo-extend", aid)
	}
	aid, dir := appOf(root, "dgo")
	if aid != "dgo-extend" || cliAlias(dir) != "link" || cliFallback(dir, "dgo") != "state" || cliFallback(dir, "link") != "link" {
		t.Errorf("«dgo dgo» resolves to %q (alias %q, fallbacks %q/%q), want dgo-extend's former alias with state",
			aid, cliAlias(dir), cliFallback(dir, "dgo"), cliFallback(dir, "link"))
	}
}
