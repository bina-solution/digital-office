"""The `shot` hook takes a page, never a flag — offline, it never reaches the browser.

    python3 apps/browser42/test_shot_args.py

`dgo b42 shot --help` opened «https://--help» in the office browser (measured 2026-12-04, the Shabbat's 3.2), and
`shot <url> --full` took the small picture without a word. Every case here exits before `task start`, so no tab is
opened and no lock is taken.
"""
from __future__ import annotations

import pathlib
import subprocess

HOOK = pathlib.Path(__file__).resolve().parent / "hooks" / "shot"


def run(*args):
    return subprocess.run(["bash", str(HOOK), *args], capture_output=True, text=True, timeout=20)


def test_help_prints_the_usage_and_opens_nothing():
    for flag in ("--help", "-h"):
        r = run(flag)
        assert r.returncode == 0, (flag, r.returncode, r.stderr)
        assert "usage: dgo b42 shot <url> [full]" in r.stdout


def test_any_other_flag_is_refused_not_opened_as_a_site():
    r = run("--forward")
    assert r.returncode == 2
    assert "is a flag, not a page" in r.stderr and "https://" not in r.stderr


def test_a_second_word_other_than_full_is_refused():
    r = run("example.com", "--full")
    assert r.returncode == 2
    assert "not '--full'" in r.stderr


def test_no_argument_is_the_usage():
    r = run()
    assert r.returncode == 2 and "usage:" in r.stderr


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    raise SystemExit(1 if failed else 0)
