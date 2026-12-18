#!/usr/bin/env python3
"""overlay.py <file> — an OVERLAYS file as compose is given it: without the services this office does not compile.

scripts/lib.sh compose_args calls it for each OVERLAYS file and passes on the path it prints — the file itself when
nothing is dropped or anything goes wrong (reconcile.overlay_for_compiled, DGO-3520). Not a verb of reconcile.py: its
argparse is mirrored by the native compiler (packaging/dgo/internal/compiler/args.go), and this is the shell's helper.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main(argv) -> int:
    if len(argv) != 1 or not argv[0]:
        print("usage: overlay.py <file>", file=sys.stderr)
        return 2
    try:
        import reconcile
        print(reconcile.overlay_for_compiled(argv[0]))
    except Exception:            # never a reason for compose to lose the overlay: the file as it is
        print(argv[0])
        return 0
    reconcile.hand_back()        # a root `dgo run` (the Mac's engine, sudo) leaves the copy the owner's (DGO-121)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
