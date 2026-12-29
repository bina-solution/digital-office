package ci

import (
	"os"
	"syscall"
	"time"
)

// accessTime is a file's last read, as the kernel keeps it.
func accessTime(st os.FileInfo) (time.Time, bool) {
	s, ok := st.Sys().(*syscall.Stat_t)
	if !ok {
		return time.Time{}, false
	}
	return time.Unix(int64(s.Atim.Sec), int64(s.Atim.Nsec)), true
}
