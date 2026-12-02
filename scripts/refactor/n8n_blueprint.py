#!/usr/bin/env python3
"""n8n_blueprint — THE way a gate reads a workflow blueprint. There is one form: code.

    from n8n_blueprint import load, CompileError
    wf = load("apps/indox/blueprint/n8n/indoxV2BSTest01.workflow.ts")   # -> dict

WHY THIS EXISTS. Commit 52b32aa4 ("blueprints are code: 96 workflows as *.workflow.ts, JSON era
removed") moved every blueprint and deleted the JSON. Eight consumers were never repointed, and
each one broke differently:

    G39/G41/G48/G50/G53   report "blueprint file not found" AS A FINDING — so they inspect
                          nothing while looking merely red
    dgo n8n push all     aborted on every invocation, with an error naming the wrong cause
    G64                   a HARD pre-flight — blocked the entire INDOX E2E battery
    hooks/sync-engine     a safety guard that could only ever refuse

They were found one failure at a time over a single session. The lesson is not "fix the paths":
repointing G64 at the .workflow.ts made it fail one line later, on

    blueprints[rel] = json.loads(p.read_text(encoding="utf-8"))

because a TypeScript file is not JSON. Every one of those gates wants the same thing — the
compiled workflow dict — and each was about to grow its own parser. Six private parsers is how
this drifts again, so there is one, here.

DELIBERATELY NOT A DUAL-FORMAT READER. Accepting `.json` "for compatibility" would keep the
retired era alive in the exact places that failed to notice it had ended. If a caller hands us a
`.json` path we say so and name the `.workflow.ts` it should be asking for instead.

HOW. There is already exactly one compiler — `apps/n8n/tooling/wrap.mjs`, the same one
`dgo n8n push` uses — so this shells out to it rather than reimplementing the transformer. It
compiles a whole DIRECTORY at a time (69 workflows in one call for apps/indox/blueprint/n8n), so
results are cached per directory: a gate reading twenty blueprints from one app pays for one
compile, not twenty.

ACROSS GATES, ONE COMPILE (`N8N_BP_CACHE=<dir>`, DGO-2123). That cache lived and died with one process, and every
gate is a process of its own: each of the ~17 gates that read blueprints compiled every directory again — about 18 s
each, a fifth of the version's proof (context/private/research/CICD 2026-11/tables.md §8). With N8N_BP_CACHE naming a directory,
a directory's compiled workflows are kept there under the hash of its files and of the transformer, so a later gate —
another process — reads them back instead of compiling. scripts/ci/gates.sh makes one for its run and removes it after;
nothing else sets it, so `dgo n8n push` and every other caller compile as before. A cache that cannot be read is a
miss, never an answer, and an entry is written whole or not at all (a rename). The key holds the transformer's
own files too (every `.mjs` beside wrap.mjs, and its lockfile): literal-check.mjs decides what a compile refuses.
"""
from __future__ import annotations   # `float | None` below, on an interpreter older than 3.10 too

import atexit
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
WRAP = REPO / "apps" / "n8n" / "tooling" / "wrap.mjs"

#: dir (absolute, resolved) -> {stem: dict}. One compile per directory, for the process lifetime.
_CACHE: "dict[pathlib.Path, dict]" = {}
_TMP: "list[str]" = []


class CompileError(RuntimeError):
    """The blueprint could not be turned into a dict. The message says which and why."""


def _cleanup():
    for d in _TMP:
        shutil.rmtree(d, ignore_errors=True)


atexit.register(_cleanup)

#: An extraction dir is removed at exit — unless the run is KILLED first. Every gate that reads a
#: blueprint runs under a timeout (run-gates, cmp harnesses, CI), and a process cut down by SIGTERM
#: never reaches atexit: measured on the HP 2026-11-09 (DGO-1393), 129 `n8n-bp-*` dirs (171 MB in all,
#: ~1.3 MB each) had accumulated since 05:05 from exactly that. They are pure temp data, so the fix is to
#: sweep the stale ones when the module loads. The cutoff is 12 hours: a run's own dir is seconds
#: old, and only a run that has sat for half a day can lose the dir it is using.
STALE_AFTER_HOURS = 12


def prune_stale(max_age_h: float = STALE_AFTER_HOURS, now: float | None = None) -> list[str]:
    """Delete `n8n-bp-*` dirs last touched more than `max_age_h` hours ago; return what went.

    A janitor may never be the reason a gate dies: a temp directory that cannot even be LISTED (an
    odd TMPDIR, a container with no /tmp) returns an empty list, and the import goes on."""
    import time as _time
    removed = []
    try:
        cutoff = (_time.time() if now is None else now) - max_age_h * 3600
        candidates = list(pathlib.Path(tempfile.gettempdir()).glob("n8n-bp-*"))
    except OSError:
        return removed
    for d in candidates:
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                removed.append(str(d))
        except OSError:            # a dir another run owns and is rewriting: leave it
            continue
    return removed


