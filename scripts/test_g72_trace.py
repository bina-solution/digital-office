#!/usr/bin/env python3
"""test_g72_trace.py — the tracer G72 records a test's inputs with (scripts/ci/trace/sitecustomize.py; DGO-2582,
plans/ci-wheel.yaml wci-204) sees what a test reads, and every way it could read something it does not see.

    python3 scripts/test_g72_trace.py

A real Python runs with the tracer first on its PYTHONPATH and DGO_CI_TRACE set, in a throwaway folder, and:
  * opens a file, lists a folder — the audit events the tracer was built on — and a folder listed after resolve() and
    is_dir() asked of it is still a listing;
  * asks whether files and folders are there (os.stat, os.access): "stat", "statdir", and "absent" for one that is not;
  * starts sh, a Python that inherits the tracer, Pythons that will not write into it (-I; -W x -I; -X x -E; an
    environment without DGO_CI_TRACE; another DGO_CI_TRACE), a shell through os.system, sh with a path the test set in its
    environment, sh after a preexec_fn, and sh after it set a path in os.environ: only the inheriting Python is
    "traced", and it writes a trace of its own; what the children were handed is noted;
  * forks a worker that leaves by os._exit (multiprocessing's): the worker writes its trace too;
  * and sees nothing else change: shutil still deletes a tree with its descriptor-relative functions.
Then: a process that becomes another Python (os.execv) keeps both programs' traces; a traced child that is killed
leaves its file saying it is not complete — and a child forked only to exec (a preexec_fn) leaves no such file.
"""
from __future__ import annotations

import json
import multiprocessing
import os
import pathlib
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
TRACER = REPO / "scripts" / "ci" / "trace"
fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        fails += 1
        for line in detail.splitlines()[-12:]:
            print("      | " + line)


def traced(tmp: pathlib.Path, code: str, timeout: int = 120) -> tuple[subprocess.CompletedProcess, dict]:
    """Runs `code` traced in `tmp`; its traces by file name."""
    out = tmp / "out"
    out.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("DGO_CI_TRACE", "PYTHONPATH")}
    env.update(PYTHONPATH=str(TRACER), DGO_CI_TRACE=str(out / "t"))
    p = subprocess.run([sys.executable, "-c", code], cwd=tmp, env=env, capture_output=True, text=True,
                       timeout=timeout)
    return p, {f.name: json.loads(f.read_text(encoding="utf-8")) for f in out.glob("t.*.json")}


def opened(traces: dict, path: pathlib.Path) -> bool:
    return any(t.get("seen", {}).get(str(path)) == "open" for t in traces.values())


