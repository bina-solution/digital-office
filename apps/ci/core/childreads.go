package ci

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// WHAT A TEST'S CHILD PROCESSES READ (DGO-3654). A Go test's action log holds what the Go process opened; what its
// children open — python on reconcile.py, bash on lib.sh — it cannot see, so those packages declared whole trees
// (Extra) and ran on every push: 73 of 73 pushes of 2026-12-22…27 ran the compiler's 20 minutes, a stylesheet's too.
//
// The file system does see it. Every tracked file and folder is given one old access time before the tests run
// (AgeReads); the kernel moves it when anyone reads the file or lists the folder, in any language; what no longer has
// that time was read (ReadsSince). Under relatime — the default — a read moves an access time older than the file's
// own change time, and setting it is such a change, so the first read always shows. Where reads do not show (noatime,
// a system whose stat this file does not read) AgeReads says so and Extra stands, whole.
//
// It can only say too much, never too little: anything else that reads the checkout meanwhile is counted as the
// children's. What it cannot see is a path ASKED for and not there, or a mode only looked at — GoAffected keeps those.
//
// Two ways to know a file with no read of it, both closed (the second reader): python loads a module from
// __pycache__ and only stats its source, so AgeReads removes the bytecode an earlier run left — what is written while
// watched came from a source read while watched; and git names every tracked file from its index, listing no folder,
// so a read of the index is recorded too, and then a file come or gone anywhere is one the child may have been told of.

// aged is the access time given: no real read has it.
var aged = time.Unix(900000159, 0) // 2000-01-01

// AgeReads gives every tracked file and folder of the checkout the old access time, or says why reads cannot be seen.
func AgeReads(root string, git Git) error {
	if err := readsShow(root); err != nil {
		return err
	}
	files, dirs, err := trackedTree(git)
	if err != nil {
		return err
	}
	for _, d := range dirs {
		if err := os.RemoveAll(filepath.Join(root, filepath.FromSlash(d), "__pycache__")); err != nil {
			return err
		}
	}
	index, err := indexFile(root, git)
	if err != nil {
		return err
	}
	for _, p := range append(files, dirs...) {
		full := filepath.Join(root, filepath.FromSlash(p))
		st, err := os.Lstat(full)
		if err != nil {
			return err
		}
		if st.Mode()&os.ModeSymlink != 0 { // its target is aged as itself; a change of the link is never content only
			continue
		}
		if err := os.Chtimes(full, aged, st.ModTime()); err != nil {
			return err
		}
	}
	st, err := os.Stat(index) // last: git reads it to answer the questions above
	if err != nil {
		return err
	}
	return os.Chtimes(index, aged, st.ModTime())
}

// indexFile is git's index of the checkout (a work tree has its own).
func indexFile(root string, git Git) (string, error) {
	out, err := git("rev-parse", "--git-path", "index")
	if err != nil {
		return "", err
	}
	p := strings.TrimSpace(string(out))
	if !filepath.IsAbs(p) {
		p = filepath.Join(root, p)
	}
	return p, nil
}

// ReadsSince is every tracked file read, and folder listed, since AgeReads, and whether git's index was read.
func ReadsSince(root string, git Git) (files, dirs []string, indexRead bool, err error) {
	index, err := indexFile(root, git)
	if err != nil {
		return nil, nil, false, err
	}
	st, err := os.Stat(index) // first: git reads it to answer the next question
	if err != nil {
		return nil, nil, false, err
	}
	at, ok := accessTime(st)
	indexRead = !ok || !at.Equal(aged)
	allFiles, allDirs, err := trackedTree(git)
	if err != nil {
		return nil, nil, false, err
	}
	read := func(ps []string) ([]string, error) {
		var out []string
		for _, p := range ps {
			st, err := os.Lstat(filepath.Join(root, filepath.FromSlash(p)))
			if err != nil { // gone while the tests ran: something had it in hand
				out = append(out, p)
				continue
			}
			if st.Mode()&os.ModeSymlink != 0 {
				continue
			}
			at, ok := accessTime(st)
			if !ok {
				return nil, errors.New("this system's stat gives no access time")
			}
			if !at.Equal(aged) {
				out = append(out, p)
			}
		}
		return out, nil
	}
	if files, err = read(allFiles); err != nil {
		return nil, nil, false, err
	}
	dirs, err = read(allDirs)
	return files, dirs, indexRead, err
}

