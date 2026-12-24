package compiler

import (
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"testing"
	"time"
)

// listNames lists a directory's entries, sorted — what the generations folder holds, staging copies included.
func listNames(t *testing.T, dir string) []string {
	t.Helper()
	des, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	var out []string
	for _, d := range des {
		out = append(out, d.Name())
	}
	sort.Strings(out)
	return out
}

// TestACopyThatDiesLeavesNoGeneration: DGO-2617. The copy into a generation died part way (C: returned EIO)
// and left a numbered folder holding part of .generated/, which rollback and the undo hint took as whole.
// Now nothing numbered is left, nor the staging copy; the error still ends the render; and a staging copy
// a killed render left is no generation, and goes at the next archive, which takes the same number.
func TestACopyThatDiesLeavesNoGeneration(t *testing.T) {
	gen := filepath.Join(t.TempDir(), ".generated")
	gens := filepath.Join(gen, "generations")
	if err := os.MkdirAll(filepath.Join(gen, "registry"), 0o777); err != nil {
		t.Fatal(err)
	}
	for f, body := range map[string]string{"compose.yml": "include: []\n", "registry/office.apps.json": "{}\n"} {
		if err := os.WriteFile(filepath.Join(gen, f), []byte(body), 0o666); err != nil {
			t.Fatal(err)
		}
	}
	if err := archiveGeneration(gen); err != nil {
		t.Fatal(err)
	}
	// a link to nothing: copy2 follows it, as shutil.copy2 does, and fails
	if err := os.Symlink(filepath.Join(gen, "nowhere"), filepath.Join(gen, "zz-dangling")); err != nil {
		t.Skip("no symlinks here:", err)
	}
	if err := archiveGeneration(gen); err == nil {
		t.Fatal("a copy that failed did not end the render")
	}
	if got := listNames(t, gens); !reflect.DeepEqual(got, []string{"0001"}) {
		t.Fatalf("a partial copy was left behind: %v", got)
	}
	os.Remove(filepath.Join(gen, "zz-dangling"))

	left := filepath.Join(gens, ".0002.999999.partial")  // a killed render's: an hour old and more
	other := filepath.Join(gens, ".0002.999998.partial") // a render's beside this one (renders take no lock)
	for _, d := range []string{left, other} {
		if err := os.MkdirAll(filepath.Join(d, "registry"), 0o777); err != nil {
			t.Fatal(err)
		}
	}
	old := time.Now().Add(-2 * time.Hour)
	if err := os.Chtimes(left, old, old); err != nil {
		t.Fatal(err)
	}
	if got := generationDirs(gens); !reflect.DeepEqual(got, []string{"0001"}) {
		t.Fatalf("a staging copy was counted as a generation: %v", got)
	}
	if err := archiveGeneration(gen); err != nil {
		t.Fatal(err)
	}
	if got := listNames(t, gens); !reflect.DeepEqual(got, []string{".0002.999998.partial", "0001", "0002"}) {
		t.Fatalf("after the next archive (the killed render's copy gone, the fresh one kept): %v", got)
	}
	if b, err := os.ReadFile(filepath.Join(gens, "0002", "registry", "office.apps.json")); err != nil || string(b) != "{}\n" {
		t.Fatalf("the new generation is not whole: %q %v", b, err)
	}

	// a container restarts on the same pid: a fresh staging copy under this pid and number is a dead render's
	mine := filepath.Join(gens, fmt.Sprintf(".0003.%d.partial", os.Getpid()))
	if err := os.MkdirAll(filepath.Join(mine, "registry"), 0o777); err != nil {
		t.Fatal(err)
	}
	if err := archiveGeneration(gen); err != nil {
		t.Fatalf("a dead render's copy on this pid stopped the archive: %v", err)
	}
	if _, err := os.Stat(mine); err == nil {
		t.Fatal("the dead render's copy on this pid is still there")
	}
}
