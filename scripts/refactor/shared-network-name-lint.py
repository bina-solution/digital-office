#!/usr/bin/env python3
"""shared-network-name-lint — gate G120: the shared network's docker NAME comes from one place (DGO-2368).

    python3 scripts/refactor/shared-network-name-lint.py              # list every place; exit 0 (WARN, stage 1)
    python3 scripts/refactor/shared-network-name-lint.py --strict     # …and exit 1 while one is left
    python3 scripts/refactor/shared-network-name-lint.py --self-test  # prove it can find one, and passes the rest

WHY
Every service of an office joins `traefik-network`. It is the network's KEY in every compose file, and by
default its docker NAME. An office installed BESIDE another stack on the same engine must not join that stack's
`traefik-network` (both answer to redis, n8n, portainer… and would cross-wire by DNS with no error anywhere), so
its .env gives the network another name (`BBOX_SHARED_NETWORK`). The compiler reads, checks and writes that name
— `.generated/shared-network.override.yml`, which also hands every container the variable — and compose, the
edge's labels and `ensure_network` follow it.

Code that names the network by its default NAME does not: `docker run --network traefik-network`, a
`--filter network=traefik-network`, `NETWORK = "traefik-network"`, `${X:-traefik-network}`. On a named office each
one silently reaches the OTHER stack's network: `dgo via` would exec into the neighbour's first container, the
computers door would read the neighbour's subnet into the host's `authorized_keys`, the nightly backup's helper
could not reach the office's own data-management (the second reader of DGO-2368, 2026-11-24, listed twelve).
This gate lists them, and then holds the line.

STAGED, AS A TIGHTENED CONTRACT IS (AGENTS.md non-negotiable 8): it WARNS today (exit 0, every place listed) and
refuses (`--strict`, then the default) once every caller has its source. The variable is not named in .env.ex
until then: an office cannot set it by following the documentation.

WHAT IS READ: every tracked file that is code an office runs — .py .sh .js .mjs .cjs .ts .go and the
extensionless scripts with a shebang (bbox, hooks, installers) — and the compose files. Not read: documents,
plans, issues, retired code, CI's own machines (.github/, which are no office), and tests (a test pins the
literal of its own fixture; it changes with its code).

WHAT IS A NAME USE (a comment line is not one; nor is the compose KEY `traefik-network:` / `- traefik-network`,
nor the label `traefik.docker.network=…`, which the overlay overrides for every service):
  --network traefik-network · --net=traefik-network · ${X:-traefik-network} · X=traefik-network
  --filter network=traefik-network · docker network inspect / create / connect / disconnect / rm … traefik-network
  "traefik-network" / 'traefik-network' as a string, in code and in shell (`.Networks "traefik-network"`)
  network_mode: traefik-network (compose)

WHAT CONSULTS THE ONE SOURCE (taken out of the line before it is read, so the rest of the line still counts):
  $(shared_network) — scripts/lib.sh's call of scripts/shared-network, the one reader of what the compiler wrote,
    for the host's shell (a script that does not load lib.sh calls that reader itself, and a line that does so holds
    no literal); scripts/shared_network.py is the same reader for Python on the host;
  os.environ.get("BBOX_SHARED_NETWORK") or "traefik-network" — code in a container, which the overlay handed it;
  ${BBOX_SHARED_NETWORK:-traefik-network} — ONLY in compose files (compose reads it from the .env the compiler
    checked) and in the scripts that run only inside a container (CONTAINER_ONLY, each with its reason). On the
    host nothing exports .env, so there it is always the default: the other stack's network.

THE ALLOWED (each with its reason, by path and line text): see ALLOWED below.
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

REPO = pathlib.Path(__file__).resolve().parents[2]
NAME = "traefik-network"

CODE_EXT = {".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".go"}
YAML_EXT = {".yml", ".yaml"}
NOT_READ = ("legacy/", "ai/", "context/private/research/", "data/", "issues/", "context/private/reports/", "digital-office/", ".github/",
            ".claude/", "ci-artifacts/", "apps/project-pln/plans/")

ASSIGN = re.compile(r"(?<![\w.])[A-Za-z_][A-Za-z0-9_]*=[\"']?" + NAME + r"\b")
SHELL_DEFAULT = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-" + NAME + r"\}")
CODE_PATTERNS = [
    ("a flag", re.compile(r"--net(?:work)?[= ]+[\"']?" + NAME + r"\b")),
    ("a shell default", SHELL_DEFAULT),
    ("a docker filter", re.compile(r"(?<![.\w])network=" + NAME + r"\b")),
    ("a docker network verb", re.compile(r"docker\s+network\s+(?:inspect|create|connect|disconnect|rm)\b[^|;&#]*\b" + NAME + r"\b")),
    ("an assignment", ASSIGN),
    ("a string", re.compile(r"[\"']" + NAME + r"[\"']")),
    ("a fallback after the reader", re.compile(r"\b(?:echo|printf)\b[^|;&#]*?(?<![\w.-])" + NAME + r"\b")),
]
#: A reader handed to a command as an ARGUMENT: a $(…) there never stops the script, so its refusal is swallowed and
#: the command gets an empty name. Read it once into a variable, with `|| die`, and hand the variable on.
INLINE_READER = re.compile(r"--net(?:work)?[= ]+[\"']?\$\((?:shared_network|bash [^)]*shared-network[^)]*)\)")
YAML_PATTERNS = [
    ("a compose default", SHELL_DEFAULT),
    ("an environment value", ASSIGN),
    ("a network mode", re.compile(r"network_mode:\s*[\"']?" + NAME + r"\b")),
]

#: What consults the one source; taken out of a line before the patterns read it.
CONSULTS_ANYWHERE = [
    re.compile(r"\$\(shared_network\)"),
    re.compile(r"os\.environ\.get\(\s*[\"']BBOX_SHARED_NETWORK[\"']\s*\)\s*or\s*[\"']" + NAME + r"[\"']"),
]
CONSULTS_IN_COMPOSE = re.compile(r"\$\{BBOX_SHARED_NETWORK:-" + NAME + r"\}")
#: Scripts that run ONLY inside a container the compiler handed BBOX_SHARED_NETWORK — so the variable is there.
CONTAINER_ONLY = {
    "platform-base/follow-runner/runner.sh": "the follow-runner service's own loop (its Dockerfile's command)",
}

#: (path, a piece of the line, why) — each one a place the default is SUPPOSED to be written.
ALLOWED = [
    ("platform/manager/reconcile.py", 'SHARED_NETWORK = "traefik-network"', "the key, and the compiler's default name"),
    ("packaging/dgo/internal/compiler/composefiles.go", '"traefik-network", "shared-network.override.yml"', "its Go twin"),
    ("platform-base/traefik/socket-proxy/proxy.py", '"traefik-network": {"IPAddress"', "the door's self-test fixture"),
    ("platform-base/traefik/socket-proxy/proxy.py", '["Networks"]["traefik-network"]', "the door's self-test fixture"),
    ("platform-base/traefik/socket-proxy/proxy.py", '"NetworkMode": "traefik-network"', "the door's self-test fixture"),
    ("scripts/shared-network", "printf 'traefik-network'", "the one shell reader's default, when no overlay names another"),
    ("scripts/shared_network.py", 'DEFAULT = "traefik-network"', "the one Python reader's default, when no overlay names another"),
    ("apps/bina-ds/self-update.sh", 'printf \'%s\' "${n:-traefik-network}"',
     "`office_network`'s default, when the container being replaced was handed no name"),
    ("apps/computers/docker-compose.yml", "COMPUTERS_NETWORK=${COMPUTERS_NETWORK:-traefik-network}",
     "the app reads this default as «not set» and takes the office's name (app.py NETWORK)"),
    ("apps/computers/app.py", '_ASKED != "traefik-network"', "the compose default, read as «not set»"),
    ("apps/sites/runtime.py", 'for want in (OFFICE_NETWORK, "traefik-network")',
     "another office's machine: its default network, after this office's own"),
    # the KEY, in compose the compiler generates (remote.override.yml's aliases): compose maps it to the name
    ("platform/manager/serve.py", '("traefik-network", dict([("aliases"', "a compose key the compiler writes"),
    ("packaging/dgo/internal/compiler/serve.go", 'ordered("traefik-network", ordered("aliases"', "its Go twin"),
    ("scripts/refactor/external-resource-lint.py", '"traefik-network": "created out-of-band', "a gate's table, by key"),
]
#: This gate's own file: its documentation and its self-test ARE the patterns.
SELF = "scripts/refactor/shared-network-name-lint.py"
#: Fewer files than this read is a blind listing, not a clean tree.
FLOOR = 200


def is_test(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return ("/tests/" in "/" + rel or name.startswith("test_") or name.endswith(("_test.go", ".test.js", ".test.mjs"))
            or name in ("selftest.py", "catalog_selftest.py"))


def is_comment(line: str) -> bool:
    return line.lstrip().startswith(("#", "//", "*", "/*", "<!--"))


def tracked() -> list[str]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def kind_of(rel: str, head: bytes | None = None) -> str:
    """'code', 'yaml' or '' (not read)."""
    if rel.startswith(NOT_READ) or is_test(rel) or rel == SELF:
        return ""
    ext = os.path.splitext(rel)[1]
    if ext in CODE_EXT:
        return "code"
    if ext in YAML_EXT:
        return "yaml"
    if ext == "":
        if head is None:
            try:
                with open(REPO / rel, "rb") as f:
                    head = f.read(2)
            except OSError:
                return ""
        return "code" if head[:2] == b"#!" else ""
    return ""


def findings_in(rel: str, text: str, kind: str) -> list[tuple[int, str, str]]:
    found = []
    for n, line in enumerate(text.split("\n"), 1):
        if is_comment(line):
            continue
        if kind == "code" and INLINE_READER.search(line):     # holds no literal name, and is still a finding
            found.append((n, "a reader inline (its refusal is swallowed)", line.strip()))
            continue
        if NAME not in line or any(rel == p and piece in line for p, piece, _ in ALLOWED):
            continue
        rest = line
        for rx in CONSULTS_ANYWHERE:
            rest = rx.sub("", rest)
        if kind == "yaml" or rel in CONTAINER_ONLY:
            rest = CONSULTS_IN_COMPOSE.sub("", rest)
        for what, rx in (YAML_PATTERNS if kind == "yaml" else CODE_PATTERNS):
            if rx.search(rest):
                found.append((n, what, line.strip()))
                break
    return found


def scan(files=None):
    read, found = 0, []
    for rel in (files if files is not None else tracked()):
        kind = kind_of(rel)
        if not kind:
            continue
        try:
            text = (REPO / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        read += 1
        for n, what, line in findings_in(rel, text, kind):
            found.append((rel, n, what, line))
    return read, found


def verdict(read: int, found: list, strict: bool) -> tuple[int, list[str]]:
    if read < FLOOR:
        return 1, [f"G120 FAIL — only {read} files read: the listing is blind, not clean"]
    if not found:
        return 0, [f"G120 PASS — {read} files read; the shared network's name is written only where it is supposed to be"]
    word = "FAIL" if strict else "WARN"
    lines = [f"G120 {word} — {len(found)} place(s) in {len({f[0] for f in found})} file(s) name the shared network by its "
             f"default docker name ({read} files read). On an office that names its own (BBOX_SHARED_NETWORK) each one "
             f"reaches the other stack's network. Give it the one source (DGO-2368 round 2):"]
    lines += [f"  {rel}:{n}  [{what}]  {line[:140]}" for rel, n, what, line in found]
    return (1 if strict else 0), lines


def run(strict: bool) -> int:
    read, found = scan()
    code, lines = verdict(read, found, strict)
    print("\n".join(lines))
    return code


def self_test() -> int:
    cases = [
        # (file, line, expected to be found)
        ("scripts/x.sh", "docker run --rm --network traefik-network img", True),
        ("scripts/x.sh", 'docker run --network="${FOLLOW_NETWORK:-traefik-network}" img', True),
        ("scripts/x.sh", "docker run --net=traefik-network img", True),
        ("scripts/x.sh", "docker ps --filter network=traefik-network -q", True),
        ("scripts/x.sh", "docker network inspect traefik-network >/dev/null", True),
        ("scripts/x.sh", 'NETWORK="${NETWORK:-traefik-network}"', True),
        ("scripts/x.sh", "NET=traefik-network", True),
        ("scripts/x.sh", "  --format '{{index .NetworkSettings.Networks \"traefik-network\" \"IPAddress\"}}'", True),
        ("apps/a/app.py", 'NETWORK = os.environ.get("X", "traefik-network")', True),
        ("apps/a/app.py", "edge['network'] = 'traefik-network'", True),
        ("apps/a/docker-compose.yml", "      - COMPUTERS_NETWORK=${COMPUTERS_NETWORK:-traefik-network}", True),
        ("apps/a/docker-compose.yml", "      - DATA_RUN_NETWORK=traefik-network", True),
        ("apps/a/docker-compose.yml", "    network_mode: traefik-network", True),
        # the reader misused: a fallback after it, a bare default printed, the reader inline as an argument
        ("scripts/x.sh", 'NET="$(shared_network || echo traefik-network)"', True),
        ("scripts/x.sh", "printf %s traefik-network", True),
        ("scripts/x.sh", 'docker run --network "$(shared_network)" img', True),
        ("scripts/x.sh", 'docker run --network "$(bash "$R/scripts/shared-network" "$R")" img', True),
        # the one source consulted, and the line still read for what else it says
        ("scripts/x.sh", 'docker run --network "${BBOX_SHARED_NETWORK:-traefik-network}" img', True),   # host: never set
        ("scripts/x.sh", "docker run --network traefik-network -e BBOX_SHARED_NETWORK=x img", True),
        ("scripts/x.sh", "docker run --network traefik-network img  # see shared_network", True),
        # not name uses
        ("scripts/x.sh", "# docker run --network traefik-network (a comment)", False),
        ("apps/a/app.py", "    # the GATEWAY of the `traefik-network` bridge", False),
        ("apps/a/docker-compose.yml", "      - traefik.docker.network=traefik-network", False),
        ("apps/a/docker-compose.yml", "  traefik-network:", False),
        ("apps/a/docker-compose.yml", "      - traefik-network", False),
        ("platform-base/traefik/docker-compose.yml", "    - --providers.docker.network=traefik-network", False),
        ("apps/a/app.py", "x = 'the docker network, traefik-network, in prose'", False),
        ("platform/manager/reconcile.py", 'SHARED_NETWORK = "traefik-network"', False),
        ("scripts/shared-network", "if [ ! -e \"${f}\" ]; then printf 'traefik-network'; exit 0; fi", False),
        ("apps/a/docker-compose.yml", "      - X_NETWORK=${X_NETWORK:-${BBOX_SHARED_NETWORK:-traefik-network}}", False),
        ("apps/a/app.py", 'NET = os.environ.get("X") or os.environ.get("BBOX_SHARED_NETWORK") or "traefik-network"', False),
        ("apps/a/hooks/x", 'NETWORK="${NETWORK:-$(shared_network)}"', False),
        ("scripts/x.sh", 'OFFICE_NET="$(shared_network)" || die "no name to read"', False),
        ("scripts/x.sh", 'docker run --rm --network "${OFFICE_NET}" img', False),
        ("platform-base/follow-runner/runner.sh", '--network "${FOLLOW_NETWORK:-${BBOX_SHARED_NETWORK:-traefik-network}}"', False),
    ]
    bad = []
    caught = sum(1 for c in cases if c[2])
    for rel, line, want in cases:
        kind = "yaml" if rel.endswith(".yml") else "code"
        got = bool(findings_in(rel, line, kind))
        if got != want:
            bad.append(f"{'missed' if want else 'flagged'}: {rel}: {line}")
    for rel, want in (("apps/a/test_x.py", True), ("apps/a/tests/x.sh", True), ("apps/a/app.py", False)):
        if is_test(rel) != want:
            bad.append(f"is_test({rel}) != {want}")
    for rel, head in ((".github/workflows/ci.yml", None), (NOT_READ[0] + "old.py", None), ("apps/a/test_x.py", None),
                      (SELF, None), ("apps/a/hooks/notes", b"no")):
        if kind_of(rel, head):
            bad.append(f"{rel} is read, and must not be")
    if kind_of("apps/a/hooks/door", b"#!") != "code":
        bad.append("an extensionless script with a shebang is not read")
    # the verdict: a blind listing fails; warn lists and passes; --strict refuses; nothing found passes
    one = [("scripts/x.sh", 1, "a flag", "docker run --network traefik-network")]
    for (read, found, strict), want, says in (((FLOOR - 1, [], False), 1, "blind"), ((FLOOR, one, False), 0, "G120 WARN"),
                                              ((FLOOR, one, True), 1, "G120 FAIL"), ((FLOOR, [], True), 0, "G120 PASS")):
        code, lines = verdict(read, found, strict)
        if code != want or says not in lines[0] or (found and "scripts/x.sh:1" not in "\n".join(lines)):
            bad.append(f"verdict(read={read}, found={len(found)}, strict={strict}) = {code} {lines[:1]}, not {want} «{says}»")
    for b in bad:
        print("self-test FAIL:", b)
    if bad:
        return 1
    print(f"shared-network-name-lint self-test: PASS ({len(cases)} lines: {caught} name uses caught — three of them "
          f"beside a consulted source — and {len(cases) - caught} others passed; what is not read is not read; a blind "
          f"listing fails, a warning passes, --strict refuses)")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    sys.exit(self_test() if "--self-test" in args else run("--strict" in args))
