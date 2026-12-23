#!/usr/bin/env python3
"""azaria-context-lint — gate G144: Azaria's context is ONE main file per language, each in its language (DGO-3962).

    python3 scripts/refactor/azaria-context-lint.py               # the checkout
    python3 scripts/refactor/azaria-context-lint.py --self-test   # proves it tells the shapes apart

WHY. The owner (msg 7030): «חייב לאחד את זה למקסימום קובץ אחד ראשי של קונטקסט ... ואסור שיהיה יותר מקובץ אחד ראשי
ותמיד בשפה של הלשכה». Measured before the change, a fresh Azaria session opened with ~74 KB from nine places: a
persona in the preset, AGENTS.md (English), an apps index, Claude's memory index (English), the office's language as
JSON, the harness's identity and tool notes, its session-info, skills and time turns (English). Now one row of the
preset (`office-context`, `mode: main`) reads `apps/azaria/context/azaria.<lang>.md` for the office's language and
owns the system message; everything else is read on demand from that file's index.

FAILS:
  (a) a file in apps/azaria/context/ that is not `azaria.<lang>.md` for a language the platform supports
      (platform/manager/reconcile.py LANGUAGES) — a second main file — and a supported language with no file;
  (b) a main file whose prose (kept_language's reading: code, paths, quotes, ids taken out; `{{model}}`-style
      variables and `{name}` placeholders too) has ONE word of another language, or fewer than MIN_WORDS of its own;
      a `{{variable}}` other than the harness's two ({{model}}, {{provider}}): one would fail every turn;
  (c) the group relay's first message: a `BRIEF.md` with no language, or a supported language with no
      `BRIEF.<lang>.md`, or a brief not in its language (as (b));
  (d) Azaria's preset (apps/azaria/harness/profile/agent-presets/azaria/preset.patch.yml) with a row that puts text
      into the session other than the main row: a persona, AGENTS.md (agent-instructions), the time, the skills
      catalog, or any office-context row that is not THE main row; and a preset with no main row, or one whose path
      is not the context folder's `azaria.{lang}.md`.
Reading no main file, no brief or no preset row FAILS: a scan that read nothing proves nothing.
"""
import ast
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CONTEXT_DIR = "apps/azaria/context"
MAIN_NAME = re.compile(r"^azaria\.([a-z]{2})\.md$")
MAIN_PATH = CONTEXT_DIR + "/azaria.{lang}.md"
RELAY_DIR = "apps/azaria-group/relay"
PRESET = "apps/azaria/harness/profile/agent-presets/azaria/preset.patch.yml"
RECONCILE = "platform/manager/reconcile.py"
#: the harness's prompt variables (0.2.x): any other `{{…}}` throws on every turn
VARIABLES = {"model", "provider"}
#: rows that put text into a session, each named by what it injects
INJECTORS = {
    "@deepseek-ai/dsh-persona": "a persona",
    "@deepseek-ai/dsh-agent-instructions": "AGENTS.md (workspace instructions)",
    "@deepseek-ai/dsh-time-context": "the time turn",
    "@deepseek-ai/dsh-skill-filesystem": "the skills catalog",
    "@deepseek-ai/dsh-tool-skill": "the skills catalog",
}
OFFICE_CONTEXT = "@bina/dsh-office-context"
MIN_WORDS = 50


