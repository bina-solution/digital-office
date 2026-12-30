#!/usr/bin/env python3
"""
ui-coverage/inventory.py — build the DENOMINATOR for UI coverage, from source.

Why this exists: you cannot prove "100% UI coverage" against a hand-written list of
screens, because the list only ever contains what someone remembered. The denominator
has to be DERIVED from the code, and the derivation itself has to be guarded — otherwise
coverage silently rises to 100% the moment an extractor stops matching.

So every extractor below does two things:
  1. pulls the view set out of the real source file, and
  2. asserts the SHAPE it depends on still exists (DriftError if not).

An extractor that finds nothing raises. It never returns an empty list quietly.

Output: ui-inventory.json  — one record per view:
    {app, id, title, kind, url|steps, tier, source, group}

Run:  python3 scripts/ui-coverage/inventory.py [--out ui-inventory.json] [--print]
"""
# `from __future__` MUST be the first statement after the docstring — Python rejects the file
# otherwise. The UTF-8 reconfigure guard below was inserted above it and broke every run.
from __future__ import annotations

# Hebrew output: python defaults stdout to the ANSI codepage on Windows (cp1255) and dies
# with UnicodeEncodeError. Linux/macOS are already UTF-8 — a no-op there.
import sys as _sys
if hasattr(_sys.stdout, "reconfigure"): _sys.stdout.reconfigure(encoding="utf-8")

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).resolve().parent / "manifest.yaml"


class DriftError(RuntimeError):
    """The source shape an extractor depends on changed — fail loudly, never under-count."""


def _read(rel: str) -> str:
    p = ROOT / rel
    if not p.exists():
        raise DriftError(f"missing source file: {rel}")
    return p.read_text(encoding="utf-8", errors="replace")


def _view(app, vid, title, *, kind, url=None, steps=None, tier="first_party",
          source="", group=None) -> dict:
    v = {"app": app, "id": vid, "title": title, "kind": kind,
         "tier": tier, "source": source}
    if url is not None:
        v["url"] = url
    if steps is not None:
        v["steps"] = steps
    if group:
        v["group"] = group
    return v


# ── extractors ───────────────────────────────────────────────────────────────

def _modules(man) -> list[dict]:
    """The console's module list — the SAME merge console/app.py performs at runtime.

    The app tiles are compiled from each app's routing[].module into
    .generated/registry/console.modules.yaml; platform-base/console/modules.yaml keeps only the
    shell's own built-in views (dashboard / apps / install). Reading just the committed file here
    saw 3 modules and reported drift — the inventory was measuring a file that is no longer the
    whole answer. Merge both, ordered by `order`, exactly like the console does."""
    rel = "platform-base/console/modules.yaml"
    own = yaml.safe_load(_read(rel)) or []
    gen_rel = ".generated/registry/console.modules.yaml"
    try:
        tiles = yaml.safe_load(_read(gen_rel)) or []
    except (OSError, FileNotFoundError):
        raise DriftError(f"{gen_rel} missing — run: python3 platform/manager/reconcile.py render")
    mods = sorted(list(tiles) + list(own), key=lambda m: m.get("order", 999))
    if not isinstance(mods, list) or len(mods) < 10:
        raise DriftError(f"{rel} + {gen_rel}: expected a list of >=10 modules, got {type(mods)} "
                         f"len={len(mods) if isinstance(mods, list) else 'n/a'}")
    for m in mods:
        if not isinstance(m, dict) or "id" not in m:
            raise DriftError(f"{rel}: module entry without id: {m!r}")
    return mods


_OFFICE: dict | None = None


def _office() -> dict:
    """What THIS office runs: {"owner": {routing host -> app id}, "on": {app ids} | None}.

    The map is of an office, and offices do not run the same apps: on hp-laptop mail is off, so
    `console_embed[mailview]` named a module the compiler had not emitted, the inventory called it
    drift, and `dgo ui-map` could not build its denominator at all (2026-10-07). The remedy had
    always been to delete the app's rows from manifest.yaml — hello-bina, then my-docs — which
    made a tracked file the description of ONE office. The compiler already knows which apps are
    on; an app that is off here is left out of this office's map and SAID, never called drift.
    `on` is None when the compiler cannot say, and then every app is taken as running."""
    global _OFFICE
    if _OFFICE is None:
        import subprocess
        owner, tiles = {}, []
        for mf in sorted(ROOT.glob("apps/*/app.json")) + sorted(ROOT.glob("platform-base/*/app.json")):
            try:
                app = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for r in app.get("routing") or []:
                owner.setdefault(r.get("host"), app.get("id"))
                mod = r.get("module") or {}
                if mod.get("tile") is False:
                    # DGO-890: a DOOR WITHOUT A TILE. reconcile.py keeps the `/a/<alias>/` route
                    # (machine's power API is what the console's power card calls) and emits no
                    # console module for it, because the app's screen now lives in another app
                    # (machine's resource view is computers'). Reading `embed` alone made this
                    # inventory demand a module the compiler deliberately does not write, and the
                    # whole map refused to build over it.
                    continue
                if mod.get("embed") and mod.get("alias"):      # a tile the shell frames at /a/<alias>/
                    tiles.append({"app": app.get("id"), "host": r.get("host"),
                                  "module": mod.get("id", app.get("id")), "proxy": mod["alias"]})
        # instances/: an app's further copies (DGO-1920), generated per office from platform.state.yaml
        # `app_instances:`, each manifest saying `instance_of`. A copy's screen is its template's — the rule
        # embed-route-lint already keeps ("judged by the template's own folder") — so its framed module is
        # explained by the template's tile, never a tile of its own (the Dell's two Claude Desktops, DGO-3266).
        copies = {}
        for mf in sorted(ROOT.glob("instances/*/app.json")):
            try:
                app = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(app.get("instance_of"), str):
                continue
            for r in app.get("routing") or []:
                mod = r.get("module") or {}
                if mod.get("embed") and mod.get("alias") and mod.get("tile") is not False:
                    copies[mod.get("id", app.get("id"))] = app["instance_of"]
        try:
            r = subprocess.run([sys.executable, str(ROOT / "platform/manager/reconcile.py"), "enabled-apps"],
                               capture_output=True, text=True, cwd=str(ROOT), timeout=120)
            on = {ln.split()[1] for ln in r.stdout.splitlines() if len(ln.split()) == 2}
        except (OSError, subprocess.TimeoutExpired):
            on = set()
        _OFFICE = {"owner": owner, "on": on or None, "tiles": tiles, "copies": copies}
    return _OFFICE


def console_embed(man) -> dict:
    """view app -> {module, proxy}: every tile a manifest declares as framed by the shell, under
    the name of the `hosts` row that carries its routing host.

    DERIVED from the manifests. It was a table in manifest.yaml that somebody had to remember:
    browser42, Plane, data-management, three apps at once on 2026-09-29 and archify each sat in the
    rail without a row, and each time the map either refused to build or measured a smaller product
    than the one in front of the owner. The module id and the alias are the manifest's own facts;
    what is still declared by hand is the `hosts` row (auth and tier are judgments), and a tile
    without one is said here.

    A tile can also EMBED a second module on a service the app already routes: drive's `recorder`
    (`{"port": 8975, "service": "drive", "module": {"alias": "recorder", …}}` in
    `apps/drive/app.json`) publishes no route of its own — it is served at `/rec/` by drive's own
    host, and reconcile renders its tile from `routing[].module`. So it has no host to look up and
    no `hosts` row to add: the row belongs to the app whose host carries it, and the tile is named
    by its own module id. Reading `r["host"]` off it is what refused the whole map (2026-10-29)."""
    by_host = {row["local"].split(".")[0]: key for key, row in (man.get("hosts") or {}).items()}
    out, orphans = {}, []
    for t in _office()["tiles"]:
        key = by_host.get(t["host"]) if t["host"] else t["module"]
        if key is None:
            orphans.append(f"{t['app']} (host `{t['host']}`)")
        else:
            out[key] = {"module": t["module"], "proxy": t["proxy"], "app": t["app"]}
    if orphans:
        raise DriftError(f"a tile the shell frames has no `hosts` row in manifest.yaml: {', '.join(orphans)} "
                         f"— add the row (env, local, auth, tier); the embed itself is read from app.json")
    return out


def runs_here(man, view_app: str, app_id: str | None = None) -> bool:
    """Does this office run the app a view belongs to? The app is found by the routing host the
    manifest's `hosts` row names; a row that names no declared host is taken as running — unless
    the caller knows the app itself (`app_id`): a tile with no host of its own (drive's `recorder`)
    has no row to look up, and taking it as running demanded its module on an office where drive
    is off, so the whole map refused to build there (2026-10-30, DGO-1037)."""
    office = _office()
    label = ((man.get("hosts") or {}).get(view_app) or {}).get("local", "").split(".")[0]
    aid = office["owner"].get(label) or app_id
    return True if aid is None or office["on"] is None else aid in office["on"]


def embed_index(man) -> dict:
    """app -> {module, proxy, group}: the tiles the manifests declare (console_embed), checked
    against what the compiler emitted for THIS office (modules.yaml).

    Both directions: a framed tile the compiler emitted that no manifest explains would be
    captured on its standalone host (a screen the product does not have), and a manifest's tile
    the compiler did not emit means the two disagree. Asked only of the apps this office runs — an
    app that is off here has no module to point at — and a tile a linked office gives (`remote`)
    is that office's screen, mapped there.
    """
    mods = _modules(man)
    declared = {app: spec for app, spec in console_embed(man).items() if runs_here(man, app, spec.get("app"))}
    by_module = {m["id"]: m for m in mods if m.get("embed") and not (m.get("remote") or m.get("office"))}
    idx = {}
    for app, spec in declared.items():
        mid = spec["module"]
        if mid not in by_module:
            raise DriftError(f"{app}: its manifest declares the framed tile {mid!r}, the office runs "
                             f"it, and the compiled registry has no such embedded module — render "
                             f"again (python3 platform/manager/reconcile.py render)")
        embed_path = by_module[mid].get("embed", "")
        if f"/a/{spec['proxy']}/" not in embed_path:
            raise DriftError(f"{app}: its manifest's alias {spec['proxy']!r} does not match the "
                             f"compiled embed {embed_path!r}")
        # A tile the shell does NOT frame, even though the compiler emitted an embed for it: an
        # `external` module is one that stands on a host of its own, and on a `.localhost` office the
        # console cannot nest that host — it shows a card with a link instead ("היישום לא נטען
        # בתוך הלשכה — אפשר לפתוח אותו בחלון נפרד", and the address it names). That is the screen a
        # person gets, so the map photographs THAT, not a frame that stays `about:blank`: measured
        # 2026-10-10, `project-pln/main` came back `embedded app near-empty (3 nodes)` — reported as
        # a broken app when it was the console's deliberate card.
        framed_here = not (by_module[mid].get("external") and not by_module[mid].get("proxy"))
        idx[app] = {**spec, "group": by_module[mid].get("group"),
                    "name": by_module[mid].get("name", mid), "framed": framed_here}
    covered = {s["module"] for s in declared.values()}
    # a copy (instances/, DGO-1920) is explained by its template's tile when that tile is declared and runs
    # here: the same screen, so the map photographs it once, as the template — a copy whose template has
    # no tile here is still named below
    templates = {s.get("app") for s in declared.values()}
    copies = _office().get("copies") or {}
    missing = [mid for mid in by_module
               if mid not in covered and not (mid in copies and copies[mid] in templates)]
    if missing:
        raise DriftError(f"the compiled registry frames modules no manifest tile explains: "
                         f"{missing} — they would be captured on their standalone host, "
                         f"which is not how users see them")
    return idx


