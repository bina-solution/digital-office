#!/usr/bin/env python3
"""patches/first-paint.py on a small bundle of the shape Plane's has (DGO-2989).

    python3 -m pytest apps/project-pln/test_first_paint.py -q

Held: the page asks ahead for every chunk its three screens import, whole tree, with the parts they load as they run and the
texts of the person's language, for none it already asks for, and only once its stylesheet is here; the addresses are the
chunks' own, and are asked for before it, an item's project as the item answers; the app takes such an answer once, and asks
by itself when there is none, it failed, or it is old; a second run changes nothing; and a bundle that moved any of these
stops the build with the page untouched.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

PATCH = pathlib.Path(__file__).resolve().parent / "patches/first-paint.py"
ASKS = ["/api/instances/", "/api/users/me/", "/api/users/me/profile/", "/api/users/me/settings/", "/api/users/me/workspaces/",
        "/api/workspaces/${e}/workspace-members/me/", "/api/users/me/workspaces/${e}/project-roles/",
        "/api/workspaces/${e}/projects/", "/api/workspaces/${e}/members/", "/api/workspaces/${e}/states/",
        "/api/workspaces/${t}/sidebar-preferences/", "/api/workspaces/${e}/user-properties/",
        "/api/workspaces/${e}/work-items/${t}-${n}/", "/api/workspaces/${e}/projects/${t}/"]
ITEM, PROJECT = ASKS[-2:]
GET = "get(e,t={},n={}){return this.axiosInstance.get(e,{...t,...n})}"
TEXTS = "".join('"../locales/%s/a.json":()=>n(()=>import(`./%s-1.js`),[]),' % (lang, lang) for lang in ("de", "en", "he"))
SPEAKS = "var T=typeof window<`u`&&localStorage.getItem(`userLanguage`)||`he`"
EXPAND = "issue_reactions,issue_attachments,issue_link,parent"


def store(asks=ASKS, expand=EXPAND):
    """The calls as Plane's own chunks write them; beside each a PATCH of the same address, and the query on another call."""
    get = {"/api/users/me/settings/": "let t=e?`/api/users/me/settings/?t=${n}`:`/api/users/me/settings/`;return this.get(t)",
           "/api/users/me/": "this.get(`/api/users/me/`,{validateStatus:null}).then(e)",
           ITEM: f"this.get(`{ITEM}`,{{params:r}});this.x.retrieveWithIdentifier(e,t,n,{{expand:`{expand}`}})"}
    return ";".join([get.get(u, f"this.get(`{u}`).then(e)") for u in asks] + [f"this.patch(`{u}`,t)" for u in ASKS]
                    + [f"this.x.retrieve(e,t,{{expand:`{EXPAND}`}})"])


def bundle(tmp_path, **swap):
    a = tmp_path / "web/assets"
    a.mkdir(parents=True)
    routes = {"root": {"id": "root", "path": "", "module": "/assets/root-1.js"},
              "in": {"id": "in", "parentId": "root", "module": "/assets/signin-1.js", "path": "sign-in"},
              "ws": {"id": "ws", "parentId": "root", "path": ":workspaceSlug", "module": "/assets/shell-1.js"},
              "it": {"id": "it", "parentId": "ws", "path": "browse/:workItem", "module": "/assets/item-1.js"},
              "li": {"id": "li", "parentId": "ws", "path": "projects/:projectId/issues", "module": "/assets/list-1.js"}}
    files = {"manifest-1.js": "window.__reactRouterManifest=" + json.dumps({"entry": {}, "routes": routes}) + ";more()",
             "root-1.js": "", "signin-1.js": 'import"./only-signin-1.js";', "only-signin-1.js": "",
             "shell-1.js": 'import{a as b}from"./store-1.js";import"./side-1.js";x=()=>import("./lazy-1.js")',
             "store-1.js": store() + ";class A{" + GET + "}", "de-1.js": "", "en-1.js": "", "he-1.js": "",
             "side-1.js": 'import*as r from"./store-1.js";m={' + TEXTS + "};" + SPEAKS + ";class B{" + GET + "}",
             "lazy-1.js": 'import"./part-1.js";', "part-1.js": "", "deep-1.js": "",
             "item-1.js": 'import{c}from"./view-1.js";', "view-1.js": 'import"./item-1.js";x=()=>import(`./deep-1.js`)', "list-1.js": ""}
    files.update(swap.pop("files", {}))
    for name, text in files.items():
        if text is not None:
            (a / name).write_text(text, encoding="utf-8")
    page = tmp_path / "web/index.html"
    page.write_text(swap.get("html", '<html><head><title>x</title><link rel="stylesheet" href="/assets/g.css"/></head>'
                                     '<body><link rel="modulepreload" href="/assets/root-1.js"/>'
                                     '</body></html>'), encoding="utf-8")
    return page


