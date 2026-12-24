//go:build !unix

package run

import "os/exec"

// Windows keeps no unix mode on a folder: the folder's own rights are the profile's.
const privateDir = false

func own(*exec.Cmd)           {}
func terminate(cmd *exec.Cmd) { _ = cmd.Process.Kill() }
func kill(cmd *exec.Cmd)      { _ = cmd.Process.Kill() }