def x_console(man) -> list[dict]:
    """console: only its OWN screens.

    Embedded modules are NOT emitted here — each is contributed by the app that lives in
    it (see rewrite_for_console), so the tile shows the real app inside the shell instead
    of an empty frame, and nothing is counted twice.
    """
    rel = "platform-base/console/modules.yaml"
    src = _read("platform-base/console/static/app.js")
    # The hash grammar `#/m/<id>[/inner][?query]` moved from an inline `seg === "m"` comparison
    # to the ONE parser the shell keeps for it. Anchoring on the old comparison made the whole
    # inventory refuse to build (2026-09-27) after the router was rewritten — the anchor is the
    # GRAMMAR, so anchor on the parser that owns it, not on how one revision spelled it.
    if "parseModuleHash" not in src or r"#\/m\/" not in src:
        raise DriftError("console/static/app.js: the `#/m/<id>` grammar (parseModuleHash + its "
                         "regex) is gone — the #/m/<id> assumption may no longer hold")
    out = []
    for m in _modules(man):
        if m.get("embed"):
            continue
        mid = m["id"]
        # One address shape for every view: the `/#/` case was the "לוח בקרה" home screen, and the
        # bare hash now just redirects to the first tile in the rail.
        url = f"/#/m/{mid}"
        out.append(_view("console", mid, m.get("name", mid), kind="hash", url=url,
                         source=f"{rel}:{mid}", group=m.get("group")))
    # The shell owns at least one screen (its display settings). Zero means modules.yaml was gutted or
    # stopped parsing — and since every other tile comes from the generated registry, the inventory
    # would still look plausible while the console's own views left the denominator.
    # Asked of the shell's OWN file, not of what came out above: a generated tile that is not framed
    # (an app shown from its own host) is a view of this list too, and one such tile was enough to
    # hide a gutted file. `if not out` passed it — "SILENTLY RETURNED 1 views" — wherever a registry
    # held one: in a fresh render of the committed state (23 tiles, 2026-10-09), though not on the
    # office this was written on, where every tile is framed. The guard's own test said so the day a
    # gate first ran it.
    if not [m for m in (yaml.safe_load(_read(rel)) or []) if isinstance(m, dict) and m.get("id")]:
        raise DriftError(f"{rel}: no console-owned views — the shell always owns its display settings")
    return out


def rewrite_for_console(views: list[dict], man: dict) -> list[dict]:
    """Re-point every embedded app's views at the console shell.

    A view that was `/trash` on drive.localhost becomes: open console #/m/drive, then set
    the iframe to /a/drive/trash. The screenshot then shows the shell AND the app —
    which is the screen the product actually has.
    """
    idx = embed_index(man)
    for v in views:
        e = idx.get(v["app"])
        if not e or v["tier"] != "first_party":
            continue
        proxy, path = e["proxy"], v.get("url") or "/"
        v["framed"] = bool(e.get("framed", True))
        if not v["framed"]:
            # Not framed here (see embed_index): the view is the console's own page for this tile —
            # the card, the link, the address — exactly what the person sees. No frame steps.
            v["url"] = f"/#/m/{e['module']}"
            v["host_override"] = "console"
            v["steps"] = []
            continue
        v["group"] = v.get("group") or e["group"]
        v["console_module"] = e["module"]
        v["proxy"] = proxy
        inner_steps = []
        if path not in ("/", ""):
            # Navigate the frame to the view's own route FIRST, then run its recipe. A
            # recipe-bearing view with a real route (e.g. the extraction detail panes, whose
            # tabs only exist on /extraction/:type/:name) previously lost this nav — the tabs
            # then ran against the module's root screen and found nothing. The leading nav is
            # a frame_src so capture.apply_subs still substitutes :type/:name into it.
            inner_steps.append(
                {"frame_src": f"/a/{proxy}{path if path.startswith('/') else '/' + path}"})
        if v.get("steps"):
            # DOM recipes (tabs) now run inside the frame
            inner_steps += [{("frame_click" if "click" in s else
                             "frame_key" if "key" in s else
                             "frame_js" if "js" in s else "frame_fill"):
                             (s.get("click") or s.get("key") or s.get("js") or s.get("fill"))}
                            for s in v["steps"]]
        v["steps"] = inner_steps
        v["url"] = f"/#/m/{e['module']}"
        v["host_override"] = "console"
    return views


def x_my_docs(_m) -> list[dict]:
    """my-docs: VIEWS object in app.js, cross-checked against the nav in index.html.

    The cross-check is the anti-drift guard: two independent declarations must agree,
    so a view added to one but not the other is a hard failure rather than a silent gap.
    """
    js = _read("apps/my-docs/static/app.js")
    html = _read("apps/my-docs/static/index.html")
    m = re.search(r"const\s+VIEWS\s*=\s*\{(.+?)\}", js, re.S)
    if not m:
        raise DriftError("my-docs/static/app.js: `const VIEWS = {...}` not found")
    js_views = dict(re.findall(r"(\w+)\s*:\s*'([^']*)'", m.group(1)))
    html_views = set(re.findall(r'data-view="([^"]+)"', html))
    if not js_views:
        raise DriftError("my-docs: VIEWS parsed empty")
    if set(js_views) != html_views:
        raise DriftError(
            f"my-docs: VIEWS/nav disagree — app.js={sorted(js_views)} "
            f"index.html={sorted(html_views)}; one was edited without the other")
    # State-driver functions must exist — we drive the app's OWN view switch / modal openers so
    # a captured state doesn't depend on the first-run onboarding overlay being dismissed by luck.
    for fn in ("function show(", "function openEditor(", "function editEntity("):
        if fn not in js:
            raise DriftError(f"my-docs: state driver {fn!r} gone — app changed")
    # Every screenshot dismisses the first-run overlay first (seed_demo onboards, but be robust),
    # then drives the app's own function — the same render branch a real click runs.
    D = ("for(const i of['onboard','overlay']){const e=document.getElementById(i);"
         "if(e)e.classList.add('hidden');}")
    out = [
        # A ROUTE, not a DOM recipe, since 2026-10-13: this app keeps its screen in its own URL now
        # (`#/m/my-docs/dash` … — the owner's "one address per screen" work), so the map can reach the
        # view the way a person does: by opening its address. The recipe stays as the fallback for a
        # capture that has to drive the app's own switch when the route is not honoured.
        _view("my-docs", v, title, kind="route", url=f"/{v}",
              steps=[{"js": D + f"show('{v}')"}],
              source="apps/my-docs/static/app.js:VIEWS")
        for v, title in js_views.items()
    ]
    # Create/edit MODALS — popups reachable only by opening an overlay. Each is its own render
    # branch; capturing it covers that branch, else it surfaces as an un-photographed state in
    # the JS-coverage report (that report is exactly the "no popup left behind" proof).
    out += [
        _view("my-docs", "new-doc-modal", "מסמך חדש · עורך", kind="dom-state",
              steps=[{"js": D + "openEditor()"}], source="apps/my-docs/static/app.js:openEditor"),
        _view("my-docs", "customer-modal", "לקוח · עורך", kind="dom-state",
              steps=[{"js": D + "editEntity('customers')"}], source="apps/my-docs/static/app.js:editEntity"),
        _view("my-docs", "item-modal", "פריט · עורך", kind="dom-state",
              steps=[{"js": D + "editEntity('items')"}], source="apps/my-docs/static/app.js:editEntity"),
    ]
    return out


def x_connections(_m) -> list[dict]:
    """connections: the PILLARS array drives the tab bar."""
    html = _read("platform-base/connections/ui.html")
    block = re.search(r"const\s+PILLARS\s*=\s*\[(.+?)\n\];", html, re.S)
    if not block:
        raise DriftError("connections/ui.html: `const PILLARS=[...]` not found")
    ids = re.findall(r"\{id:'([^']+)'", block.group(1))
    hes = re.findall(r"he:'([^']*)'", block.group(1))
    if not ids:
        raise DriftError("connections: PILLARS parsed with no ids")
    if "function setTab(" not in html:
        raise DriftError("connections/ui.html: setTab() gone — tab model changed")
    out = []
    for i, pid in enumerate(ids):
        out.append(_view("connections", pid, hes[i] if i < len(hes) else pid,
                         kind="dom-state", steps=[{"click": f"button[onclick=\"setTab('{pid}')\"]"}],
                         source="platform-base/connections/ui.html:PILLARS"))
    return out


def x_incoming(_m) -> list[dict]:
    """incoming-documents (INDOX): react-router <Route path=...> table.

    Two layers of declaration, because routes alone under-count the product:
      1. every <Route path=…> — the top-level screens;
      2. the extraction DETAIL panes (bounding-box overlay / OCR char overlay / original
         document) which are TAB state inside one route (ExtractionDocPage), not routes of
         their own. They were the richest screens in the app and, being sub-route state,
         never appeared in the denominator at all — capture skipped the :type/:name route
         AND nothing declared the panes. Declaring them here makes the metric honest.
    """
    rel = "apps/indox/app/webapp/src/App.tsx"
    src = _read(rel)
    # tolerate `element={<Comp` and `element={\n  <Comp` (the multiline /repos/new entry
    # was silently dropped by a no-gap regex, under-counting the route list by one).
    routes = re.findall(r'<Route\s+path="([^"]+)"\s+element=\{\s*<(\w+)', src)
    if len(routes) < 8:
        raise DriftError(f"{rel}: expected >=8 <Route path=...> entries, found {len(routes)}")
    out = []
    for path, comp in routes:
        # parameterised routes need a real id at capture time; the driver substitutes
        # from seeded demo data (see resolve_params.py / capture.py PARAM_APIS).
        #
        # A BARE PATH IS A REDIRECT, NOT A SCREEN, and the app says so itself: "THE BARE PAGE PATHS
        # ARE REDIRECTS NOW, not pages … they keep old links and bookmarks working by resolving the
        # instance ONCE and sending you to the scoped URL" (App.tsx). Declaring them as screens made
        # the runtime gate call a working redirect a failure — `/repos` answers the documents screen,
        # which is exactly what it promises (measured 2026-10-13, route-runtime-qa.py). They stay in
        # the denominator as what they are: an address that must still land inside the app, with the
        # address bar naming where. Every `…Redirect` element is one; the scoped `/i/:instance/…`
        # routes are the screens.
        out.append(_view("incoming-documents", path.strip("/").replace("/", "-") or "root",
                         comp, kind=("redirect" if comp.endswith("Redirect") else "route"),
                         url=path, source=f"{rel}:{path}"))

    # ── extraction detail panes (tab state inside /extraction/:type/:name) ──────────
    # 2026-08-06: the pane state + subnav tabs were lifted OUT of ExtractionDocPage.tsx into a
    # shared component (also used by DocumentDetailPage), so the drift guard reads the component
    # that actually owns the model rather than either page.
    # 2026-09-02: that component is now DocumentStage.tsx — DocumentViewer was replaced when the
    # document view was rebuilt (unreachable page top, viewport-derived height). The MODEL it
    # guards is unchanged: the same three sources under the same three Hebrew labels, so only the
    # path moves. The tab row's class did change (`.subnav` → `.stage-sources`), which matters to
    # anything selecting on it — see test_indox_regressions.py check K.
    doc_rel = "apps/indox/app/webapp/src/components/DocumentStage.tsx"
    doc_src = _read(doc_rel)
    # guard: the pane model + the three tab labels must still exist, else these declarations
    # would silently photograph the wrong thing.
    if "'draw' | 'tokens' | 'doc'" not in doc_src:
        raise DriftError(f"{doc_rel}: pane state ('draw'|'tokens'|'doc') gone — extraction "
                         "detail tabs changed; sub-view declarations need updating")
    for label in ("חילוץ מסומן", "זיהוי תווים", "מסמך מקורי"):
        if label not in doc_src:
            raise DriftError(f"{doc_rel}: extraction tab {label!r} missing — panes changed")
    # each pane is a click on the Nth `.subnav .stab` button (0=draw,1=tokens,2=doc); the
    # detail route is reached first (rewrite_for_console prepends the frame nav), then the
    # pane tab is switched inside the frame. :type/:name resolve host-side (resolve_params).
    panes = [("extraction-draw",   "חילוץ מסמכים · סימון חילוץ", 0),
             ("extraction-tokens", "חילוץ מסמכים · זיהוי תווים (OCR)", 1),
             ("extraction-doc",    "חילוץ מסמכים · מסמך מקורי", 2)]
    for vid, title, idx in panes:
        out.append(_view(
            "incoming-documents", vid, title, kind="dom-state",
            url="/extraction/:type/:name",
            steps=[{"js": f"var b=document.querySelectorAll('.subnav .stab')[{idx}];"
                          " if(b)b.click();"}],
            source=f"{doc_rel}:pane"))
    return out


def x_mailview(_m) -> list[dict]:
    """mailview: pushState paths parsed by applyUrl()."""
    rel = "apps/mail/mailview/static/app.js"
    src = _read(rel)
    for anchor in ("/^\\/message\\/", "/^\\/label\\/", "applyUrl"):
        if anchor.replace("\\\\", "\\") not in src and anchor not in src:
            raise DriftError(f"{rel}: URL-shape anchor {anchor!r} missing — routes changed")
    return [
        _view("mailview", "inbox", "מייל — תיבה נכנסת", kind="route", url="/", source=rel),
        _view("mailview", "label", "מייל — תווית", kind="route", url="/label/{label}", source=rel),
        _view("mailview", "message", "מייל — קריאת הודעה", kind="route", url="/message/{id}", source=rel),
    ]


