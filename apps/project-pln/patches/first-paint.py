#!/usr/bin/env python3
"""first-paint.py — the page asks at once for what its screen will need.  RUN at build time (DGO-2989).

    RUN python3 /app/patches/first-paint.py        (Dockerfile, before patches/bundle-version.py, which renames assets/)

WHY. Every link to an item opens this app from nothing, and from the owner's phone a round trip is 0.3 s. Measured
2026-12-27 on such a link: the browser found the code in nine waves, each file naming the next, and only when the last had
run did the app ask who is signed in, then for the profile, then for the workspace, then for the item: six round trips one
after another, for things the address had already named.

WHAT IT DOES, to index.html and to one line of the code, in the two chunks that have it:

  * a few lines that ask for what the app asks first: the instance, the person, the workspace, the item, and, with the item's
    answer, its project (nothing of an item is drawn before the project's answer, and it was asked as one of seventeen, 2.4 s
    in). The app's own `get` takes an answer that waits for it, once, and asks as it always did when there is none or it
    failed. BEFORE the page's stylesheet: a script after one waits for it.
    Not `<link rel=preload>`, as this was first (2026-12-27): as it starts, React puts a new document in place of this one
    (its error 418, in the bundle as it comes), and an answer still on its way to a link of the old one is given up. One
    opening in three asked again for what it had nearly received;
  * `modulepreload` for every chunk the three screens a link leads to import (the workspace's home, an item, a project's
    items), read from the build's own route manifest and the chunks' own static imports. By a script AFTER the stylesheet,
    for that very reason: nothing is drawn before the stylesheet is here, and two hundred files asked for beside it kept
    the screen empty for 6 s where it had been 3 (2026-12-27). With them, what the code names only as it runs: the parts
    these screens load by `import()`, and the texts of the person's language and of English, 56 files that came in rounds
    after everything else (1.3 s of a first opening, measured the same day on a machine at rest).

Upstream moving a route, its manifest or one of these addresses must FAIL THE BUILD, as in the other patches. Re-running is
a no-op.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web")
MARK = "bina:first-paint"
SCREENS = (":workspaceSlug", ":workspaceSlug/browse/:workItem", ":workspaceSlug/projects/:projectId/issues")
IMPORT = re.compile(r"""(?:^|[;}\s])(?:import|export)\s*(?:[\w${},*\s]+?\s*from\s*)?["']\./([^"']+\.js)["']""")

#: What the app asks first, in the order it asks. `{w}` is the workspace in the address, `{i}` the item.
EVERYWHERE = ("instances/", "users/me/", "users/me/profile/", "users/me/settings/", "users/me/workspaces/")
WORKSPACE = ("workspaces/{w}/workspace-members/me/", "users/me/workspaces/{w}/project-roles/", "workspaces/{w}/projects/",
             "workspaces/{w}/members/", "workspaces/{w}/states/", "workspaces/{w}/sidebar-preferences/",
             "workspaces/{w}/user-properties/")
ITEM = "workspaces/{w}/work-items/{i}/?expand=issue_reactions,issue_attachments,issue_link,parent"
PROJECT = ("workspaces/{w}/projects/{p}/",)

#: `binaAhead(address, options)`: the answer that waits for this call of the app's, or nothing.
ASK = """<script data-by="%s">(function(){var p=location.pathname.split("/").filter(Boolean),w=p[0],a=%s,q={};
function ask(u){var o={t:performance.now()};q["/api/"+u]=o;return o.p=fetch("/api/"+u,{credentials:"include"}).then(function(r){
return r.ok?r.json():Promise.reject()}).then(function(d){return{data:d,status:200,statusText:"",headers:{},config:{},request:null}})
.catch(function(){return null})}
window.binaAhead=function(u,o){var k=o&&o.params||{},s=Object.keys(k).map(function(n){return n+"="+k[n]}).join("&"),f=q[s?u+"?"+s:u];
if(!f)return;delete q[s?u+"?"+s:u];return performance.now()-f.t<%d?f.p:void 0};
if(w&&%s.indexOf(w)>=0)return;a.concat(w?%s:[]).forEach(function(u){ask(u.replace("{w}",w))});
function project(d){if(/^[0-9a-f-]{36}$/.test(d||""))%s.forEach(function(u){ask(u.replace("{w}",w).replace("{p}",d))})}
if(p[1]==="projects")project(p[2]);
if(p[1]==="browse"&&/^[A-Za-z0-9]+-[0-9]+$/.test(p[2]||""))ask("%s".replace("{w}",w).replace("{i}",p[2])).then(function(r){
if(r)project(r.data.project_id)})})()</script>"""
#: an answer older than this says what was, not what is: a page opened in the background, a computer that slept
KEPT_MS = 15000
GET = "get(e,t={},n={}){return this.axiosInstance.get(e,{...t,...n})}"
TAKES = ("get(e,t={},n={}){let r=()=>this.axiosInstance.get(e,{...t,...n}),i=globalThis.binaAhead?.(e,t);"
         "return i?i.then(e=>e||r()):r()}")
#: each address whole: bundle-version.py gives it the bundle's own folder, and refuses one it cannot read
THEN = """<script data-by="%s">(function(){var a=%s,g;try{g=localStorage.getItem("userLanguage")}catch(x){}
if((g||"%s")==="%s")a=a.concat(%s);a.forEach(function(f){var l=document.createElement("link");l.rel="modulepreload";
l.href=f;document.head.appendChild(l)})})()</script>"""
LAZY = re.compile(r"""import\([`"']\./([^`"']+\.js)[`"']\)""")
TEXTS = r"""locales/%s/[\w-]+\.json":\(\)=>\w+\(\(\)=>import\(`\./([^`]+\.js)`"""
SPOKEN = re.compile(r"localStorage\.getItem\(`userLanguage`\)\|\|`([\w-]+)`")
SHEET = '<link rel="stylesheet"'


def refuse(why: str) -> None:
    print(f"REFUSING first-paint: {why}", file=sys.stderr)
    raise SystemExit(1)


def routes(assets: pathlib.Path) -> dict:
    found = sorted(assets.glob("manifest-*.js"))
    if len(found) != 1:
        refuse(f"{len(found)} route manifests in {assets}")
    text = found[0].read_text(encoding="utf-8")
    try:
        return json.JSONDecoder().raw_decode(text[text.index("{"):])[0]["routes"]
    except (ValueError, KeyError) as exc:
        refuse(f"{found[0].name} is not the manifest it was ({exc})")


def address(table: dict, key: str) -> tuple[str, list[str]]:
    """→ (the route's whole path, the module of each route above it and its own)."""
    parts, modules = [], []
    while key:
        row = table[key]
        parts.append(row.get("path") or "")
        modules.append(os.path.basename(row["module"]))
        key = row.get("parentId")
    return "/".join(p for p in reversed(parts) if p), modules


def imports(assets: pathlib.Path, first: list[str]) -> list[str]:
    """Every chunk these import, whole tree, themselves included: the order they are met in."""
    seen, queue = [], list(first)
    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        if not (assets / name).is_file():
            refuse(f"{name} is named by the bundle and is not in it")
        seen.append(name)
        queue += IMPORT.findall((assets / name).read_text(encoding="utf-8"))
    return seen


def texts(assets: pathlib.Path) -> tuple[str, list[str], list[str]]:
    """→ (the bundle's own language, its files of texts, English's: every other language falls back to it)."""
    found = [t for t in (f.read_text(encoding="utf-8") for f in sorted(assets.glob("*.js"))) if "../locales/en/" in t]
    said = SPOKEN.findall(found[0]) if len(found) == 1 else []
    if len(set(said)) != 1:
        refuse(f"the texts are in {len(found)} chunks, and their language is said as {said}")
    own, english = (re.findall(TEXTS % re.escape(lang), found[0]) for lang in (said[0], "en"))
    if not own or not english:
        refuse(f"no texts of {said[0]} or of English in the bundle")
    return said[0], own if said[0] != "en" else [], english


def unknown(assets: pathlib.Path) -> list[str]:
    """The addresses above that no chunk GETS as they are written here. The call itself, with its closing bracket: the
    same address in a PATCH, or the same query on another call, says nothing about the one the page asks ahead of."""
    code = "\n".join(f.read_text(encoding="utf-8") for f in sorted(assets.glob("*.js")))
    lost = []
    for ask in EVERYWHERE + WORKSPACE + (ITEM,) + PROJECT:
        path, _, query = ask.partition("?expand=")
        said = "`" + (re.escape("/api/" + path).replace(r"\{w\}", r"\$\{\w+\}")
                      .replace(r"\{i\}", r"\$\{\w+\}-\$\{\w+\}").replace(r"\{p\}", r"\$\{\w+\}")) + "`"
        call = r"\.get\(" + said + r"(?:,\{validateStatus:null\})?\)"          # that option changes no address
        if ask == "users/me/settings/":             # held in a variable first: the other arm adds a `?t=`
            call = ":" + said + r";return this\.get\("
        elif query:
            call = r"\.get\(" + said + r",\{params:\w+\}\)"
            if not re.search(r"\.retrieveWithIdentifier\([\w,]+,\{expand:`" + re.escape(query) + r"`\}\)", code):
                lost.append(ask)
                continue
        if not re.search(call, code):
            lost.append(ask)
    return lost


def main() -> int:
    page = WEB / "index.html"
    html = page.read_text(encoding="utf-8")
    if MARK in html:
        print("first-paint: already in the page")
        return 0
    if html.count("</head>") != 1 or not 0 < html.find(SHEET) < html.find("</head>"):
        refuse("the page has no single </head>, or no stylesheet before it")
    assets = WEB / "assets"
    if not assets.is_dir():
        refuse(f"{assets} is not there (this runs before bundle-version.py)")
    lost = unknown(assets)
    if lost:
        refuse(f"no chunk asks for {', '.join(lost)}")
    table = routes(assets)
    named = [address(table, key) for key in table]
    wanted: list[str] = []
    for screen in SCREENS:
        modules = [m for path, m in named if path == screen]
        if not modules:
            refuse(f"no route {screen} in the manifest")
        for chain in modules:
            wanted += [f for f in imports(assets, chain) if f not in wanted]
            for module in chain:
                parts = LAZY.findall((assets / module).read_text(encoding="utf-8"))
                wanted += [f for f in imports(assets, parts) if f not in wanted]
    already = set(re.findall(r'rel="modulepreload" href="/assets/([^"]+)"', html))
    if not already:
        refuse("the page preloads no module of its own: its shape changed")
    lang, own_texts, english = texts(assets)
    new = [f for f in wanted + english if f not in already]
    # a first segment that is a screen of the app's own, not a workspace: its links ask for no workspace's data
    own = sorted({path.split("/")[0] for path, _ in named if path and path[0] not in ":*"})
    said = lambda value: json.dumps(value, separators=(",", ":"))
    ask = ASK % (MARK, said(EVERYWHERE), KEPT_MS, said(own), said(WORKSPACE), said(PROJECT), ITEM)
    whole = lambda files: said(["/assets/" + f for f in files])
    then = THEN % (MARK, whole(new), lang, lang, whole(own_texts))
    callers = [f for f in sorted(assets.glob("*.js")) if GET in f.read_text(encoding="utf-8")]
    if len(callers) != 2:
        refuse(f"the app's own `get` is in {len(callers)} chunks, not in 2")
    for chunk in callers:
        chunk.write_text(chunk.read_text(encoding="utf-8").replace(GET, TAKES), encoding="utf-8")
    page.write_text(html.replace(SHEET, ask + SHEET, 1).replace("</head>", then + "</head>"), encoding="utf-8")
    print(f"first-paint: {page}: {len(new)} chunks beside the page's own {len(already)}, for {len(SCREENS)} screens; "
          f"{len(own_texts)} of texts in {lang}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