def languages(root: str) -> list:
    """The languages the platform supports: the keys of reconcile.py's LANGUAGES literal (read, never imported)."""
    tree = ast.parse(open(os.path.join(root, RECONCILE), encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "LANGUAGES" for t in node.targets):
            return sorted(ast.literal_eval(node.value).keys())
    return []


def _kept_language(root: str):
    sys.path.insert(0, os.path.join(root, "apps/project-pln"))
    try:
        import kept_language  # noqa: PLC0415 — the office's one reading of «which language is this prose»
        return kept_language
    finally:
        sys.path.pop(0)


_GROUP_AT = re.compile(r"\{\{([^{}]*)\}\}")       # the harness's own grammar (dsh-system-prompt `interpolate`)
_VARIABLE_NAME = re.compile(r"[a-z][a-z0-9_]*")


def variable_findings(text: str) -> list:
    """What the harness's interpolation throws on, read the way it reads: every `{{` is a reference when a `}}` follows
    anywhere; a reference is `{{name}}` exactly, and the name is one it knows. Code blocks are not spared: it reads them."""
    out, at = [], text.find("{{")
    while at >= 0:
        group = _GROUP_AT.match(text, at)
        if group is None:
            if text.find("}}", at + 2) >= 0:
                out.append(f"a malformed reference at {text[at:at + 16]!r}")
            at = text.find("{{", at + 2)
            continue
        name = group.group(1)
        if not _VARIABLE_NAME.fullmatch(name):
            out.append(f"a malformed reference {group.group(0)!r}")
        elif name not in VARIABLES:
            out.append(f"{group.group(0)} — the harness knows only {{{{model}}}} and {{{{provider}}}}")
        at = text.find("{{", group.end())
    return out


def language_findings(text: str, lang: str, where: str, kl, variables: bool = True) -> list:
    out = [f"{where}: {f}, and it fails every turn" for f in variable_findings(text)] if variables else []
    plain = re.sub(r"\{\{[^}]*\}\}|\{[a-z_]+\}", " ", text)
    counts = kl.words(plain)
    own = kl.SCRIPTS.get(lang)
    if own is None:
        return out + [f"{where}: no script is known for the language {lang!r} (kept_language.SCRIPTS)"]
    others = {s: n for s, n in counts.items() if s != own and n}
    if others:
        prose = kl.prose(plain)
        sample = [w for w in re.findall(r"[A-Za-z]{2,}|[א-ת]+", prose)  # @i18n-ok — a script's letters the rule compares
                  if (re.match(r"[A-Za-z]", w) is not None) != (own == "hebrew")][:12]
        out.append(f"{where}: {sum(others.values())} prose word(s) not in {lang} ({', '.join(sample)}) — "
                   f"a command, a path or a name goes in `code`")
    if counts.get(own, 0) < MIN_WORDS:
        out.append(f"{where}: {counts.get(own, 0)} word(s) of {lang} — under {MIN_WORDS}, this is not a context")
    return out


def _rows(node):
    """Every plugin row under a preset, groups' children included."""
    if isinstance(node, dict):
        if "name" in node and "id" in node:
            yield node
        for v in node.values():
            yield from _rows(v)
    elif isinstance(node, list):
        for v in node:
            yield from _rows(v)


def preset_findings(root: str) -> tuple:
    import yaml  # noqa: PLC0415

    class Loader(yaml.SafeLoader):
        pass
    Loader.add_constructor("tag:yaml.org,2002:js", lambda loader, node: None)
    doc = yaml.load(open(os.path.join(root, PRESET), encoding="utf-8"), Loader=Loader)
    plugins = []
    for entry in doc or []:
        for row in (entry or {}).get("insert") or []:
            if (row.get("config") or {}).get("id") == "azaria":
                plugins = list(_rows((row.get("config") or {}).get("plugins") or []))
    out, mains = [], []
    for r in plugins:
        name, cfg = r.get("name"), r.get("config") or {}
        if r.get("disabled") is True:
            continue
        if name in INJECTORS:
            out.append(f"{PRESET}: row {r.get('id')!r} ({name}) injects {INJECTORS[name]} — the main file's index "
                       f"points there instead")
        elif name == OFFICE_CONTEXT:
            if cfg.get("mode") == "main":
                mains.append(r)
            else:
                out.append(f"{PRESET}: row {r.get('id')!r} injects {cfg.get('path') or 'the apps index'} beside the "
                           f"main file — a second main context")
    if len(mains) != 1:
        out.append(f"{PRESET}: {len(mains)} main row(s) (office-context, mode: main) — exactly one")
    for r in mains:
        if (r.get("config") or {}).get("path") != MAIN_PATH:
            out.append(f"{PRESET}: the main row reads {(r.get('config') or {}).get('path')!r}, not {MAIN_PATH!r}")
        if "keep" in (r.get("config") or {}):
            out.append(f"{PRESET}: the main row sets `keep` — it brings other sections back beside the main file")
    return out, len(plugins)


def check(root: str) -> tuple:
    """(findings, what was read)."""
    out = []
    langs = languages(root)
    if not langs:
        return [f"{RECONCILE}: no LANGUAGES read — the supported languages are unknown"], {}
    kl = _kept_language(root)
    ctx = os.path.join(root, CONTEXT_DIR)
    names = sorted(os.listdir(ctx)) if os.path.isdir(ctx) else []
    mains = {}
    for n in names:
        m = MAIN_NAME.match(n)
        if not m or m.group(1) not in langs:
            out.append(f"{CONTEXT_DIR}/{n}: not azaria.<lang>.md for a supported language ({', '.join(langs)}) — "
                       f"a second main file")
        else:
            mains[m.group(1)] = f"{CONTEXT_DIR}/{n}"
    for lang in langs:
        if lang not in mains:
            out.append(f"{CONTEXT_DIR}/azaria.{lang}.md: missing — the platform supports {lang}")
    for lang, rel in sorted(mains.items()):
        out += language_findings(open(os.path.join(root, rel), encoding="utf-8").read(), lang, rel, kl)
    briefs = 0
    if os.path.exists(os.path.join(root, RELAY_DIR, "BRIEF.md")):
        out.append(f"{RELAY_DIR}/BRIEF.md: a brief with no language — BRIEF.<lang>.md, one per language")
    for lang in langs:
        rel = f"{RELAY_DIR}/BRIEF.{lang}.md"
        if not os.path.exists(os.path.join(root, rel)):
            out.append(f"{rel}: missing — the platform supports {lang}")
            continue
        briefs += 1   # a brief is a user message: the harness does not interpolate it, so its {name} are the relay's
        out += language_findings(open(os.path.join(root, rel), encoding="utf-8").read(), lang, rel, kl, variables=False)
    found, rows = preset_findings(root)
    out += found
    read = {"languages": len(langs), "main files": len(mains), "briefs": briefs, "preset rows": rows}
    if not mains or not briefs or not rows:
        out.append(f"read {read} — a scan that read nothing proves nothing")
    return out, read


def main(argv: list) -> int:
    if "--self-test" in argv:
        return self_test()
    findings, read = check(ROOT)
    said = ", ".join(f"{n} {k}" for k, n in read.items())
    if findings:
        print(f"azaria-context-lint — G144 FAIL ({said}):")
        for f in findings:
            print(f"  - {f}")
        return 1
    print(f"azaria-context-lint — G144: {said}; one main file per language, each in its language, and the preset "
          f"injects nothing else")
    return 0


def self_test() -> int:
    """Each shape on a copy of the checkout's own files, changed one way."""
    files = [CONTEXT_DIR + "/azaria.he.md", CONTEXT_DIR + "/azaria.en.md", RELAY_DIR + "/BRIEF.he.md",
             RELAY_DIR + "/BRIEF.en.md", PRESET, RECONCILE, "apps/project-pln/kept_language.py"]

    def tree(change=None):
        d = tempfile.mkdtemp(prefix="g144-")
        for f in files:
            os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True)
            shutil.copy(os.path.join(ROOT, f), os.path.join(d, f))
        if change:
            change(d)
        return d

    def write(rel, text, mode="w"):
        return lambda d: open(os.path.join(d, rel), mode, encoding="utf-8").write(text)

    def rm(rel):
        return lambda d: os.remove(os.path.join(d, rel))

    he = CONTEXT_DIR + "/azaria.he.md"
    cases = [
        ("the checkout as it is", None, ""),
        ("a second main file", write(CONTEXT_DIR + "/notes.md", "# עוד הקשר\n"), "a second main file"),
        ("a main file for a language the platform lacks", write(CONTEXT_DIR + "/azaria.fr.md", "x"), "a second main"),
        ("a supported language with no main file", rm(CONTEXT_DIR + "/azaria.en.md"), "azaria.en.md: missing"),
        ("English prose in the Hebrew file", write(he, "\nAlways check the branch before you commit anything.\n", "a"),
         "not in he"),
        ("an English command in code is no prose", write(he, "\n`git commit --amend --no-edit`\n", "a"), ""),
        ("Hebrew prose in the English file", write(CONTEXT_DIR + "/azaria.en.md", "\nתמיד בודקים את הענף לפני כל שינוי.\n",
                                                   "a"), "not in en"),
        ("an unknown variable", write(he, "\n{{cwd}}\n", "a"), "{{cwd}}"),
        ("a spaced reference the harness rejects", write(he, "\n{{ model }}\n", "a"), "malformed"),
        ("a lone {{ with a }} later", write(he, "\n`{{x` ו-`y}}`\n", "a"), "malformed"),
        ("a main row that keeps other sections", lambda d: open(os.path.join(d, PRESET), "w", encoding="utf-8").write(
            open(os.path.join(ROOT, PRESET), encoding="utf-8").read().replace(
                "              mode: main\n", "              mode: main\n              keep: [harness:identity]\n", 1)),
         "sets `keep`"),
        ("a brief with no language", write(RELAY_DIR + "/BRIEF.md", "x"), "BRIEF.md: a brief with no language"),
        ("an English brief for Hebrew", lambda d: shutil.copy(os.path.join(d, RELAY_DIR, "BRIEF.en.md"),
                                                               os.path.join(d, RELAY_DIR, "BRIEF.he.md")), "not in he"),
        ("a persona row comes back", write(PRESET, "\n          - id: persona\n            name: '@deepseek-ai/dsh-persona'\n"
                                           "            config:\n              prefix: x\n",
                                           "a"), None),
    ]
    bad = 0
    for title, change, expect in cases:
        d = tree(change)
        try:
            if title == "a persona row comes back":
                # appended rows land outside the preset's list; put one INSIDE it, the way an editor would
                p = os.path.join(d, PRESET)
                text = open(os.path.join(ROOT, PRESET), encoding="utf-8").read()
                text = text.replace("          - id: tool-bash\n", "          - id: persona\n            name: "
                                    "'@deepseek-ai/dsh-persona'\n            config:\n              prefix: x\n"
                                    "          - id: tool-bash\n", 1)
                open(p, "w", encoding="utf-8").write(text)
                expect = "injects a persona"
            findings, _ = check(d)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        joined = "\n".join(findings)
        ok = (not findings) if not expect else (expect in joined)
        bad += not ok
        print(f"  {'ok  ' if ok else 'FAIL'} {title}" + ("" if ok else f" — got: {joined or 'no finding'}"))
    print(f"azaria-context-lint --self-test: {len(cases) - bad}/{len(cases)} cases hold")
    return 1 if bad else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):          # it prints Hebrew: UTF-8 io on Windows too (G10)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