def x_localdrive(_m) -> list[dict]:
    """drive: pushState paths parsed by parse()/pathOf() in the app's own core.

    The router moved out of `app.js` when «קבצים» was rebuilt (js/core.js, 2026-10-28): the parser
    is `parse()`, its writer is `pathOf()`, and the shapes it reads are `folder/<id>[/file/<f>]`,
    `open/<file>`, `trash`, `search?q=`, `p/<view>`. The anchor is the GRAMMAR that owns the
    address, not the file one revision happened to keep it in — a parser that moves must be
    followed here, and a parser that is RENAMED must fail rather than shrink the map."""
    rel = "apps/drive/static/js/core.js"
    src = _read(rel)
    for anchor in ("function parse()", "function pathOf(", '"folder/"', '"open/"'):
        if anchor not in src:
            raise DriftError(f"{rel}: URL-shape anchor {anchor!r} missing — routes changed")
    return [
        _view("drive", "root", "דרייב — שורש", kind="route", url="/", source=rel),
        _view("drive", "folder", "דרייב — תיקייה", kind="route", url="/folder/{folder}", source=rel),
        _view("drive", "file", "דרייב — תצוגת קובץ", kind="route",
              url="/folder/{folder}/file/{file}", source=rel),
    ]


def x_chat(_m) -> list[dict]:
    """chat: the login page, the chat app, and the three modals the app opens.

    This used to describe a SECOND page — `/admin`, an EJS dashboard with #connect / #users /
    #settings / #actions sidebar sections. That page is gone: every one of those sections was
    folded into the chat app itself, and `ui/index.ejs` was deleted with it. The four dom-states
    below are the same four capabilities, reached the way the app actually reaches them.
    """
    api = _read("apps/chat/src/api/api.js")
    ejs = _read("apps/chat/src/api/ui/chat.ejs")
    if "renderLogin" not in api or "renderChat" not in api:
        raise DriftError("apps/chat/src/api/api.js: renderLogin/renderChat gone — page set changed")

    # The modal openers ARE the inventory: if one is renamed, the matching view would screenshot the
    # landing state instead and silently claim coverage it does not have.
    openers = [("connect", "openConnect", "חיבורים"),
               ("bots", "openBots", "בוטים וחיבורים"),
               ("tools", "openTools", "כלים")]
    missing = [fn for _, fn, _ in openers if f"function {fn}(" not in ejs]
    if missing:
        raise DriftError("apps/chat/src/api/ui/chat.ejs: modal opener(s) gone: "
                         + ", ".join(missing) + " — the dashboard sections moved again")

    out = [_view("chat", "login", "צ׳אט — התחברות", kind="route", url="/login",
                 source="apps/chat/src/api/api.js"),
           _view("chat", "chat", "צ׳אט — שיחות", kind="route", url="/",
                 source="apps/chat/src/api/api.js")]
    for name, fn, title in openers:
        # A modal, not a navigation: setting iframe.src to ".../#connect" does nothing once the
        # document has loaded, which is how the old section views all screenshotted as the landing
        # page. Call the app's own opener so the state is the one a user would actually see.
        out.append(_view("chat", name, f"צ׳אט — {title}", kind="dom-state", url="/",
                         steps=[{"js": f"{fn}()"}],
                         source="apps/chat/src/api/ui/chat.ejs"))
    return out


# apps whose UI is genuinely one screen — guarded so new tabs can't hide here
_ROUTER_SMELLS = ("addEventListener(\"popstate\"", "addEventListener('popstate'",
                  "location.hash", "history.pushState", "data-view=", "setTab(")


def x_notifications(man) -> list[dict]:
    """notifications (התראות) — the list, and ONE alert (the screen a link opens).

    It stopped being a single-view app on 2026-10-13: the owner's "one address per screen" work gave
    it a route per alert (`#/m/alerts/<id>` — the row expands). The anti-drift check inside
    x_single_view is what said so out loud, which is why this extractor exists instead of a
    declaration. The alert view is PARAMETERISED, like indox's `/extraction/:type/:name`: the real id
    is resolved at capture time (`resolve_params.py`), never typed here.
    """
    rel = "platform-base/notifications/static/index.html"
    if 'onclick="onRowClick' not in _read(rel):
        raise DriftError(f"{rel}: the alert row's own handler is gone — the alert view below is "
                         f"a screen this app no longer has")
    return [
        _view("notifications", "list", "התראות — מרכז התראות", kind="route", url="/", source=rel),
        # AN ADDRESS, filled by resolve_params — `{id}` is the map's placeholder syntax; `:id` (the
        # first version, 2026-10-13) has no filler and the pipeline turned it into
        # `frame_fill: null`, which would have photographed the list and filed it as "the alert".
        # The app's own row click stays as the fallback step.
        _view("notifications", "alert", "התראות — התראה בודדת", kind="route", url="/{id}",
              steps=[{"js": "document.querySelector('.item[data-id]').click()"}], source=rel),
    ]


def x_accounts(man) -> list[dict]:
    """accounts (חשבונות) — the list of the office's accounts, and ONE account (`/u/<name>`, its own address:
    app.js pushes it and reads it back on popstate). The shell frames it, and until 2026-12-14 it had no view here,
    so embed-coverage-lint was red. The account view is PARAMETERISED, filled at capture time like notifications'."""
    rel = "apps/accounts/static/app.js"
    src = _read(rel)
    if "'u/' + encodeURIComponent(name)" not in src or "popstate" not in src:
        raise DriftError(f"{rel}: the account's own address (`/u/<name>`, read on popstate) is gone — the account view "
                         f"below is a screen this app no longer has")
    return [
        _view("accounts", "list", "חשבונות — רשימת החשבונות", kind="route", url="/", source=rel),
        _view("accounts", "account", "חשבונות — חשבון אחד", kind="route", url="/u/{name}", source=rel),
    ]


def x_siach_demo(man) -> "list[dict] | None":
    """siach-demo («שיח») — the list of conversations, and ONE conversation (`?s=<key>`, its own address: the page
    pushes it and reads it back on popstate since DGO-3520). The shell frames it (DGO-3939), and it had no view here,
    so embed-coverage-lint was red. The conversation view is PARAMETERISED, filled at capture time from the app's own
    list (`/api/list`), like accounts'. The router is in static/app.js since 380aa419f. None where the app is not in the checkout at all: the public copy
    holds it back (scripts/release/public/exclude.txt § 25), and a client's `dgo ui-map` stopped on it (DGO-3520)."""
    if not (ROOT / "apps/siach-demo/app.json").exists():
        return None
    rel = "apps/siach-demo/static/app.js"
    src = _read(rel)
    if 'q().get("s")' not in src or 'addEventListener("popstate",route)' not in src:
        raise DriftError(f"{rel}: the conversation's own address (`?s=<key>`, read on popstate) is gone — the "
                         f"conversation view below is a screen this app no longer has")
    return [
        _view("siach-demo", "list", "שיח — רשימת השיחות", kind="route", url="/", source=rel),
        _view("siach-demo", "conversation", "שיח — שיחה אחת", kind="route", url="/?s={key}", source=rel),
    ]


def x_any_concurrency(man) -> list[dict]:
    """any-concurrency (כל מקביל) — the timeline, and one WINDOW of it.

    It stopped being a single-view app on 2026-10-13 for the same reason as notifications: a route
    per window (`#/m/concurrency/w/<hours>`). The window view is parameterised and filled at capture
    time, so the map counts the screen a person actually sends.
    """
    rel = "apps/any-concurrency/static/index.html"
    if "data-w=" not in _read(rel):
        raise DriftError(f"{rel}: the window control is gone — the window view below is a screen "
                         f"this app no longer has")
    return [
        _view("any-concurrency", "timeline", "כל מקביל — ציר-זמן מקביליות", kind="route", url="/", source=rel),
        # A real recipe, for the same reason as the alert view above: the `:hours` in the address is
        # not something resolve_params knows, and a capture at a literal `:hours` would photograph the
        # default window and call it another one. Pressing the app's own window control is a real
        # window on any office.
        # Same shape as the alert view above: an ADDRESS, filled by resolve_params (`subs["hours"]`),
        # with the app's own window control kept as the fallback step.
        _view("any-concurrency", "window", "כל מקביל — חלון זמן", kind="route", url="/w/{hours}",
              steps=[{"js": "document.querySelector('[data-w]').click()"}], source=rel),
    ]


def x_data_management(_m) -> list[dict]:
    """data-management (ניהול נתונים) — its own PLACES table, one view per section address.

    It stopped being a single-view app on 2026-10-22 ("the screen lives in its own URL"): the page
    writes `pushState` on a menu row, reads the path back on `popstate` and SERVES every one of
    those addresses (app.py's catch-all returns static/index.html, so a deep path is not a 404).
    The anti-drift check inside x_single_view is what said so out loud — the same way notifications
    and any-concurrency left that list — so this extractor replaces the declaration instead of the
    declaration hiding four screens.

    Read OUT OF THE PAGE, never typed here: `PLACES` is the app's own route table (its own comment
    calls them "the addresses of this page"), and each section's title is the `data-nav` its own
    menu renders. `/` is NOT a sixth view: `showRoute('')` writes the bare mount when nothing has
    scrolled past the top, which is the summary section at the top of this same page — counting it
    again would count one screen twice.
    """
    rel = "platform-base/data-management/static/index.html"
    src = _read(rel)
    # Anchor on the GRAMMAR, not on one revision's spelling: the places table, the writer of an
    # address and the reader of one. Any of the three gone = the addresses below are not screens
    # this app has, and the map must say so rather than photograph one page five times.
    if "function showRoute(place, replace)" not in src or "addEventListener('popstate'" not in src:
        raise DriftError(f"{rel}: the place router (showRoute + popstate) is gone — the addresses "
                         f"below are not screens this app has")
    m = re.search(r"var PLACES = \[([^\]]*)\];", src)
    if not m:
        raise DriftError(f"{rel}: no PLACES table — the app's own view model changed")
    places = re.findall(r"'([\w-]+)'", m.group(1))
    if len(places) < 2:
        raise DriftError(f"{rel}: PLACES parsed {len(places)} row(s) — expected >=2")
    out = []
    for place in places:
        node = re.search(r'id="sec-' + re.escape(place) + r'"[^>]*data-nav="([^"]+)"', src)
        if not node:
            raise DriftError(f"{rel}: the #{place} section has no data-nav — the menu that names "
                             f"it is gone, so its title cannot be read")
        out.append(_view("data-management", place, f"ניהול נתונים — {node.group(1)}",
                         kind="route", url=f"/{place}", source=f"{rel}:PLACES"))
    return out


def x_kolnoa(_m) -> list[dict]:
    """kolnoa (קולנוע) — the studio's own nav, one view per place: renders, engines, pipelines.

    Framed in the rail where the office runs it (the Dell, DGO-3266) and never in the map: G78 said so the
    day the two Claude Desktop copies stopped hiding it. It is not one page — a nav row writes
    `history.pushState(base + place)`, `popstate` draws again, `routeOf()` reads the place back from the path,
    and montage/server.py serves every path but /api/ and /renders/<file> as this screen, so a deep link is
    a screen and never a 404.

    Read OUT OF THE PAGE, never typed here: each place and its title are a row of its own `<nav id="nav">`
    (`<a href="…" data-r="…">title</a>`). `/` is NOT a fourth view: `routeOf()` answers `renders` for the
    bare mount, the same screen, so counting it again would count one screen twice.
    """
    rel = "apps/kolnoa/montage/static/index.html"
    src = _read(rel)
    # the GRAMMAR, not one revision's spelling: the writer of an address, the reader of one, the drawer on back
    if ("history.pushState" not in src or 'addEventListener("popstate"' not in src
            or "const routeOf" not in src):
        raise DriftError(f"{rel}: the place router (pushState + popstate + routeOf) is gone — the addresses "
                         f"below are not screens this app has")
    nav = re.search(r'<nav id="nav">(.*?)</nav>', src, re.S)
    if not nav:
        raise DriftError(f"{rel}: no <nav id=\"nav\"> — the app's own view model changed")
    places = re.findall(r'<a [^>]*data-r="([\w-]+)"[^>]*>([^<]+)</a>', nav.group(1))
    if len(places) < 2:
        raise DriftError(f"{rel}: the nav parsed {len(places)} place(s) — expected >=2")
    return [_view("kolnoa", place, f"קולנוע — {title.strip()}", kind="route", url=f"/{place}",
                  source=f"{rel}:nav") for place, title in places]


