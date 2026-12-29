// Package machine is `dgo be-child machine`: the phone's office machine brought into the app's own storage
// (DGO-3613) — its list read and held to the SHA-256 the APK carries, every piece it names fetched with a
// resume where a fetch was cut (Range) and held to its own SHA-256, what an earlier list left swept away, the
// pieces unpacked through the APK's own zstd (libzstd-cli.so: it reads .xz) into the disk's .part, and the
// machine's AVF kernel and initrd fetched the same way. It was ~550 lines of Java in Guest.java; the app keeps
// only what Android alone can do: the network. Every connection goes out through the app's loopback CONNECT
// proxy, whose sockets Android binds to an unmetered network (never the owner's data plan) — so TLS stays end
// to end here, and the proxy refuses once the network is metered. Why it could not is a refusal of DGO-3611's
// codes (serve.Refused*), the same line the app writes to run/machine-refused.
package machine

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
)

const (
	// About is what a machine to fetch is said to be before its list is read (the list itself is at most MaxList).
	About = 2 << 30
	// MaxList is the largest list read; MaxPiece the largest piece a list may name; MaxPieces how many.
	MaxList   = 1 << 20
	MaxPiece  = 1 << 30
	MaxPieces = 4096
)

// Piece is one piece of the machine's .xz, or its kernel or initrd: its SHA-256, which is its name, and its size.
type Piece struct {
	SHA  string `json:"sha256"`
	Size int64  `json:"size"`
}

// Boot is the machine's AVF kernel (a raw arm64 Image) and initrd (DGO-1328).
type Boot struct {
	Kernel Piece `json:"kernel"`
	Initrd Piece `json:"initrd"`
}

// List is the machine's list: its pieces in order and their total, and its kernel and initrd, or nil (a
// machine made before them boots under QEMU alone).
type List struct {
	Version int     `json:"version"`
	Total   int64   `json:"total"`
	Pieces  []Piece `json:"pieces"`
	Boot    *Boot   `json:"boot,omitempty"`
}

var hex64 = regexp.MustCompile(`^[0-9a-f]{64}$`)

// ParseList reads {"version": 1, "total": <bytes>, "pieces": [{"sha256": "<hex>", "size": <bytes>}, …],
// "boot": {"kernel": {…}, "initrd": {…}}}: every piece named by 64 hex characters, its size above 0 and at
// most MaxPiece, the sizes adding up to the total; "boot" is optional.
func ParseList(raw []byte) (List, error) {
	var l List
	if err := json.Unmarshal(raw, &l); err != nil {
		return List{}, fmt.Errorf("the machine's list does not read: %v", err)
	}
	if l.Version != 1 {
		return List{}, fmt.Errorf("the machine's list is of version %d", l.Version)
	}
	if len(l.Pieces) == 0 || len(l.Pieces) > MaxPieces {
		return List{}, fmt.Errorf("the machine's list names %d pieces", len(l.Pieces))
	}
	var sum int64
	for i, p := range l.Pieces {
		if err := p.check(fmt.Sprintf("a piece %d", i)); err != nil {
			return List{}, err
		}
		sum += p.Size
	}
	if sum != l.Total {
		return List{}, errors.New("the machine's pieces do not add up to its total")
	}
	if l.Boot != nil {
		if err := l.Boot.Kernel.check("its kernel"); err != nil {
			return List{}, err
		}
		if err := l.Boot.Initrd.check("its initrd"); err != nil {
			return List{}, err
		}
	}
	return l, nil
}

func (p Piece) check(what string) error {
	if !hex64.MatchString(p.SHA) || p.Size <= 0 || p.Size > MaxPiece {
		return fmt.Errorf("the machine's list holds %s that is no piece", what)
	}
	return nil
}

// sumOf is the SHA-256 of raw, in hex.
func sumOf(raw []byte) string {
	s := sha256.Sum256(raw)
	return hex.EncodeToString(s[:])
}

// fileSum is a file's SHA-256 in hex, or "" if it cannot be read.
func fileSum(path string) string {
	f, err := os.Open(path)
	if err != nil {
		return ""
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return ""
	}
	return hex.EncodeToString(h.Sum(nil))
}

// size is a file's length, or -1 when it is not there.
func size(path string) int64 {
	st, err := os.Stat(path)
	if err != nil || !st.Mode().IsRegular() {
		return -1
	}
	return st.Size()
}

// cached is the list kept from an earlier fetch, if it is there and still hashes to sha.
func cached(kept, sha string) (List, bool) {
	raw, err := os.ReadFile(kept)
	if err != nil || sumOf(raw) != sha {
		return List{}, false
	}
	l, err := ParseList(raw)
	return l, err == nil
}

// sweep removes from dir what an earlier list left that this one does not name (an update's new machine).
func sweep(dir string, l List, kept string) {
	keep := map[string]bool{filepath.Base(kept): true}
	for _, p := range l.Pieces {
		keep[p.SHA] = true
		keep[p.SHA+".part"] = true
	}
	all, _ := os.ReadDir(dir)
	for _, e := range all {
		if !keep[e.Name()] {
			os.RemoveAll(filepath.Join(dir, e.Name()))
		}
	}
}

// writeFile places raw at path through a .part and a rename, synced when sync says so.
func writeFile(path string, raw []byte, sync bool) error {
	part := path + ".part"
	f, err := os.OpenFile(part, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600)
	if err != nil {
		return err
	}
	if _, err = f.Write(raw); err == nil && sync {
		err = f.Sync()
	}
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		os.Remove(part)
		return err
	}
	return os.Rename(part, path)
}
