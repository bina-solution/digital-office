#!/usr/bin/env python3
"""provider-spoken-lint — gate G137: every provider the office adds can be called by name in the group, in Hebrew.

WHY (DGO-3551, the owner's msg 5344: «תדווח באג אני לא אמור להגיד לך להוסיף כל פעם כשיש ספק חדש זה צריך להיות ברור
ולקרות כחלק מהתהליך של הוספת ספק»). He wrote «היי גלם מה השעה» (msg 5338) and Opus answered: GLM (Z.ai) had been
added as a provider of bina-ds on 2026-11-30 (its row in the providers sheet, DGO-2753), and nothing in adding it asked
how the group says its name — the Hebrew names were a hand-kept list in the relay (route.HEBREW_MODELS). The relay now
hears a Hebrew word by its sound against the names the catalog gives each provider (route.sounds / route.heard: «גלם»
is g-l-m, GLM), so a provider with a name of route.HEARD_MIN sounds or more needs no step at all. A shorter name is
never guessed by sound («היי פני» must not reach OpenAI, p-n), so such a provider needs a Hebrew word in
HEBREW_MODELS — and this gate is what makes that part of adding it.

WHAT IT READS. The office's provider rows: the OFFERS table of apps/bina-ds/adapter/ui.mjs (Azaria's providers sheet,
where a provider is added: its key, its connection, its name). For each row, the names the catalog will call it by —
the first word of its name («Google Gemini» → Google) and its id — and the relay's own route.sounds, HEARD_MIN and
HEBREW_MODELS (imported, never copied). A row passes when one of those names is heard by sound, or when HEBREW_MODELS
has a Hebrew word for it (its value is one of those names). It fails naming the row and where its word goes, and it
fails when it read no row at all.

    python3 scripts/refactor/provider-spoken-lint.py             # the check
    python3 scripts/refactor/provider-spoken-lint.py --self-test # a row heard, a row declared, a row nobody can call
"""
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")          # it prints Hebrew: a Windows console would die on it (G10)
REPO = pathlib.Path(__file__).resolve().parents[2]
OFFERS = REPO / "apps/bina-ds/adapter/ui.mjs"
RELAY = REPO / "apps/azaria-group/relay"
#: a row of the table: its id (quoted or not) and its own `{…}` — a row is a flat object, so its first «}» ends it
ROW = re.compile(r"""(?:^|[,{])\s*["']?([A-Za-z0-9][A-Za-z0-9_-]*)["']?\s*:\s*\{([^}]*)\}""", re.M)
NAME = re.compile(r"""\bname\s*:\s*(["'`])(.*?)\1""", re.S)


def rows(text):
    """[(id, name)] of the OFFERS table in ui.mjs's source, from «const OFFERS = {» to its closing «};» — every row,
    however it is quoted or laid out, and "" for a name that is not a plain string (L(…), none): that row fails."""
    m = re.search(r"^const OFFERS = \{\n(.*?)^\};", text, re.M | re.S)
    out = []
    for pid, body in ROW.findall(m.group(1)) if m else []:
        n = NAME.search(body)
        out.append((pid, n.group(2) if n else ""))
    return out


def names(pid, name):
    """The names the catalog will call a row by: the first Latin word of its name, and its id."""
    first = re.match(r"[A-Za-z][A-Za-z0-9]*", name)
    return list(dict.fromkeys(([first.group(0).lower()] if first else []) + [pid.lower()]))


def unheard(table, route):
    """The rows of `table` that no Hebrew word reaches, each with the sounds of its names."""
    declared = {str(v).lower() for k, v in route.HEBREW_MODELS.items() if route.hebrew(k)}
    out = []
    for pid, name in table:
        if not name:
            out.append((pid, name, ["no plain name read: write `name: \"…\"` on its row"]))
            continue
        ns = names(pid, name)
        if any(len(route.sounds(n)) >= route.HEARD_MIN for n in ns) or declared & set(ns):
            continue
        out.append((pid, name, ["%s=%s" % (n, route.sounds(n) or "-") for n in ns]))
    return out


def relay_route():
    sys.path.insert(0, str(RELAY))
    import route  # noqa: PLC0415 — the relay's own hearing, never a copy of it
    return route


def main():
    table = rows(OFFERS.read_text(encoding="utf-8")) if OFFERS.exists() else []
    if not table:
        print(f"G137 FAIL — no provider row read from {OFFERS.relative_to(REPO)} (OFFERS)")
        return 1
    route = relay_route()
    bad = unheard(table, route)
    print(f"G137 — {len(table)} provider row(s) read from {OFFERS.relative_to(REPO)}: "
          + ", ".join(pid for pid, _ in table) + f"; heard by sound from {route.HEARD_MIN} sounds")
    for pid, name, said in bad:
        print(f"  FAIL  {pid} ({name}): no name of it is heard by sound ({', '.join(said)}) — give it the Hebrew word "
              "the group says in apps/azaria-group/relay/route.py HEBREW_MODELS")
    print("G137 " + ("FAIL" if bad else "PASS"))
    return 1 if bad else 0


def self_test():
    route = relay_route()
    src = '''const VAULT = 1;
const OFFERS = {
  deepseek: { ref: "DEEPSEEK_API_KEY", connection: "deepseek-key", name: "DeepSeek" },
  "glm-x": { ref: "ZAI_API_KEY", connection: "zai-key", name: "GLM (Z.ai)" },
  kimi: { ref: "KIMI_API_KEY", connection: "kimi-key", name: "Kimi" },
  openai: { ref: "OPENAI_API_KEY", connection: "openai-key", name: "OpenAI" },
};
const OTHER = { x: { name: "Not a row" } };
'''
    # the second reader's: rows the first cut skipped and passed — single quotes, two on a line, a name that is no string
    odd = '''const OFFERS = {
  qwen: { ref: 'Q', connection: 'q', name: 'Qwen' }, mistral: { ref: "M", name: "Mistral" },
  xai: { ref: "X", connection: "x", name: L("גרוק", "Grok") },
  nameless: { ref: "N", connection: "n" },
};
'''

    class Without:                                    # the relay as it was: no word for OpenAI
        HEBREW_MODELS = {k: v for k, v in route.HEBREW_MODELS.items() if v != "openai"}
        HEARD_MIN, sounds, hebrew = route.HEARD_MIN, staticmethod(route.sounds), staticmethod(route.hebrew)
    table = rows(src)
    cases = [
        ([r[0] for r in table], ["deepseek", "glm-x", "kimi", "openai"], "the table's rows, quoted ids too, and no other"),
        (names("google", "Google Gemini"), ["google"], "the first word of its name, and its id"),
        ([r[0] for r in unheard(table, route)], ["kimi"], "a name too short to be heard, with no word for it, fails"),
        ([r[0] for r in unheard(table, Without)], ["kimi", "openai"], "OpenAI without its word in HEBREW_MODELS fails"),
        (rows("const X = {};"), [], "no OFFERS table, no rows (main fails on it)"),
        ([r[0] for r in rows(odd)], ["qwen", "mistral", "xai", "nameless"], "every row read, however quoted or laid out"),
        ([r[0] for r in unheard(rows(odd), route)], ["qwen", "xai", "nameless"],
         "a short name (q-n), a name that is no string and no name at all fail; Mistral passes"),
    ]
    bad = 0
    for got, want, what in cases:
        if got != want:
            bad += 1
            print(f"  self-test FAIL: {what}: got {got!r}")
    print(f"G137 self-test: {len(cases) - bad} of {len(cases)} as intended")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv[1:] else main())
