#!/usr/bin/env python3
"""test_follow_suite_3.py — parts 5 and 6 of the take's own suite, beside each other (DGO-3836).

    python3 scripts/test_follow_suite_3.py

The third of the three G72 files of scripts/test_follow.sh. scripts/test_follow_suite.py runs parts 1 and 2,
scripts/test_follow_suite_2.py parts 3 and 4. This file runs parts 5 and 6 at the same time, under a budget of its own.
The why, the cut and the rules are scripts/ci/follow_suite.py's.
"""
import importlib.util
from pathlib import Path

# This file's ONE budget, as in scripts/test_follow_suite.py; G72_MEASURED likewise.
G72_TIMEOUT_S = 1800
G72_MEASURED = "656 s at load 24.7 on 4 cores (the Dell's gates runner ci-runner-agent-portable, 2026-12-20: part 5 71 checks in 656 s, part 6 75 in 592 s, beside each other, every check passing)"

_spec = importlib.util.spec_from_file_location("follow_suite", Path(__file__).resolve().parent / "ci" / "follow_suite.py")
follow_suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(follow_suite)
raise SystemExit(follow_suite.main(__file__, G72_TIMEOUT_S))
