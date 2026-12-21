#!/usr/bin/env python3
"""test_follow_suite_2.py — parts 3 and 4 of the take's own suite, beside each other (DGO-3836).

    python3 scripts/test_follow_suite_2.py

The second of the three G72 files of scripts/test_follow.sh. scripts/test_follow_suite.py runs parts 1 and 2,
scripts/test_follow_suite_3.py parts 5 and 6. This file runs parts 3 and 4 at the same time, under a budget of its own.
The why, the cut and the rules are scripts/ci/follow_suite.py's.
"""
import importlib.util
from pathlib import Path

# This file's ONE budget, as in scripts/test_follow_suite.py; G72_MEASURED likewise.
G72_TIMEOUT_S = 1800
G72_MEASURED = "603 s at load 23.5 on 4 cores (the Dell's gates runner ci-runner-agent-portable, 2026-12-20: part 3 82 checks in 603 s, part 4 64 in 487 s, beside each other, every check passing)"

_spec = importlib.util.spec_from_file_location("follow_suite", Path(__file__).resolve().parent / "ci" / "follow_suite.py")
follow_suite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(follow_suite)
raise SystemExit(follow_suite.main(__file__, G72_TIMEOUT_S))