prune_stale()


def _node():
    """Find a node binary. PATH is not enough: a gate invoked from a hook or a test harness
    inherits whatever PATH that caller had, and a userland install (~/.local/bin) is invisible
    to it. That is not hypothetical — it is how `dgo indox test` came to refuse to run: G64
    could not read a blueprint, reported ten findings that were all the same missing binary,
    and blocked the whole battery.

    $NODE_BIN wins, then PATH, then the usual install locations. Same shape as the
    UI_CHROME_BIN resolution in the sim scripts, for the same reason.
    """
    env = os.environ.get("NODE_BIN")
    if env and os.access(env, os.X_OK):
        return env
    found = shutil.which("node")
    if found:
        return found
    for cand in (os.path.expanduser("~/.local/bin/node"),
                 os.path.expanduser("~/.local/opt/node/bin/node"),
                 "/usr/local/bin/node", "/usr/bin/node"):
        if os.access(cand, os.X_OK):
            return cand
    return None


def _shared_key(src: pathlib.Path) -> str:
    """The shared cache's key for a directory: its path, every file under it, and the transformer itself — wrap.mjs,
    the modules beside it and its lockfile."""
    h = hashlib.sha256(str(src).encode("utf-8"))
    tool = WRAP.parent
    for p in [WRAP] + sorted(q for q in tool.glob("*.mjs") if q != WRAP) + [tool / "package-lock.json"]:
        if p.is_file():
            h.update(b"\0" + p.name.encode("utf-8") + b"\0" + p.read_bytes())
    for p in sorted(src.rglob("*")):
        if p.is_file():
            h.update(b"\0" + p.relative_to(src).as_posix().encode("utf-8") + b"\0" + p.read_bytes())
    return h.hexdigest()[:40]


def _shared_get(src: pathlib.Path):
    """(key, {stem: dict} or None) from N8N_BP_CACHE; (None, None) when there is none or it cannot be read."""
    shared = os.environ.get("N8N_BP_CACHE", "")
    if not shared or not WRAP.exists():
        return None, None
    try:
        key = _shared_key(src)
        hit = pathlib.Path(shared) / key
        if not hit.is_dir():
            return key, None
        return key, {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in hit.glob("*.json")}
    except (OSError, ValueError):
        return None, None


