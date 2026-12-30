#!/usr/bin/env python3
"""
resolve_params.py — find real ids for the parameterised routes, host-side.

/repos/:repo, /repos/:repo/documents/:id, /folder/{id}, /message/{id} can't be visited
blind. This asks each app's own API for a live id and writes ui-params.json, which
capture.py substitutes into URLs and frame_src before deciding whether to skip.

Host-side on purpose: an in-browser fetch through the console reverse proxy came back
empty, and the map must not stay blocked on that. Here we talk to each container directly.

Also seeds INDOX documents when the repo is empty — most of INDOX's routes are
document-shaped, so an empty repo makes them permanently unreachable. The full
`dgo indox demo run` path drives the whole n8n sync pipeline; this writes the same kind
of rows straight through the documents upsert API, which is all the UI map needs.

Run: python3 scripts/ui-coverage/resolve_params.py [--data data/browser42]
"""
from __future__ import annotations
# Hebrew output: python defaults stdout to the ANSI codepage on Windows (cp1255) and dies
# with UnicodeEncodeError. Linux/macOS are already UTF-8 — a no-op there.
import sys as _sys
if hasattr(_sys.stdout, "reconfigure"): _sys.stdout.reconfigure(encoding="utf-8")

import argparse
import json
import re
import subprocess
from datetime import date, timedelta
from pathlib import Path


def _deployment_name() -> str:
    """Match ci-ui-map.sh: read DEPLOYMENT_NAME from .env, default bina-deployment.

    The old hardcoded "owner-laptop" is only right on one dev laptop; in CI the
    deployment name comes from ci-env.sh, so container lookups (`<svc>-<DN>`) silently
    resolved to nothing and every param stayed unresolved. Discover it instead.
    """
    try:
        for ln in Path(".env").read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^DEPLOYMENT_NAME=(.*)$", ln.strip())
            if m:
                return m.group(1).strip().strip('"') or "bina-deployment"
    except Exception:
        pass
    return "bina-deployment"


DN = _deployment_name()


def _container(service: str) -> str:
    """Real container name for a compose service — `<svc>` or `<svc>-<DN>`, whichever
    docker actually shows. Robust to deployment-name drift between laptop and CI."""
    try:
        names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"],
                               capture_output=True, timeout=15).stdout.decode().split()
    except Exception:
        names = []
    for cand in (f"{service}-{DN}", service):
        if cand in names:
            return cand
    for n in names:  # last resort: prefix match (`<svc>-<something>`)
        if n == service or n.startswith(f"{service}-"):
            return n
    return f"{service}-{DN}"

INDOX_DOCS = [
    {"ID": "demo-inv-1001", "TYPE": "INVOICE", "SHORT_DOC_ID": "00001",
     "COMPANY_DOC_ID": "SI250000001", "COMPANY_ID": "500000062",
     "COMPANY_NAME": "פלוני סוכנויות בע\"מ", "NAME": "חשבונית מס 00001",
     "DOC_DATE": "12/06/2026", "DOC_TOTAL_AMOUNT": "5400"},
    {"ID": "demo-shp-5001", "TYPE": "SHIPMENT", "SHORT_DOC_ID": "00009",
     "COMPANY_DOC_ID": "S0125000009", "COMPANY_ID": "500000096",
     "COMPANY_NAME": "ספק כף תעשיות", "NAME": "תעודת משלוח 00009",
     "DOC_DATE": "03/06/2026", "SHIPMENT_DOC_ID": "S0125000009"},
    {"ID": "demo-ord-7001", "TYPE": "ORDER", "SHORT_DOC_ID": "10004",
     "COMPANY_DOC_ID": "PO25010004", "COMPANY_ID": "500000039",
     "COMPANY_NAME": "אלמוני שיווק", "NAME": "הזמנת רכש 10004",
     "DOC_DATE": "28/05/2026", "PURCHASE_ID": "PO25010004"},
    {"ID": "demo-inv-1002", "TYPE": "INVOICE", "SHORT_DOC_ID": "00005",
     "COMPANY_DOC_ID": "SI260000005", "COMPANY_ID": "500000369",
     "COMPANY_NAME": "ספק יוד", "NAME": "חשבונית מס 00005",
     "DOC_DATE": "14/05/2026", "DOC_TOTAL_AMOUNT": "12800"},
    {"ID": "demo-inv-1003", "TYPE": "INVOICE", "SHORT_DOC_ID": "00003",
     "COMPANY_DOC_ID": "SI250000003", "COMPANY_ID": "500000310",
     "COMPANY_NAME": "א.ב. הדוגמה בע\"מ", "NAME": "חשבונית מס 00003",
     "DOC_DATE": "22/04/2026", "DOC_TOTAL_AMOUNT": "3120"},
]


