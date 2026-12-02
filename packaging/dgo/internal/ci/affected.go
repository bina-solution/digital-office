// Package ci is the office's CI decided natively (DGO-2582): which apps a change touches, so that only what changed
// — and what depends on it — runs, and everything runs whenever that cannot be proven.
//
// THE RULE IS FAIL-CLOSED. Every mature selector over-selects when it cannot prove a change is independent (Bazel's
// tools fall back to a full run when a build file changes, GN's analyzer answers "all" for its root files, Turborepo
// counts every package changed on a clone too shallow to tell): a path is an app's only when it sits in that app's
// folder; a path known to be read by nothing runs nothing; EVERY other path — the chassis (platform-base/), the
// compiler, the scripts, the workflows, a new top-level folder — is the core's, and the core's change runs everything.
// So the cost of a mistake here is a run too many, never a red that nobody ran (context/private/research/תקן CI לליבה
// וליישומים/affected-only-ci.md). A git that cannot answer is the same: everything runs.
//
// THE BASE is what the change is measured from, and it must be a PROVEN tree: the line's green ref
// (refs/green/dgo-stable, moved only forward by gates-hosted), or a commit the caller names (CI names the green it
// fetched). What differs from a proven tree is selected; what is identical to it was proven there — so the green
// need not be an ancestor of HEAD: a branch behind it differs from it by the line's newer work, which is selected too
// (and past 400 paths, everything runs). Never a merge-base, which nobody proved (and which IS HEAD on a branch the
// line already took: an empty diff, nothing run — the second reader, 2026-11-25), and never the previous push: a
// cancelled or replaced run would take its changes with it. No green: everything runs.
package ci

import (
	"bytes"
	"errors"
	"fmt"
	"os/exec"
	"sort"
	"strings"
)

// Inert are the folders no APP's suite reads: research and reports are prose, issues are defect records. A path
// under one of them runs no app's suites — which is all this package answers. The core's own gates are another
// matter: issue-file-lint and compile-lint read issues/, and the gates' fast lane runs on every push whatever this
// says; a planner of the core's units (ci-wheel.yaml wci-201) must not read "inert" as "nothing at all".
var Inert = []string{"context/private/research/", "context/private/reports/", "issues/"}

// AppsRoot is the folder whose children are the apps a change can be narrowed to (layer 3). platform-base/ holds the
// chassis — every app's tests import its modules (link_identity, signin, flowpub) — so it is the core's.
const AppsRoot = "apps/"

// MaxFiles is how many changed paths a narrowed answer is trusted for; past it, everything runs (a merge of the line,
// a rename sweep: the selection would be most of the office anyway, and one missed edge is a missed red).
const MaxFiles = 400

// Affected is the answer: what changed between Base and Head, and what must therefore run.
type Affected struct {
	Base     string            `json:"base"`              // the commit measured from ("" when there is none)
	BaseFrom string            `json:"base_from"`         // green, given, missing, empty, none
	Head     string            `json:"head"`              // the commit measured
	Files    int               `json:"files"`             // how many paths changed
	All      bool              `json:"all"`               // everything runs
	Reason   string            `json:"reason"`            // why All, or why this set
	Core     []string          `json:"core,omitempty"`    // the first core paths that changed (at most 20)
	Apps     []string          `json:"apps"`              // the apps whose suites run, sorted (all of them when All)
	Because  map[string]string `json:"because,omitempty"` // app → why it is in the set
	Inert    int               `json:"inert_files"`       // changed paths that run nothing
}

// Git runs git in the checkout: stdout, or an error that wraps git's *exec.ExitError (so "no match" can be told from
// a failure) and carries its own words.
type Git func(args ...string) ([]byte, error)

// RealGit is git(1) in root.
func RealGit(root string) Git {
	return func(args ...string) ([]byte, error) {
		cmd := exec.Command("git", append([]string{"-C", root}, args...)...)
		var stderr bytes.Buffer
		cmd.Stderr = &stderr
		out, err := cmd.Output()
		if err != nil {
			return out, fmt.Errorf("git %s: %w %s", strings.Join(args, " "), err, strings.TrimSpace(stderr.String()))
		}
		return out, nil
	}
}

// exitCode is git's exit status in err, -1 when err is not one.
func exitCode(err error) int {
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		return ee.ExitCode()
	}
	return -1
}

// Base picks what HEAD is measured from: the commit given, or (given "auto") the green ref — the fetched one first —
// or none. A given base this checkout does not have (a clone too shallow, a ref not fetched) is "missing"; an empty
// one (CI's "$green" when no green could be fetched) is "empty" — never a local ref a self-hosted workspace kept from
// an earlier job, never auto. Each of the three runs everything.
func Base(git Git, given string) (sha, from string) {
	switch given {
	case "":
		return "", "empty"
	case "auto":
	default:
		if out, err := git("rev-parse", "--verify", "-q", given+"^{commit}"); err == nil {
			return strings.TrimSpace(string(out)), "given"
		}
		return "", "missing"
	}
	for _, green := range []string{"refs/remotes/origin/green/dgo-stable", "refs/green/dgo-stable"} {
		if out, err := git("rev-parse", "--verify", "-q", green+"^{commit}"); err == nil {
			return strings.TrimSpace(string(out)), "green"
		}
	}
	return "", "none"
}

