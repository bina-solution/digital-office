#!/usr/bin/env python3
"""An input that cannot be READ is not an empty one (DGO-2618).

On the HP on 2026-11-26, while C: (drvfs) returned EIO under memory pressure, catalog.load_registry and
give.load_herd took the failing read as an empty registry and an empty herd: the link plan and the door's route
table shrank, and apps given to vps1 answered «no app is served under that name» between 200s (21:17–21:37Z).
Now an I/O error that is not «there is none» answers the last document read whole from that path; a MISSING
file is still empty, and so is bad content (a malformed registry, a herd file YAML refuses) — one bad commit
costs the floor, as give.load_herd's docstring wants.

    python3 apps/dgo-extend/tests/test_unreadable_inputs.py
"""
from __future__ import annotations

import errno
import importlib.util
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import catalog  # noqa: E402
import give  # noqa: E402

FAIL: list = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def eio(*_a, **_kw):
    raise OSError(errno.EIO, "Input/output error")


HERD = "offices:\n  vps1:\n    key: KEY-VPS\n  hp-laptop:\n    key: KEY-HP\n"


def main() -> int:
    d = Path(tempfile.mkdtemp(prefix="unreadable-"))
    real_read, real_stat = Path.read_text, Path.stat
    try:
        # ── the registry ──
        reg = catalog.registry_path(d)
        reg.write_text(json.dumps({"apps": [{"id": "telegram"}, {"id": "plane"}]}), encoding="utf-8")
        whole = catalog.load_registry(d)
        check(len(whole.get("apps") or []) == 2, "a registry read whole gives its apps")
        Path.read_text = eio
        try:
            got = catalog.load_registry(d)
        finally:
            Path.read_text = real_read
        check(got == whole, "an EIO on the registry answers the last registry read whole, not {} (%r)" % (got,))
        check(catalog.load_registry(d / "never") == {}, "a registry never read, missing, is still {}")
        reg.write_text("{not json", encoding="utf-8")
        check(catalog.load_registry(d) == {}, "a malformed registry is still {} (its content, not the read)")
        reg.unlink()
        check(catalog.load_registry(d) == {}, "a registry that is gone is {} — no apps is what the office has")

        # ── the herd file ──
        herd = d / "herd.yaml"
        herd.write_text(HERD, encoding="utf-8")
        good = give.load_herd(herd)
        check(set((good.get("offices") or {})) == {"vps1", "hp-laptop"}, "a herd file read whole gives its offices")
        give._cache["entry"] = (None, {})          # what a reader beside this one would see: no key to answer from
        Path.read_text = eio
        try:
            got = give.load_herd(herd)
        finally:
            Path.read_text = real_read
        check(got == good, "an EIO on reading the herd file answers its last good read, not {}")

        def stat_eio(self, *a, **kw):
            if self == herd:
                raise OSError(errno.EIO, "Input/output error")
            return real_stat(self, *a, **kw)

        Path.stat = stat_eio
        try:
            got = give.load_herd(herd)
        finally:
            Path.stat = real_stat
        check(got == good, "an EIO on the herd file's stat answers its last good read, not {}")
        check(give.load_herd(d / "none.yaml") == {}, "a herd file that is missing is still {}")
        bad = d / "bad.yaml"
        bad.write_text("offices: [\n", encoding="utf-8")
        check(give.load_herd(bad) == {}, "a herd file YAML refuses is still {} (a bad commit costs the floor)")

        # ── app._herd_doc, the tunnel's and the door's reader of the same file ──
        spec = importlib.util.spec_from_file_location("test_app_input", HERE / "test_app_input.py")
        tai = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tai)
        app = tai.load()
        app.HERD_FILE = d / "app-herd.yaml"
        app.HERD_FILE.write_text(HERD, encoding="utf-8")
        app._HERD_GOOD["doc"] = None
        first = app._herd_doc()
        check(set((first.get("offices") or {})) == {"vps1", "hp-laptop"}, "app._herd_doc reads the herd file whole")
        Path.read_text = eio
        try:
            got = app._herd_doc()
        finally:
            Path.read_text = real_read
        check(got == first, "an EIO under app._herd_doc answers its last good read, not {}")
        # parsed again only when its text changed (DGO-3605: 25 of the 36 s of /api/link/gives) — and at once when it did
        real_load, parses = app.yaml.safe_load, []
        app.yaml.safe_load = lambda t: parses.append(1) or real_load(t)
        try:
            app._herd_doc(), app._herd_doc()
            check(not parses, "an unchanged herd file is not parsed again")
            app.HERD_FILE.write_text(HERD.replace("hp-laptop", "hp-laptoq"), encoding="utf-8")
            check("hp-laptoq" in app._herd_doc()["offices"], "a changed one, of the same size and tick, is read at once")
            check(len(parses) == 1, "…and parsed once")
        finally:
            app.yaml.safe_load = real_load
        app.HERD_FILE.write_text("offices: [\n", encoding="utf-8")
        check(app._herd_doc() == {}, "a herd file YAML refuses is still {} under app._herd_doc")
        app.HERD_FILE.unlink()
        check(app._herd_doc() == {}, "a herd file that is gone is {} under app._herd_doc")
    finally:
        Path.read_text, Path.stat = real_read, real_stat
        shutil.rmtree(d, ignore_errors=True)
    print(f"\n{'FAILED: ' + str(len(FAIL)) if FAIL else 'all passed'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
