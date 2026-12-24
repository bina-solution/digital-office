//go:build windows

package main

import (
	"os"
	"syscall"
	"unsafe"
)

// kernel32.dll is loaded into every Go program on Windows, so naming it searches no directory a planted DLL could
// sit in (platform/golib/compiler/lock_windows.go's way).
var (
	kernel32     = syscall.NewLazyDLL("kernel32.dll")
	lockFileEx   = kernel32.NewProc("LockFileEx")
	unlockFileEx = kernel32.NewProc("UnlockFileEx")
)

// lockFile blocks until this process holds an exclusive lock on f's first byte; unlockFile lets it go. Windows
// releases it too when the handle is closed or the process ends.
func lockFile(f *os.File) error {
	const exclusive = 0x2 // LOCKFILE_EXCLUSIVE_LOCK
	var ol syscall.Overlapped
	if ok, _, err := lockFileEx.Call(f.Fd(), exclusive, 0, 1, 0, uintptr(unsafe.Pointer(&ol))); ok == 0 {
		return err
	}
	return nil
}

func unlockFile(f *os.File) {
	var ol syscall.Overlapped
	_, _, _ = unlockFileEx.Call(f.Fd(), 0, 1, 0, uintptr(unsafe.Pointer(&ol)))
}

// ownFile is true on Windows: a file there has no uid, and a replaced one takes its directory's inherited ACL.
func ownFile(os.FileInfo) bool { return true }