def run(page):
    return subprocess.run([sys.executable, str(PATCH)], env={**os.environ, "PLANE_WEB_DIR": str(page.parent)},
                          capture_output=True, text=True)


def test_every_chunk_of_the_three_screens_is_asked_for_ahead_and_no_other(tmp_path):
    page = bundle(tmp_path)
    assert run(page).returncode == 0
    before, _, after = page.read_text(encoding="utf-8").split("</head>")[0].partition('<link rel="stylesheet"')
    asked, spoken = ([f.removeprefix("/assets/") for f in json.loads(found)]
                     for found in re.search(r"a=(\[.*?\]),g.*concat\((\[.*?\])\)", after, re.S).groups())
    assert '"instances/"' in before and "/assets/" not in before
    assert sorted(asked) == ["en-1.js", "item-1.js", "lazy-1.js", "list-1.js", "part-1.js", "shell-1.js", "side-1.js",
                             "store-1.js", "view-1.js"]
    assert spoken == ["he-1.js"] and '(g||"he")==="he"' in after


NODE = """
const [code, gets] = JSON.parse(process.argv[1]), out = {}, P = "0123abcd-0123-4567-89ab-0123456789ab";
let now = 0;
const open = (path, bad) => { const asked = [], window = {};
  new Function("location", "window", "performance", "fetch", code)({ pathname: path }, window, { now: () => now },
    (u, o) => { asked.push(u + " " + o.credentials); const ok = !(bad && u.includes(bad));
                return Promise.resolve({ ok, json: async () => ({ project_id: P, of: u }) }) });
  return [asked, window]; };
const rest = () => new Promise((r) => setTimeout(r, 5));
(async () => {
  for (const path of ["/", "/bina/", "/bina/browse/DGO-7/", "/bina/browse/", "/bina/projects/1/issues/", `/bina/projects/${P}/issues/`, "/sign-in/"]) {
    const [asked] = open(path); await rest(); out[path] = asked; }
  const item = "/api/workspaces/bina/work-items/DGO-7/", q = { params: { expand: "EXPAND" } };
  for (const [n, get] of gets.entries()) {
    const App = new Function("return class{constructor(l){this.axiosInstance={get:async(u,o)=>(l.push(u),{data:{of:'app'},o})}}" + get + "}")();
    const run = async (bad, wait) => { const l = [], a = new App(l); now = 0; [, globalThis.binaAhead] = [0, open("/bina/browse/DGO-7/", bad)[1].binaAhead];
      await rest(); now = wait || 0; const got = [];
      for (const c of [[item, q], [item, q], [item], ["/api/users/me/", { validateStatus: null }], [`/api/workspaces/bina/projects/${P}/`]]) got.push((await a.get(...c)).data.of);
      return [got, l]; };
    out["app" + n] = await run(); out["failed" + n] = await run("users/me/"); out["old" + n] = await run("", 20000);
    delete globalThis.binaAhead; const l = []; out["bare" + n] = [(await new App(l).get(item, q)).o, l];
  }
  console.log(JSON.stringify(out));
})()"""