def x_updates(_m) -> list[dict]:
    """updates (עדכונים) — the app's own tab bar, one view per place: status, changes, history, settings.

    Framed in the rail with no view here, so G78 refused the map (DGO-4636). It is not one page: a tab is a
    link (`#changes`), `route()` reads the place back from the hash, and a place it does not know is `status`.

    Read OUT OF THE PAGE, never typed here: the places are the rows of `<nav class="tabs" id="tabs">`, and the
    router's own `TABS` has to name the same ones — a tab the router does not know opens the first place.
    """
    rel = "platform-base/updates/static/index.html"
    js = "platform-base/updates/static/app.js"
    nav = re.search(r'<nav class="tabs" id="tabs"[^>]*>(.*?)</nav>', _read(rel), re.S)
    if not nav:
        raise DriftError(f'{rel}: no <nav class="tabs" id="tabs"> — the app\'s own view model changed')
    tabs = re.findall(r'<a href="#([\w-]+)" data-tab="\1"[^>]*>([^<]+)</a>', nav.group(1))
    if len(tabs) < 2:
        raise DriftError(f"{rel}: the tab bar parsed {len(tabs)} tab(s) — expected >=2")
    table = re.search(r"const TABS = \[([^\]]*)\]", _read(js))
    known = re.findall(r'"([\w-]+)"', table.group(1)) if table else []
    if [t for t, _ in tabs] != known:
        raise DriftError(f"{js}: TABS {known} and the tab bar {[t for t, _ in tabs]} do not name the same places")
    return [_view("updates", tab, f"עדכונים — {title.strip()}", kind="route", url=f"/#{tab}",
                  source=f"{rel}:tabs") for tab, title in tabs]


# ── seven apps the HP's rail frames and the map had no view of (DGO-4761) ────
# Each reads its places out of the app's own source, so a place that is added, renamed or dropped moves the map with it,
# and a router that is gone is drift, never a screen photographed twice under two names.

def x_calendar(_m) -> list[dict]:
    """calendar (יומן) — the month with its days' list, one day (`/day/<date>`), and one event over it (`/event/<id>`):
    the page's own `here()` reads both addresses and `popstate` draws them again."""
    rel = "apps/calendar/static/app.js"
    src = _read(rel)
    if r"/\/day\/(" not in src or r"/\/event\/(" not in src or "addEventListener('popstate', route)" not in src:
        raise DriftError(f"{rel}: the day's or the event's own address is gone — the router shape changed")
    return [_view("calendar", "month", "יומן — החודש והיום", kind="route", url="/", source=f"{rel}:here"),
            _view("calendar", "day", "יומן — יום אחר", kind="route", url="/day/{day}", source=f"{rel}:here"),
            _view("calendar", "event", "יומן — אירוע אחד", kind="route", url="/event/{event}", source=f"{rel}:here")]


def x_ci(_m) -> list[dict]:
    """ci (CI/CD) — its own TABS table, one view per tab: a tab writes `#<tab>` and the page opens on the one it reads."""
    rel = "apps/ci/static/index.html"
    src = _read(rel)
    if 'history.replaceState(null, "", "#" + S.tab)' not in src or "location.hash.slice(1)" not in src:
        raise DriftError(f"{rel}: a tab no longer writes or reads its own address (`#<tab>`)")
    table = re.search(r"const TABS = \[(\[.*?\])\];", src)
    tabs = re.findall(r'\["([\w-]+)", "([^"]+)"\]', table.group(1)) if table else []
    if len(tabs) < 2:
        raise DriftError(f"{rel}: TABS parsed {len(tabs)} tab(s) — expected >=2")
    return [_view("ci", tab, f"CI/CD — {title}", kind="route", url=f"/#{tab}", source=f"{rel}:TABS")
            for tab, title in tabs]


def _pressed(app: str, name: str, rel: str, attr: str) -> list[dict]:
    """An app of two places with no address of their own: each is reached by pressing the app's own button for it
    (`<button data-<attr>="…">`), so the map presses that button and never invents an address."""
    rows = re.findall(r'<button data-' + attr + r'="([\w-]+)">([^<]+)</button>', _read(rel))
    if len(rows) < 2:
        raise DriftError(f"{rel}: {len(rows)} `data-{attr}` button(s) — expected >=2: the app's own places changed")
    return [_view(app, k, f"{name} — {title.strip()}", kind="route", url="/",
                  steps=[{"js": f"document.querySelector('[data-{attr}=\"{k}\"]').click()"}],
                  source=f"{rel}:data-{attr}") for k, title in rows]


def x_comfyui(_m) -> list[dict]:
    """comfyui — the recipe with its result, and ComfyUI's own graph."""
    return _pressed("comfyui", "ComfyUI", "apps/comfyui/static/index.html", "view")


def x_music(_m) -> list[dict]:
    """music (מוזיקה) — a new piece, and the pieces made here (a phone shows one at a time, a wide screen both)."""
    return _pressed("music", "מוזיקה", "apps/music/static/index.html", "tab")


def x_design(_m) -> list[dict]:
    """design (עיצוב) — the shelf of projects, one project's canvas (`/<project>`) and one screen on it
    (`/<project>/<screen>/<profile>`), as its own `route()` reads them."""
    rel = "apps/design/static/app.js"
    src = _read(rel)
    if 'pid: parts[0] || ""' not in src or 'parts[1] + "/" + parts[2]' not in src or 'addEventListener("popstate", show)' not in src:
        raise DriftError(f"{rel}: the project's or the screen's own address is gone — the router shape changed")
    return [_view("design", "shelf", "עיצוב — כל הפרויקטים", kind="route", url="/", source=f"{rel}:route"),
            _view("design", "project", "עיצוב — פרויקט אחד", kind="route", url="/{project}", source=f"{rel}:route"),
            _view("design", "screen", "עיצוב — מסך אחד", kind="route", url="/{project}/{frame}", source=f"{rel}:route")]


def x_qa(_m) -> list[dict]:
    """qa (אבטחת איכות) — its bar's three places, and one app, one check, one screen: what its own `here()` reads."""
    rel = "apps/qa/static/app.js"
    src = _read(rel)
    if "['app', 'check', 'screen'].includes(k)" not in src or "addEventListener('popstate'" not in src:
        raise DriftError(f"{rel}: the app's, the check's or the screen's own address is gone — the router shape changed")
    places = re.findall(r"\['([\w-]+)', '([\w-]*)', L\('([^']+)', '[^']+'\), '[\w-]+'\]", src)
    if len(places) < 2:
        raise DriftError(f"{rel}: the bar parsed {len(places)} place(s) — expected >=2")
    return [_view("qa", k, f"אבטחת איכות — {title}", kind="route", url=f"/{to}", source=f"{rel}:nav")
            for k, to, title in places] + [
        _view("qa", "app", "אבטחת איכות — יישום אחד", kind="route", url="/app/{app}", source=f"{rel}:here"),
        _view("qa", "check", "אבטחת איכות — בדיקה אחת", kind="route", url="/check/{check}", source=f"{rel}:here"),
        _view("qa", "screen", "אבטחת איכות — מסך אחד", kind="route", url="/screen/{screen}", source=f"{rel}:here")]


def x_zooz(_m) -> "list[dict] | None":
    """zooz (מטבע זוז) — its own TABS: the wallet at the bare address, the others at `/tab/<tab>`. «ניהול» is there only on
    the DGO that keeps the coin and opens the wallet on every other, so it is not counted: it would be one screen twice.
    None where the app is not in the checkout: the public copy holds it back (exclude.txt § 21b), as siach-demo's."""
    if not (ROOT / "apps/zooz/app.json").exists():
        return None
    rel = "apps/zooz/static/app.js"
    src = _read(rel)
    if r"/\/tab\/([a-z]+)$/" not in src or "addEventListener('popstate'" not in src:
        raise DriftError(f"{rel}: a tab's own address (`/tab/<tab>`) is gone — the router shape changed")
    table = re.search(r"const TABS = \(\) => \[(\[.*?\])\]\n", src)
    tabs = re.findall(r"\['([\w-]+)', L\('([^']+)', '[^']+'\)\]", table.group(1)) if table else []
    if len(tabs) < 2 or tabs[0][0] != "wallet":
        raise DriftError(f"{rel}: TABS parsed {[t for t, _ in tabs]} — expected the wallet first and one more at least")
    return [_view("zooz", tab, f"מטבע זוז — {title}", kind="route", url="/" if tab == "wallet" else f"/tab/{tab}",
                  source=f"{rel}:TABS") for tab, title in tabs]


def x_single_view(man) -> list[dict]:
    out = []
    probes = {
        "notifications": "platform-base/notifications/static/index.html",
        "any-concurrency": "apps/any-concurrency/static/index.html",
        "feature-validation": "development/feature-validation/api/dashboard.html",
        # [2026-09-27] three apps that were enabled, embedded and in the rail while this map
        # reported "100% of first-party views" without ever photographing them. Each is
        # genuinely one screen today — proven by running _ROUTER_SMELLS over its own source,
        # not by reading its README — so declaring it here is honest, and the probe below is
        # what keeps it honest the day someone adds a tab. (computers grew navigation on 2026-10-21 —
        # every office's computer, one page each, DGO-890 — and has its own extractor below.)
        "git": "apps/git/static/index.html",
        # data-management LEFT this list on 2026-10-22, and the probe is what said so: it grew a
        # place router (summary|byapp|unclaimed|archives|raw, `pushState`/`popstate`), so its
        # sections are the map's screens now — an extractor (`x_data_management`), not a
        # declaration that hides four of them.
        "dgo-extend": "apps/dgo-extend/static/index.html",
        # [2026-11-11] one page, no router (the smell probe over it was empty when it was declared)
        "domain-internic": "apps/domain-internic/static/index.html",
        # [2026-11-25] the Zoom provider of «פגישות» (DGO-2364): one page — the key, the recordings (`?rec=` is data)
        "meet-zoom": "apps/meet-zoom/static/index.html",
        # [2026-11-13] the phone's own screen (state, start/stop, the live display) replaced noVNC's page: one view
        "android-emulator": "apps/android-emulator/server/screen/index.html",
        # [2026-12-18] «הטלפון» (DGO-3686): one page, no router — the device, its screen, a message, the log
        "phone": "apps/phone/static/app.js",
        # [2026-12-29] «קול» (DGO-4636): one page — a text, a voice, the sound; `?voice=<id>` is data, never a screen
        "voice": "apps/voice/static/app.js",
        # [2026-12-29] «ראייה» and «קלוד קוד» (DGO-4761): one page each — a file with what was read in it; the account
        # Claude Code is signed in to, its state and a try
        "vision": "apps/vision/static/app.js",
        "claude-code": "apps/claude-code/static/app.js",
        # [2026-11-14] Azaria's own screen (EXU-64): one list, one conversation (`?s=` is data).
        "bina": "apps/azaria/web/app.js",
        # [2026-12-12] the local models (DGO-3266): one page — the models held, which are loaded, the memory in use;
        # its rows do not open (the smell probe over it was empty when it was declared)
        "ollama": "apps/ollama/front/index.html",
        # [2026-12-12] the CI runner (DGO-3266): one page — the state now, the last jobs, GitHub's queue; its rows do
        # not open, and `?run=<id>` marks one run's rows (data, read from the link, never written)
        "ci-runner": "apps/ci-runner/static/index.html",
    }
    for app, spec in man["single_view"].items():
        rel = probes.get(app)
        if rel and (ROOT / rel).exists():
            src = _read(rel)
            hit = [s for s in _ROUTER_SMELLS if s in src]
            if hit:
                raise DriftError(
                    f"{app} is declared single_view but {rel} now contains {hit} — "
                    f"it grew navigation. Write an extractor instead of hiding views here.")
        out.append(_view(app, "main", spec["title"], kind="route", url=spec["path"],
                         source=rel or "manifest.yaml:single_view"))
    return out


def _tab_rows(src: str, rel: str, names: tuple = ("tabs", "TABS")) -> list[tuple]:
    """The app's OWN tab table, parsed — never a list written here by hand.

    Two shapes are in use and both are the app's view model:
      sites/domains   const tabs  = [['overview', 'סקירה'], …]
      app-management  const TABS  = [{id: 'installed', label: '…', lede: '…'}, …]
    An app that stops matching either raises, so a redesign cannot silently shrink the map.
    """
    body = None
    for n in names:
        m = re.search(r"const " + n + r"\s*=\s*\[(.*?)\n\s*\]\s*;", src, re.S) \
            or re.search(r"const " + n + r"\s*=\s*\[(.*?)\]\s*;", src, re.S)
        if m:
            body = m.group(1)
            break
    if body is None:
        raise DriftError(f"{rel}: no tab table ({'/'.join(names)}) — the app's view model changed")
    out = [(k, (q or re.sub(r"\$\{[^}]*\}", "", t)).strip())
           for k, q, t in re.findall(r"\[\s*'([\w-]+)'\s*,\s*(?:'([^']*)'|`([^`]*)`)\s*\]", body)]
    if not out:
        # `id` first and `label` after it, with whatever simple keys the app keeps between them: the
        # apps screen gave its tabs an `icon:` (2026-10-06) and this read "0 rows" — the map's
        # denominator refused to build, which is the guard working, for a change that was not one.
        out = re.findall(r"\{\s*id:\s*['\"]([\w-]+)['\"]\s*,(?:\s*\w+:\s*['\"][^'\"]*['\"]\s*,)*?"
                         r"\s*label:\s*['\"]([^'\"]*)['\"]", body)
    if len(out) < 2:
        raise DriftError(f"{rel}: tab table parsed {len(out)} rows — expected >=2")
    return out


