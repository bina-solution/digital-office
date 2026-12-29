//go:build !linux

package machine

import "syscall"

// dieWithParent: only Linux (and Android) can ask it; elsewhere the unpacker ends on its stdin's close.
func dieWithParent() *syscall.SysProcAttr { return nil }
