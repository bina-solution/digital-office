#!/usr/bin/env python3
"""test_engine_guard — no session and no tracked script sends `docker buildx history` (DGO-1872).

    python3 scripts/claude-hooks/test_engine_guard.py

It runs the hook as .claude/settings.json registers it (the very command line, JSON on stdin) and reads its verdict. No
command judged here is ever run: this test never talks to an engine.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOK = Path(__file__).resolve().with_name("engine-guard.py")
FAIL: list[str] = []
TOOLS = ("Bash", "Monitor", "PowerShell")

#: the command of 2026-12-28 00:27:46, word for word
THE_ONE = ("docker buildx history ls 2>/dev/null | head -4; docker top 1dd1e9f622fc -eo pid,etimes,args | grep -E "
           "'compose|build' | cut -c1-120; id=$(docker buildx history ls -q 2>/dev/null | head -1); timeout 8 docker "
           "buildx history logs --progress=plain ${id##*/} 2>&1 | tail -8 | cut -c1-200")

REFUSED = [
    THE_ONE,
    "docker buildx history ls",
    "cd /x && docker buildx history inspect abc",
    "timeout 8 docker buildx history logs abc",
    "sudo -n docker builder history ls",
    "/usr/bin/docker buildx history ls",
    "docker-buildx history ls",
    "/usr/libexec/docker/cli-plugins/docker-buildx history ls",
    "docker -H unix:///run/dgo-docker.sock buildx history ls",
    "docker --context x buildx --builder default history ls",
    "docker buildx --builder=default history ls",
    "docker \"buildx\" 'history' ls",
    "docker buildx \\\n  history ls",
    "id=$(docker buildx history ls -q | head -1)",
    "echo \"last: $(docker buildx history ls -q)\"",
    "echo `docker buildx history ls`",
    "bash -c 'docker buildx history ls'",
    "bash -lc \"cd /x && docker buildx history ls\"",
    "ssh host 'docker buildx history ls'",
    "wsl.exe -d Ubuntu -u root -- bash -lc \"docker buildx history ls\"",
    "bash <<'E'\ndocker buildx history ls\nE",
    "if true; then docker buildx history ls; fi",
    "docker ps\ndocker buildx history ls\n",
    "echo start; docker buildx history ls",
    # the second reader's (2026-12-28): each of these went through the first version
    "echo '=== builds ==='\ndocker buildx history ls",
    "git log -3\ndocker buildx history ls",
    "bash <<'E'\necho a\ndocker buildx history ls\nE",
    "n=$((1<<20)); head -c $n f\ndocker buildx history ls",
    "grep x <<< \"$v\"\ndocker buildx history ls",
    "grep -n '<<EOF' f\ndocker buildx history ls",
    "cat <<E > s.md\nlast $(docker buildx history ls -q)\nE",
    "cat <<E > s.md\nlast `docker buildx history ls -q`\nE",
    "watch -n5 'docker buildx history ls'",
    "echo 'docker buildx history ls' | bash",
    "echo docker buildx history ls | sudo -n sh",
    "cat <<'E' | sudo bash\ndocker buildx history ls\nE",
    "docker --context builder buildx --builder builder history ls",
]
ALLOWED = [
    "docker buildx history --help",
    "docker buildx ls",
    "docker buildx build -t x .",
    "docker history mydgo-azaria",
    "docker image history mydgo-azaria",
    "docker builder prune -f",
    "git log --oneline | grep history",
    "grep -rn 'docker buildx history' scripts",
    "grep -rn docker.buildx.history scripts",
    "git commit -m 'never run docker buildx history on an office'",
    "git commit -F - <<'MSG'\nthe guard: `docker buildx history ls` is refused\nMSG",
    "cat > /tmp/note.md <<'E'\ndocker buildx history ls crashed the engine\nE",
    "./dgo project-pln tasks comment DGO-1872 --comment 'docker buildx history ls is refused'",
    "echo docker buildx history ls",
    "docker ps  # never docker buildx history ls",
    "docker exec x cat /data/history",
    "docker buildx build -t history .",
    "history | tail",
    "echo 'an unclosed quote about history",
    "cat > a.md <<'END-DOC'\ndocker buildx history ls\nEND-DOC",
    "cat > a.md <<\\EOF\ndocker buildx history ls\nEOF",
    "cat > a.md <<'E'\n    E\ndocker buildx history ls\nE",
    "git commit -F - <<MSG\nthe guard: \\`docker buildx history ls\\` is refused\nMSG",
    "git commit -m \"\\`docker buildx history ls\\` is refused\"",
    "wsl.exe -d Ubuntu -- grep -rn 'docker buildx history' /x",
    "wsl.exe -d Ubuntu -- git -C /x commit -m 'docker buildx history ls is refused'",
    "rg -t sh 'docker buildx history'",
    "if true; then echo docker buildx history ls; fi",
    "grep -rn 'docker buildx history' scripts | sort | head",
]
#: long commands: read in a moment, not in seconds (a hook that times out is a guard that is not there)
LONG = [
    "docker" + " --opt val" * 2000 + " history",
    "docker buildx" + " --debug" * 2000 + " x y history",
    "printf x" + " 'a history b'" * 5000,
    "cat x" + ' "a b"' * 20000 + " history",
    "cat > f <<'E'\n" + "a history line\n" * 14000 + "E",
]


def registered() -> str:
    """The hook's own command line in .claude/settings.json; the test fails when it is not there."""
    doc = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    for group in doc["hooks"]["PreToolUse"]:
        for h in group["hooks"]:
            if "engine-guard.py" in h["command"]:
                if set(group["matcher"].split("|")) != set(TOOLS) or "if" in h:
                    FAIL.append(f"the hook must see every command of {TOOLS}: a filter misses `timeout 8 docker …` and `$(…)`")
                return h["command"]
    FAIL.append("engine-guard.py is not registered in .claude/settings.json")
    return ""


