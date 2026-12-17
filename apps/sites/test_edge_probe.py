"""EXU-194: the edge's middleware catalogue is read with an exit code that means something.

`probe_edge` reads the file provider's `*.yaml`/`*.yml` from inside the edge container (through
`computers`' exec). The old read was `sh -c 'cat <dir>/*.yaml <dir>/*.yml 2>/dev/null'`: on an edge
with no `.yml` file the second glob stays literal, cat fails on it AFTER printing the `.yaml` files,
and every read was recorded as a failed command (42 of 42 on 29.11) while a real failure looked
the same.

No docker here: the fake `stdout_of` answers the container listing, and runs the catalogue read's
OWN command (the part after `docker exec <container>`) in a local shell against a temporary
directory, so what is tested is the command string `computers` really receives — run by THIS host's
`find` (GNU in sites' image). The edge's own busybox `find` was measured apart, in a throwaway of
the edge's image (EXU-194).

Run: python3 apps/sites/test_edge_probe.py   (exit 0 = every case passed). It imports sites'
`runtime`, which needs `requests`: G72 runs it with `--in-images`, in sites' own image.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runtime  # noqa: E402

EDGE = "traefik-test"
MW_A = "http:\n  middlewares:\n    compress:\n      compress: {}\n"
MW_B = "http:\n  middlewares:\n    security-headers:\n      headers:\n        stsSeconds: 1\n"


def probe(directory: str) -> tuple[dict, list[int]]:
    """`probe_edge` against a fake machine whose edge's file provider is `directory`."""
    codes: list[int] = []
    prefix = f"docker exec {shlex.quote(EDGE)} "

    def fake_stdout_of(machine_id, command, timeout=0, default=""):
        if command.startswith("for c in $(docker ps"):
            return (f"CTR {EDGE}\nNET traefik-network \n"
                    f"CMD {json.dumps(['--providers.file.directory=' + directory])}\n")
        assert command.startswith(prefix), f"unexpected command: {command[:80]}"
        p = subprocess.run(["sh", "-c", command[len(prefix):]], capture_output=True, text=True,
                           timeout=30)
        codes.append(p.returncode)
        return p.stdout or default

    saved = runtime.stdout_of
    runtime.stdout_of = fake_stdout_of
    try:
        return runtime.probe_edge("m"), codes
    finally:
        runtime.stdout_of = saved


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


FAILED: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILED.append(name)


def main() -> int:
    with tempfile.TemporaryDirectory() as root:
        # 1. the exampleu edge's shape: `.yaml` files only, beside acme.json
        only_yaml = os.path.join(root, "only-yaml")
        os.mkdir(only_yaml)
        write(os.path.join(only_yaml, "a.yaml"), MW_A)
        write(os.path.join(only_yaml, "b.yaml"), MW_B)
        write(os.path.join(only_yaml, "acme.json"), '{"secret-marker": 1}\n')
        res, codes = probe(only_yaml + "/")
        mws = res["edges"][0]["middlewares"]
        check("only .yaml files: the read exits 0", codes == [0], f"codes {codes}")
        check("only .yaml files: both catalogues are read",
              "compress" in mws and "security-headers" in mws, f"middlewares {mws}")

        # 2. `.yml` and `.yaml` together, and no trailing slash on the provider's directory
        both = os.path.join(root, "both")
        os.mkdir(both)
        write(os.path.join(both, "a.yaml"), MW_A)
        write(os.path.join(both, "b.yml"), MW_B)
        res, codes = probe(both)
        mws = res["edges"][0]["middlewares"]
        check(".yaml and .yml: the read exits 0", codes == [0], f"codes {codes}")
        check(".yaml and .yml: both are read", "compress" in mws and "security-headers" in mws,
              f"middlewares {mws}")

        # 3. a provider directory with no catalogue at all: an empty answer, not a failure
        empty = os.path.join(root, "empty")
        os.mkdir(empty)
        write(os.path.join(empty, "acme.json"), "{}\n")
        res, codes = probe(empty + "/")
        check("no yaml: exits 0 with an empty catalogue",
              codes == [0] and res["edges"][0]["middlewares"] == [], f"codes {codes}")

        # 3b. the provider directory is a symlink (its trailing `/` is what makes find enter it), and
        #     a directory whose own name ends in `.yaml` is not itself a match (`-mindepth 1`)
        link = os.path.join(root, "link")
        os.symlink(only_yaml, link)
        res, codes = probe(link)
        check("a symlinked provider directory is read", codes == [0]
              and "compress" in res["edges"][0]["middlewares"], f"codes {codes}")
        named = os.path.join(root, "conf.yaml")
        os.mkdir(named)
        write(os.path.join(named, "a.yaml"), MW_A)
        res, codes = probe(named + "/")
        check("a provider directory named *.yaml: exits 0, its files read", codes == [0]
              and "compress" in res["edges"][0]["middlewares"], f"codes {codes}")

        # 4. a real failure keeps its code: the directory is gone
        res, codes = probe(os.path.join(root, "gone") + "/")
        check("a missing directory still fails", len(codes) == 1 and codes[0] != 0, f"codes {codes}")
        check("a missing directory: an empty catalogue", res["edges"][0]["middlewares"] == [])

        # 5. only the catalogue: acme.json (the edge's certificates) is never read
        seen: list[str] = []
        prefix = f"docker exec {shlex.quote(EDGE)} "

        def spy(machine_id, command, timeout=0, default=""):
            if command.startswith("for c in $(docker ps"):
                return f"CTR {EDGE}\nCMD {json.dumps(['--providers.file.directory=' + only_yaml])}\n"
            out = subprocess.run(["sh", "-c", command[len(prefix):]], capture_output=True,
                                 text=True, timeout=30).stdout
            seen.append(out)
            return out

        saved = runtime.stdout_of
        runtime.stdout_of = spy
        try:
            runtime.probe_edge("m")
        finally:
            runtime.stdout_of = saved
        check("acme.json is not read", bool(seen) and all("secret-marker" not in s for s in seen))

    print(f"{'FAILED ' + str(len(FAILED)) if FAILED else 'all passed'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
