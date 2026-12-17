"""hebrew-states.py — the states a NEW project is born with, in the office's language (Hebrew, or English).

    RUN python3 /app/patches/hebrew-states.py     (Dockerfile, build time)

WHY. `plane/db/models/state.py` carries `DEFAULT_STATES` — the six states every fresh project gets:
Backlog, Todo, In Progress, Done, Cancelled, Triage. Renaming them is not a translation of the UI
(that is `plane-he`): these are DATA written into the database the first time a project is created, so
a project made in the UI, by an import, or by any tool that does not rename states itself comes up in
English — and the owner's complaint about a new project is exactly that. The declared bootstrap
(`bootstrap.yaml`) and the plan applier already name their own states in Hebrew; this closes the hole
underneath both.

The names match the ones this office uses everywhere else (`bootstrap.yaml`, `plans/dgo-dev.yaml`), so
a project created by hand looks like a project created by a plan.

ONE IMAGE, EVERY OFFICE (DGO-3535, from DGO-3313). An English office's new project came up in Hebrew, so each name is
written as the office's choice — `"name": "מלאי" if _DGO_HE else "Backlog",` — read once from PLANE_LANGUAGE, which
entrypoint.sh exports from the office's locale.json. Unset, it is Hebrew: a Hebrew office is born with what it had.
"""

from __future__ import annotations

import pathlib
import sys

STATE_PY = pathlib.Path("/app/backend/plane/db/models/state.py")

# upstream name -> the office's name. The GROUP is untouched: code branches on it, people do not.
NAMES = {
    "Backlog": "מלאי",
    "Todo": "לביצוע",
    "In Progress": "בתהליך",
    "Done": "בוצע",
    "Cancelled": "בוטל",
    "Triage": "מיון",
}


# Read once, where DEFAULT_STATES is built: the office's language is the container's, not a request's.
CHOICE = ('import os  # the office\'s language — patches/hebrew-states.py (DGO-3535)\n'
          '_DGO_HE = (os.environ.get("PLANE_LANGUAGE") or "he") == "he"\n\n'
          'DEFAULT_STATES = [')


def main() -> int:
    if not STATE_PY.exists():
        print(f"hebrew-states: {STATE_PY} is missing — the image layout changed, refusing to guess")
        return 1
    src = STATE_PY.read_text(encoding="utf-8")
    if "_DGO_HE = " in src:
        print("hebrew-states: already applied")
        return 0
    # Every anchor must be present BEFORE we touch anything: a partial rename would leave a project with some states
    # in Hebrew and some in English, which is worse than none.
    missing = [u for u in NAMES if src.count(f'"name": "{u}",') != 1]
    if missing or src.count("DEFAULT_STATES = [") != 1:
        print(f"hebrew-states: upstream DEFAULT_STATES changed — not found once: {', '.join(missing) or 'DEFAULT_STATES'}")
        return 1
    out = src.replace("DEFAULT_STATES = [", CHOICE)
    for up, he in NAMES.items():
        out = out.replace(f'"name": "{up}",', f'"name": "{he}" if _DGO_HE else "{up}",')
    STATE_PY.write_text(out, encoding="utf-8")
    print("hebrew-states: DEFAULT_STATES follow the office's language — " + ", ".join(
        f"{he}/{up}" for up, he in NAMES.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