def pyrun(container: str, code: str, timeout: int = 60, run: tuple = ("python3", "-c")) -> str:
    """`run` is the interpreter the app's image has: a Node app has no python3 (siach-demo)."""
    try:
        r = subprocess.run(["docker", "exec", _container(container), *run, code],
                           capture_output=True, timeout=timeout)
        return r.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""


def indox_probe(build_code, timeout: int = 60) -> str:
    """Run an INDOX probe, resilient to the app refusing its own loopback.

    incoming-documents' gunicorn answers peers on :8080 but REFUSES connections to
    127.0.0.1 from inside its own container (a hairpin/bind quirk — the healthcheck is
    `unhealthy` for the same reason). So probing it in-container came back empty and every
    :type/:name stayed unresolved → the extraction detail screens were skipped. Probe it the
    way its real clients do: first try in-container loopback (works for the other apps), then
    fall back to a PEER (the console container) hitting it by compose DNS `incoming-documents`,
    which is exactly the path the console reverse proxy uses and is proven to answer 200.

    `build_code(base_url)` returns the probe code for a given base URL; the last non-empty
    JSON line of stdout is returned.
    """
    for exec_container, base in (("incoming-documents", "http://127.0.0.1:8080/incomingDocuments"),
                                 ("console", "http://incoming-documents:8080/incomingDocuments")):
        out = pyrun(exec_container, build_code(base), timeout=timeout)
        if out:
            try:
                got = json.loads(out.splitlines()[-1])
                if got:
                    return out
            except Exception:
                pass
    return ""


def indox_documents_code(B: str, instance: str, may_seed: bool) -> str:
    """The probe that fills `:repo` and `:id` — FROM THE INSTANCE the screens show (`:instance`), never INDOX's
    default one (DGO-1815). A document table that is empty is seeded with the fixture documents ONLY when that
    instance is the office's `test` tenant: on a fresh office the default is a client's production books, and
    fixture documents there are fake documents in a client's books."""
    from urllib.parse import quote
    scope = f"?instance={quote(instance, safe='')}" if instance else ""
    seed = f'''
if not rows:
    body = json.dumps({json.dumps(INDOX_DOCS, ensure_ascii=False)}, ensure_ascii=False).encode()
    rq = urllib.request.Request(D + "{scope}", data=body, method="PUT",
                                headers={{"Content-Type": "application/json"}})
    urllib.request.urlopen(rq, timeout=30).read()
    rows = json.loads(urllib.request.urlopen(q, timeout=20).read())
    rows = rows.get("documents") or rows.get("items") or rows.get("rows") or []
''' if (may_seed and instance) else ""
    return f'''
import urllib.request, json
B = "{B}"
repos = json.loads(urllib.request.urlopen(B + "/repos", timeout=15).read()).get("repos", [])
if not repos:
    print(json.dumps({{}})); raise SystemExit
name = repos[0].get("name")
D = f"{{B}}/repos/{{name}}/documents"
q = urllib.request.Request(D + "/query{scope}", data=b"{{}}",
                           headers={{"Content-Type": "application/json"}})
rows = json.loads(urllib.request.urlopen(q, timeout=20).read())
rows = rows.get("documents") or rows.get("items") or rows.get("rows") or []
{seed}
out = {{":repo": name}}
if rows:
    doc = rows[0]
    for k in ("ID", "id", "pk"):
        if doc.get(k):
            out[":id"] = str(doc[k]); break
print(json.dumps(out, ensure_ascii=False))
'''


def indox(subs: dict, instance: str = "", purpose: str = "") -> None:
    # NOTE: INDOX mounts its API under INCOMING_DOCS_API_PREFIX (/incomingDocuments).
    # A bare /repos hits the SPA fallback and returns HTML, which reads as "no data".
    may_seed = purpose == "test"
    out = indox_probe(lambda B: indox_documents_code(B, instance, may_seed))
    try:
        got = json.loads(out.splitlines()[-1]) if out else {}
    except Exception:
        got = {}
    if got:
        # merged, not assigned: `:instance` is filled first now and must survive
        subs.setdefault("incoming-documents", {}).update(got)