FORK = "fork" in multiprocessing.get_all_start_methods()
CHILD = r"""
import multiprocessing, os, pathlib, shutil, subprocess, sys
open("present.txt", encoding="utf-8").read()
os.listdir("sub")
pathlib.Path("sub2").resolve(); assert os.path.isdir("sub2"); os.listdir("sub2")
assert pathlib.Path("asked.txt").exists() and not os.path.exists("missing.txt") and os.path.isdir("sub")
assert os.access("granted.txt", os.R_OK)
subprocess.run(["sh", "-c", "true"], check=True)
subprocess.run([sys.executable, "-c", "open('grandchild.txt', encoding='utf-8').read()"], check=True)
subprocess.run([sys.executable, "-I", "-c", "pass"], check=True)
subprocess.run([sys.executable, "-c", "pass"], env={k: v for k, v in os.environ.items() if k != "DGO_CI_TRACE"},
               check=True)  # (the rest of it stays: setup-python's interpreter starts only with its LD_LIBRARY_PATH)
os.system("true")
subprocess.run([sys.executable, "-W", "ignore", "-I", "-c", "pass"], check=True)
subprocess.run([sys.executable, "-X", "dev", "-E", "-c", "pass"], check=True)
subprocess.run([sys.executable, "-c", "pass"], env=dict(os.environ, DGO_CI_TRACE="/elsewhere/t"), check=True)
subprocess.run(["sh", "-c", "true"], env=dict(os.environ, WHERE="/the/checkout/bin"), check=True)
subprocess.run(["sh", "-c", "true"], preexec_fn=lambda: None, check=True)
os.environ["WHERE2"] = "/via/environ"
subprocess.run(["sh", "-c", "true"], check=True)

def work():
    open("forked.txt", encoding="utf-8").read()

if %(fork)r:
    p = multiprocessing.get_context("fork").Process(target=work)
    p.start(); p.join()
    assert p.exitcode == 0
os.makedirs("gone/deep")
shutil.rmtree("gone")
print("fd functions", shutil._use_fd_functions)
"""

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d).resolve()
    for name in ("present.txt", "asked.txt", "granted.txt", "grandchild.txt", "forked.txt"):
        (tmp / name).write_text("x\n", encoding="utf-8")
    (tmp / "sub").mkdir()
    (tmp / "sub2").mkdir()
    p, traces = traced(tmp, CHILD % {"fork": FORK})
    said = f"rc={p.returncode}\n{p.stdout}{p.stderr}"
    check("the traced test runs as it would without the tracer", p.returncode == 0, said)
    check("…shutil still deletes with its descriptor-relative functions (os.stat stays in os.supports_dir_fd)",
          sys.platform != "linux" or "fd functions True" in p.stdout, said)
    # the test's own process: it opened present.txt, and not forked.txt (the worker's copy of it did)
    own = next((t for t in traces.values() if str(tmp / "present.txt") in (t.get("seen") or {})
                and str(tmp / "forked.txt") not in (t.get("seen") or {})), {})
    seen = own.get("seen") or {}
    check("a file opened and a folder listed are seen — a folder listed after resolve() and is_dir() asked it too",
          seen.get(str(tmp / "present.txt")) == "open" and seen.get(str(tmp / "sub")) == "os.listdir"
          and seen.get(str(tmp / "sub2")) == "os.listdir", json.dumps(seen))
    check("existence asked: a file is \"stat\" (os.stat and os.access), a path that is not there \"absent\"",
          seen.get(str(tmp / "asked.txt")) == "stat" and seen.get(str(tmp / "granted.txt")) == "stat"
          and seen.get(str(tmp / "missing.txt")) == "absent", json.dumps(seen))
    spawned = [(os.path.basename(s["argv"][0]), s["argv"][1:2], s["traced"], s.get("env"))
               for s in own.get("spawned") or []]
    py = os.path.basename(sys.executable)
    check("every program started is noted, and only a Python that inherits this tracer is \"traced\"",
          spawned == [("sh", ["-c"], False, None), (py, ["-c"], True, None), (py, ["-I"], False, None),
                      (py, ["-c"], False, None), ("sh", ["-c"], False, None), (py, ["-W"], False, None),
                      (py, ["-X"], False, None), (py, ["-c"], False, ["/elsewhere/t"]),
                      ("sh", ["-c"], False, ["/the/checkout/bin"]), ("sh", ["-c"], False, None),
                      ("sh", ["-c"], False, ["/via/environ"])]
          and all(s["cwd"] == str(tmp) for s in own.get("spawned") or []), json.dumps(spawned))
    check("the inheriting Python wrote a trace of its own", opened(traces, tmp / "grandchild.txt"),
          json.dumps(list(traces)))
    check("a forked worker that leaves by os._exit wrote its trace too", not FORK or opened(traces, tmp / "forked.txt"),
          json.dumps({k: list(v.get("seen", {})) for k, v in traces.items()}))
    worker = [t for t in traces.values() if str(tmp / "forked.txt") in (t.get("seen") or {})]
    check("…and repeats none of the parent's starts (each would be counted again against the files left)",
          not FORK or (len(worker) == 1 and worker[0].get("spawned") == []), json.dumps([w.get("spawned") for w in worker]))
    check("every file is whole: no child (the preexec_fn's among them) left one «not complete»",
          traces and not any(t.get("incomplete") for t in traces.values()), json.dumps(list(traces)))

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d).resolve()
    for name in ("before.txt", "after.txt"):
        (tmp / name).write_text("x\n", encoding="utf-8")
    p, traces = traced(tmp, "import os, sys\nopen('before.txt', encoding='utf-8').read()\n"
                            "os.execv(sys.executable, [sys.executable, '-c', "
                            "\"open('after.txt', encoding='utf-8').read()\"])\n")
    check("a process that becomes another Python keeps both programs' traces (an exec keeps the pid)",
          p.returncode == 0 and opened(traces, tmp / "before.txt") and opened(traces, tmp / "after.txt")
          and len(traces) == 2, f"rc={p.returncode} {p.stderr[-300:]} {json.dumps(list(traces))}")

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d).resolve()
    (tmp / "k.txt").write_text("x\n", encoding="utf-8")
    p, traces = traced(tmp, "import os, subprocess, sys, time\n"
                            "c = subprocess.Popen([sys.executable, '-c', \"open('k.txt', encoding='utf-8').read(); "
                            "open('ready', 'w').close(); import time; time.sleep(60)\"])\n"
                            "for _ in range(600):\n"
                            "    if os.path.exists('ready'): break\n"
                            "    time.sleep(0.05)\n"
                            "c.kill(); c.wait()\n")
    check("a traced child that is killed leaves its file saying it is not complete",
          p.returncode == 0 and sum(1 for t in traces.values() if t.get("incomplete")) == 1,
          f"rc={p.returncode} {p.stderr[-300:]} {json.dumps(traces)[:600]}")

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d).resolve()
    env = {k: v for k, v in os.environ.items() if k not in ("DGO_CI_TRACE", "PYTHONPATH")}
    env.update(PYTHONPATH=str(TRACER))
    p = subprocess.run([sys.executable, "-c", "import os; print(os.stat.__module__, os._exit.__module__)"], cwd=tmp,
                       env=env, capture_output=True, text=True, timeout=60)
    check("without DGO_CI_TRACE the tracer does nothing: os.stat and os._exit are Python's own",
          p.returncode == 0 and p.stdout.split() == ["posix", "posix"] if os.name == "posix" else p.returncode == 0,
          p.stdout + p.stderr)

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
