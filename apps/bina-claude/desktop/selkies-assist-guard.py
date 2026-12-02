#!/usr/bin/env python3
"""selkies-assist-guard.py — the phone keyboard's field forgets a word only together with the word (DGO-575, msg 2508).

The owner, msg 2508: characters he did not type keep coming in, «in Claude Desktop too». Selkies 2.1.0 (the base
image's) types from a hidden field, #keyboard-input-assist: `_handleMobileInput` sends the difference between what it
typed (`_assistTyped`) and the field's value, and empties the field once no word is being composed. On a focus change
`_assistFocusChange` forgets what it typed — but not the field. Focus that leaves in the middle of a word without the
browser ending the composition leaves «71» in the field and nothing remembered, so the next key is read as «712»
typed from nothing, and the remote gets «71712» (test_selkies_assist.mjs, case 3, on the bundle's own methods).

The guard: `_assistFocusChange` calls the bundle's own `_resetAssist()` (which empties the field and `_assistTyped`)
where it emptied `_assistTyped` alone. One change, in every copy of selkies-core under /usr/share/selkies: the base's
init-nginx deletes web/ and copies the dashboard back at every start, so the dashboards' copies are the ones that count.

Pinned: a copy whose sha256 is not the selkies 2.1.0 bundle this was read on fails the build, so a new base image is
read again before it is patched. Run by Dockerfile.desktop; then test_selkies_assist.mjs runs on the patched bundle.

    python3 selkies-assist-guard.py [/usr/share/selkies]
"""
import hashlib
import pathlib
import sys

ORIGINAL = "866a4ddf63c8f65e136b244ef9b8d33242c8d0cf6a5f728267707642f30330af"   # selkies 2.1.0's selkies-core
GUARDED = "601a284fa5af31a2c89bc369bd413f6cd84ecc048303d55e85d54c0238e876e7"    # the same with the guard
FORGETS = "_assistFocusChange(){this._assistComposing&&(this._assistComposing=!1,this.isComposing=!1),this._assistTyped=``}"
GUARD = "_assistFocusChange(){this._assistComposing&&(this._assistComposing=!1,this.isComposing=!1),this._resetAssist()}"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def guard(path: pathlib.Path) -> str:
    """Guard one copy; what was done, in a word. Anything but the pinned bundle stops with a reason, unchanged."""
    data = path.read_bytes()
    if sha(data) == GUARDED:
        return "already"
    if sha(data) != ORIGINAL:
        raise SystemExit(f"[selkies-guard] {path}: sha256 {sha(data)[:12]}… is not the selkies 2.1.0 bundle "
                         f"{ORIGINAL[:12]}… — the base image changed: read _assistFocusChange there, then re-pin")
    text = data.decode("utf-8")
    if text.count(FORGETS) != 1:
        raise SystemExit(f"[selkies-guard] {path}: _assistFocusChange is not where it was read")
    out = text.replace(FORGETS, GUARD).encode("utf-8")
    if sha(out) != GUARDED:
        raise SystemExit(f"[selkies-guard] {path}: the guarded bundle is not the one pinned ({sha(out)[:12]}…)")
    path.write_bytes(out)                       # in place: the file keeps its owner and mode
    return "guarded"


def main(root: str) -> int:
    copies = sorted(pathlib.Path(root).rglob("selkies-core*.js"))
    if not copies:
        raise SystemExit(f"[selkies-guard] no selkies-core under {root}")
    for path in copies:
        print(f"[selkies-guard] {guard(path)}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/usr/share/selkies"))