def indox_instances(subs: dict) -> tuple:
    """Resolve `:instance` — the id in INDOX's real addresses (`/i/<instance>/documents`).

    The bare paths (`/repos`, `/documents`, `/sync` …) are redirects now: they resolve the instance
    ONCE and send you to the scoped URL (App.tsx), which is why the scoped form is what a screen's
    address is. The app's own `/instances` lists them with `enabled` and `purpose`; the front door shows the
    first enabled one whose purpose is not 'test' (api.ts `defaultInstanceId`), else the first enabled, so that
    is the one filled here. `:repo` is a DIFFERENT thing — a repository
    name from `/repos`, which is what the legacy deep links carry.

    Returns (id, purpose) of that instance, '' for each when none answers — the documents probe reads
    that instance and seeds only a `test` one. An INDOX that does not say purpose reads as production.
    """
    def build(B):
        return f'''
import urllib.request, json
B = "{B}"
got = json.loads(urllib.request.urlopen(B + "/instances", timeout=15).read()).get("instances", [])
on = [i for i in got if i.get("enabled")] or got
# the front door's own default (webapp/src/api.ts defaultInstanceId): the first one whose purpose is not 'test'
on = [i for i in on if (i.get("purpose") or "") != "test"] or on
if on:
    print(json.dumps({{":instance": on[0].get("id"), "purpose": on[0].get("purpose") or ""}}))
'''
    out = indox_probe(build)
    try:
        got = json.loads(out.splitlines()[-1]) if out else {}
    except Exception:
        got = {}
    purpose = str(got.pop("purpose", "") or "")
    if got:
        subs.setdefault("incoming-documents", {}).update(got)
    return str(got.get(":instance") or ""), purpose


def indox_extraction(subs: dict) -> None:
    """Resolve a real doc for the extraction DETAIL route /extraction/:type/:name.

    This is the crown-jewel INDOX screen — the bounding-box overlay, the OCR
    character-recognition overlay and the original-document preview all live here as
    tab panes. Its route carries TWO params (:type, :name); the dataset endpoint returns
    docs whose id is "<type>/<file>", so split that into the two substitutions the
    capture driver needs. Without this the route matches the leftover ':' and is skipped,
    which is exactly how the richest screens went uncaptured.
    """
    def build(B):
        return f'''
import urllib.request, json
B = "{B}"
d = json.loads(urllib.request.urlopen(B + "/extraction/dataset", timeout=25).read())
docs = d.get("docs") or []
out = {{}}
if docs:
    doc = docs[0]
    did = doc.get("id") or ""
    typ = doc.get("type") or (did.split("/", 1)[0] if "/" in did else "")
    name = did.split("/", 1)[1] if "/" in did else (doc.get("file") or "")
    if typ and name:
        out[":type"] = typ
        out[":name"] = name
print(json.dumps(out, ensure_ascii=False))
'''
    out = indox_probe(build)
    try:
        got = json.loads(out.splitlines()[-1]) if out else {}
    except Exception:
        got = {}
    if got:
        subs.setdefault("incoming-documents", {}).update(got)


def simple(subs: dict, app: str, container: str, port: int,
           path: str, key: str, placeholder: str, id_keys: tuple, node: bool = False) -> None:
    code = (f'fetch("http://127.0.0.1:{port}{path}",{{signal:AbortSignal.timeout(12000)}}).then(r=>r.json()).then(d=>'
            f'console.log(JSON.stringify((Array.isArray(d)?d:d["{key}"]||[])[0]??null)))') if node else (
            f'import urllib.request,json;'
            f'd=json.loads(urllib.request.urlopen("http://127.0.0.1:{port}{path}",timeout=12).read());'
            f'rows=d.get("{key}") if isinstance(d,dict) else d;'
            f'print(json.dumps(rows[0] if rows else None,ensure_ascii=False))')
    out = pyrun(container, code, run=("node", "-e")) if node else pyrun(container, code)
    try:
        row = json.loads(out.splitlines()[-1]) if out else None
    except Exception:
        row = None
    val = None
    if isinstance(row, str):
        val = row
    elif isinstance(row, dict):
        for k in id_keys:
            if row.get(k) not in (None, ""):
                val = str(row[k])
                break
        if val is None:  # fallback: any id-like field (fileId, folderId, …)
            for k, v in row.items():
                if "id" in k.lower() and v not in (None, "") and isinstance(v, (str, int)):
                    val = str(v)
                    break
    if val:
        subs.setdefault(app, {})[placeholder] = val


