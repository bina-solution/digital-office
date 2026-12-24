#!/usr/bin/env python3
"""held.py — a unit of the gates that already passed is not run again where its verdict cannot have changed (DGO-3654)

The owner, msg 5814 (2026-12-18): «שים לב שאתה לא מריץ סתם את אותם שערים שוב ושוב על קוד שלא השתנה». v0.4.3's seventh
candidate (9925aaaa1) ran the whole gates job three times on ONE commit (2026-12-20, about two hours each at load
18–35): every gate, every self-test and all 772 of G72's tests, to learn again the verdict of the one suite that had
been cut by its clock. A unit — a gate, a gate's self-test, one of G72's tests — is HELD, not run, in two cases:

  1. THE SAME TREE, WITH THE SAME TOOLS. It passed on this very tree (`git rev-parse HEAD^{tree}`, so a rerun of the
     failed jobs and a new commit of an identical tree alike) with the same Python, node, git, pip packages and
     system. Nothing it could read differs, so its verdict cannot differ: a rerun runs what failed and nothing else.
  2. NOTHING IT READ CHANGED (G72's tests, when the job names a built `dgo` in DGO_BIN). What each passing test read
     is recorded by scripts/ci/trace (G72_TRACE_DIR, wci-204) and kept on the runner (G72_RECORDS, by
     scripts/ci/g72-shadow.sh); `dgo ci py-affected` says which tests a new tree must run, each measured from the
     commit it passed on. A test whose record does not hold it — a shell or node test, one that started a program in
     the checkout the tracer cannot follow — always runs on a new tree. Measured in shadow on 24 proofs since 12-05.
     A record counts only if it was made with the same tools (G72_TRACE_ENV is `held.py trace-env`: the Python and
     the hash of the same tools as case 1 — a test does not trace the pip packages it imports) and holds nothing from
     before a change to the selector itself (SELF: this file, dgo's internal/ci).

Everything else runs, and every doubt runs it: no store (DGO_HELD_STORE unset — a hand-run, `dgo baseline`), a
checkout with changes or untracked files, a git that cannot answer, a store that cannot be read, a checkout other than
the one the top-level run named (DGO_HELD_ROOT: a test that runs gates.sh in a tree of its own never reads or writes
the store). Only a PASS is kept; a red, a NOT RUN and a self-test that is the plain run are never held.

    held.py key                         the key of this checkout and these tools, or nothing (and why, on stderr)
    held.py trace-env                   what G72's records of reads are made and read with: the Python and these tools
    held.py held --kind K --key KEY     units on stdin, one per line → «unit<TAB>why» for each one held
    held.py keep --kind K --key KEY     «unit<TAB>verdict» on stdin → its passes kept under KEY

As a module (scripts/ci is no package; load it by its path): key(repo), held(repo, kind, units, key=None),
keep(repo, kind, verdicts, key=None), carry(record, units), trace_env(). Exit 0 always: a store that fails runs
everything.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import platform
import re
import subprocess
import sys
import tempfile

try:
    import fcntl
except ImportError:                       # Windows: one writer per machine there anyway (gates-lock.sh)
    fcntl = None

if hasattr(sys.stdout, "reconfigure"):   # its words quote the owner in Hebrew: Windows' python would die printing them
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

KEEP_FILES = 60                           # ledgers kept: one per tree and tools, ~100 KB each
#: the selector's own code (the second reader of DGO-3654): a record that holds a test from before a change to one of
#: these holds nothing, or a slip here would hold its own test and, from then on, everything. dgo's G72Always is the
#: same for the gate, the tracer and the workflow; the exit guard judges what a test left (test_guard.py), so a test
#: held from before a change to it would never meet the new rule.
SELF = ("scripts/ci/held.py", "packaging/dgo/internal/ci", "scripts/ci/test_guard.py")
_TOOLS: dict = {}


def say(*a) -> None:
    print("held:", *a, file=sys.stderr)


def _git(repo, *args, timeout=60) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def store() -> pathlib.Path | None:
    s = os.environ.get("DGO_HELD_STORE", "").strip()
    if not s:
        return None
    p = pathlib.Path(s)
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        say(f"off — the store {s} cannot be made ({e.strerror}): every unit runs")
        return None
    return p


def tools() -> str:
    """What a verdict was had with, besides the tree: the Python, node, git, the pip packages, the system."""
    if not _TOOLS:
        def first(cmd):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                return (r.stdout or r.stderr).strip().splitlines()[0] if r.returncode == 0 else "none"
            except (OSError, subprocess.SubprocessError, IndexError):
                return "none"
        try:
            freeze = subprocess.run([sys.executable, "-m", "pip", "freeze", "--all"], capture_output=True, text=True,
                                    timeout=120).stdout
        except (OSError, subprocess.SubprocessError):
            freeze = "unreadable"
        _TOOLS["text"] = "; ".join([
            "python " + sys.version.split()[0] + " (" + platform.python_implementation() + ")",
            "node " + first([os.environ.get("NODE_BIN") or "node", "--version"]),
            first(["git", "--version"]),
            "pip " + hashlib.sha256(freeze.encode()).hexdigest()[:12],
            platform.system() + " " + platform.machine()])
    return _TOOLS["text"]


def key(repo) -> str:
    """<tree>.<tools> for a clean checkout this run may hold units of; "" (and why, said) when there is any doubt."""
    if store() is None:
        return ""
    root = os.environ.get("DGO_HELD_ROOT", "")
    if not root or os.path.realpath(root) != os.path.realpath(str(repo)):
        return ""                         # a tree of a test's own, or no top-level run named one: silent, and off
    status = _git(repo, "status", "--porcelain", "--untracked-files=normal")
    tree = (_git(repo, "rev-parse", "HEAD^{tree}") or "").strip()
    if status is None or not re.fullmatch(r"[0-9a-f]{40}", tree):
        say("off — git cannot name this checkout's tree: every unit runs")
        return ""
    if status.strip():
        say(f"off — the checkout has {len(status.splitlines())} changed or untracked path(s): every unit runs")
        return ""
    return tree + "." + hashlib.sha256(tools().encode()).hexdigest()[:12]


def trace_env() -> str:
    """What G72's records of reads are made and asked with (G72_TRACE_ENV): a record counts only with the same tools.
    The tracer sees the checkout alone, so a pip package another job installed into the runner's shared Python would
    otherwise change a test's verdict with nothing it read changed."""
    return f"Python {platform.python_version()} tools {hashlib.sha256(tools().encode()).hexdigest()[:12]}"


