//go:build !windows

package compiler

import (
	"os"
	"path/filepath"
)

// instancesLock is instances.sync's `with reconcile._state_lock()`: data/.locks/platform.state held (flock) while
// instances/ is written — the lock lockState takes, as Python's is the one its writers take.
func instancesLock(repo string) func() {
	return lockState(repo).release
}

// handBackInstance is the hand-back of instances._write: written by root into a checkout another user owns (the
// app-management container compiles as root), instances/ and the instance's folder — when this write made them —
// and the file go to the checkout's owner, so the owner's next sync may write them again.
func handBackInstance(repo, folder, name string, made bool) {
	if os.Geteuid() != 0 {
		return
	}
	uid, gid, ok := ownerOf(repo, false)
	if !ok || uid == 0 {
		return
	}
	paths := []string{filepath.Join(folder, name)}
	if made {
		paths = append([]string{filepath.Join(repo, instancesRoot), folder}, paths...)
	}
	for _, p := range paths {
		_ = os.Lchown(p, uid, gid)
	}
}