def _shared_put(key: str, out: str) -> None:
    """Keep a compile's JSON under `key`, whole or not at all: written beside, then renamed into place."""
    shared = pathlib.Path(os.environ.get("N8N_BP_CACHE", ""))
    tmp = None
    try:
        # no `prefix=` here: G100 (blueprint-tmp-test) reads the module's extraction prefix from its first mkdtemp
        # that names one — the second reader of 33fb4e34f found this line had become it, and G100 red
        tmp = tempfile.mkdtemp(dir=str(shared))
        for p in pathlib.Path(out).glob("*.json"):
            shutil.copyfile(p, pathlib.Path(tmp) / p.name)
        os.replace(tmp, shared / key)          # another run wrote the same key first: it stays, ours goes
        tmp = None
    except OSError:
        pass
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def _compile_dir(src: pathlib.Path) -> dict:
    """Compile every .workflow.ts in `src` once; return {stem: workflow-dict}."""
    if src in _CACHE:
        return _CACHE[src]
    key, got = _shared_get(src)
    if got is not None:
        _CACHE[src] = got
        return got
    if not WRAP.exists():
        raise CompileError(
            "the transformer is missing at %s — cannot read blueprints as code" % WRAP)
    node = _node()
    if node is None:
        raise CompileError(
            "no `node` found, and blueprints are TypeScript. Gates that read a blueprint need "
            "the same toolchain `dgo n8n push` uses. Looked at $NODE_BIN, PATH, "
            "~/.local/bin/node, /usr/local/bin/node, /usr/bin/node. Install node or set "
            "NODE_BIN=/path/to/node.")
    out = tempfile.mkdtemp(prefix="n8n-bp-")
    _TMP.append(out)
    # wrap.mjs self-installs its toolchain (npm ci) on first use and is chatty about it; its
    # stdout is progress, not data, so it is captured and only surfaced when it fails.
    r = subprocess.run([node, str(WRAP), "compile", str(src), out],
                       capture_output=True, text=True, cwd=str(REPO))
    if r.returncode != 0:
        raise CompileError("wrap.mjs could not compile %s:\n%s"
                           % (src.relative_to(REPO) if src.is_relative_to(REPO) else src,
                              (r.stdout + r.stderr).strip()[-2000:]))
    got = {}
    for p in pathlib.Path(out).glob("*.json"):
        try:
            got[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as ex:      # a compiler that emits non-JSON is a real bug
            raise CompileError("wrap.mjs emitted invalid JSON for %s: %s" % (p.name, ex))
    if key:
        _shared_put(key, out)
    _CACHE[src] = got
    return got


def load(path) -> dict:
    """Read one blueprint. `path` may be repo-relative or absolute, and MUST be .workflow.ts."""
    p = pathlib.Path(path)
    if not p.is_absolute():
        p = REPO / p
    name = p.name

    if name.endswith(".json"):
        raise CompileError(
            "%s is a JSON blueprint path. Blueprints are code since 52b32aa4 — ask for "
            "%s instead." % (path, name[:-len(".json")] + ".workflow.ts"))
    if not name.endswith(".workflow.ts"):
        raise CompileError("%s is not a .workflow.ts blueprint" % path)
    if not p.exists():
        raise CompileError("no such blueprint: %s" % path)

    stem = name[:-len(".workflow.ts")]
    compiled = _compile_dir(p.parent.resolve())
    if stem not in compiled:
        raise CompileError(
            "%s compiled, but produced no %s.json — the workflow id inside the file does not "
            "match its filename." % (path, stem))
    return compiled[stem]


def load_many(paths) -> dict:
    """{path: dict} for several blueprints; directories are still compiled once each."""
    return {str(x): load(x) for x in paths}


# ── self-test ────────────────────────────────────────────────────────────────────────────────
#: Proving a reader CAN fail is part of shipping it (GATES.md, "Adding a gate", step 3).
def _self_test() -> int:
    fails = []

    def check(label, cond):
        if not cond:
            fails.append(label)

    # A .json path must be REFUSED with a message naming the .workflow.ts to ask for instead —
    # this is the whole "no dual-format reader" decision, so it is the first thing asserted.
    try:
        load("apps/indox/blueprint/n8n/indoxV2BSTest01.json")
        check("json path refused", False)
    except CompileError as ex:
        check("json path refused", "indoxV2BSTest01.workflow.ts" in str(ex))

    for bad, label in ((REPO / "README.md", "non-blueprint refused"),
                       ("apps/indox/blueprint/n8n/doesNotExist01.workflow.ts", "missing refused")):
        try:
            load(bad)
            check(label, False)
        except CompileError:
            check(label, True)

    # The real thing, if the toolchain is here. Skipped (not failed) where node is absent, so
    # this stays runnable on a host that cannot compile.
    if _node() and WRAP.exists():
        try:
            wf = load("apps/indox/blueprint/n8n/indoxV2BSTest01.workflow.ts")
            check("returns a dict", isinstance(wf, dict))
            check("has nodes", isinstance(wf.get("nodes"), list) and len(wf["nodes"]) > 0)
            check("has connections", "connections" in wf)
            check("node shape", all({"name", "type"} <= set(n) for n in wf["nodes"]))
            d = (REPO / "apps/indox/blueprint/n8n").resolve()
            check("directory cached once", d in _CACHE)
            load("apps/indox/blueprint/n8n/indoxV2DocBaseTest01.workflow.ts")
            check("second read reuses the cache", len(_CACHE) == 1)
        except CompileError as ex:
            fails.append("compile round-trip: %s" % str(ex)[:200])
    else:
        print("  (no node found — compile round-trip skipped, refusal cases still checked)")

    total = 8 if _node() else 3
    print("n8n_blueprint self-test: %d/%d passed" % (total - len(fails), total))
    for f in fails:
        print("  FAIL", f)
    return 1 if fails else 0


if __name__ == "__main__":
    # Blueprints carry Hebrew and emoji (node names like "🏁 Test Summary"). A Windows
    # console defaults to the ANSI codepage - cp1255 on a Hebrew install - and dumping there dies
    # with UnicodeEncodeError partway through, which reads as a compile failure when the compile
    # in fact succeeded. Force UTF-8 on our own streams; the platform must behave the same on all
    # three OSes.
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):      # already-wrapped or non-tty stream
            pass
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
    if len(sys.argv) > 1:
        json.dump(load(sys.argv[1]), sys.stdout, indent=2, ensure_ascii=False)
        sys.exit(0)
    sys.exit(__doc__ and print(__doc__.strip()) or 0)
