"""What a test process reads of the checkout (DGO-2582, plans/ci-wheel.yaml wci-204) — loaded by Python itself when this
folder is first on PYTHONPATH, and silent unless DGO_CI_TRACE names where to write.

G72 (scripts/refactor/plane-tests-lint.py) puts this folder first on a test's PYTHONPATH and DGO_CI_TRACE in its
environment when it is asked to record (G72_TRACE_DIR). Every interpreter of the test — the test's own and every
Python child that inherits the environment — then writes, at exit, $DGO_CI_TRACE.<pid>.json: each path it opened, each
folder it listed (os.listdir, os.scandir) and each pattern it globbed, by Python's own audit events, and the file of
every module it imported. G72 turns those into the test's inputs; a test is then run again only when one of them
changed. A process that dies without exit handlers (os._exit, a kill) writes nothing — and a test with no trace is one
the record does not hold: it runs.

Python's site module imports the FIRST sitecustomize on the path, so this one shadows the system's (Debian's carries
apport's hook, which no test needs); it imports nothing of the checkout and changes nothing a test sees.
"""
import atexit
import json
import os
import sys

_OUT = os.environ.get("DGO_CI_TRACE")
if _OUT:
    _seen = {}

    def _hook(event, args):
        if event in ("open", "os.listdir", "os.scandir", "glob.glob"):
            p = args[0] if args else None
            if p is None or isinstance(p, int):  # a descriptor: what it names was opened (and seen) before
                return
            try:
                p = os.fsdecode(p)
            except Exception:
                return
            _seen.setdefault(p if event == "glob.glob" else os.path.abspath(p), event)

    sys.addaudithook(_hook)

    def _dump():
        modules = sorted({os.path.abspath(m.__file__) for m in list(sys.modules.values())
                          if isinstance(getattr(m, "__file__", None), str)})
        try:
            with open(f"{_OUT}.{os.getpid()}.json", "w", encoding="utf-8") as f:
                json.dump({"argv": sys.argv, "cwd": os.getcwd(), "seen": _seen, "modules": modules}, f)
        except Exception:
            pass

    atexit.register(_dump)