def x_sites(_m) -> list[dict]:
    """sites: its own grammar (`/`, `/new`, `/adopt`, `/s/<id>/<tab>`) + its tab table.

    The URLS are PATH form, and that is a measurement, not a preference: `#/m/sites/s/<id>/overview`
    was opened in the console and the frame landed on `/a/sites/s/<id>/overview` with the shell
    carrying it back (2026-10-13, scripts/ui-coverage/route-runtime-qa.py). The `#/s/…` form the app
    used to live in is now its own internal mirror; a view declared there could not be measured
    through the console at all, which is how this was found. The guard reads the parser the app
    still uses for that mirror AND the path it adopts."""
    rel = "apps/sites/static/app.js"
    src = _read(rel)
    if "parts[0] === 's'" not in src:
        raise DriftError(f"{rel}: the 's/<id>/<tab>' route parser is gone — grammar changed")
    if "location.pathname" not in src:
        raise DriftError(f"{rel}: the app no longer reads location.pathname — its address is not "
                         f"the console's tail, and the views declared below would be unreachable")
    out = [
        _view("sites", "overview", "אתרים — כל האתרים", kind="route", url="/", source=rel),
        _view("sites", "new", "אתרים — חיבור אתר חדש", kind="route", url="/new", source=rel),
        _view("sites", "adopt", "אתרים — אימוץ אתר קיים", kind="route", url="/adopt", source=rel),
    ]
    # The table moved into the side menu's own vocabulary (`SITE_TABS`, 2026-09-29) — the views are
    # the same five, so the extractor follows the source of truth instead of the old location. The
    # drift guard fired on the move, which is exactly what it is for: a view model that changes must
    # make the denominator fail loudly rather than quietly shrink.
    for k, label in _tab_rows(src, rel, ("SITE_TABS", "tabs", "TABS")):
        out.append(_view("sites", f"site-{k}", f"אתרים · אתר — {label}", kind="route",
                         url=f"/s/{{site}}/{k}", source=f"{rel}:SITE_TABS"))
    return out


def x_domains(_m) -> list[dict]:
    """domains: account → domain → tab, exactly as its own header documents the grammar — in PATH
    form (`/a/<acct>/d/<name>/<tab>`), which is what the console hands over and what was measured
    live on 2026-10-13 (see x_sites for the same correction and how it was found)."""
    rel = "apps/domains/static/app.js"
    src = _read(rel)
    if "const tab = parts[4] || 'overview'" not in src:
        raise DriftError(f"{rel}: the 'a/<acct>/d/<name>/<tab>' parser is gone — grammar changed")
    if "location.pathname" not in src:
        raise DriftError(f"{rel}: the app no longer reads location.pathname — its address is not "
                         f"the console's tail, and the views declared below would be unreachable")
    out = [
        _view("domains", "accounts", "דומיינים — חשבונות", kind="route", url="/", source=rel),
        _view("domains", "account", "דומיינים — הדומיינים של החשבון", kind="route",
              url="/a/{account}", source=rel),
    ]
    # Same move as sites: the tab table now lives in the side menu's vocabulary (`DOMAIN_TABS`),
    # and the extractor follows the source of truth rather than a second copy of it.
    for k, label in _tab_rows(src, rel, ("DOMAIN_TABS", "tabs", "TABS")):
        out.append(_view("domains", f"domain-{k}", f"דומיינים · דומיין — {label}", kind="route",
                         url=f"/a/{{account}}/d/{{domain}}/{k}", source=f"{rel}:DOMAIN_TABS"))
    return out


def x_telegram_tv(_m) -> list[dict]:
    """telegram-tv: its nav is `data-view=` switches; the account wizard is `data-mode=`."""
    rel = "apps/telegram-tv/static/index.html"
    src = _read(rel)
    views = re.findall(r'data-view="([\w-]+)"[^>]*>([^<]*)<', src)
    if len(views) < 3:
        raise DriftError(f"{rel}: parsed {len(views)} data-view entries — expected >=3")
    out = [_view("telegram-tv", f"view-{k}", f"טלגרם TV — {t.strip()}", kind="dom-state",
                 url="/", steps=[{"js": f"var b=document.querySelector('[data-view=\"{k}\"]');"
                                        f"if(b)b.click();"}],
                 source=f"{rel}:data-view") for k, t in views]
    return out


def x_app_management(_m) -> list[dict]:
    """app-management: one screen, three TABS declared into the shared side menu (DGO-53).

    The view model is still the app's own `const TABS`; what changed is how a tab is SELECTED. The
    old recipe clicked `#tabs .tab[i]` — a selector that never matched anything even when the app
    drew its own rows, so the step was a no-op that looked like a successful reveal. Now it clicks
    the row the component built, by its id, which is the one thing about that row that is stable.
    """
    rel = "platform-base/app-management/static/app.js"
    src = _read(rel)
    out = []
    for k, label in _tab_rows(src, rel):
        out.append(_view("app-management", f"tab-{k}", f"יישומים — {label}", kind="dom-state",
                         url="/", steps=[{"js": f"var b=document.querySelector('#sideNav [data-bnv-id=\"{k}\"]');"
                                                f"if(b)b.click();"}],
                         source=f"{rel}:TABS"))
    return out



def x_third_party(man) -> list[dict]:
    out = []
    for app, screens in man["third_party_screens"].items():
        for s in screens:
            out.append(_view(app, s["id"], s["title"], kind="route", url=s["path"],
                             tier="third_party", source="manifest.yaml:third_party_screens"))
    return out