def _ledger(k: str) -> pathlib.Path | None:
    s = store()
    return s / f"{k}.json" if s and re.fullmatch(r"[0-9a-f]{40}\.[0-9a-f]{12}", k or "") else None


def _read(p: pathlib.Path) -> dict:
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) and isinstance(doc.get("units"), dict) else {}
    except (OSError, ValueError):
        return {}


def _records() -> list[pathlib.Path]:
    """G72's records of what each passing test read (g72-shadow.sh keeps them, newest first)."""
    d = pathlib.Path(os.environ.get("G72_RECORDS") or pathlib.Path.home() / ".cache" / "dgo-g72-records")
    try:
        recs = [p for p in d.glob("*.json") if re.fullmatch(r"[0-9a-f]{40}\.json", p.name)]
        return sorted(recs, key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _after_self(repo, recs: list[pathlib.Path]) -> list[pathlib.Path]:
    """The records every commit of which (the record's, and each test's in it) is after the last change to SELF: a
    record git cannot measure so is left out."""
    seen: dict[str, bool] = {}

    def ok(head) -> bool:
        if head not in seen:
            seen[head] = (isinstance(head, str) and bool(re.fullmatch(r"[0-9a-f]{40}", head))
                          and _git(repo, "diff", "--quiet", head, "HEAD", "--", *SELF) is not None)
        return seen[head]
    out = []
    for rec in recs:
        try:
            doc = json.loads(rec.read_text(encoding="utf-8"))
            heads = {doc.get("head")} | {(e or {}).get("head") for e in (doc.get("packages") or {}).values()}
        except (OSError, ValueError, AttributeError):
            continue
        if all(ok(h) for h in heads):
            out.append(rec)
    return out


def _by_reads(repo, units: list[str]) -> dict[str, str]:
    """G72's tests that `dgo ci py-affected` does not name for HEAD: {test: why}. Nothing when it cannot answer."""
    dgo = os.environ.get("DGO_BIN", "")
    if not units or not dgo or not os.access(dgo, os.X_OK):
        return {}
    every = _records()
    recs = _after_self(repo, every)
    if len(recs) < len(every):
        say(f"{len(every) - len(recs)} of {len(every)} record(s) are from before a change to the selector "
            f"({', '.join(SELF)}) or cannot be measured: they hold nothing")
    if not recs:
        return {}
    env = os.environ.get("G72_TRACE_ENV") or trace_env()
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write("\n".join(units) + "\n")
    try:
        r = subprocess.run([dgo, "ci", "py-affected", "--tests", f.name, "--inputs", ",".join(map(str, recs)),
                            "--env", env], cwd=str(repo), capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        say(f"dgo ci py-affected did not answer ({e}): no test is held by what it read")
        return {}
    finally:
        os.unlink(f.name)
    run = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    say("by what each test read: " + (r.stderr.strip().splitlines() or ["(no word)"])[-1])
    if r.returncode != 0 or not run or run[0] == "ALL":
        return {}
    heads = {}
    for rec in recs:                                    # the newest record that holds each, for the line it says
        try:
            for t, entry in (json.loads(rec.read_text(encoding="utf-8")).get("packages") or {}).items():
                heads.setdefault(t, (entry or {}).get("head", "")[:9])
        except (OSError, ValueError):
            continue
    keep = set(run)
    return {u: f"nothing it read changed since it passed on {heads.get(u) or 'a recorded commit'} (dgo ci py-affected)"
            for u in units if u not in keep}


def held(repo, kind: str, units: list[str], k: str | None = None) -> dict[str, str]:
    """{unit: why} for each of units this run need not run (see the module's words); {} when there is any doubt."""
    k = key(repo) if k is None else k
    out: dict[str, str] = {}
    p = _ledger(k)
    if p is not None:
        got = _read(p).get("units", {})
        for u in units:
            e = got.get(f"{kind}:{u}")
            if isinstance(e, dict) and e.get("verdict") == "PASS":
                out[u] = f"passed on this tree ({k[:9]}) with these tools in {e.get('run') or 'a run'}, {e.get('at', '')}"
    if kind == "g72" and k:
        out.update(_by_reads(repo, [u for u in units if u not in out]))
    return out


def keep(repo, kind: str, verdicts: dict[str, str], k: str | None = None) -> int:
    """Keeps the passes of verdicts ({unit: "PASS" | …}) under the key; the number kept."""
    k = key(repo) if k is None else k
    p = _ledger(k)
    passes = sorted(u for u, v in verdicts.items() if v == "PASS")
    if p is None or not passes:
        return 0
    run = os.environ.get("GITHUB_RUN_ID")
    run = f"run {run}/{os.environ.get('GITHUB_RUN_ATTEMPT', '1')}" if run else "a run on " + platform.node()
    at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    head = (_git(repo, "rev-parse", "HEAD") or "").strip()
    lock = None
    try:
        lock = open(p.with_suffix(".lock"), "w") if fcntl else None
        if lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
        doc = _read(p) or {"tree": k.split(".")[0], "tools": tools(), "units": {}}
        for u in passes:
            doc["units"][f"{kind}:{u}"] = {"verdict": "PASS", "head": head, "run": run, "at": at}
        part = p.with_suffix(".part")
        part.write_text(json.dumps(doc, indent=0, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(part, p)
    except OSError as e:
        say(f"the passes could not be kept ({e.strerror}): the next run runs them")
        return 0
    finally:
        if lock:
            lock.close()
            try:
                os.unlink(lock.name)
            except OSError:
                pass
    try:                                                # the newest ledgers stay
        old = sorted(p.parent.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[KEEP_FILES:]
        for x in old:
            x.unlink()
    except OSError:
        pass
    return len(passes)


def carry(record: pathlib.Path, units: list[str]) -> int:
    """G72's record of this run (record.json) names only the tests it ran: each held one gets its entry from the newest
    record that has it — or the record kept under this HEAD, which this one replaces, would lose them."""
    try:
        doc = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    pk = doc.setdefault("packages", {})
    want = [u for u in units if u not in pk and u not in (doc.get("unheld") or {})]
    n = 0
    for rec in _records():
        if not want:
            break
        try:
            old = json.loads(rec.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if old.get("env") != doc.get("env"):
            continue
        for u in list(want):
            e = (old.get("packages") or {}).get(u)
            if e:
                pk[u], n = e, n + 1
                want.remove(u)
    if n:
        try:
            record.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        except OSError as e:
            say(f"the held tests' entries could not be carried into {record} ({e.strerror}): they run next time")
            return 0
    return n


def main(argv: list[str]) -> int:
    repo = pathlib.Path((_git(".", "rev-parse", "--show-toplevel") or ".").strip()).resolve()
    verb = argv[0] if argv else ""
    opts = dict(zip(argv[1::2], argv[2::2]))
    if verb == "key":
        print(key(repo))
        return 0
    if verb == "trace-env":
        print(trace_env())
        return 0
    kind, k = opts.get("--kind", ""), opts.get("--key", "")
    if verb not in ("held", "keep") or not kind:
        print(__doc__, file=sys.stderr)
        return 2
    lines = [ln.rstrip("\n") for ln in sys.stdin if ln.strip()]
    if verb == "held":
        for u, why in held(repo, kind, [ln.strip() for ln in lines], k).items():
            print(f"{u}\t{why}")
        return 0
    verdicts = dict(ln.split("\t", 1) for ln in lines if "\t" in ln)
    n = keep(repo, kind, {u.strip(): v.strip() for u, v in verdicts.items()}, k)
    if n:
        say(f"{n} {kind} pass(es) kept for this tree and these tools")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
