//go:build linux

package machine

import "syscall"

// dieWithParent: the unpacker is killed when this process is (Android's destroyForcibly is a SIGKILL, which no
// handler here sees) — never left writing gigabytes into a .part nobody will name.
func dieWithParent() *syscall.SysProcAttr {
	return &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
}
