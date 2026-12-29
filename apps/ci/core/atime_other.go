//go:build !linux

package ci

import (
	"os"
	"time"
)

// accessTime is not read here: the CI's runner is Linux, and elsewhere what a package declares (Extra) stands.
func accessTime(os.FileInfo) (time.Time, bool) { return time.Time{}, false }
