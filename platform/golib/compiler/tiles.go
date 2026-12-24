package compiler

// ── the tiles of linked offices, for a core that compiles nothing ───────────────────────────────────

import (
	"errors"

	"github.com/bina-solution/digital-office/platform/golib/yamlish"
)

// RemoteTiles is the console's tiles for a `remote:` block handed over as JSON: planRemote accepts it and
// moduleEntries draws it, exactly as a render writes them into the registry. The phone's core has no render to
// put a linked office's catalog through — nothing compiles on a phone — and a second drawing of the same tiles
// would drift from this one (DGO-4040). The answer is a JSON list of tiles, and what the plan refused, in words;
// a refusal costs its own app or office, never the others'.
func RemoteTiles(repo string, block []byte) (tiles []byte, refused []string, err error) {
	v, err := yamlish.LoadJSON(string(block))
	if err != nil {
		return nil, nil, err
	}
	list, ok := v.([]any)
	if !ok {
		return nil, nil, errors.New("the remote block is not a list of offices")
	}
	cat, err := LoadCatalog(repo)
	if err != nil {
		return nil, nil, err
	}
	served, refused, err := planRemote(repo, "remote", list)
	if err != nil {
		return nil, nil, err
	}
	return []byte(yamlish.UnicodeJSON(orEmptyList(moduleEntries(served, cat)))), refused, nil
}
