#!/usr/bin/env python3
"""android-palette-lint — gate G141: the Android app's colours are theme-tokens.css's own values (DGO-3609).

    python3 scripts/refactor/android-palette-lint.py               # values/ and values-night/colors.xml
    python3 scripts/refactor/android-palette-lint.py --self-test   # proves it tells the shapes apart

WHY. The office has one palette, «Olive Grove», written once in platform-base/bina-ui/theme-tokens.css (G27, G82).
Android cannot read a CSS file, so the app carries a copy in res/values/colors.xml (light) and res/values-night/
colors.xml (dark), each colour named after its token. Nothing compared the copy: the palette moved on 2026-11-17
(DGO-1593 — the accent became the logo's tile on the light ground and its mint on the dark one, the dark ground the
logo's deep green) and the app kept the olive accent and the old olive-dark ground, so the phone showed a different
office from every screen (DGO-3605, msg 5620).

HOW. It reads the light block (`:root,:root[data-theme="light"]`) and the dark one (`:root[data-theme="midnight"]`,
laid over the light, as the browser does), resolves every var() in each, and compares every <color> of the app:
  values/colors.xml        against the light value of its token;
  values-night/colors.xml  against the dark value;
  a colour values-night does not name is the light one in both themes on Android — so its dark token must equal it.
The name is the token's (surface_2 → --surface-2) except where the app names the mark or the text: tile, ink, mint,
text (NAMES below).

FAILS: a colour whose value differs from its token's; a name with no token; a colour that is not a literal; a token
that does not resolve; a scan that read no colour.
"""
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

CSS = "platform-base/bina-ui/theme-tokens.css"
RES = "packaging/android/app/src/main/res"
LIGHT = ':root,:root[data-theme="light"]'
DARK = ':root[data-theme="midnight"]'
#: the app's name → the token, where the token's own name (with _ for -) is not the app's
NAMES = {"tile": "mark-tile", "ink": "mark-glyph", "mint": "mark-accent", "text": "ink"}
#: what the palette writes: #rgb or #rrggbb (it has no alpha colour a copy could take)
LITERAL = re.compile(r"#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}")