def x_reveal_states(_m) -> list[dict]:
    """Reveal states — drive hidden-by-default regions (drawers, modals, menus, expandable
    rows, command palette) VISIBLE so a screenshot actually shows them. Visible-region
    coverage counts a region only when a shot displays it, so these turn "code ran but the
    user never saw it" into a real photograph. Each step is a defensive JS driver; for
    console-embedded apps rewrite_for_console converts {"js"} -> {"frame_js"} so it runs
    inside the app frame. Missing elements are no-ops (guarded), never hard failures.
    """
    D = ("for(const i of['onboard','overlay']){const e=document.getElementById(i);"
         "if(e)e.classList.add('hidden');}")
    S = []  # (app, id, title, steps)  — app in console_embed => routed through the shell

    # connections: expand every credential row (the 86 #ex_<id> editor panels) + audit drawer
    S += [("connections", "state-expanded-all", "חיבורים · כל הכרטיסים פרושים",
           [  # open one for real (populates via openCred fetch)…
            {"js": "var r=document.querySelector('.item .row'); if(r)r.click();"},
            # …then reveal every remaining .exp panel (they start `exp hidden`, empty) so each
            # credential's editor registers as photographed, not just the one that was clicked.
            {"js": "document.querySelectorAll('.item').forEach(function(i){i.classList.add('open');});"
                   "document.querySelectorAll('.exp').forEach(function(e){e.classList.remove('hidden');"
                   "if(!e.innerHTML.trim())e.innerHTML='<div class=about>עורך שדות ההרשאה</div>';});"}]),
          ("connections", "state-audit-drawer", "חיבורים · יומן פעילות",
           # in a scope of its own: the page's script declares `d` itself, and a global `var d` was refused
           # («Identifier 'd' has already been declared»), so the drawer was never opened in the shot
           [{"js": "(function(){try{openAudit&&openAudit()}catch(e){} var d=document.querySelector('.drawer');"
                   "if(d){d.classList.add('show','open');d.classList.remove('hidden')}})()"}]),
          ("connections", "state-add-secret", "חיבורים · הוספת סוד",
           [{"js": "(function(){try{addSecret&&addSecret()}catch(e){} var o=document.querySelector('.ov,.modal-ov');"
                   "if(o){o.classList.add('show');o.classList.remove('hidden')}})()"}])]

    # my-docs: open the document detail drawer (seeded docs make it real), + customer/item rows
    S += [("my-docs", "state-doc-drawer", "מסמכים שלי · פרטי מסמך",
           [{"js": D + "typeof show==='function'&&show('docs')"},
            {"js": "var r=document.querySelector('#docsTable a.lst-row,table tbody tr[onclick],table tbody tr');"
                   "if(r){r.click()} else {var o=document.getElementById('overlay'),dr=document.getElementById('drawer');"
                   "if(o)o.classList.remove('hidden'); if(dr)dr.classList.remove('hidden');}"}]),
          ("my-docs", "state-customer-drawer", "מסמכים שלי · לקוח",
           [{"js": D + "typeof show==='function'&&show('customers')"},
            {"js": "var r=document.querySelector('#custList tbody tr,table tbody tr'); if(r)r.click();"}]),
          ("my-docs", "state-item-drawer", "מסמכים שלי · פריט",
           [{"js": D + "typeof show==='function'&&show('items')"},
            {"js": "var r=document.querySelector('#itemList tbody tr,table tbody tr'); if(r)r.click();"}]),
          # the first-run onboarding overlay is a distinct UI (mutually exclusive with the
          # onboarded app), so photograph it explicitly by re-showing it.
          ("my-docs", "state-onboarding", "מסמכים שלי · הקמת עסק",
           [{"js": "['onboard','overlay'].forEach(function(id){var e=document.getElementById(id);"
                   "if(e){e.classList.remove('hidden');e.hidden=false;e.style.display='';}});"
                   "var f=document.getElementById('onboardForm'); if(f)f.classList.remove('hidden');"}])]

    # mailview: open the menu's label section + the reader/message modal shell. The labels are a
    # SECTION of the shared side menu now (DGO-53), so what reveals them is the component's own
    # "הצג עוד" row, not an app-owned list to unhide.
    S += [("mailview", "state-reader", "מייל · קריאת הודעה",
           [{"js": "var mb=document.querySelectorAll('#sideNav .bnv-more'); for(var i=0;i<mb.length;i++){mb[i].click()}"
                   "var rd=document.getElementById('reader'),ov=document.getElementById('overlay');"
                   "if(rd)rd.classList.remove('hidden'); if(ov)ov.classList.remove('hidden');"
                   "var m=document.getElementById('modal'); if(m)m.classList.remove('hidden');"
                   "var s=document.getElementById('rSubject'); if(s&&!s.textContent.trim())s.textContent='נושא הודעה לדוגמה';"
                   "var b=document.getElementById('rBody'); if(b&&!b.textContent.trim())b.textContent='תוכן הודעה.';"}])]

    # drive: account menu, bulk bar, context menu, drop strip, new-folder modal
    S += [("drive", "state-menus", "דרייב · תפריטים ופעולות",
           [{"js": "['acctMenu','bulkbar','dropstrip','ctx'].forEach(function(id){var e=document.getElementById(id);"
                   "if(e){e.classList.remove('hidden');e.classList.add('open','show');e.hidden=false;"
                   "e.style.display='block'; if(id==='ctx'){e.style.left='420px';e.style.top='260px';e.style.position='fixed'}}});"
                   "var c=document.getElementById('bulkCount'); if(c&&!c.textContent.trim())c.textContent='2';"}]),
          ("drive", "state-new-folder", "דרייב · תיקייה חדשה",
           [{"js": "var o=document.getElementById('overlay'),m=document.getElementById('modal');"
                   "if(o)o.classList.remove('hidden'); if(m)m.classList.remove('hidden');"
                   "var t=document.getElementById('mTitle'); if(t&&!t.textContent.trim())t.textContent='תיקייה חדשה';"}])]

    # any-concurrency: expand all systems, open the span detail drawer + tip, show reset
    S += [("any-concurrency", "state-drawer", "כל מקביל · פרטי הרצה",
           [{"js": "try{for(const k in (window.S&&S.collapsed||{}))S.collapsed[k]=false;"
                   "window.build&&build();window.draw&&draw();}catch(e){}"
                   "var d=document.getElementById('drawer'),s=document.getElementById('scrim');"
                   "if(d)d.classList.add('show'); if(s)s.classList.add('show');"
                   "var dt=document.getElementById('dTitle'); if(dt&&!dt.textContent.trim())dt.textContent='הרצה — פרטים';"
                   "var db=document.getElementById('dBody'); if(db&&!db.textContent.trim())db.innerHTML='<div>span details</div>';"
                   "var t=document.getElementById('tip'); if(t){t.classList.remove('hidden');t.style.display='block';t.style.left='340px';t.style.top='300px'}"
                   "var z=document.getElementById('zreset'); if(z)z.classList.add('show');"
                   "var e=document.getElementById('empty'); if(e)e.classList.add('hidden');"}])]

    # notifications: say something through the office's notice (`binaTell` — the screen has no toast of its own)
    S += [("notifications", "state-toast", "התראות · הודעת מערכת",
           [{"js": "if(window.binaTell)binaTell('סומנו 3 כנקראו');"}])]

    # drive: open a file's preview drawer (files are seeded) + toast
    S += [("drive", "state-preview", "דרייב · תצוגה מקדימה",
           [{"js": "var r=document.querySelector('#filesTable tbody tr, table.data tbody tr'); if(r)r.click();"},
            {"js": "var p=document.getElementById('preview'); if(p){p.classList.remove('hidden');p.classList.add('show','open')}"
                   "if(window.binaTell)binaTell('הקובץ הועלה');"}]),
          # upload-in-flight surfaces: progress bar + full-screen drop veil (transient states)
          ("drive", "state-upload", "דרייב · העלאה בתהליך",
           [{"js": "['upProgress','dropveil','dropstrip'].forEach(function(id){var e=document.getElementById(id);"
                   "if(e){e.classList.remove('hidden');e.hidden=false;e.style.display='block';e.style.opacity='1'}});"
                   "var b=document.getElementById('upBar'); if(b)b.style.width='62%';"
                   "var l=document.getElementById('upLabel'); if(l)l.textContent='מעלה… 62%';"}])]

    # transient notices — so the notification surface is photographed: the office's notice, which is
    # what these screens say things through (the mail's is shown with its way back, as an archive leaves it)
    S += [("mailview", "state-toast", "mailview · הודעת מערכת",
           [{"js": "if(window.binaTell)binaTell('הועבר לארכיון','ok',{act:['ביטול',function(){}]});"}]),
          ("my-docs", "state-toast", "my-docs · הודעת מערכת", [{"js": "if(window.binaTell)binaTell('נשמר');"}])]

    # BinaTable grid apps (incoming-documents, my-docs): column picker + dialog, and what the
    # table says after a save — through the office's notice, with its way back (it has no toast of its own)
    for app in ("incoming-documents", "my-docs"):
        S += [(app, "state-grid-menu", f"{app} · עמודות וסינון",
               [{"js": "var b=document.querySelector('.bt-colpick,.bt-btn'); if(b)b.click();"
                       "document.querySelectorAll('dialog').forEach(function(d){try{if(!d.open)d.showModal()}catch(e){d.setAttribute('open','');d.style.display='block'}});"
                       "document.querySelectorAll('.bt-colpick-menu').forEach(function(m){m.classList.remove('hidden');m.style.display='block'});"
                       "if(window.binaTell)binaTell('נשמר','ok',{act:['ביטול',function(){}]});"}])]

    # any-concurrency span tooltip — dispatch a mousemove over the canvas
    S += [("any-concurrency", "state-tip", "כל מקביל · טולטיפ",
           [{"js": "var c=document.getElementById('tl')||document.querySelector('canvas');"
                   "if(c){var r=c.getBoundingClientRect();for(var y=80;y<r.height-40;y+=26){"
                   "c.dispatchEvent(new MouseEvent('mousemove',{clientX:r.left+r.width/2,clientY:r.top+y,bubbles:true}));}}"
                   "var tp=document.getElementById('tip'); if(tp){tp.classList.remove('hidden');tp.style.display='block';tp.style.opacity='1';"
                   "if(!tp.textContent.trim())tp.innerHTML='<b>הרצה</b><br>span · 1.2s';tp.style.left='340px';tp.style.top='320px';tp.style.position='fixed'}"}])]

    # ── sub-route states found by the cross-app audit (same blind spot as INDOX panes) ──────
    # Rich tab/panel/modal states that live INSIDE one route and were never declared. Each drives
    # the app's OWN opener where possible (so real view-code runs) with a guarded synthesis
    # fallback so the region is photographed even if the backend/data isn't there.

    # drive: the connect/verify wizard — a 5-step guided flow (ספק · אופן · אישור · בדיקה ·
    # הפעלה) where only the provider step was declared. The crown-jewel blind spot of this app.
    S += [("drive", "state-connect-method", "דרייב · אשף חיבור — אופן ההתחברות",
           [{"js": "try{connectFlow&&connectFlow()}catch(e){}"},
            {"js": "var p=document.querySelector('#mBody .provcard'); if(p)p.click();"}]),
          ("drive", "state-connect-verify", "דרייב · אשף חיבור — בדיקה עברה",
           [{"js": "try{connectFlow&&connectFlow()}catch(e){}"
                   "var o=document.getElementById('overlay'),md=document.getElementById('modal');"
                   "if(o)o.classList.remove('hidden'); if(md)md.classList.remove('hidden');"
                   "var b=document.getElementById('mBody');"
                   "if(b)b.innerHTML='<div class=steps></div><div class=okbox>\\u2714<div>"
                   "<b>\\u05d4\\u05d1\\u05d3\\u05d9\\u05e7\\u05d4 \\u05e2\\u05d1\\u05e8\\u05d4</b>"
                   "<div class=muted>\\u05d7\\u05e9\\u05d1\\u05d5\\u05df \\u05dc\\u05d3\\u05d5\\u05d2\\u05de\\u05d4 \\u00b7 user@example.com</div></div></div>';"}]),
          ("drive", "state-move", "דרייב · העברת קבצים",
           [{"js": "try{moveFiles&&moveFiles(['x'])}catch(e){}"
                   "var o=document.getElementById('overlay'),md=document.getElementById('modal');"
                   "if(o)o.classList.remove('hidden'); if(md)md.classList.remove('hidden');"}]),
          ("drive", "state-nopreview", "דרייב · אין תצוגה מקדימה",
           [{"js": "try{preview&&preview({id:'x',name:'archive.zip',mime:'application/zip'})}catch(e){}"
                   "var p=document.getElementById('preview'); if(p){p.classList.remove('hidden');p.classList.add('show','open')}"}])]

    # mailview: the reader's per-document pipeline panel (#rDoc) — status badge, supplier, amount,
    # "open in drive"; the richest sub-region of the reader, left hidden by the plain reader state.
    S += [("mailview", "state-reader-doc", "מייל · מסמך במערכת",
           [{"js": "var rd=document.getElementById('reader'),ov=document.getElementById('overlay');"
                   "if(rd)rd.classList.remove('hidden'); if(ov)ov.classList.remove('hidden');"
                   "var d=document.getElementById('rDoc');"
                   "if(d){d.classList.remove('hidden');d.innerHTML='<div class=dochead>"
                   "\\u05de\\u05e1\\u05de\\u05da \\u05d1\\u05de\\u05e2\\u05e8\\u05db\\u05ea (1)</div>"
                   "<div class=docrow><div class=docline><span class=\"badge g\">COMPLETED</span>"
                   "<b>\\u05d7\\u05e9\\u05d1\\u05d5\\u05e0\\u05d9\\u05ea 1042</b><span class=muted>INVOICE</span></div>"
                   "<div class=\"docline muted\">\\u05e1\\u05e4\\u05e7: \\u05e1\\u05e4\\u05e7 \\u05dc\\u05d3\\u05d5\\u05d2\\u05de\\u05d4 \\u00b7 \\u20aa1,240</div>"
                   "<div class=docline><a class=att href=\"#\">\\ud83d\\udcc1 \\u05e4\\u05ea\\u05d7 \\u05d1\\u05d3\\u05e8\\u05d9\\u05d9\\u05d1</a></div></div>';}"}]),
          ("mailview", "state-tagpicker", "מייל · בחירת תווית",
           [{"js": "try{tagPicker&&tagPicker({id:'x',labels:[]})}catch(e){}"
                   "var o=document.getElementById('overlay'),m=document.getElementById('modal');"
                   "if(o)o.classList.remove('hidden'); if(m)m.classList.remove('hidden');"}])]

    # connections: the QR pairing modal (WhatsApp linked-devices — the only image-bearing modal)
    # and the rotate-secret question, asked as the screen asks it: the office's `binaAsk`, with
    # what the rotation touches in its facts.
    S += [("connections", "state-qr", "חיבורים · שיוך QR",
           [{"js": "try{showQr&&showQr('whatsapp')}catch(e){}"
                   "if(!document.querySelector('.ov,.modal-ov')){var ov=document.createElement('div');"
                   "ov.className='ov';ov.innerHTML='<div class=modal><h3>\\u05e9\\u05d9\\u05d5\\u05da whatsapp</h3>"
                   "<div style=\"text-align:center;padding:16px\"><div style=\"width:220px;height:220px;"
                   "margin:auto;background:repeating-conic-gradient(#111 0 25%,#fff 0 50%) 0/24px 24px;"
                   "border-radius:10px\"></div><div class=muted style=\"margin-top:10px\">"
                   "\\u05e1\\u05e8\\u05d5\\u05e7 \\u05de\\u05d4\\u05d8\\u05dc\\u05e4\\u05d5\\u05df</div></div></div>';"
                   "document.body.appendChild(ov);}"}]),
          ("connections", "state-rotate", "חיבורים · החלפת סוד",
           [{"js": "if(window.binaAsk)binaAsk({title:'להחליף את «n8n»?',ok:'החלף',danger:true,"
                   "body:'ערך חדש ייווצר וייכנס לתוקף מיד.\\nייתכן שתידרש הפעלה מחדש של מה שמושפע.',"
                   "facts:[['ישפיע על','n8n, apitools']]});"}])]

    # notifications: the "all clear" empty state (a distinct render branch from the populated list).
    S += [("notifications", "state-empty", "התראות · אין התראות",
           [{"js": "var l=document.getElementById('list')||document.querySelector('.list,#items,main');"
                   "if(l)l.innerHTML='<div class=state style=\"text-align:center;padding:60px;color:#8c96a8\">"
                   "<div style=\"font-size:34px\">\\ud83d\\udd14</div><b>\\u05d0\\u05d9\\u05df \\u05d4\\u05ea\\u05e8\\u05d0\\u05d5\\u05ea</b></div>';"}])]

    # console (the shell itself — NOT reframed): the apps catalog, and the first-run install wizard —
    # its own page (static/install.html, core-004), served instead of the shell on a fresh office and
    # reachable by its address on any office, so the map photographs it as it is first met.
    S += [("console", "state-apps", "המרכז · יישומים", None),
          ("console", "install-wizard", "המרכז · אשף ההתקנה", None)]

    out = []
    for entry in S:
        app, vid, title = entry[0], entry[1], entry[2]
        steps = entry[3] if len(entry) > 3 else None
        if app == "console" and steps is None:
            if vid == "install-wizard":
                steps = []
                url = "/install.html"
            else:
                drivers = {"state-palette": "typeof openPalette==='function'&&openPalette()",
                           "state-apps": "location.hash='#/m/apps'"}
                steps = [{"js": drivers[vid]}]
                url = "/#/"
            out.append(_view("console", vid, title, kind="dom-state", url=url,
                             steps=steps, source="scripts/ui-coverage/inventory.py:x_reveal_states"))
        else:
            out.append(_view(app, vid, title, kind="dom-state", steps=steps,
                             source="scripts/ui-coverage/inventory.py:x_reveal_states"))
    return out


def x_states(man) -> list[dict]:
    """Declared states: same route, different render. Coverage proves whether we hit them."""
    out = []
    for app, states in man.get("states", {}).items():
        for s in states:
            out.append(_view(app, f"state-{s['id']}", s["title"], kind="state",
                             url=s["of"], steps=s.get("steps"),
                             source="manifest.yaml:states"))
    return out


def _routes(src: str, rel: str, pattern: str) -> list[str]:
    """Collect the literal route strings an app's own router compares against.

    The two newest apps (social-list, digital-assets) switch on `path === '/x'`, so the route table
    IS the source — reading it here means a new screen cannot be added to the app without appearing
    in the map. A router that stops matching raises rather than returning nothing.
    """
    found = sorted(set(re.findall(pattern, src)))
    if not found:
        raise DriftError(f"{rel}: no literal routes matched {pattern!r} — the router shape changed")
    return found