def verdict(line: str, payload: str, root: Path = ROOT) -> str:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root)}
    p = subprocess.run(["sh", "-c", line], input=payload, capture_output=True, text=True, encoding="utf-8", env=env)
    if p.returncode:
        return f"exit {p.returncode}: {p.stderr[:120]}"
    if not p.stdout.strip():
        return "allow"
    return json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"]


def main() -> int:
    line = registered()
    if line:
        for want, commands in (("deny", REFUSED), ("allow", ALLOWED)):
            for c in commands:
                got = verdict(line, json.dumps({"tool_name": "Bash", "tool_input": {"command": c}}))
                if got != want:
                    FAIL.append(f"want {want}, got {got}: {c[:110]!r}")
        for bad in ("", "not json about history", '{"tool_name": "Bash", "tool_input": "history"}'):
            if verdict(line, bad) != "allow":
                FAIL.append(f"a payload it cannot read must pass: {bad!r}")
        for tool in TOOLS:
            if verdict(line, json.dumps({"tool_name": tool, "tool_input": {"command": THE_ONE}})) != "deny":
                FAIL.append(f"{tool} runs a command too, and it went through")
        # a checkout without the file (a part of a commit taken): exit 2 would refuse every command that says «history»
        got = verdict(line, json.dumps({"tool_name": "Bash", "tool_input": {"command": "history"}}), Path("/nonexistent"))
        if got != "allow":
            FAIL.append(f"a missing guard must not stop the work: {got}")

    # …and no tracked script holds it: what a file runs, the hook does not see
    spec = importlib.util.spec_from_file_location("engine_guard", HOOK)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    for c in LONG:
        t0 = time.process_time()
        if guard.asks_history(c):
            FAIL.append(f"refused, and asks nothing: {c[:60]!r}…")
        if time.process_time() - t0 > 2:
            FAIL.append(f"{time.process_time() - t0:.1f} s to read a long command: {c[:60]!r}…")
    listed = subprocess.run(["git", "-C", str(ROOT), "grep", "-lE", "history", "--", "dgo", "bbox", "scripts", "platform",
                             "platform-base", "apps", "packaging", ".github"], capture_output=True, text=True).stdout.split("\n")
    read = 0
    for rel in filter(None, listed):
        path = ROOT / rel
        if path.name in ("engine-guard.py", "test_engine_guard.py") or not path.is_file():
            continue
        if path.suffix not in ("", ".sh", ".yml", ".yaml", ".cmd", ".ps1") or path.stat().st_size > 2_000_000:
            continue
        read += 1
        for n, ln in enumerate(path.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if "history" in ln and guard.asks_history(ln):
                FAIL.append(f"{rel}:{n} asks an engine for its build history: {ln.strip()[:90]}")
    if not read:
        FAIL.append("no tracked script was read: the scan looked at nothing")

    for f in FAIL:
        print("  ✗", f)
    print("test_engine_guard:", f"all passed ({len(REFUSED)} refused, {len(ALLOWED)} allowed, {read} scripts read)"
          if not FAIL else f"{len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
