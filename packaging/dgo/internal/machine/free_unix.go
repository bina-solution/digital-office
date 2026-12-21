//go:build unix

package machine

import "syscall"

// Free is the bytes free to this process where dir is (the app's own storage on a phone).
func Free(dir string) (int64, error) {
	var st syscall.Statfs_t
	if err := syscall.Statfs(dir, &st); err != nil {
		return 0, err
	}
	return int64(st.Bavail) * int64(st.Bsize), nil
}