def x_social_list(_m) -> list[dict]:
    """social-list: its own `route()` table, one view per screen."""
    rel = "apps/social-list/static/app.js"
    src = _read(rel)
    titles = {"/": "רשתות חברתיות — כל החשבונות", "/matrix": "רשתות חברתיות — מה כל רשת יודעת",
              "/activity": "רשתות חברתיות — פעילות"}
    out = []
    for path in _routes(src, rel, r"path === '(/[\w-]*)'"):
        out.append(_view("social-list", "page" + (path.strip("/") or "networks"),
                         titles.get(path, f"רשתות חברתיות — {path}"), kind="hash",
                         url=f"/#{path}", source=f"{rel}:route"))
    if "path.startsWith('/a/')" not in src:
        raise DriftError(f"{rel}: the per-account route is gone — grammar changed")
    out.append(_view("social-list", "account", "רשתות חברתיות — חשבון", kind="hash",
                     url="/#/a/{account}", source=f"{rel}:route"))
    return out


def x_digital_assets(_m) -> list[dict]:
    """digital-assets: its own `route()` table."""
    rel = "apps/digital-assets/static/app.js"
    src = _read(rel)
    titles = {"/": "זהות — סקירה", "/media": "זהות — מדיה",
              "/channels": "זהות — ערוצים", "/blueprints": "זהות — תבניות"}
    out = []
    for path in _routes(src, rel, r"path === '(/[\w-]*)'"):
        out.append(_view("digital-assets", "page" + (path.strip("/") or "overview"),
                         titles.get(path, f"זהות — {path}"), kind="hash",
                         url=f"/#{path}", source=f"{rel}:route"))
    if "path.startsWith('/s/')" not in src:
        raise DriftError(f"{rel}: the per-section route is gone — grammar changed")
    out.append(_view("digital-assets", "section", "זהות — מקטע", kind="hash",
                     url="/#/s/{section}", source=f"{rel}:route"))
    return out


def x_entities(_m) -> list[dict]:
    """entities («ישויות», DGO-2101): the list of everyone, one role's list and one entity's card — `/`,
    `/r/<role>` and `/e/<id>` under the app's mount, read off its own router (`readRoute`); one view per role
    the patterns table holds, so a role added there is a view here."""
    rel = "apps/entities/static/app.js"
    src = _read(rel)
    if r"/^(r|e)\/([^/]+)/.exec(rest)" not in src:
        raise DriftError(f"{rel}: the /r/<role> and /e/<id> routes are gone — the router shape changed")
    prel = "apps/entities/patterns.py"
    table = _read(prel).split("ROLES = {", 1)[-1].split("\n}\n", 1)[0]
    roles = re.findall(r'^    "([^"]+)": \{\n        "he": "([^"]+)", "en": "[^"]+", "plural_he": "([^"]+)"', table, re.M)
    keys = re.findall(r'^    "([^"]+)": \{', table, re.M)
    if len(keys) < 4 or [r[0] for r in roles] != keys:
        # every role the table holds is read, or none is: a sixth role in another shape is drift, not a view fewer
        raise DriftError(f"{prel}: the ROLES table did not read ({len(roles)} of {len(keys)} roles) — its shape changed")
    out = [_view("entities", "all", "ישויות — כל הישויות", kind="route", url="/", source=f"{rel}:readRoute")]
    for role, _he, plural in roles:
        out.append(_view("entities", f"role-{role}", f"ישויות — {plural}", kind="route", url=f"/r/{role}",
                         source=f"{prel}:ROLES"))
    out.append(_view("entities", "entity", "ישויות — כרטיס של ישות", kind="route", url="/e/{entity}",
                     source=f"{rel}:readRoute"))
    return out


def x_product(_m) -> list[dict]:
    """product («מוצרים», DGO-4393): every product, one product with its sections, one section of it, a new section and a
    new product — read off its own router (`route()` and what it draws for `/<product>/+`)."""
    rel = "apps/product/static/app.js"
    src = _read(rel)
    if 'parts[0] === "+"' not in src or "p: parts[0]" not in src or "s: parts[1]" not in src or 'r.s === "+"' not in src:
        raise DriftError(f"{rel}: the /<product>/<section>, /<product>/+ and /+ routes are gone — the router shape changed")
    return [_view("product", "all", "מוצרים — כל המוצרים", kind="route", url="/", source=f"{rel}:route"),
            _view("product", "product", "מוצרים — מוצר אחד", kind="route", url="/{product}", source=f"{rel}:route"),
            _view("product", "section", "מוצרים — חלק אחד של מוצר", kind="route", url="/{product}/{section}",
                  source=f"{rel}:route"),
            _view("product", "add", "מוצרים — חלק חדש במוצר", kind="route", url="/{product}/+", source=f"{rel}:route"),
            _view("product", "new", "מוצרים — מוצר חדש", kind="route", url="/+", source=f"{rel}:route")]


def x_search(_m) -> list[dict]:
    """search («חיפוש», DGO-4127): the empty box, a search's results (`/q/<words>`, one app's: `/q/<words>/<app>`)
    and the sources — read off its own router (`route()`), so a fourth screen there is drift here."""
    rel = "apps/search/static/app.js"
    src = _read(rel)
    if 'parts[0] === "sources"' not in src or 'parts[0] === "q"' not in src:
        raise DriftError(f"{rel}: the q/<words> and sources routes are gone — the router shape changed")
    return [_view("search", "box", "חיפוש — תיבה אחת על כל היישומים", kind="route", url="/", source=f"{rel}:route"),
            _view("search", "results", "חיפוש — מה נמצא", kind="route", url="/q/{words}", source=f"{rel}:route"),
            _view("search", "app", "חיפוש — מה נמצא ביישום אחד", kind="route", url="/q/{words}/{app}",
                  source=f"{rel}:route"),
            _view("search", "sources", "חיפוש — המקורות ומצבם", kind="route", url="/sources", source=f"{rel}:route")]


def x_archify(_m) -> list[dict]:
    """archify: the list of diagrams and a diagram — its two pages, read off its own server and its
    own sources (a diagram's address is the first part of its source file's name)."""
    rel = "apps/archify/server.mjs"
    src = _read(rel)
    if "function indexPage" not in src or "function viewerPage" not in src:
        raise DriftError(f"{rel}: the list page or the viewer page is gone — its screens changed")
    names = sorted(p.name.split(".")[0] for p in (ROOT / "apps/archify/diagrams").glob("*.*.json"))
    if not names:
        raise DriftError("apps/archify/diagrams: no diagram source — the viewer has nothing to show")
    one = "office" if "office" in names else names[0]
    return [_view("archify", "list", "ארכיטקטורה — כל התרשימים", kind="route", url="/", source=rel),
            _view("archify", "diagram", "ארכיטקטורה — תרשים", kind="route", url=f"/v/{one}",
                  source=f"apps/archify/diagrams:{one}")]


def x_security(_m) -> list[dict]:
    """security (DGO-890): its own VIEWS table — one view per screen — and the two drawers (an address
    that came in, a destination that was called), which are addresses of their own."""
    rel = "platform-base/security/static/app.js"
    src = _read(rel)
    say = r'(?:L\()?"([^"]+)"(?:, "[^"]+"\))?'        # "…", or L("עברית", "English"): the map keeps the Hebrew
    views = re.findall(r'\{ id: "(\w*)", label: ' + say + r', icon: "[\w-]+", title: ' + say, src)
    if len(views) < 5:
        raise DriftError(f"{rel}: the VIEWS table did not read ({len(views)} rows) — the router shape changed")
    out = [_view("security", "view-" + (vid or "overview"), f"אבטחה — {title if vid else label}", kind="hash",
                 url=f"/#/{vid}", source=f"{rel}:VIEWS") for vid, label, title in views]
    for vid, what, fn in (("in", "כתובת שנכנסה", "dInbound"), ("out", "יעד שהלשכה פנתה אליו", "dOutbound")):
        if f'view === "{vid}") {fn}(arg)' not in src:
            raise DriftError(f"{rel}: the {vid} drawer route is gone — grammar changed")
        out.append(_view("security", f"drawer-{vid}", f"אבטחה — {what}", kind="hash",
                         url=f"/#/{vid}/{{address}}", source=f"{rel}:route"))
    return out


def x_computers(_m) -> list[dict]:
    """computers (DGO-890, machine's screen moved in): the fleet, and one computer's page by its tabs."""
    rel = "apps/computers/static/app.js"
    src = _read(rel)
    m = re.search(r'\[((?:"\w+",\s*)+"\w+")\]\.indexOf\(parts\[2\]\)', src)
    if 'parts[0] === "c"' not in src or not m:
        raise DriftError(f"{rel}: the /c/<computer>/<tab> route is gone — grammar changed")
    tabs = re.findall(r'"(\w+)"', m.group(1))
    titles = {"res": "המשאבים של מחשב", "net": "הרשת של מחשב", "disk": "האחסון של מחשב", "ssh": "הגישה למחשב"}
    # the path under the app's mount, like every app the console frames (G83): `/` the fleet,
    # `/c/<where>/<tab>` one computer of the herd
    out = [_view("computers", "fleet", "מחשבים — כל המחשבים", kind="route", url="/", source=f"{rel}:paintView")]
    for t in tabs:
        out.append(_view("computers", f"computer-{t}", f"מחשבים — {titles.get(t, t)}", kind="route",
                         url=f"/c/local/{t}", source=f"{rel}:paintView"))
    return out


def x_nav_links(rel: str, pattern: str, app: str, prefix: str) -> list[dict]:
    """An app whose screen list is its own NAV — `<a href="…">label</a>` rows — parsed, never written here.

    A first-party route in this file by hand is what the manifest forbids; what it allows is reading the
    app's own table. The pattern is a regex over one row that yields (href, label); an app that redesigns
    its nav raises instead of quietly shrinking the map."""
    src = _read(rel)
    rows = re.findall(pattern, src)
    if len(rows) < 2:
        raise DriftError(f"{rel}: the nav did not read ({len(rows)} row(s)) — the app's own table changed")
    out = []
    for href, label in rows:
        href = href.strip()
        url = "/" + href.lstrip("./") if href not in ("./", "", "/") else "/"
        out.append(_view(app, "page-" + (url.strip("/") or "home").replace("/", "-"),
                         f"{prefix} — {re.sub(r'<[^>]*>', '', label).strip()}",
                         kind="route", url=url, source=f"{rel}:nav"))
    return out


def x_accounting(_m) -> list[dict]:
    """accounting: its own rail — ראשי, יומן, כרטסת, מע״מ, דוחות, לוח חשבונות, הקורס — and ONE ACCOUNT's card
    (`/ledger/<id>`), which the app's own router answers with three parts."""
    rel = "apps/accounting/core/static/app.js"
    src = _read(rel)
    if "parts.length === 2 && parts[0] === 'ledger'" not in src:
        raise DriftError(f"{rel}: the /ledger/<account> card route is gone — grammar changed")
    out = x_nav_links("apps/accounting/core/static/index.html",
                      r'<a href="([^"]+)">([^<]+)</a>', "accounting", "הנהלת חשבונות")
    out.append(_view("accounting", "account-card", "הנהלת חשבונות — כרטיס חשבון", kind="route",
                     url="/ledger/{account}", source=f"{rel}:route"))
    return out


def x_azaria_group(_m) -> list[dict]:
    """azaria-group: its TABS table (`feed`, `azaria`, `access`, `reports`, `setup`) and the label each tab
    carries on the screen — read off the app, not listed here."""
    rel = "apps/azaria-group/static/app.js"
    src = _read(rel)
    m = re.search(r"const TABS = \[([^\]]+)\]", src)
    if not m:
        raise DriftError(f"{rel}: the TABS table is gone — the app's view model changed")
    tabs = re.findall(r'"([\w-]+)"', m.group(1))
    if len(tabs) < 2:
        raise DriftError(f"{rel}: TABS parsed {len(tabs)} rows — expected >=2")
    labels2 = {k: (a or b) for (k, a, b) in re.findall(
        r'<button data-t="([\w-]+)"[^>]*>(?:<span class="l">([^<]+)</span>|([^<]+))',
        _read("apps/azaria-group/static/index.html"))}
    out = []
    for tab in tabs:
        label = labels2.get(tab, tab)
        out.append(_view("azaria-group", "tab-" + tab, f"עזריה בקבוצה — {label}",
                         kind="hash", url=("/" if tab == "feed" else "/" + tab), source=f"{rel}:TABS"))
    return out


def x_telegram(_m) -> list[dict]:
    """telegram: the places its own nav names — `./`, `account`, `chats`, `flow` — as PATHs under the mount
    (the anchors' own hrefs; `data-route` is the same string)."""
    return x_nav_links("apps/telegram/static/index.html",
                       r'<a class="tab" href="([^"]+)"[^>]*>([^<]+)</a>', "telegram", "טלגרם")


