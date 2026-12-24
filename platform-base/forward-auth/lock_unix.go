//go:build !windows

package main

import (
	"os"
	"syscall"
)

// lockFile blocks until this process holds the exclusive flock(2) on f; unlockFile lets it go. Every file two
// processes of forward-auth write (the service, and a command run beside it) is held this way.
func lockFile(f *os.File) error { return syscall.Flock(int(f.Fd()), syscall.LOCK_EX) }

func unlockFile(f *os.File) { _ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN) }

// ownFile answers whether the file is this process's own user's.
func ownFile(fi os.FileInfo) bool {
	st, ok := fi.Sys().(*syscall.Stat_t)
	return !ok || int(st.Uid) == os.Geteuid()
}
