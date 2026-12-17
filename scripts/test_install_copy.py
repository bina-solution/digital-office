#!/usr/bin/env python3
"""test_install_copy — the installer the site serves is packaging/install.sh, byte for byte.

    python3 scripts/test_install_copy.py

packaging/install.sh is the source («Served at https://digital-office.co.il/install.sh (a copy of this file)»); the
site's tree carries that copy at digital-office/website/site/install.sh. They were kept equal by hand — changed
together in one commit (146ca6c2e) — and held by nothing: G110 reads apps/ and platform-base/ only. A fix to the
source that misses the copy would reach no stranger, since the copy is what `curl … | bash` runs. Found by the
Shabbat run's census of identical files (2026-12-12, cell 9.6).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packaging" / "install.sh"
SERVED = ROOT / "digital-office" / "website" / "site" / "install.sh"


def main() -> int:
    if not SOURCE.is_file() or not SERVED.is_file():
        print(f"FAIL: a side is missing — {SOURCE.relative_to(ROOT)}: {SOURCE.is_file()}, "
              f"{SERVED.relative_to(ROOT)}: {SERVED.is_file()}")
        return 1
    if SOURCE.read_bytes() != SERVED.read_bytes():
        print(f"FAIL: {SERVED.relative_to(ROOT)} is not {SOURCE.relative_to(ROOT)} — copy the source over it "
              f"(the site serves the copy; the source is where the installer is written)")
        return 1
    print("test_install_copy: the served installer is the source")
    return 0


if __name__ == "__main__":
    sys.exit(main())