// readsShow proves, on the checkout's own file system, that a child's read of a file and listing of a folder move the
// access time, and that nothing moves it by itself.
func readsShow(root string) error {
	dir, err := os.MkdirTemp(root, ".dgo-ci-reads-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	read, left := filepath.Join(dir, "read"), filepath.Join(dir, "left")
	for _, f := range []string{read, left} {
		if err := os.WriteFile(f, []byte("x\n"), 0o644); err != nil {
			return err
		}
	}
	for _, p := range []string{read, left, dir} {
		if err := os.Chtimes(p, aged, time.Now()); err != nil {
			return err
		}
	}
	if err := exec.Command("cat", read).Run(); err != nil {
		return err
	}
	if err := exec.Command("ls", dir).Run(); err != nil {
		return err
	}
	for p, want := range map[string]bool{read: true, dir: true, left: false} {
		st, err := os.Lstat(p)
		if err != nil {
			return err
		}
		at, ok := accessTime(st)
		if !ok {
			return errors.New("this system's stat gives no access time")
		}
		if !at.Equal(aged) != want {
			return fmt.Errorf("a read does not show in the access time here (%s)", filepath.Base(p))
		}
	}
	return nil
}

// trackedTree is every tracked file, and every folder that holds one ("." is the checkout's root).
func trackedTree(git Git) (files, dirs []string, err error) {
	out, err := git("ls-files", "-z", "--full-name", ":/")
	if err != nil {
		return nil, nil, err
	}
	seen := map[string]bool{".": true}
	for _, f := range nulList(out) {
		files = append(files, f)
		for d := f; ; {
			i := strings.LastIndexByte(d, '/')
			if i < 0 {
				break
			}
			d = d[:i]
			if seen[d] {
				break
			}
			seen[d] = true
		}
	}
	for d := range seen {
		dirs = append(dirs, d)
	}
	sort.Strings(files)
	sort.Strings(dirs)
	return files, dirs, nil
}

// AddChildReads puts what the children read into the record of each package that declares Extra, and marks it: from
// then on Extra asks only about what a read cannot show.
func (g *GoInputs) AddChildReads(files, dirs []string, indexRead bool) {
	if len(files) == 0 { // a child that read nothing at all is a watch that did not work
		return
	}
	for key, in := range g.Packages {
		if len(Extra[g.Module][key]) == 0 {
			continue
		}
		in.Files = uniq(append(append([]string{}, in.Files...), files...))
		in.Dirs = uniq(append(append([]string{}, in.Dirs...), dirs...))
		in.ChildrenSeen, in.IndexRead = true, indexRead
	}
}

// ChildPackages is the packages of module that declare Extra, as `go test` names them.
func ChildPackages(module string) []string {
	var out []string
	for key := range Extra[module] {
		out = append(out, goTestName(key))
	}
	sort.Strings(out)
	return out
}

// readsWouldShow is whether a change of p since the record's commit is one the recorded reads answer for: a plain
// file's content (a child that needs it reads it), or a test file come or gone (only a listing or git's index finds
// one: the listings are recorded, and with the index read this is not said). Any other file added, removed or changed in mode may be asked for by name: not answered.
func (d *unitDelta) readsWouldShow(p string, indexRead bool) bool {
	if d.content[p] {
		return true
	}
	if indexRead {
		return false
	}
	base := p[strings.LastIndexByte(p, '/')+1:]
	return strings.HasPrefix(base, "test_") || strings.HasSuffix(base, "_test.go")
}

// contentOnly is the paths whose content alone differs between two commits: a plain file on both sides, same mode.
func contentOnly(git Git, base, head string) (map[string]bool, error) {
	out, err := git("diff", "--raw", "--no-renames", "--no-color", "--no-relative", "--no-abbrev", "-z", base, head)
	if err != nil {
		return nil, err
	}
	got := map[string]bool{}
	parts := nulList(out)
	for i := 0; i+1 < len(parts); i += 2 { // ":<mode> <mode> <object> <object> <status>" then the path
		f := strings.Fields(strings.TrimPrefix(parts[i], ":"))
		if len(f) == 5 && f[4] == "M" && f[0] == f[1] && strings.HasPrefix(f[0], "100") {
			got[parts[i+1]] = true
		}
	}
	return got, nil
}
