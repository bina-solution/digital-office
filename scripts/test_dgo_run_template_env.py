#!/usr/bin/env python3
"""test_dgo_run_template_env.py — `dgo run` takes an unedited copy of .env.ex for no .env (GitHub #5, msg 5697).

`dgo install windows` (debian-install.sh) copied .env.ex, whose BUSINESS_NAME is empty on purpose, and the first
`dgo run` stopped on it. The block in dgo that takes such a copy away is read out of dgo itself and run in bash, with
office_holds_data and say stubbed, in a throwaway folder:
  1. .env byte for byte .env.ex, no data      → .env is gone (the local office is made next)
  2. the same copy, the checkout holds data    → .env stays (never fresh secrets over an office's volumes)
  3. .env one byte off the template            → .env stays (someone wrote in it)
  4. no .env.ex beside it                       → .env stays
Needs bash and nothing else.
"""
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = "BUSINESS_NAME=\nDGO_BRANCH=main\n"


def block() -> str:
    text = (ROOT / "dgo").read_text(encoding="utf-8")
    m = re.search(r"\n(\s+if \[ -f \"\$\{REPO_ROOT\}/\.env\" \] && \[ -f \"\$\{REPO_ROOT\}/\.env\.ex\" \] && cmp -s .*?\n\s+fi\n\s+fi\n)",
                  text, re.S)                       # the copy's block: its `if`, the data check inside it, both `fi`
    if not m:
        raise SystemExit("FAIL  the block that takes an unedited .env.ex copy away is not in dgo")
    return m.group(1)


def run(env: str | None, template: str | None, holds: int) -> bool:
    """True when .env is still there after the block ran."""
    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        if env is not None:
            (root / ".env").write_text(env, encoding="utf-8")
        if template is not None:
            (root / ".env.ex").write_text(template, encoding="utf-8")
        # under dgo's own `set -euo pipefail`: `office_holds_data; _held=$?` would end the run silently there (DGO-1782)
        script = ('set -euo pipefail\n'
                  f'REPO_ROOT="{root}"\nsay() {{ :; }}\ndie() {{ echo "DIE $*"; exit 9; }}\n'
                  f'office_holds_data() {{ return {holds}; }}\n'
                  f'office_unnamed() {{ ! grep -qE "^BUSINESS_NAME=.+" "${{REPO_ROOT}}/.env"; }}\n' + block()
                  + '\nif [ -f "${REPO_ROOT}/.env" ]; then echo KEPT; else echo GONE; fi\n')
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30).stdout.strip()
        return out == "KEPT"


def main() -> int:
    if not shutil.which("bash"):
        print("NOT RUN no bash on this machine")
        return 1
    cases = [
        ("an unedited copy, no data: taken away", run(TEMPLATE, TEMPLATE, 1), False),
        ("an unedited copy, the checkout holds data: kept", run(TEMPLATE, TEMPLATE, 0), True),
        ("an unedited copy, the engine cannot tell: kept", run(TEMPLATE, TEMPLATE, 2), True),
        ("one byte off the template: kept", run(TEMPLATE.replace("=\n", "=x\n", 1), TEMPLATE, 1), True),
        ("no .env.ex beside it: kept", run(TEMPLATE, None, 1), True),
        ("a template that names an office: its copy is that office's first .env, kept",
         run(TEMPLATE.replace("BUSINESS_NAME=", "BUSINESS_NAME=Acme"), TEMPLATE.replace("BUSINESS_NAME=", "BUSINESS_NAME=Acme"), 1),
         True),
    ]
    bad = [name for name, kept, want in cases if kept != want]
    for name in bad:
        print(f"FAIL  {name}")
    print(f"test_dgo_run_template_env: {len(cases) - len(bad)}/{len(cases)} hold")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