def picked(subs: dict, app: str, port: int, path: str, want: dict) -> None:
    """The ids an app's own answer `d` holds deeper than `simple` reads: {placeholder: where it is in `d`}. One that is
    not there (an office with no event, no picture taken) stays unresolved, and its view is SKIPPED, honestly."""
    code = (f"import urllib.request, json\n"
            f"d = json.loads(urllib.request.urlopen('http://127.0.0.1:{port}{path}', timeout=12).read())\n"
            f"out = {{}}\n"
            f"for k, at in {want!r}.items():\n"
            f"    try:\n        out[k] = str(eval(at))\n"
            f"    except (LookupError, StopIteration, TypeError):\n        pass\n"
            f"print(json.dumps(out, ensure_ascii=False))")
    out = pyrun(app, code)
    if out:
        subs.setdefault(app, {}).update(json.loads(out.splitlines()[-1]))


def domains(subs: dict) -> None:
    """domains: ONE call answers both placeholders.

    `/#/a/{account}/d/{domain}/<tab>` needs an account id AND a domain name, and the app's
    `/api/domains` list carries the owning account beside each name — so asking twice would
    only risk the two disagreeing. A registry with no domain leaves both unresolved; the
    per-domain tabs then report as SKIPPED rather than being filled with an invented name.
    """
    code = ('import urllib.request,json;'
            'd=json.loads(urllib.request.urlopen("http://127.0.0.1:8980/api/domains",timeout=20).read());'
            'rows=d.get("domains") or [];'
            'r=rows[0] if rows else {};'
            'print(json.dumps({"account":(r.get("account") or {}).get("id"),'
            '"domain":r.get("name")},ensure_ascii=False))')
    out = pyrun("domains", code, timeout=40)
    try:
        row = json.loads(out.splitlines()[-1]) if out else {}
    except Exception:
        row = {}
    if row.get("account"):
        subs.setdefault("domains", {})["{account}"] = str(row["account"])
    if row.get("domain"):
        subs.setdefault("domains", {})["{domain}"] = str(row["domain"])


