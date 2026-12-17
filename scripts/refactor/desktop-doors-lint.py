#!/usr/bin/env python3
"""desktop-doors-lint — G133: every desktop app declares its door per verb, and no hot-path verb uses pixels without a reason.

    python3 scripts/refactor/desktop-doors-lint.py              # report, exit 0
    python3 scripts/refactor/desktop-doors-lint.py --strict     # a finding fails (how CI and gates.sh run it)
    python3 scripts/refactor/desktop-doors-lint.py --self-test

THE RULE (context/dgo/desktop-app-adapter.md §1; DGO-3299, DGO-3304; the owner's msg 4630: «שליטה מלאה מקבילית ויציבה
של כל יישום דסקטופ»): a desktop app of the office is driven through the best door it opens, and pixels are never on
the hot path. Claude Desktop's messages went through pixels for weeks (a click on the composer at its place, a
clipboard read-back, a fixed 12 s wait after every link) while its single-instance socket took a link in 5–70 ms and
its accessibility tree pressed a button by name in under 1 ms (REVERSE-MAP.md). Nothing made an app say which door
each verb uses, so nobody saw the pixels on a message's path.

WHICH APPS. Enumerated, not listed (AGENTS.md rule 8): an app that ships the wrapped template's `Dockerfile.desktop`
(the vendor's window, streamed) or declares `wraps` in its app.json. Its verbs are G108's (wrapped-app-lint.py,
imported, not copied): the executable files of hooks/ as `dgo <app>` offers them, minus the platform's lifecycle hooks.

WHAT IT CHECKS, per app, against `wraps.doors` (platform/schema/app.schema.json):
  - the app declares `wraps` (a desktop app without it escapes G108 too) and `wraps.doors`;
  - every verb has an entry, and every entry is a verb (a door kept for a verb that is gone is stale);
  - every entry is an object of via/hot/why, and every door is one of the ladder's (desktop-app-adapter.md §2), or
    headless, or office;
  - a verb that uses pixels says whether it is `hot`, and a hot one says `why`;
  - the declaration matches the APP's code (not each verb's: a verb's path runs through hooks, adapters and drivers
    in three languages), both ways, for the three doors a word in the code shows — pixels (xdotool, xwd, tesseract,
    scrot, import -window), atspi (Atspi), cdp (--remote-debugging-port, Runtime.evaluate): a door some verb declares
    is named in the code, and a door the code names is declared by some verb. A declaration is not an implementation
    (G131's lesson). The code is the source files (.py .mjs .js .cjs .ts .sh, or a script with a #! line), not a
    Dockerfile that installs a tool; whole-line comments are not code, and in Python no comment or docstring is.
It also fails when it finds no desktop app, or reads no source file in one that has verbs: then it read nothing.

STAGES (rule 8: warn, then refuse). Stage 1 printed every finding and exited 0 while the list shrank. Stage 2 since
2026-12-14, when meet-zoom declared its doors and the list was empty: CI and gates.sh run it `--strict`, so a finding
fails.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import tokenize
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
DOORS = ("vendor", "files", "entry", "atspi", "cdp", "pixels", "headless", "office")
ENTRY_KEYS = ("via", "hot", "why")
#: the doors a word in the code shows
SEEN = {
    "pixels": re.compile(r"\bxdotool\b|\bxwd\b|\btesseract\b|\bscrot\b|\bimport -window\b"),
    "atspi": re.compile(r"\bAtspi\b|\bpyatspi\b"),
    "cdp": re.compile(r"--remote-debugging-port\b|\bRuntime\.evaluate\b|\bchrome-remote-interface\b"),
}
SOURCE = (".py", ".mjs", ".js", ".cjs", ".ts", ".sh")
COMMENT = re.compile(r"^\s*(#|//)")
SKIP_DIRS = {"node_modules", "__pycache__", "test", "tests", ".git"}


def g108():
    """wrapped-app-lint (G108), for its manifests(), lifecycle() and verbs(): one definition of an app and its verbs."""
    spec = importlib.util.spec_from_file_location("wrapped_app_lint", Path(__file__).with_name("wrapped-app-lint.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def code_of(p: Path, text: str) -> list[str]:
    """The lines of one source file that are code: whole-line comments out and, in Python, every comment and every
    docstring (a docstring that names a door is prose, as a comment is). Lines are split on \\n, as ast and tokenize
    count them."""
    lines = text.split("\n")
    if p.suffix == ".py" or (text.startswith("#!") and "python" in lines[0]):
        try:
            for node in ast.walk(ast.parse(text)):
                body = getattr(node, "body", None)
                if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body
                        and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    for n in range(body[0].lineno - 1, body[0].end_lineno):
                        lines[n] = ""
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                if tok.type == tokenize.COMMENT:
                    row, col = tok.start
                    lines[row - 1] = lines[row - 1][:col]
        except (SyntaxError, ValueError, IndexError, tokenize.TokenError):
            pass                                    # not parsable: read as any source, whole-line comments out
    return ["" if COMMENT.match(ln) else ln for ln in lines]


def seen(app_dir: Path) -> tuple[dict[str, str], int]:
    """{door: the first `file:line` of the app's code that names it}, and how many source files were read."""
    got, read = {}, 0
    for dirpath, dirnames, names in os.walk(app_dir):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(names):
            p = Path(dirpath) / name
            if name.startswith("test_"):
                continue
            try:
                data = p.read_bytes()
            except OSError:
                continue
            if not (p.suffix in SOURCE or (not p.suffix and data.startswith(b"#!"))) or b"\0" in data[:4096]:
                continue
            read += 1
            for n, line in enumerate(code_of(p, data.decode("utf-8-sig", "replace")), 1):   # a BOM would stop ast
                for door, word in SEEN.items():
                    if door not in got and word.search(line):
                        got[door] = "%s:%d" % (p.relative_to(app_dir).as_posix(), n)
    return got, read


def check(app_dir: Path, d: dict, have: list[str]) -> tuple[list[str], int]:
    """The findings for one desktop app whose verbs are `have`, and how many of its source files were read."""
    out = []
    code, read = seen(app_dir)
    wraps = d.get("wraps")
    if not isinstance(wraps, dict):
        return ["declares no `wraps` object, so no door of its %d verb(s) is known (%s)"
                % (len(have), ", ".join(have) or "none")], read
    doors = wraps.get("doors")
    if doors is None and not have:   # no verb of its own (cad's are cad-api's, its headless side): nothing to declare
        doors = {}
    if not isinstance(doors, dict):
        return ["declares no wraps.doors: %d verb(s) name no door (%s)" % (len(have), ", ".join(have))], read
    for v in have:
        if v not in doors:
            out.append("verb `%s` has no entry in wraps.doors" % v)
    for v in sorted(doors):
        if v not in have:
            out.append("wraps.doors names `%s`, which is no verb of hooks/ (stale)" % v)
    used = set()
    for v, e in sorted(doors.items()):
        if not isinstance(e, dict):
            out.append("`%s`: its entry is not an object of %s" % (v, "/".join(ENTRY_KEYS)))
            continue
        extra = sorted(set(e) - set(ENTRY_KEYS))
        if extra:
            out.append("`%s`: %s is no key of an entry (%s)" % (v, ", ".join(extra), ", ".join(ENTRY_KEYS)))
        via = e.get("via")
        if not isinstance(via, list) or not via:
            out.append("`%s`: no `via` list" % v)
            continue
        bad = [x for x in via if x not in DOORS]
        if bad:
            out.append("`%s`: %s is no door (the ladder: %s)" % (v, ", ".join(map(str, bad)), ", ".join(DOORS)))
        used.update(x for x in via if x in DOORS)
        if "pixels" in via:
            if not isinstance(e.get("hot"), bool):
                out.append("`%s` uses pixels and does not say whether it is `hot`" % v)
            elif e["hot"] and not str(e.get("why") or "").strip():
                out.append("`%s` is hot and uses pixels with no `why`" % v)
    for door in SEEN:
        if door in used and door not in code:
            out.append("a verb declares %s, and the app's code names none (%s)" % (door, SEEN[door].pattern))
        if door in code and door not in used:
            out.append("the code uses %s (%s) and no verb declares it" % (door, code[door]))
    return out, read


def run(root: Path) -> tuple[list[str], list[tuple[str, str]], int, list[str]]:
    """(the desktop apps, [(app, finding)], source files read, failures that are no finding of an app)."""
    w = g108()
    fail: list[str] = []
    apps = w.manifests(root, fail)
    skip = w.lifecycle(root)
    desk = sorted(a for a, (p, d) in apps.items() if (p / "Dockerfile.desktop").is_file() or "wraps" in d)
    found, total = [], 0
    for a in desk:
        app_dir, d = apps[a]
        have = w.verbs(app_dir, skip)
        got, read = check(app_dir, d, have)
        total += read
        if read == 0 and have:       # verbs, and no code read behind them: the check against the code read nothing
            fail.append("%s: no source file was read, so its %d verb(s) were not checked against code" % (a, len(have)))
        found += [(a, f) for f in got]
    if not desk:
        fail.append("no desktop app was found (no Dockerfile.desktop, no `wraps`): the scan read nothing")
    return desk, found, total, fail


def main(argv) -> int:
    if "--self-test" in argv or "--selftest" in argv:
        return self_test()
    desk, found, read, fail = run(ROOT)
    print("G133 desktop-doors-lint: %d desktop app(s) (%s), %d source file(s) read" % (len(desk), ", ".join(desk), read))
    for f in fail:
        print("  FAIL %s" % f)
    for a, f in found:
        print("  %s %s: %s" % ("FAIL" if "--strict" in argv else "warn", a, f))
    if fail or (found and "--strict" in argv):
        print("G133 FAIL — %d finding(s), %d failure(s)" % (len(found), len(fail)))
        return 1
    if found:
        print("G133 WARN — %d finding(s) in %d app(s); stage 1, listed and not failed (--strict fails on them)"
              % (len(found), len({a for a, _ in found})))
        return 0
    print("G133 PASS — every desktop app declares a door per verb, and every hot verb that uses pixels says why")
    return 0


def self_test() -> int:
    """Both directions, on a fabricated repo: a whole declaration is quiet, and each fault is found ALONE, by its own
    words. Then this repo: the apps are found, and bina-claude's declaration (the worked example) matches its code."""
    whole = {"send": {"via": ["entry", "pixels", "files"], "hot": True, "why": "no API for the composer"},
             "status": {"via": ["office"]}}
    sh = "#!/bin/sh\nxdotool key Return\n# Atspi is for later\n"
    py = ('#!/usr/bin/env python3\n"""Atspi comes later."""\n\n\ndef f():\n    """And Atspi here."""\n'
          '    return ["xdotool", "key"]  # Atspi in a comment\n')
    cases = [  # (name, wraps or None, desktop/drive's source, the words of the ONE finding wanted; None = none)
        ("whole", {"client": "c", "doors": whole}, sh, None),
        ("a docstring and a comment are not code", {"client": "c", "doors": whole}, py, None),
        ("no verb of its own, no doors", {"client": "c", "headless_app": "w-api"}, "#!/bin/sh\necho\n", None),
        ("no wraps", None, sh, "declares no `wraps` object"),
        ("no doors", {"client": "c"}, sh, "declares no wraps.doors"),
        ("a verb with no entry", {"client": "c", "doors": {"send": whole["send"]}}, sh, "`status` has no entry"),
        ("a stale entry", {"client": "c", "doors": {**whole, "gone": {"via": ["files"]}}}, sh, "`gone`"),
        ("an entry that is no object", {"client": "c", "doors": {**whole, "status": "office"}}, sh, "not an object"),
        ("a key no entry has", {"client": "c", "doors": {**whole, "status": {"via": ["office"], "note": "x"}}}, sh,
         "note is no key"),
        ("no via", {"client": "c", "doors": {**whole, "status": {"hot": False}}}, sh, "no `via` list"),
        ("no such door", {"client": "c", "doors": {**whole, "status": {"via": ["telepathy"]}}}, sh,
         "telepathy is no door"),
        ("pixels, hot unsaid", {"client": "c", "doors": {**whole, "send": {"via": ["entry", "pixels"]}}}, sh,
         "does not say whether it is `hot`"),
        ("hot pixels, no why", {"client": "c", "doors": {**whole, "send": {"via": ["pixels"], "hot": True}}}, sh,
         "hot and uses pixels with no `why`"),
        ("pixels in the code, undeclared", {"client": "c", "doors": {**whole, "send": {"via": ["entry"]}}}, sh,
         "the code uses pixels"),
        ("pixels only in the Dockerfile", {"client": "c", "doors": whole}, "#!/bin/sh\necho\n",
         "declares pixels, and the app's code names none"),
        ("atspi declared, not in the code", {"client": "c", "doors": {**whole, "status": {"via": ["atspi"]}}}, sh,
         "declares atspi, and the app's code names none"),
        ("cdp declared, not in the code", {"client": "c", "doors": {**whole, "status": {"via": ["cdp"]}}}, sh,
         "declares cdp, and the app's code names none"),
    ]
    ok = True
    for name, wraps, code, want in cases:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "apps" / "w"
            (app / "hooks").mkdir(parents=True)
            (app / "desktop").mkdir()
            for verb in ("send", "status.sh") if "headless_app" not in (wraps or {}) else ():
                (app / "hooks" / verb).write_text("#!/bin/sh\n", encoding="utf-8")
                os.chmod(app / "hooks" / verb, 0o755)
            (app / "hooks" / "helper.awk").write_text("{ print }\n", encoding="utf-8")   # not executable: no verb
            (app / "Dockerfile.desktop").write_text("FROM x\nRUN apt-get install -y xdotool\n", encoding="utf-8")
            (app / "desktop" / "drive").write_text(code, encoding="utf-8")
            (app / "app.json").write_text(json.dumps({"id": "w", **({"wraps": wraps} if wraps else {})}),
                                          encoding="utf-8")
            desk, found, _, fail = run(Path(tmp))
            words = [f for _, f in found]
            good = desk == ["w"] and not fail and (not words if want is None else len(words) == 1 and want in words[0])
            ok &= good
            print("%s %s%s" % ("ok  " if good else "FAIL", name, "" if good else " — got %s %s" % (words, fail)))
    desk, found, read, fail = run(ROOT)
    mine = [f for a, f in found if a == "bina-claude"]
    good = "bina-claude" in desk and len(desk) >= 6 and read > 0 and not fail and not mine
    ok &= good
    print("%s this repo: %d desktop app(s), %d source file(s) read; bina-claude %s"
          % ("ok  " if good else "FAIL", len(desk), read, "matches its code" if not mine else "— %s" % mine))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
