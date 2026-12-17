#!/usr/bin/env python3
"""test_forbidden_word — the word the owner forbade stays in no tracked file (DGO-2046).
    python3 scripts/test_forbidden_word.py
The owner, 2026-11-19: stop using the old Hebrew name of «מסמכים שלי», and delete it from every place — a full scan.
43f081cda removed it everywhere; nine days later it came back in a plan's text (v040.yaml, 2026-11-28), because
nothing held it. Written here only as its code points, so this file does not hold it either; INDOX's fixtures keep it
as JSON \\u escapes (a supplier prints it), which a plain search does not match.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")          # it prints Hebrew: a Windows console would die on it (G10)
ROOT = Path(__file__).resolve().parents[1]
WORD = "".join(map(chr, (0x05E4, 0x05E0, 0x05E7, 0x05E1)))


def main() -> int:
    p = subprocess.run(["git", "grep", "-n", "-I", WORD, "--", "."], cwd=ROOT, capture_output=True, text=True)
    hits = [line for line in p.stdout.splitlines() if line]
    if hits:
        print("FAIL: the word the owner forbade (DGO-2046) is back in %d line(s):" % len(hits))
        for line in hits[:20]:
            print("  " + line.split(":", 2)[0] + ":" + line.split(":", 2)[1])
        return 1
    print("test_forbidden_word: the word the owner forbade is in no tracked file")
    return 0


if __name__ == "__main__":
    sys.exit(main())
