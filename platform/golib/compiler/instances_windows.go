//go:build windows

package compiler

// instancesLock is nothing on Windows, as reconcile._state_lock is: it imports fcntl, which Windows has not, and
// then «stops nothing and SAYS nothing» — no data/.locks is made, so none is made here either.
func instancesLock(string) func() { return func() {} }

// handBackInstance is nothing on Windows: instances._write hands back only where os.geteuid exists.
func handBackInstance(string, string, string, bool) {}
