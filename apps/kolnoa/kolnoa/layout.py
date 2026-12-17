"""kolnoa/layout.py — a film is a folder. projects/<slug>/ holds everything one film needs (ai report x4435 §4):

    project.json   slug, title, idea, created, length
    brief.md       what the film is for, who it speaks to, the true claims it may make
    bible/         bible.md: characters, world, style
    script/        script.md: the Hebrew script and the shot list with timings
    boards/        board.py -> storyboard.html / storyboard.jpg
    voice/         cast.yaml: each voice and the consent behind it
    music/  sfx/   the score specs and the synthesized stems
    shots/         animatic.py and, later, one file per shot
    edit/          working frames (removed after an encode), timelines
    master/        the finished films (16:9 and 9:16) and their contact sheets
    pipeline/      scenes.py: the film's own drawings, shared by boards/ and shots/
"""
import datetime
import json
import os
import re
from pathlib import Path

DIRS = ["bible", "script", "boards", "voice", "music", "sfx", "shots", "edit", "master", "pipeline"]
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")


def home():
    return Path(os.environ.get("KOLNOA_HOME") or "/data/kolnoa/projects")


def check_slug(slug):
    if not SLUG.match(slug or ""):
        raise ValueError(f"«{slug}» is not a project name: 2–48 of a-z, 0-9 and «-», starting with a letter or digit")
    return slug


def path(slug):
    return home() / check_slug(slug)


def new(slug, title=None, idea=None, length="3:20"):
    p = path(slug)
    if (p / "project.json").exists():
        raise FileExistsError(f"the project {slug} already exists at {p}")
    for d in DIRS:
        (p / d).mkdir(parents=True, exist_ok=True)
    meta = {"slug": slug, "title": title or slug, "idea": idea or "", "length": length,
            "created": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    (p / "project.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stubs = {
        "brief.md": f"# {meta['title']}\n\nמה הסרט אומר, למי, ומה מותר לטעון (רק טענות אמיתיות).\n",
        "bible/bible.md": f"# {meta['title']} — ביבליה\n\n## דמויות\n\n## עולם\n\n## סגנון\n",
        "script/script.md": f"# {meta['title']} — תסריט\n\n| זמן | שוט | מה רואים | טקסט / קול |\n|---|---|---|---|\n",
        "voice/cast.yaml": "# every voice: who, which engine, and the written consent behind a cloned voice\nvoices: []\n",
    }
    for rel, body in stubs.items():
        f = p / rel
        if not f.exists():
            f.write_text(body, encoding="utf-8")
    return describe(slug)


def describe(slug):
    p = path(slug)
    if not (p / "project.json").exists():
        raise FileNotFoundError(f"no project {slug} under {home()} (./dgo kolnoa projects lists them)")
    meta = json.loads((p / "project.json").read_text(encoding="utf-8"))
    has = {
        "bible": (p / "bible/bible.md").exists(),
        "script": (p / "script/script.md").exists(),
        "board_code": (p / "boards/board.py").exists(),
        "storyboard": (p / "boards/storyboard.jpg").exists(),
        "animatic_code": (p / "shots/animatic.py").exists(),
        "voices": _count_voices(p / "voice/cast.yaml"),
    }
    masters = sorted(x.name for x in (p / "master").glob("*") if x.suffix in (".mp4", ".jpg")) if (p / "master").exists() else []
    missing = [d for d in DIRS if not (p / d).is_dir()]
    return meta | {"path": str(p), "has": has, "master": masters, "missing_dirs": missing}


def _count_voices(f):
    if not f.exists():
        return 0
    return sum(1 for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip().startswith("- "))


def projects():
    h = home()
    if not h.is_dir():
        return []
    return [describe(d.name) for d in sorted(h.iterdir()) if (d / "project.json").exists() and SLUG.match(d.name)]