// nulList splits git's -z output.
func nulList(out []byte) []string {
	var paths []string
	for _, p := range bytes.Split(out, []byte{0}) {
		if len(p) > 0 {
			paths = append(paths, string(p))
		}
	}
	return paths
}

// Changed is every path that differs between base and head — both sides of a rename (--no-renames lists the old path
// deleted and the new one added).
func Changed(git Git, base, head string) ([]string, error) {
	// the flags say what a user's config could otherwise change: colour, paths relative to a subfolder
	out, err := git("diff", "--name-only", "--no-renames", "--no-color", "--no-relative", "-z", base, head)
	if err != nil {
		return nil, err
	}
	return nulList(out), nil
}

// AppsAt is every app at a commit: apps/<id>/app.json tracked, sorted.
func AppsAt(git Git, rev string) ([]string, error) {
	out, err := git("ls-tree", "-r", "-z", "--name-only", rev, "--", AppsRoot)
	if err != nil {
		return nil, err
	}
	var ids []string
	for _, f := range nulList(out) {
		if id, name, ok := strings.Cut(strings.TrimPrefix(f, AppsRoot), "/"); ok && name == "app.json" {
			ids = append(ids, id)
		}
	}
	sort.Strings(ids)
	return ids, nil
}

// Classify is what one changed path means: the app it belongs to, or inert, or the core ("", false).
func Classify(p string, isApp func(id string) bool) (app string, inert bool) {
	for _, dir := range Inert {
		if strings.HasPrefix(p, dir) {
			return "", true
		}
	}
	if rest, ok := strings.CutPrefix(p, AppsRoot); ok {
		if id, _, deeper := strings.Cut(rest, "/"); deeper && id != "" && isApp(id) {
			return id, false
		}
	}
	return "", false
}

// Compute answers for HEAD against base (from Base), reading only git.
func Compute(git Git, base, from string) (*Affected, error) {
	headOut, err := git("rev-parse", "HEAD")
	if err != nil {
		return nil, err
	}
	a := &Affected{Base: base, BaseFrom: from, Head: strings.TrimSpace(string(headOut)), Apps: []string{}}
	apps, err := AppsAt(git, a.Head)
	if err != nil {
		return nil, err
	}
	all := func(reason string) (*Affected, error) {
		a.All, a.Reason, a.Apps, a.Because = true, reason, append([]string{}, apps...), nil
		return a, nil
	}
	switch {
	case base == "" && from == "missing":
		return all("the base given is not a commit in this checkout")
	case base == "" && from == "empty":
		return all("no base was given (no green could be fetched): nothing to measure from")
	case base == "":
		return all("nothing to measure from: no green ref of dgo-stable here")
	}
	changed, err := Changed(git, base, a.Head)
	if err != nil {
		return all("git could not say what changed (" + err.Error() + ")")
	}
	a.Files = len(changed)
	if len(changed) > MaxFiles {
		return all(fmt.Sprintf("%d paths changed, past the %d a narrowed answer is trusted for", len(changed), MaxFiles))
	}
	known := map[string]bool{}
	for _, id := range apps {
		known[id] = true
	}
	before, err := AppsAt(git, base)
	if err != nil {
		return all("git could not list the apps at the base (" + err.Error() + ")")
	}
	wasApp := map[string]bool{}
	for _, id := range before {
		wasApp[id] = true
	}
	direct := map[string]bool{}
	for _, p := range changed {
		app, inert := Classify(p, func(id string) bool { return known[id] || wasApp[id] })
		switch {
		case inert:
			a.Inert++
		case app != "":
			direct[app] = true
		default:
			if len(a.Core) < 20 {
				a.Core = append(a.Core, p)
			}
		}
	}
	if len(a.Core) > 0 {
		return all(fmt.Sprintf("the core changed (%s%s): every app runs", a.Core[0], more(len(a.Core))))
	}
	a.Because = map[string]string{}
	if len(direct) > 0 {
		targets := map[string]bool{}
		for id := range known {
			targets[id] = true
		}
		for id := range wasApp {
			targets[id] = true
		}
		g, err := ReadGraph(git, a.Head, apps, targets)
		if err != nil {
			return all("git could not say which apps read which (" + err.Error() + ")")
		}
		a.Because = g.Closure(keys(direct), known)
	}
	for id := range a.Because {
		a.Apps = append(a.Apps, id)
	}
	sort.Strings(a.Apps)
	if len(a.Apps) == 0 {
		a.Reason = fmt.Sprintf("%d path(s) changed, none of them an app's or the core's: nothing runs", a.Files)
	} else {
		a.Reason = fmt.Sprintf("%d path(s) changed in %d app(s): %d app(s) run, their dependents included", a.Files, len(direct), len(a.Apps))
	}
	return a, nil
}

func keys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func more(n int) string {
	if n <= 1 {
		return ""
	}
	return fmt.Sprintf(" and %d more", n-1)
}
