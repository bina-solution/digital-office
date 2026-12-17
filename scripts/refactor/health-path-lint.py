#!/usr/bin/env python3
"""health-path-lint — gate G134: a service this repo builds answers its health at /healthz.

WHY (the daily run 2026-12-14, slice 8.9 «one API, minimal and consistent»). The health address is the one route every
app has, and the one a person or a tool probes without reading the app: 59 healthchecks in the office's compose files
ask /healthz, and the services this repo builds answer it too — except a few that took /health, /v1/health or
/_health/. A second name for the same question is what makes «is it up?» a lookup instead of a habit.

WHAT IT CHECKS. Every tracked apps/*/ and platform-base/*/docker-compose.yml; in each, every service with a `build:`
(first-party, as G18 defines it — a third-party image names its own path, and that is its maker's choice); in its
healthcheck, every http(s) URL to localhost / 127.0.0.1 / 0.0.0.0. A path other than /healthz is a finding, keyed
(file, service, path). The ones that exist are a BASELINE — debt, not permission: the count may only go down, and a
count that fell without being recorded fails too (the old ceiling would still stand).

    python3 scripts/refactor/health-path-lint.py             # the check
    python3 scripts/refactor/health-path-lint.py --self-test # the shapes it catches and spares
"""
import pathlib
import re
import sys

import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::(?:\d+|\$\{[^}]+\}|\$\w+))?(/[A-Za-z0-9_./-]*)?")

#: (compose file, service, path) — measured 2026-12-14 on hp-dgo: 15 in 90 compose files. Shrink only. Some wrap a
#: server that is not ours to rename (the desktops' web desktop answers /, browser42's Chrome /json/version); they stay
#: here until the service in front of them answers /healthz itself.
BASELINE = {
    ("apps/apitools/docker-compose.yml", "apitools", "/"),
    ("apps/bina-claude/docker-compose.yml", "bina-claude", "/v1/health"),
    ("apps/bina-claude/docker-compose.yml", "bina-claude-desktop", "/"),
    ("apps/browser42/docker-compose.yml", "browser42-browser", "/json/version"),
    ("apps/cad/docker-compose.yml", "cad", "/"),
    ("apps/chat/docker-compose.yml", "chat", "/"),
    ("apps/element/docker-compose.yml", "element", "/v1/health"),
    ("apps/element/docker-compose.yml", "element-desktop", "/"),
    ("apps/indox/docker-compose.yml", "incoming-documents", "/health"),
    ("apps/llc-office/docker-compose.yml", "llc-office", "/health"),
    ("apps/mail/docker-compose.yml", "mailapi", "/"),
    ("apps/meet-zoom/docker-compose.yml", "meet-zoom-desktop", "/"),
    ("apps/project-pln/docker-compose.yml", "project-pln", "/api/instances"),
    ("apps/slack/docker-compose.yml", "slack", "/v1/health"),
    ("apps/slack/docker-compose.yml", "slack-desktop", "/"),
}


def findings(rel, text):
    """(rel, service, path) for every first-party healthcheck that asks a path other than /healthz."""
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return set()
    out = set()
    for name, svc in ((doc.get("services") or {}) if isinstance(doc, dict) else {}).items():
        if not isinstance(svc, dict) or "build" not in svc:
            continue
        test = (svc.get("healthcheck") or {}).get("test") if isinstance(svc.get("healthcheck"), dict) else None
        words = " ".join(test) if isinstance(test, list) else str(test or "")
        for m in URL.finditer(words):
            path = (m.group(1) or "/").rstrip("/") or "/"
            if path != "/healthz":
                out.add((rel, name, path))
    return out


def scan():
    # tracked files only: a compose another writer has not committed is not the office's yet, and CI sees git
    import subprocess
    rels = subprocess.run(["git", "-C", str(REPO), "ls-files", "apps/*/docker-compose.yml",
                           "platform-base/*/docker-compose.yml"], capture_output=True, text=True).stdout.split()
    files = sorted(REPO / r for r in rels if r.count("/") == 2)
    found = set()
    for f in files:
        found |= findings(f.relative_to(REPO).as_posix(), f.read_text(encoding="utf-8", errors="replace"))
    return files, found


def judge(found, baseline):
    out = [f"{r} {s}: its health is asked at {p} — the office's address is /healthz" for r, s, p in sorted(found - baseline)]
    out += [f"{r} {s}: {p} is in the baseline and no longer asked — take it out: the number only goes down"
            for r, s, p in sorted(baseline - found)]
    return out


def main():
    files, found = scan()
    if not files:
        print("G134 FAIL — no compose file read")
        return 1
    problems = judge(found, BASELINE)
    print(f"G134 — {len(files)} compose file(s) read; {len(found)} first-party healthcheck(s) off /healthz "
          f"({len(BASELINE)} in the baseline)")
    for p in problems:
        print(f"  FAIL  {p}")
    print("G134 " + ("FAIL" if problems else "PASS"))
    return 1 if problems else 0


def self_test():
    a = "services:\n  web:\n    build: .\n    healthcheck:\n      test: [CMD, curl, -f, http://localhost:8080/health]\n"
    b = "services:\n  web:\n    build: .\n    healthcheck:\n      test: [CMD, curl, -f, http://127.0.0.1:8080/healthz]\n"
    c = "services:\n  db:\n    image: x\n    healthcheck:\n      test: [CMD, curl, -f, http://localhost/v1/health]\n"
    d = "services:\n  web:\n    build: .\n    healthcheck:\n      test: wget -qO- http://localhost:3000/healthz/\n"
    cases = [
        (findings("a", a), {("a", "web", "/health")}, "a built service on /health is found"),
        (findings("b", b), set(), "/healthz passes"),
        (findings("c", c), set(), "a third-party image is its maker's"),
        (findings("d", d), set(), "a string test and a trailing slash still read /healthz"),
        (findings("e", d.replace("localhost:3000", "localhost:${PORT}")), set(), "a port written as a variable"),
        (findings("f", "services:\n  web:\n    build: .\n    healthcheck:\n      test:\n        - CMD\n        - curl\n"
                           "        - 'http://[::1]:8080/health'\n"), {("f", "web", "/health")}, "[::1] is localhost too"),
        (judge({("a", "web", "/health")}, {("a", "web", "/health")}), [], "the baseline holds"),
        (len(judge({("a", "web", "/health")}, set())), 1, "a new one fails"),
        (len(judge(set(), {("a", "web", "/health")})), 1, "a fixed one not taken out fails"),
    ]
    bad = 0
    for got, want, what in cases:
        if got != want:
            bad += 1
            print(f"  self-test FAIL: {what}: got {got!r}")
    print(f"G134 self-test: {len(cases) - bad} of {len(cases)} as intended")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main())
