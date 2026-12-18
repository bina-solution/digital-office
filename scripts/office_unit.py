#!/usr/bin/env python3
"""office_unit — the name this office's host timer takes, on a server that may run more than one office (DGO-3588).
    python3 scripts/office_unit.py <base> [--root DIR] [--unit-dir DIR]    → the unit's name, without .service

WHY. The host's timers had one name each (dgo-follow, dgo-follow-heal, dgo-progress, dgo-shabbat), and a run writes
them with ITS checkout. Two offices on one server share /etc/systemd/system, so the second office's whole-stack run
rewrote the first's units: the first then followed, and healed after a boot, as the second. Measured on Examplen's
server, 2026-12-17: dgo-follow and dgo-follow-heal name /root/digital-office, and Kol BaRama's run from
/root/kol-barama would have written itself into both (scripts/follow.sh install_timer, UNIT=dgo-follow).

THE RULE. `<base>` is this office's when the host has none, or its WorkingDirectory is this checkout, a checkout of
the SAME compose project (the old folder of a home move: scripts/home-move.sh runs the new one before it marks the
old, and pins the old project in the new .env), a folder that no longer holds a checkout, or none it names (as
before). Otherwise, beside another office's `<base>`, it is `<base>-<project>`, and an office that has that keeps it.
So an office that runs alone keeps every name it has, and its readers (follow status, home-move) ask here too.
"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNIT_DIR = Path("/etc/systemd/system")


def env_value(env: Path, key: str) -> str:
    """KEY's value as scripts/lib.sh _env_raw reads it: the FIRST line that starts `KEY=`, as written ("" when absent)."""
    try:
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].replace("\r", "")
    except OSError:
        pass
    return ""


def project(root: Path, environ: bool = True) -> str:
    """The compose project, as scripts/lib.sh office_project names it: COMPOSE_PROJECT_NAME (the environment, then
    .env), else the checkout's physical folder name as compose keeps it, else digital-office. Another checkout's is
    read from its own files alone (environ=False): this process's environment is this office's."""
    pn = (os.environ.get("COMPOSE_PROJECT_NAME", "") if environ else "") or env_value(root / ".env", "COMPOSE_PROJECT_NAME")
    if not pn:
        name = root.resolve().name.encode("utf-8", "surrogateescape").lower().decode("utf-8", "ignore")   # tr's bytes
        pn = re.sub(r"^[^a-z0-9]*", "", re.sub(r"[^a-z0-9_-]", "", name))
    return pn or "digital-office"


def working_dir(unit: Path):
    """The folder a unit runs in (its WorkingDirectory, `-` and doubled % undone), or None when it names none."""
    try:
        text = unit.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("WorkingDirectory="):
            return line.split("=", 1)[1].lstrip("-").replace("%%", "%") or None
    return None


def is_checkout(p: Path) -> bool:
    """A folder holds an office's checkout when it holds the library every entry of every release sources — whatever
    its command is called, so this names none (G127, dgo-caller-lint)."""
    return (p / "scripts" / "lib.sh").is_file()


def name(base: str, root: Path = ROOT, unit_dir: Path = UNIT_DIR) -> str:
    mine = project(root)
    own = f"{base}-{mine}"
    wd = working_dir(unit_dir / f"{base}.service")
    if wd is not None:
        there = Path(wd)
        try:
            if there.resolve() == root.resolve() or (is_checkout(there) and project(there, environ=False) == mine):
                return base                     # this office's: from this folder, or the one it is moving from
            if is_checkout(there):
                return own                      # another office's
        except OSError:
            return base
    # no unit, one that names no folder, or one whose folder holds no checkout any more: the name this office has
    return own if (unit_dir / f"{own}.service").exists() else base


def main(argv) -> int:
    ap = argparse.ArgumentParser(description="the name of this office's host unit for <base>")
    ap.add_argument("base")
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--unit-dir", type=Path, default=UNIT_DIR)
    a = ap.parse_args(argv)
    print(name(a.base, a.root, a.unit_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
