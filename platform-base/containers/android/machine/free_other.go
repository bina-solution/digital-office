//go:build !unix

package machine

import "errors"

// Free is the phone's question: off a Unix it is not asked, and saying so is a failure, not a guess.
func Free(string) (int64, error) {
	return 0, errors.New("free room is read on a Unix only")
}
