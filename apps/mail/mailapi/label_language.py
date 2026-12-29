"""The labels the product itself wrote, read in the office's language (DGO-3868, msg 4663).

A mailbox keeps the NAME of every label for good (local_app's registry). An office that changed its language and moved
its organizer's rules kept both: EXW, English, showed twenty-odd Hebrew labels beside their English twins, most of them
INDOX's, which it does not have.

This is only how a registered name is READ. Nothing is written: not the mailbox, not its registry, not the rules. A
label a person named is never in it, and neither is a name the office's rules still speak — a rule compares it with
what a message carries. (Rules are not translated here on purpose: one store serves every mailbox, and a Gmail one has
no twins, so its whole mail would read as not yet processed — the second reader, 2026-12-28.)
"""
import os

import options
import organizer_seed as seed

_cache = {"key": None, "view": ({}, frozenset())}


def _pairs():
    """{KEY: (hebrew, english)} — each seeded label's two names, as a mailbox registers them (stripped)."""
    return {r["KEY"]: ((r.get("LABEL") or "").strip(), seed.LABEL_EN[r["KEY"]].strip())
            for r in seed._rows_from_fixture() if r["KEY"] in seed.LABEL_EN}


def _stamp():
    reg = os.environ.get("DGO_REGISTRY_DIR") or "/registry"
    out = []
    for p in (os.environ.get("OFFICE_LOCALE_FILE") or os.path.join(reg, "locale.json"),
              os.path.join(reg, "office.apps.json"), options.DEFAULTS_PATH):
        try:
            out.append((p, os.stat(p).st_mtime_ns))
        except OSError:
            out.append((p, None))
    return tuple(out)


def view():
    """(twins, idle): `twins` — a registered name in the other language → the name it is read by; `idle` — INDOX's
    labels, in both languages, which the list leaves out while no message carries them. INDOX's own labels are read as
    they are wherever INDOX is (or may be) installed: its flows look for them by name."""
    key = _stamp()
    if _cache["key"] == key:
        return _cache["view"]
    apps = seed._registry_apps()
    without_indox = apps is not None and "indox" not in apps
    to = 1 if seed.office_lang() == "en" else 0
    rules = options.rules_of(options.get_defaults())
    spoken = "\n".join("%s\n%s" % (r.get("LABEL") or "", r.get("RULE") or "") for r in rules if isinstance(r, dict))
    pairs = _pairs() if rules else {}
    twins = {pair[1 - to]: pair[to] for k, pair in pairs.items()
             if pair[0] != pair[1] and pair[1 - to] not in spoken and (without_indox or k not in seed.INDOX_KEYS)}
    idle = frozenset(name for k, pair in pairs.items() if without_indox and k in seed.INDOX_KEYS
                     for name in pair if name not in spoken)
    _cache.update(view=(twins, idle), key=key)
    return twins, idle


def also(name):
    """Every name the same label is registered by: what is read as `name`, and `name`."""
    twins = view()[0]
    shown = twins.get(name, name)
    return {name, shown} | {old for old, new in twins.items() if new == shown}