def x_newsflow(_m) -> list[dict]:
    """newsflow: the feed and ONE CATEGORY of it — `/c/<category>` (gate G83: a category is a place). The
    categories are the app's own table in its server, not a list written here."""
    rel = "apps/newsflow/main.py"
    src = _read(rel)
    m = re.search(r"CATEGORIES\s*=\s*\[(.*?)\n\]", src, re.S)
    if not m:
        raise DriftError(f"{rel}: the CATEGORIES table is gone — the screen's places changed")
    cats = re.findall(r'\("([\w-]+)"\s*,\s*"([^"]+)"\)', m.group(1))
    if len(cats) < 3:
        raise DriftError(f"{rel}: CATEGORIES parsed {len(cats)} rows — expected >=3")
    out = [_view("newsflow", "feed", "זרימת חדשות — ראשי", kind="route", url="/", source=f"{rel}:screen")]
    for cid, he in cats:
        out.append(_view("newsflow", "cat-" + cid, f"זרימת חדשות — {he}", kind="route",
                         url=f"/c/{cid}", source=f"{rel}:CATEGORIES"))
    return out


def x_calculator(_m) -> list[dict]:
    """calculator: the pad, and ONE CALCULATION as a place — `/expr/<the sum>` (gate G83). Two screens is
    what this app has; the sum itself is the data the second one carries."""
    rel = "apps/calculator/core/static/index.html"
    src = _read(rel)
    if "goExpr" not in src or "routeOf" not in src:
        raise DriftError(f"{rel}: the /expr/<sum> route is gone — grammar changed")
    return [_view("calculator", "pad", "מחשבון", kind="route", url="/", source=f"{rel}:pad"),
            _view("calculator", "sum", "מחשבון — חישוב מקושר", kind="route", url="/expr/{sum}",
                  source=f"{rel}:routeOf")]


def x_cameras(_m) -> list[dict]:
    """cameras: the camera's own screen (`/` — the shutter, the exposure, the last photograph) and the LIVE
    VIEW (`/live`), which is a place of its own since gate G83."""
    rel = "apps/cameras/core/static/index.html"
    src = _read(rel)
    if "goLive" not in src or "onLive" not in src:
        raise DriftError(f"{rel}: the /live route is gone — grammar changed")
    return [_view("cameras", "screen", "מצלמות — הצילום וההגדרות", kind="route", url="/",
                  source=f"{rel}:screen"),
            _view("cameras", "live", "מצלמות — התצוגה החיה", kind="route", url="/live",
                  source=f"{rel}:onLive")]


def x_office_routes(_m) -> list[dict]:
    """office-routes: the routes screen, and ONE ADDRESS being checked (`/check/<host:port>`) — the question
    the app can be sent to answer (gate G83)."""
    rel = "apps/office-routes/static/app.js"
    src = _read(rel)
    if "goCheck" not in src or "routeOf" not in src:
        raise DriftError(f"{rel}: the /check/<address> route is gone — grammar changed")
    return [_view("office-routes", "routes", "ניהול רשת — הנתיבים של הלשכה", kind="route", url="/",
                  source=f"{rel}:render"),
            _view("office-routes", "check", "ניהול רשת — בדיקת כתובת", kind="route",
                  url="/check/{address}", source=f"{rel}:goCheck")]


def x_kadima(_m) -> list[dict]:
    """kadima: the page, and ONE INTENSITY as a place — `/preset/<id>` (gate G83). The presets are the app's
    own table in its server (what «כבוי» and «מקסימום» MEAN, in the numbers the engine reasons with)."""
    rel = "apps/kadima/core/server.py"
    src = _read(rel)
    m = re.search(r"PRESETS\s*=\s*\{(.*?)\n\}", src, re.S)
    if not m:
        raise DriftError(f"{rel}: the PRESETS table is gone — the screen's places changed")
    presets = re.findall(r'"(\w+)":\s*\{\s*"he":\s*"([^"]+)"', m.group(1))
    if len(presets) < 3:
        raise DriftError(f"{rel}: PRESETS parsed {len(presets)} rows — expected >=3")
    out = [_view("kadima", "page", "קדימה — הקצב, המכשולים והתכנון", kind="route", url="/",
                 source=f"{rel}:screen")]
    for pid, he in presets:
        out.append(_view("kadima", "preset-" + pid, f"קדימה — עצימות {he}", kind="route",
                         url=f"/preset/{pid}", source=f"{rel}:PRESETS"))
    return out


def _data_tab_routes(app, rel, prefix, source=None) -> list[dict]:
    """The views of an app whose screen is a row of `data-tab="<id>">label` links that each push their own path
    (attendance's `go({tab})`: MOUNT + tab). One generic reader for that shape: a tab added to the page is a view the
    map counts the same night, and a page whose tabs are gone refuses to build instead of counting nothing."""
    html = _read(rel)
    tabs = re.findall(r'data-tab="([a-z0-9-]+)"[^>]*>\s*([^<]+?)\s*<', html)
    if not tabs:
        raise DriftError(f"{rel}: no data-tab links — the screen's tabs changed")
    return [_view(app, tid, f"{prefix} — {label}", kind="route", url=f"/{tid}", source=source or rel)
            for tid, label in tabs]


def x_attendance(_m) -> list[dict]:
    """attendance «נוכחות» (DGO-3503): one row of tabs, each its own path (static/app.js go(): MOUNT + tab)."""
    js = _read("apps/attendance/core/static/app.js")
    m = re.search(r"const TABS\s*=\s*\[([^\]]*)\]", js)
    if not m or "history.pushState" not in js:
        raise DriftError("apps/attendance/core/static/app.js: TABS or go()'s path gone — a tab may no longer have its own path")
    views = _data_tab_routes("attendance", "apps/attendance/core/static/index.html", "נוכחות")
    routed, drawn = set(re.findall(r"[\"']([a-z0-9-]+)[\"']", m.group(1))), {v["id"] for v in views}
    if routed != drawn:     # only TABS ids are routed (parseRoute): a tab dropped or mis-read from the page is said
        raise DriftError(f"apps/attendance: the page's tabs {sorted(drawn)} are not app.js TABS {sorted(routed)}")
    return views


EXTRACTORS = [
    ("console", x_console),
    ("security", x_security),
    ("computers", x_computers),
    ("my-docs", x_my_docs),
    ("connections", x_connections),
    ("incoming-documents", x_incoming),
    ("mailview", x_mailview),
    ("drive", x_localdrive),
    ("chat", x_chat),
    # [2026-09-27] five apps that shipped enabled + embedded and were never in the denominator.
    ("social-list", x_social_list),
    # [2026-12-09] nine framed apps the map had no row for at all — it refused to build for two of them
    # (kadima, mcp had no `hosts` row) and then counted the other seven as unseen screens (DGO-3095). Each
    # extractor reads the APP's own table — its nav, its tabs, its routes, its server's presets.
    ("accounting", x_accounting),
    ("azaria-group", x_azaria_group),
    ("telegram", x_telegram),
    ("newsflow", x_newsflow),
    ("calculator", x_calculator),
    ("cameras", x_cameras),
    ("office-routes", x_office_routes),
    ("kadima", x_kadima),
    ("digital-assets", x_digital_assets),
    ("entities", x_entities),
    ("sites", x_sites),
    ("domains", x_domains),
    ("telegram-tv", x_telegram_tv),
    ("app-management", x_app_management),
    # [2026-12-16] the time clock (DGO-3503), framed since ec6e957b2 with no view: G78 refused the map
    ("attendance", x_attendance),
    ("archify", x_archify),
    # [2026-12-24] «חיפוש» (DGO-4127), framed with no view: G78 refused the map
    ("search", x_search),
    # [2026-12-28] «מוצרים» (DGO-4393), framed with no view: G78 refused the map
    ("product", x_product),
    ("data-management", x_data_management),
    ("kolnoa", x_kolnoa),
    # [2026-12-29] «עדכונים», framed with no view: G78 refused the map (DGO-4636)
    ("updates", x_updates),
    # [2026-12-29] framed on the HP with no view, all seven at once (DGO-4761)
    ("calendar", x_calendar),
    ("ci", x_ci),
    ("comfyui", x_comfyui),
    ("design", x_design),
    ("music", x_music),
    ("qa", x_qa),
    ("zooz", x_zooz),
    ("single-view apps", x_single_view),
    ("notifications", x_notifications),
    ("accounts", x_accounts),
    # [2026-12-22] «שיח» (DGO-3939), framed with no view: G78 refused the map (DGO-3520)
    ("siach-demo", x_siach_demo),
    ("any-concurrency", x_any_concurrency),
    ("third-party", x_third_party),
    ("reveal states", x_reveal_states),
    ("declared states", x_states),
]


def build() -> dict:
    man = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    views, errors = [], []
    for name, fn in EXTRACTORS:
        try:
            got = fn(man)
            if got is None:      # its app is not in this checkout: no views, and no fault (an empty list still is one)
                continue
            if not got:
                errors.append(f"{name}: extractor returned 0 views")
            views.extend(got)
        except DriftError as e:
            errors.append(f"{name}: {e}")
        except Exception as e:  # a broken extractor must never mean "no views"
            errors.append(f"{name}: UNEXPECTED {type(e).__name__}: {e}")

    # The denominator is THIS office's product: a view of an app the office does not run is left
    # out and counted apart (`not_here`, printed by main) — not captured as a failure, which made
    # the map of a 22-app office mostly red, and not hidden, which is how a screen goes unlooked at.
    not_here: dict[str, int] = {}
    # A tile with no host of its own (drive's `recorder`) is a view app of its own name: its app is
    # the one that declares the tile, the same answer embed_index asks of it.
    tile_app = {t["module"]: t["app"] for t in _office()["tiles"]}
    for v in views:
        if not runs_here(man, v["app"], tile_app.get(v["app"])):
            not_here[v["app"]] = not_here.get(v["app"], 0) + 1
    views = [v for v in views if v["app"] not in not_here]

    # tier/auth come from the app's own entry...
    hosts = man["hosts"]
    for v in views:
        h = hosts.get(v["app"])
        if not h:
            errors.append(f"{v['app']}: no host entry in manifest.yaml:hosts")
            continue
        v["auth"], v["tier"] = h["auth"], h["tier"]

    # ...then embedded apps get re-pointed at the console shell...
    framed = []
    try:
        rewrite_for_console(views, man)
        framed = sorted(embed_index(man))     # every app the shell frames here, with views or without
    except DriftError as e:
        errors.append(f"console embedding: {e}")

    # ...and only now is the host resolved, so host_override wins.
    for v in views:
        h = hosts.get(v.get("host_override") or v["app"])
        if not h:
            continue
        v["host_env"], v["host_local"] = h["env"], h["local"]
        if v.get("host_override"):
            v["auth"] = hosts[v["host_override"]]["auth"]

    seen = {}
    for v in views:
        k = (v["app"], v["id"])
        if k in seen:
            errors.append(f"duplicate view id {k}")
        seen[k] = v

    fp = [v for v in views if v["tier"] == "first_party"]
    return {
        "views": views,
        "errors": errors,
        "totals": {
            "all": len(views),
            "first_party": len(fp),
            "third_party": len(views) - len(fp),
            "apps": len({v["app"] for v in views}),
        },
        # the apps the shell frames on this office — what embed-coverage-lint asks about
        "framed": framed,
        # present only on an office that does not run everything
        **({"not_here": not_here} if not_here else {}),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "ci-artifacts" / "ui-inventory.json"))
    ap.add_argument("--print", action="store_true")
    a = ap.parse_args()

    inv = build()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8")

    t = inv["totals"]
    print(f"UI inventory: {t['all']} views across {t['apps']} apps "
          f"({t['first_party']} first-party, {t['third_party']} third-party) -> {out}")
    off = inv.get("not_here") or {}
    if off:
        print(f"  not in this office's map: {sum(off.values())} view(s) of {len(off)} app(s) it does "
              f"not run — {', '.join(f'{a} ({n})' for a, n in sorted(off.items()))}")
    if a.print:
        by_app: dict[str, list] = {}
        for v in inv["views"]:
            by_app.setdefault(v["app"], []).append(v)
        for app in sorted(by_app):
            print(f"\n  {app}  ({len(by_app[app])})")
            for v in by_app[app]:
                loc = v.get("url") or "(dom steps)"
                print(f"    - {v['id']:<22} {v['kind']:<10} {loc}")
    if inv["errors"]:
        print("\nDRIFT / ERRORS (inventory is NOT trustworthy until these are fixed):",
              file=sys.stderr)
        for e in inv["errors"]:
            print(f"  ✗ {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