def block(css: str, selector: str) -> dict:
    """The custom properties a rule declares, by name (without --)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    m = re.search(r"(?:^|[}\s])" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    if not m:
        raise ValueError(f"no rule {selector} in {CSS}")
    return {d.group(1): d.group(2).strip() for d in re.finditer(r"--([\w-]+)\s*:\s*([^;}]+)", m.group(1))}


def norm(value: str) -> str:
    v = value.strip().lower()
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        v = "#" + "".join(c * 2 for c in v[1:])
    return v


def resolve(props: dict, name: str, seen=()) -> str:
    if name in seen or name not in props:
        raise ValueError(f"--{name} does not resolve" + (" (a cycle)" if name in seen else ""))
    v = props[name]
    m = re.fullmatch(r"var\(--([\w-]+)\)", v)
    return resolve(props, m.group(1), seen + (name,)) if m else norm(v)


def themes(css: str) -> tuple:
    light = block(css, LIGHT)
    return light, {**light, **block(css, DARK)}


def colours(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    return {c.get("name"): (c.text or "").strip() for c in ET.parse(path).getroot().iter("color")}


def findings(css: str, light_xml: dict, night_xml: dict) -> list:
    light, dark = themes(css)
    out = []

    def want(props, name, theme):
        token = NAMES.get(name, name.replace("_", "-"))
        try:
            return resolve(props, token), token
        except ValueError as e:
            out.append(f"{theme} {name}: {e}")
            return None, token

    for theme, props, got in (("values", light, light_xml), ("values-night", dark, night_xml)):
        for name, value in got.items():
            if not LITERAL.fullmatch(value):
                out.append(f"{theme} {name}: {value!r} is not a colour literal")
                continue
            w, token = want(props, name, theme)
            if w is not None and norm(value) != w:
                out.append(f"{theme} {name}: {norm(value)}, but --{token} is {w}")
    for name, value in light_xml.items():                 # not named for the night: the light one in both themes
        if name in night_xml or not LITERAL.fullmatch(value):
            continue
        w, token = want(dark, name, "values-night")
        if w is not None and norm(value) != w:
            out.append(f"values-night {name}: not named, so {norm(value)} on the dark ground too, but --{token} "
                       f"is {w} there")
    for name in night_xml.keys() - light_xml.keys():      # the light ground would have no value for it at all
        out.append(f"values {name}: named only for the night — the light ground has no value for it")
    return out


def check(root: str) -> int:
    with open(os.path.join(root, CSS), encoding="utf-8") as f:
        css = f.read()
    light_xml = colours(os.path.join(root, RES, "values", "colors.xml"))
    night_xml = colours(os.path.join(root, RES, "values-night", "colors.xml"))
    n = len(light_xml) + len(night_xml)
    if not light_xml:
        print(f"android-palette-lint — G141 FAIL: no colour read in {RES}/values/colors.xml — a scan that read "
              "nothing proves nothing")
        return 1
    try:
        bad = findings(css, light_xml, night_xml)
    except ValueError as e:                                # the palette's own rule is not where it was
        print(f"android-palette-lint — G141 FAIL: {e}")
        return 1
    if bad:
        print(f"android-palette-lint — G141 FAIL: {len(bad)} of the app's {n} colour(s) are not the palette's:")
        print("\n".join("  " + b for b in bad))
        print(f"  fix: copy the token's value from {CSS} (DGO-3609)")
        return 1
    print(f"android-palette-lint — G141: {n} colour(s) of the app read ({len(light_xml)} light, {len(night_xml)} "
          f"dark), each the value of its token in {CSS}")
    return 0


def self_test() -> int:
    css = (':root,:root[data-theme="light"]{ --bg:#fff; /* a comment: --bg:#000 */ --mark-tile:#1b5e4a;'
           ' --accent:var(--mark-tile); --ink:#111111; --muted:#777777; --lime-d:#69732e; --warn:var(--lime-d); }\n'
           '@media (prefers-color-scheme:dark){ :root{ --bg:#000000; } }\n'
           ':root[data-theme="midnight"] { --bg:#000000; --accent:var(--muted); --lime-d:#a9b84c; }\n')
    cases = [
        ("the copy is the palette", {"bg": "#FFFFFF", "accent": "#1b5e4a", "text": "#111111", "tile": "#1b5e4a",
                                     "warn": "#69732e"},
         {"bg": "#000000", "accent": "#777777", "warn": "#a9b84c"}, 0),
        # the real warn's shape: a light var() whose target only the dark rule re-points — resolved after the overlay
        ("the dark warn taken from the light rule", {"bg": "#ffffff", "accent": "#1b5e4a", "warn": "#69732e"},
         {"bg": "#000000", "accent": "#777777", "warn": "#69732e"}, 1),
        ("a colour named only for the night", {"bg": "#ffffff"}, {"bg": "#000000", "accent": "#777777"}, 1),
        ("a light value drifted", {"bg": "#f3f5f7", "accent": "#1b5e4a"}, {"bg": "#000000", "accent": "#777777"}, 1),
        ("a var() resolved to the wrong token", {"bg": "#ffffff", "accent": "#777777"},
         {"bg": "#000000", "accent": "#777777"}, 1),
        ("the night not named where the dark token differs", {"bg": "#ffffff", "accent": "#1b5e4a"},
         {"bg": "#000000"}, 1),
        ("a name with no token", {"bg": "#ffffff", "shade": "#123456"}, {"bg": "#000000"}, 1),
        ("a value that is not a literal", {"bg": "@color/x"}, {"bg": "#000000"}, 1),
    ]
    bad = 0
    for name, light, night, want in cases:
        got = len(findings(css, light, night))
        if (got == 0) != (want == 0):
            bad += 1
            print(f"  FAIL {name}: {got} finding(s), wanted {'none' if not want else 'some'}")
    try:
        resolve({"a": "var(--b)", "b": "var(--a)"}, "a")
        bad += 1
        print("  FAIL a cycle of var() resolved")
    except ValueError:
        pass
    with tempfile.TemporaryDirectory() as d:                  # the whole run, on a tree of its own
        os.makedirs(os.path.join(d, os.path.dirname(CSS)))
        os.makedirs(os.path.join(d, RES, "values"))
        open(os.path.join(d, CSS), "w").write(css)
        if check(d) != 1:
            bad += 1
            print("  FAIL a tree with no colour read passed")
        open(os.path.join(d, RES, "values", "colors.xml"), "w").write(
            '<resources><color name="bg">#ffffff</color><color name="tile">#1b5e4a</color></resources>')
        if check(d) != 1:
            bad += 1
            print("  FAIL a light bg with no night copy (its dark token differs) passed")
        os.makedirs(os.path.join(d, RES, "values-night"))
        open(os.path.join(d, RES, "values-night", "colors.xml"), "w").write(
            '<resources><color name="bg">#000000</color></resources>')
        if check(d) != 0:
            bad += 1
            print("  FAIL the same tree with the night's bg was refused")
    total = len(cases) + 4
    print(f"android-palette-lint --self-test: {total - bad}/{total} cases hold")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", ".."))
    sys.exit(self_test() if "--self-test" in sys.argv[1:] else check(root))
