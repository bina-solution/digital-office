#!/usr/bin/env python3
"""A terminal for Claude Code's OWN sign-in: `claude auth login`, run in a PTY (DGO-4336).

The CLI's sign-in needs a terminal: piped, it cannot start its local listener and prints nothing (measured on 2.1.355,
2026-12-26). The browser is on the person's phone, not on this box, so the CLI shows a URL and waits at «Paste code here
if prompted»; Anthropic's page shows the person a code, and the person pastes it into the app's screen.

This bridge is the keyboard and nothing else (code.claude.com/docs/en/legal-and-compliance: «sign-in to a Claude account
must complete through Anthropic's own flow»; a developer may not «collect, store, or intermediate» credentials):
  - it says on stdout, one JSON line each: {"url": ...} once the URL is printed, {"prompt": true} once the CLI asks for
    the code, and {"exit": rc, "ok": bool, "said": "<the CLI's last words>"} when the CLI ends;
  - it reads ONE line from stdin — the code — and types it into the CLI. The code is never printed, logged or kept: it is
    cut out of everything the CLI echoes back, and so is any long token-like word;
  - the credential is written by the CLI itself, into its own CLAUDE_CONFIG_DIR. This file never reads it.

Usage: pty-login.py <claude> auth login --claudeai [--email <address>]
"""
import fcntl
import json
import os
import pty
import re
import select
import signal
import struct
import sys
import termios
import time

LIMIT_S = 600                     # a sign-in left open longer than this is given up (Anthropic's code expires before)
ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b[()][A-Z0-9]|\x1b[=>]")
URL = re.compile(r"https://(?:claude\.ai|claude\.com|platform\.claude\.com|console\.anthropic\.com)/[^\s\"'<>]*oauth[^\s\"'<>]*")
LONG = re.compile(r"[A-Za-z0-9_#\-]{24,}")


def say(**kv):
    sys.stdout.write(json.dumps(kv, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def clean(raw: bytes) -> str:
    return ANSI.sub("", raw.decode("utf-8", "replace"))


def main(argv):
    if not argv:
        say(exit=2, ok=False, said="no command")
        return 2
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)
    # a wide terminal: the URL is printed on one line, never wrapped into pieces
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 2000, 0, 0))
    text, url_said, prompt_said, code, began = "", False, False, None, time.time()
    stdin_open = True
    rc = None
    while True:
        if time.time() - began > LIMIT_S:
            os.kill(pid, signal.SIGTERM)
        fds = [fd] + ([sys.stdin] if stdin_open and code is None else [])
        try:
            r, _, _ = select.select(fds, [], [], 0.5)
        except (OSError, ValueError):
            r = []
        if fd in r:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                chunk = b""
            if not chunk:
                break
            text = (text + clean(chunk))[-20000:]
            if not url_said:
                m = URL.search(text)
                if m and re.search(r"\s", text[m.end():m.end() + 1] or "x"):
                    say(url=m.group(0))
                    url_said = True
            if not prompt_said and "Paste code" in text:
                say(prompt=True)
                prompt_said = True
        if sys.stdin in r:
            line = sys.stdin.readline()
            if not line:
                stdin_open = False
            else:
                code = line.strip()
                if code:
                    os.write(fd, code.encode("utf-8") + b"\r")
                else:
                    code = None
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            rc = os.waitstatus_to_exitcode(status)
            # what is still buffered in the terminal
            try:
                while select.select([fd], [], [], 0.1)[0]:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    text = (text + clean(chunk))[-20000:]
            except OSError:
                pass
            break
    if rc is None:
        _, status = os.waitpid(pid, 0)
        rc = os.waitstatus_to_exitcode(status)
    tail = text
    if code:
        tail = tail.replace(code, "…")
    tail = LONG.sub("…", URL.sub("<url>", tail))
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip() and not set(ln.strip()) <= set("·✢*✶✻✽ ")]
    say(exit=rc, ok=rc == 0, said=" | ".join(lines[-3:])[:400])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