def test_what_is_asked_ahead_and_what_the_app_does_with_it(tmp_path):
    page = bundle(tmp_path)
    run(page)
    script = re.search(r"(?s)<script data-by[^>]*>(.*?)</script>", page.read_text(encoding="utf-8")).group(1)
    gets = [re.search(r"class \w\{(get\(.*)\}$", (page.parent / "assets" / f).read_text(encoding="utf-8")).group(1)
            for f in ("store-1.js", "side-1.js")]
    assert GET not in gets
    node = shutil.which("node")
    if not node:
        return                                                  # the image's gate has it; the text alone proves nothing
    out = json.loads(subprocess.run([node, "-e", NODE.replace("EXPAND", EXPAND), json.dumps([script, gets])],
                                    capture_output=True, text=True, check=True).stdout)
    mine = "0123abcd-0123-4567-89ab-0123456789ab"
    said = [re.sub(r"\$\{\w+\}-\$\{\w+\}", "DGO-7", u).replace("${e}", "bina").replace("${t}", "bina") for u in ASKS]
    said[-2:] = [said[-2] + "?expand=" + EXPAND, f"/api/workspaces/bina/projects/{mine}/"]
    said = [u + " include" for u in said]
    assert out["/"] == said[:5] and out["/sign-in/"] == []
    assert out["/bina/"] == out["/bina/browse/"] == out["/bina/projects/1/issues/"] == said[:12]
    assert out["/bina/browse/DGO-7/"] == said and out[f"/bina/projects/{mine}/issues/"] == said[:12] + said[-1:]
    item, whole, me = said[-2].split("?")[0], said[-2].split()[0], "/api/users/me/"
    project = said[-1].split()[0]
    for n in "01":
        assert out["app" + n] == [[whole, "app", "app", me, project], [item, item]], "each is taken once, by its own call"
        assert out["failed" + n] == [[whole, "app", "app", "app", project], [item, item, me]], "a failed one is asked again"
        assert out["old" + n] == [["app"] * 5, [item, item, item, me, project]], "an old one is not what is"
        assert out["bare" + n] == [{"params": {"expand": EXPAND}}, [item]], "and with none, the call is what it was"


def test_a_second_run_changes_nothing(tmp_path):
    page = bundle(tmp_path)
    run(page)
    once = page.read_text(encoding="utf-8")
    assert run(page).returncode == 0 and page.read_text(encoding="utf-8") == once


def test_a_bundle_that_moved_stops_the_build_and_leaves_the_page(tmp_path):
    took = ";class A{" + GET + "}"
    cases = [{"files": {"store-1.js": store([u for u in ASKS if u != gone]) + took}} for gone in ASKS]     # each, its PATCH left
    cases += [{"files": {"store-1.js": store(expand="parent") + took}},                             # the item's own query
             {"files": {"store-1.js": store()}},                                                     # the app's own `get`
             {"files": {"side-1.js": took + SPEAKS}}, {"files": {"side-1.js": took + "m={" + TEXTS + "}"}},   # its texts
             {"files": {"view-1.js": None}},                                                                  # a chunk
             {"files": {"manifest-1.js": 'm={"routes":{"root":{"path":"","module":"/assets/root-1.js"}}}'}},  # a route
             {"files": {"manifest-1.js": None}},
             {"html": '<html><body><link rel="modulepreload" href="/assets/root-1.js"/></body></html>'},      # the head
             {"html": "<html><head></head><body></body></html>"},
             {"html": '<html><head><title>x</title></head><body><link rel="modulepreload" href="/assets/root-1.js"/></body></html>'}]  # the sheet
    for n, case in enumerate(cases):
        page = bundle(tmp_path / str(n), **case)
        whole = lambda: {f.name: f.read_text(encoding="utf-8") for f in page.parent.rglob("*") if f.is_file()}
        before, got = whole(), run(page)
        assert got.returncode == 1 and "REFUSING first-paint" in got.stderr, (n, got)
        assert whole() == before, n
