#!/usr/bin/env python3
"""windows-disk-contract-lint — gate G146: what Windows measures of C: has ONE reader, and it reads only what is written
(DGO-4072, part of DGO-4063).

    python3 scripts/refactor/windows-disk-contract-lint.py               # every tracked file
    python3 scripts/refactor/windows-disk-contract-lint.py --untracked   # untracked files too (work not yet committed)
    python3 scripts/refactor/windows-disk-contract-lint.py --self-test   # proves it tells the shapes apart

WHY. Windows' own survey of C: (data/power/disk-survey.json) was written on 12-13 and read by nothing; the vhdx's
three facts were written into host.json every five minutes and dropped by the one reader there was. And when the
storage work began, two readers were being written at once (machine's `_host_facts` and the storage scanner), each
undoing the survey's nested rows and the sparse vhdx's length its own way. One reader, `platform-base/machine/
windows_disk.py`, now reads both files; the scanner and app.py call it. The writer is PowerShell, the reader Python:
nothing but this gate holds the two to the same names.

FAILS
  - a code file other than the reader, the writer and tests that READS `disk-survey.json` (names it as a string,
    alone or at a path's end), or that opens host.json itself (names a string ending in it) and reads one of the
    reader's host keys
    (`_HOST_C_INTS`, `_HOST_C_TEXTS`: `.get("key"`, or `["key"]` not assigned to) — a second reader. A caller that
    reads the reader's answer (facts_of's dict) names no host.json, and a key as a field of one's own is no read;
  - a host key of the reader (those two, plus vhdx_sparse, c_free, c_total) that the writer does not write as
    `"<key>":`, and a survey field (`SURVEY_FIELDS`) it does not write as `<field> =` (a hashtable's key, quoted or
    not, not a `$variable`) in the survey's own objects (`$doc = [pscustomobject]@{…}`, `$rows.Add([pscustomobject]
    @{…})` in the `Invoke-Survey…` functions: the cache's `path`, the state's `seconds` are not the survey's) —
    in its code: a name in its comments is not written;
  - a reader or writer it cannot find, or one whose constants it cannot read; and a scan that read no file.
Not read: docs (*.md) and the records of what was true then (issues/, context/, legacy/, ci-artifacts/). Not seen: a
survey path that is no string (`cat $POWER/disk-survey.json` unquoted) and a host key read as a property
(`.swap_vhdx`, `jq .swap_vhdx`) — a second reader written so passes.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

READER = "platform-base/machine/windows_disk.py"
WRITER = "scripts/windows/platform-disk-facts.ps1"
SKIP_DIRS = ("issues/", "context/", "legacy/", "ci-artifacts/", ".github/")
SELF = "scripts/refactor/windows-disk-contract-lint.py"
#: the reader's keys written by the facts line beside its constants
FIXED_HOST_KEYS = ("vhdx_sparse", "c_free", "c_total")
#: host keys read before this contract by a reader that cannot import Python: the shell's disk floor (scripts/lib.sh,
#: DGO-1393/DGO-2019) finds the vhdx's drive from vhdx_path, as it reads c_free and vhdx_sparse
SHARED = ("vhdx_path",)


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name.startswith("test_") or name.startswith("test-") or re.search(r"[._-]test\.[a-z]+$", name) is not None


def files(root: Path, untracked: bool) -> list[str]:
    args = ["git", "-C", str(root), "ls-files", "-z"]
    out = subprocess.run(args, capture_output=True, check=True).stdout.decode().split("\0")
    if untracked:
        out += subprocess.run(args + ["--others", "--exclude-standard"], capture_output=True,
                              check=True).stdout.decode().split("\0")
    return sorted({p for p in out if p})


def reader_constants(text: str) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for node in ast.parse(text).body:
        targets = node.targets if isinstance(node, ast.Assign) else ([node.target] if isinstance(node, ast.AnnAssign) else [])
        for t in targets:
            if isinstance(t, ast.Name) and t.id in ("_HOST_C_INTS", "_HOST_C_TEXTS", "SURVEY_FIELDS"):
                try:
                    found[t.id] = tuple(ast.literal_eval(node.value))
                except (ValueError, TypeError):
                    pass
    return found


def _bodies(code: str, head: str) -> list[str]:
    """The text of each block whose opening matches `head` (ending at its `{`), to its closing brace."""
    out = []
    for m in re.finditer(head, code):
        depth, i = 1, m.end()
        while i < len(code) and depth:
            depth += {"{": 1, "}": -1}.get(code[i], 0)
            i += 1
        out.append(code[m.end():i - 1])
    return out


def check(root: Path, untracked: bool = False) -> tuple[list[str], int]:
    findings: list[str] = []
    try:
        reader = (root / READER).read_text(encoding="utf-8")
        writer = (root / WRITER).read_text(encoding="utf-8-sig")
    except OSError as e:
        return [f"the contract's reader or writer is missing: {e}"], 0
    try:
        const = reader_constants(reader)
    except SyntaxError as e:
        return [f"{READER} does not parse: {e}"], 0
    missing = [k for k in ("_HOST_C_INTS", "_HOST_C_TEXTS", "SURVEY_FIELDS") if not const.get(k)]
    if missing:
        return [f"{READER}: cannot read {', '.join(missing)}"], 0
    host_keys = const["_HOST_C_INTS"] + const["_HOST_C_TEXTS"]
    # the writer's CODE: a key or a field named only in its comments is not written
    code = "\n".join(ln for ln in re.sub(r"<#.*?#>", "", writer, flags=re.S).split("\n")
                     if not ln.lstrip().startswith("#"))
    for key in host_keys + FIXED_HOST_KEYS:
        if f'"{key}":' not in code:
            findings.append(f"{WRITER}: does not write host key {key!r}, which {READER} reads")
    # the survey's own objects alone - its document (`$doc = [pscustomobject]@{…}`) and its rows
    # (`$rows.Add([pscustomobject]@{…})`) in the Invoke-Survey* functions: a field of the same name in another object
    # (the cache's `path`, the state's `seconds`, a helper's `kind`) is not the survey's
    survey_code = "\n".join(lit for body in _bodies(code, r"function\s+Invoke-Survey[\w-]*\s*\{")
                            for lit in _bodies(body, r"(?:\$rows\.Add\(|\$doc\s*=\s*)\[pscustomobject\]@\{"))
    if not survey_code:
        findings.append(f"{WRITER}: writes no survey (no $doc or $rows.Add object in a function Invoke-Survey…), "
                        f"which {READER} reads")
    for field in const["SURVEY_FIELDS"] if survey_code else ():
        # a hashtable's key (`@{ path = …; file = $true }`, quoted or not), not a variable of that name (`$file = …`)
        if not re.search(rf"(?<![$\w])(['\"]?){re.escape(field)}\1\s*=", survey_code):
            findings.append(f"{WRITER}: does not write survey field {field!r}, which {READER} reads")
    keys = [k for k in host_keys if k not in SHARED]
    # a READ: the survey's file named as a string, by its name or at the end of a path ("/data/power/disk-survey.json",
    # f"{power}/disk-survey.json", "$POWER\\disk-survey.json"); a key asked for — `.get("key"`, or `["key"]` that is
    # not assigned to. A key in a dict of one's own (`{"survey_at": …}`) is a name, not a read of host.json.
    alt = "|".join(map(re.escape, keys))
    guarded = re.compile(r"""["'](?:[^"'\n]*[/\\])?(disk-survey\.json)["']|get\(\s*["'](""" + alt +
                         r""")["']|\[\s*["'](""" + alt + r""")["']\s*\](?!\s*=[^=])""")
    wanted = {p for p in files(root, untracked)
              if not (p.startswith(SKIP_DIRS) or p.endswith(".md") or p in (READER, WRITER, SELF) or is_test(p))}
    read = len(wanted)
    # git's own search over the whole tree (seconds, where reading each file here took minutes at the HP's load);
    # binary files are left out (-I), and every line it finds is matched again here
    # one pass: the lines that name a guarded string, and those that open host.json themselves (a string that ends in
    # it) — a key read in a file that does not is read from the reader's own answer (facts_of's dict), as it should be
    opens_re = re.compile(r"""["'][^"']*host\.json["']""")
    # (POSIX ERE: a backslash inside brackets is itself, so [/\\] is a slash or a backslash)
    ere = ("[\"']([^\"']*[/\\\\])?disk-survey\\.json[\"']|[\"'](" + "|".join(keys) + ")[\"']|"
           "[\"'][^\"']*host\\.json[\"']")
    args = ["git", "-C", str(root), "grep", "-n", "-I", "-z"] + (["--untracked"] if untracked else []) + ["-E", ere]
    run = subprocess.run(args, capture_output=True)
    if run.returncode not in (0, 1):        # 1: nothing found; anything else: the search itself failed
        return findings + [f"git grep failed ({run.returncode}): {run.stderr.decode('utf-8', 'replace').strip()}"], 0
    # one record per line git printed: split on its newlines only (splitlines() also splits inside a line, on \x0c,
    # \x1c, \u2028 …)
    recs = [r.split("\0", 2) for r in run.stdout.decode("utf-8", "replace").split("\n") if r]
    recs = [r for r in recs if len(r) == 3 and r[0] in wanted]
    opens_host = {r[0] for r in recs if opens_re.search(r[2])}
    for parts in recs:
        m = guarded.search(parts[2])
        if m and (m.group(1) or parts[0] in opens_host):
            what = next(g for g in m.groups() if g)
            findings.append(f"{parts[0]}:{parts[1]}: reads {what!r} itself — a second reader; call {READER} "
                            f"(facts_of / host_facts / read_survey / accounted_rows / c_drive)")
    if read == 0:
        findings.append("read no file: nothing was checked")
    return findings, read


def self_test() -> int:
    reader = ('_HOST_C_INTS = ("vhdx_on_disk", "swap_vhdx")\n_HOST_C_TEXTS = ("survey_state",)\n'
              'SURVEY_FIELDS = ("updated_at", "items", "path", "bytes")\n')
    writer = ('$out += \',"c_free":\' + 1 + \',"c_total":\' + 2 + \',"vhdx_sparse":\' + 3\n'
              '$out += \',"vhdx_on_disk":\' + 1 + \',"swap_vhdx":\' + 2 + \',"survey_state":\' + 3\n'
              'function Invoke-SurveyWalk {\n    $doc = [pscustomobject]@{ updated_at = 1; items = @() }\n'
              '    [void]$rows.Add([pscustomobject]@{ path = 1; \'bytes\' = 2 })\n}\n')
    cases = [
        ("the contract as it is", {}, 0),
        ("a second reader of the survey", {"apps/x/scan.py": 'p = power / "disk-survey.json"\n'}, 1),
        ("a second reader of a host key, in shell",
         {"scripts/y.sh": "python3 -c \"import json; print(json.load(open('data/power/host.json')).get('swap_vhdx'))\"\n"},
         1),
        ("a host key read by subscript from host.json",
         {"apps/x/b.py": 'd = json.loads((p / "host.json").read_text())\nn = d[\'vhdx_on_disk\'] + 1\n'}, 1),
        ("a caller of the reader reads its answer", {"apps/x/d.py": 'f = windows_disk.host_facts(P, t)\nf.get("swap_vhdx")\n'},
         0),
        ("a key as a name of one's own, or assigned",
         {"apps/x/c.py": 'h = "host.json"\nout = {"survey_state": 1}\nout["swap_vhdx"] = 2\n'}, 0),
        ("a doc and a test may name them", {"apps/x/README.md": '"disk-survey.json"\n',
                                            "apps/x/test_scan.py": '"vhdx_on_disk"\n'}, 0),
        ("a mention outside quotes is no read", {"apps/x/notes.py": "# reads data/power/disk-survey.json via windows_disk\n"}, 0),
        ("a key the writer does not write", {READER: reader.replace('"swap_vhdx")', '"swap_vhdx", "recycle_bin")')}, 1),
        ("a survey field the writer does not write",
         {READER: reader.replace('"bytes")', '"bytes", "file")')}, 1),
        ("a reader without its constants", {READER: "x = 1\n"}, 1),
        ("no reader", {READER: None}, 1),
        ("a second reader of the survey by its full path",
         {"apps/x/full.py": 'd = json.load(open("/data/power/disk-survey.json"))\n'}, 1),
        ("a second reader of the survey in shell, through a variable", {"scripts/z.sh": 'jq .items "$POWER/disk-survey.json"\n'},
         1),
        ("a host key the writer names only in a comment",
         {WRITER: writer.replace(',"swap_vhdx":', ',"x":') + '# "swap_vhdx": is written elsewhere\n'}, 1),
        ("a survey field the writer has only as a variable",
         {READER: reader.replace('"bytes")', '"bytes", "file")'), WRITER: writer + '$file = 1\n'}, 1),
        ("a survey field the writer has only outside the survey's functions",
         {READER: reader.replace('"bytes")', '"bytes", "file")'), WRITER: writer + '$k0 = @{ file = 1 }\n'}, 1),
        ("a writer with no survey function", {WRITER: writer.replace("function Invoke-SurveyWalk", "function Get-Other")}, 1),
        ("a survey field only on a helper object inside the survey's function",
         {READER: reader.replace('"bytes")', '"bytes", "file")'),
          WRITER: writer.replace("function Invoke-SurveyWalk {\n", "function Invoke-SurveyWalk {\n    $files += "
                                 "[pscustomobject]@{ f = 1; file = 2 }\n")}, 1),
    ]
    bad = 0
    for name, change, want in cases:
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            tree = {READER: reader, WRITER: writer, "apps/x/app.py": "print(1)\n"}
            tree.update(change)
            for p, text in tree.items():
                if text is None:
                    continue
                (root / p).parent.mkdir(parents=True, exist_ok=True)
                (root / p).write_text(text)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            got, read = check(root)
            ok = len(got) == want
            bad += not ok
            print(("ok   " if ok else "FAIL ") + f"{name}: {len(got)} finding(s), {read} read" +
                  ("" if ok else f" (wanted {want}): {got}"))
    with tempfile.TemporaryDirectory() as t:     # an empty scan fails
        root = Path(t)
        for p, text in {READER: reader, WRITER: writer}.items():
            (root / p).parent.mkdir(parents=True, exist_ok=True)
            (root / p).write_text(text)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        got, read = check(root)
        ok = read == 0 and any("read no file" in g for g in got)
        bad += not ok
        print(("ok   " if ok else "FAIL ") + f"a scan that read no file fails: {got}")
    with tempfile.TemporaryDirectory() as t:     # --untracked sees work not yet committed
        root = Path(t)
        for p, text in {READER: reader, WRITER: writer, "apps/x/app.py": "print(1)\n"}.items():
            (root / p).parent.mkdir(parents=True, exist_ok=True)
            (root / p).write_text(text)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        (root / "apps/x/new.py").write_text("facts = json.load(open('host.json'))\nk = facts['survey_state']\n")
        ok = len(check(root)[0]) == 0 and len(check(root, untracked=True)[0]) == 1
        bad += not ok
        print(("ok   " if ok else "FAIL ") + "an untracked second reader: unseen by default, named with --untracked")
    print(f"self-test: {bad} failed" if bad else "self-test: all cases hold")
    return 1 if bad else 0


def main(argv: list[str]) -> int:
    if "--self-test" in argv:
        return self_test()
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                               check=True).stdout.strip())
    findings, read = check(root, untracked="--untracked" in argv)
    for f in findings:
        print("FAIL " + f)
    print(f"G146 windows-disk-contract: {read} files read, {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
