#!/usr/bin/env python3
"""test_follow_suite.py — parts 1 and 2 of the take's own suite, beside each other (DGO-2123, DGO-3836).

    python3 scripts/test_follow_suite.py

scripts/test_follow.sh holds the take of every office: follow.sh takes only a green version, keeps it only while the
office stays healthy, never loses an office's own changes, and pulls a ready-made image only where it is the office's
own build. It plays every outside dependency of follow.sh by a stub: no engine, no office, no network. Its checks are
cut into six parts. This file runs the first two at the same time, scripts/test_follow_suite_2.py the next two and
scripts/test_follow_suite_3.py the last two, each under its own budget. The why, the cut and the rules are
scripts/ci/follow_suite.py's.
"""
import importlib.util
from pathlib import Path

# This file's ONE budget. G72 reads this line in place of its flat 900 s (plane-tests-lint.py budget(), capped at
# 1800), and the two parts share it less a minute. G72_MEASURED is what they took together on the Dell, in the gates
# job's own runner at its standing load. G72 compares it with the runner's load at the slow lane's start (--reach).
G72_TIMEOUT_S = 1800
G72_MEASURED = "846 s at load 26.7 on 4 cores (the Dell's gates runner ci-runner-agent-portable, 2026-12-20: part 1 51 checks in 525 s, part 2 54 in 846 s, beside each other, every check passing)"

_spec = importlib.util.spec_from_file_location("follow_suite", Path(__file__).resolve().parent / "ci" / "follow_suite.py")
follow_suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(follow_suite)
raise SystemExit(follow_suite.main(__file__, G72_TIMEOUT_S))