def digital_assets_section(subs: dict) -> None:
    """digital-assets: `/#/s/{section}` — the id that follows `/s/` in the app's own sections.

    The value is the app's own data: `/api/overview` answers with the live `sections` map, and the app's own MENU
    declares which sections have a `/s/<id>` address (its `media`/`gallery` are routes of their own, so `#/s/media`
    would measure a screen the app does not have). The intersection is the value; with no app answering, nothing is
    written and the route stays SKIPPED and honest. A top-level LITERAL, the same shape as `{hours}` (EXF's c5c1943).
    """
    code = ('import urllib.request,json;'
            'd=json.loads(urllib.request.urlopen("http://127.0.0.1:8985/api/overview",timeout=20).read());'
            'print(json.dumps(sorted((d.get("sections") or {}).keys())))')
    out = pyrun("digital-assets", code, timeout=40)
    try:
        live = json.loads(out.splitlines()[-1]) if out else []
    except Exception:
        live = []
    try:
        src = (Path(__file__).resolve().parents[2] / "apps/digital-assets/static/app.js").read_text(
            encoding="utf-8", errors="replace")
        served = re.findall(r"path: '/s/([\w-]+)'", src)
    except Exception:
        served = []
    pick = next((s for s in served if s in live), None)
    if pick:
        subs["{section}"] = pick


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/browser42")
    a = ap.parse_args()

    subs: dict = {}
    # the instance first: the documents probe reads the one the screens show, and seeds only a `test` one
    instance, purpose = indox_instances(subs)
    indox(subs, instance, purpose)
    indox_extraction(subs)
    simple(subs, "drive", "drive", 8975, "/api/folders", "folders",
           "{folder}", ("id", "folderId", "label", "name"))
    # /api/files is EMPTY without a folder — it lists files WITHIN a folder. Query it with the
    # folder we just resolved so {file} actually gets an id (this, not a key mismatch, was why the
    # drive file route stayed SKIPPED).
    _fld = subs.get("drive", {}).get("{folder}")
    if _fld:
        from urllib.parse import quote
        simple(subs, "drive", "drive", 8975,
               "/api/files?folder=" + quote(_fld, safe=""), "files",
               "{file}", ("id", "fileId", "name"))
    simple(subs, "mailview", "mailview", 8976, "/api/messages", "messages",
           "{id}", ("id", "uid", "mid"))
    simple(subs, "mailview", "mailview", 8976, "/api/labels", "labels",
           "{label}", ("name", "label", "id"))
    # [2026-12-14] accounts' one account is its own address (`/u/<name>`, inventory x_accounts): the first account of
    # its roster (`/api/accounts` → {"accounts": [{"name": …}]}, read live) fills it
    simple(subs, "accounts", "accounts", 8974, "/api/accounts", "accounts", "{name}", ("name",))
    # [2026-12-22] «שיח»'s one conversation is its own address (`/?s=<key>`, inventory x_siach_demo): the first
    # conversation of its own list (`/api/list` → {"sessions": [{"key": …}]}, read live, by node: its image has no
    # python3) fills it (DGO-3520)
    simple(subs, "siach-demo", "siach-demo", 8993, "/api/list", "sessions", "{key}", ("key",), node=True)
    # [2026-12-29] «יומן», «עיצוב» and «אבטחת איכות» (DGO-4761), each from its own list. A day needs no lookup: tomorrow
    # is a page of the calendar on every office, and never today's, which is the bare address
    subs["calendar"] = {"{day}": (date.today() + timedelta(days=1)).isoformat()}
    picked(subs, "calendar", 8968, "/api/events", {"{event}": "d['data'][0]['id']"})
    picked(subs, "design", 8080, "/api/projects", {"{project}": "d['data']['projects'][0]['id']"})
    if subs.get("design"):
        picked(subs, "design", 8080, "/api/projects/" + subs["design"]["{project}"],
               {"{frame}": "d['data']['frames'][0]['key']"})
    kind = "next(c['id'] for a in d['data']['apps'] for c in a['checks'] if %s)"
    picked(subs, "qa", 8966, "/api/state", {"{app}": "next(a['id'] for a in d['data']['apps'] if a['checks'])",
                                            "{check}": kind % "c['kind'] == 'code'",
                                            "{screen}": kind % "c.get('shot')"})
    # [2026-10-13] notifications grew an address per alert (`#/m/alerts/<id>` — the row expands), so
    # its alert view is declared with `{id}` in the map and this row is what fills it. Without it the
    # capture falls back to the view's own step (the app's row click) — a real alert on any office,
    # but the owner's rule is that the ADDRESS opens the screen, so the address is what is filled.
    simple(subs, "notifications", "notifications", 8977, "/api/notifications", "notifications",
           "{id}", ("id",))
    # [2026-10-13] any-concurrency's window is not a lookup — it is one of the app's own values
    # (`WINS`: 0.25 · 1 · 2 · 6 · 24 hours), so the placeholder is filled with a literal. Two hours is
    # a real window on any office; if WINS ever loses it, the view's own step (the app's window
    # control) is what the capture runs. The key carries the BRACES (`{hours}`): the map writes placeholders as
    # `{hours}` and both readers replace the key literally, so a bare `hours` key never matched anything and the window
    # screen stayed SKIPPED (EXF's c5c1943, brought home; DGO-1839).
    subs["{hours}"] = "2"

    # [2026-09-27] sites and domains joined the map. Their detail views are parameterised
    # (`#/s/{site}/<tab>`, `#/a/{account}/d/{domain}/<tab>`), so with no id every one of them is
    # SKIPPED and the app looks like a single screen. Both ids come from the app's own API; a
    # fleet with no sites stays unresolved, which the map reports honestly rather than hiding.
    simple(subs, "sites", "sites", 8979, "/api/overview", "sites", "{site}",
           ("id", "sid", "label"))
    domains(subs)
    # digital-assets' `#/s/{section}` had a placeholder nobody filled, so that screen was always SKIPPED — filled
    # from the app's own sections (see the function)
    digital_assets_section(subs)
    # «ישויות»' card (`/e/{entity}`, DGO-2101): the first entity its own list answers with — an office with none
    # leaves the card SKIPPED, honestly
    simple(subs, "entities", "entities", 8999, "/api/entities", "entities", "{entity}", ("id",))

    out = Path(a.data) / "ui-params.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(subs, ensure_ascii=False, indent=1), encoding="utf-8")
    for app, d in sorted(subs.items()):
        # A top-level key can be a LITERAL rather than an app's lookup (`hours` below, filled from the
        # app's own WINS). Calling .items() on it crashed at the END of a run that had already
        # resolved every app — after the file was written, so the crash was noise around real work.
        if not isinstance(d, dict):
            print(f"  {app:<20} {'(literal)':<10} -> {d}")
            continue
        for k, v in d.items():
            print(f"  {app:<20} {k:<10} -> {v}")
    if not subs:
        print("  (nothing resolved — apps have no data)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
