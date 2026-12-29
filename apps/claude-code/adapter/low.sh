#!/bin/sh
# low.sh — a session's commands run behind its words (DGO-2907). Claude Code hands every shell command it starts to
# CLAUDE_CODE_SHELL_PREFIX as ONE argument (measured on 2.1.355). A command (a test, a grep, a build) goes at nice 10: on
# full cores Claude Code itself, and the next message's first word, go before it. A hook keeps its place — the CLI names
# the project to hooks alone (CLAUDE_PROJECT_DIR) — because it has a deadline, and one that misses it refuses the command
# it guards (office-branch.py, 10 s: seen twice on the HP at load 60, 2026-12-28).
[ -n "${CLAUDE_PROJECT_DIR:-}" ] && exec /bin/bash -c "$1"
exec nice -n 10 /bin/bash -c "$1"
