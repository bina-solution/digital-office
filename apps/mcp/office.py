""": office — the office's OTHER apps, reached the way the platform says to reach them.

Every tool in this server is a call to an app that already owns that data, over `traefik-network`,
or a read of the credential plane for a key nobody pastes anywhere. This module is that whole
surface, in one place, with the addresses it uses stated once:

  apps    the control plane (`APP_MANAGEMENT_URL`, deployment-suffixed: the bare name is answered by
          two containers when a second deployment runs on the same engine — measured on the HP,
          2026-10-12).
  drive   `DRIVE_URL` — the office's files, by path.
  tasks   Plane, through `PLANE_API_URL`, with the same key `apps/project-pln/tasks.py` uses: the
          vault's `plane_local_api_token-<who>`, read at call time and never stored here.

Nothing in this module writes anything outside those apps' own declared APIs, and no secret is
returned to a caller: a key is used and forgotten.
"""
import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

APP_MANAGEMENT = (os.environ.get("APP_MANAGEMENT_URL")
                  or "http://app-management:8080").rstrip("/")
DRIVE = (os.environ.get("DRIVE_URL") or "http://drive:8975").rstrip("/")
PLANE = (os.environ.get("PLANE_API_URL") or "http://project-pln:80").rstrip("/")
#: Plane on a linked office (http://<alias>.<office>:<port>): the link's door signs the call in, so no key is asked for
#: or sent — the rule apps/meet/hooks/prepare keeps for its recordings. This office's own Plane has no dot in its name.
PLANE_LINKED = PLANE.startswith("http://") and "." in (urllib.parse.urlsplit(PLANE).hostname or "")
WORKSPACE = os.environ.get("PLANE_WORKSPACE") or "bina"
CONNECTIONS = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
# the DGO's web search (apps/web-search, SearXNG, DGO-4351): every engine gets 3 s there and a whole search 6 s
WEB_SEARCH = (os.environ.get("WEB_SEARCH_URL") or "http://web-search:8080").rstrip("/")
TIMEOUT = float(os.environ.get("MCP_BACKEND_TIMEOUT") or 25)


class OfficeError(Exception):
    """A backend said no, or said nothing. The message is a sentence a person can act on."""


def _request(method: str, url: str, body=None, headers=None, timeout: float = TIMEOUT,
             raw: bool = False):
    data = None
    hdrs = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            blob = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:400]
        raise OfficeError(f"{method} {urllib.parse.urlsplit(url).path} → HTTP {e.code}: {detail}")
    except (urllib.error.URLError, OSError) as e:
        raise OfficeError(f"{urllib.parse.urlsplit(url).hostname} did not answer: {e}")
    if raw:
        return blob
    if not blob.strip():
        return {}
    try:
        return json.loads(blob.decode("utf-8", "replace"))
    except ValueError:
        raise OfficeError(f"{urllib.parse.urlsplit(url).path} answered something that is not JSON")


# ── the credential plane: a connection this app declares, leased at the moment it is needed ───────
# The broker grants a service only the connections its app.json names, after it identified the container (its
# address and its own container id, platform-base/connections/identity.py). Leasing at the call — as sms-019 and
# browser42 do — rather than through a boot-time injector keeps this app's start independent of the vault: a DGO
# whose credential plane is restarting still serves every other tool.

_LEASES: dict = {}
LEASE_TTL = 60.0


def _self_container_id() -> str:
    """Our own container id, the broker's second factor, read out of mountinfo (cgroup as the fallback)."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    i = line.find(marker)
                    while i != -1:
                        c = line[i + len(marker):i + len(marker) + 64]
                        if len(c) == 64 and all(ch in "0123456789abcdef" for ch in c):
                            return c
                        i = line.find(marker, i + 1)
        except OSError:
            continue
    return ""


def lease(connection: str) -> dict:
    """{ENV: value} of one declared connection, or {} when the plane does not grant it (not installed, refused,
    not answering). Kept LEASE_TTL seconds, so a tools/list does not ask the vault each time."""
    got = _LEASES.get(connection)
    if got and time.time() - got[0] < LEASE_TTL:
        return got[1]
    headers = {"X-Conn-Container": _self_container_id()} if _self_container_id() else {}
    try:
        doc = _request("POST", f"{CONNECTIONS}/api/broker/lease",
                       {"service": "mcp", "connections": [connection]}, headers=headers, timeout=5)
        env = doc.get("env") or {}
    except OfficeError:
        env = {}
    _LEASES[connection] = (time.time(), env)
    return env


# ── the control plane: what is installed, and what is running ───────────────────────────────────

_APPS = {"at": 0.0, "rows": []}


def apps(fresh: bool = False) -> list:
    """Every app this office knows: declared state AND running state. Cached 5 s — the screen and a
    run of tool calls ask for it more than once, and it is a 90 KB answer."""
    if not fresh and _APPS["rows"] and time.time() - _APPS["at"] < 5:
        return _APPS["rows"]
    out = _request("GET", f"{APP_MANAGEMENT}/api/apps")
    rows = out.get("apps") if isinstance(out, dict) else out
    if not isinstance(rows, list):
        raise OfficeError("the control plane answered no app list")
    _APPS.update(at=time.time(), rows=rows)
    return rows


def app(aid: str) -> dict:
    for row in apps():
        if row.get("id") == aid:
            return row
    raise OfficeError(f"no app '{aid}' here — the apps list has the ids this office knows")


def shape_app(row: dict) -> dict:
    """The few things a caller acts on, in the words the screens use."""
    return {"id": row.get("id"), "name": row.get("name") or row.get("name_en"),
            "name_en": row.get("name_en"), "layer": row.get("layer"), "kind": row.get("kind"),
            "version": row.get("version"), "desired": row.get("state_desired"),
            "enabled": bool(row.get("enabled")), "running": row.get("state"),
            "health": row.get("health"), "services_running": f"{row.get('running')}/{row.get('total')}",
            "summary": row.get("summary"), "archived": bool(row.get("archived"))}


def lifecycle(aid: str, verb: str, body=None) -> dict:
    """enable / disable: the control plane answers 202 while the work goes on. This waits for the
    job, because a tool call that says "started" and returns is a call the caller cannot act on."""
    if verb not in ("enable", "disable", "apply"):
        raise OfficeError(f"unknown lifecycle verb {verb}")
    out = _request("POST", f"{APP_MANAGEMENT}/api/apps/{urllib.parse.quote(aid)}/{verb}",
                   body if body is not None else {}) or {}
    if isinstance(out, dict) and (out.get("job") or out.get("state")):
        return wait_job(aid, out, timeout=float(os.environ.get("MCP_LIFECYCLE_TIMEOUT") or 300))
    return out


def wait_job(aid: str, first: dict, timeout: float = 300) -> dict:
    """`GET /api/apps/<id>/job` — the progress of the last lifecycle call for THAT app."""
    deadline = time.time() + timeout
    last = first or {}
    while time.time() < deadline:
        state = str(last.get("state") or last.get("status") or "").lower()
        if state in ("done", "error", "failed", "ok", "complete", "completed"):
            return last
        time.sleep(2)
        last = _request("GET", f"{APP_MANAGEMENT}/api/apps/{urllib.parse.quote(aid)}/job") or last
    return dict(last, timed_out=True)


def install(aid: str) -> dict:
    """Place an app from the office's own catalog: preview, then the install that preview staged.
    Two calls, because that is how the control plane keeps a refusal from writing anything."""
    prev = _request("POST", f"{APP_MANAGEMENT}/api/catalog/preview",
                    {"id": aid, "app": aid, "install": True, "ref": aid})
    token = (prev or {}).get("token")
    if not token:
        why = "; ".join((prev or {}).get("refusals") or []) or \
              (prev or {}).get("error") or "the preview staged nothing"
        raise OfficeError(f"install of '{aid}' was not staged: {why}")
    out = _request("POST", f"{APP_MANAGEMENT}/api/catalog/install", {"token": token}) or {}
    if isinstance(out, dict) and (out.get("job") or out.get("state")):
        return wait_job(aid, out)
    return out


def room(aid: str) -> dict:
    return _request("GET", f"{APP_MANAGEMENT}/api/apps/{urllib.parse.quote(aid)}/room")


# ── drive: the office's files, by path ─────────────────────────────────────────────────────────

def drive_list(path: str = "/") -> dict:
    q = urllib.parse.urlencode({"path": path or "/"})
    return _request("GET", f"{DRIVE}/api/fs?{q}")


def shape_listing(out: dict) -> list:
    """Drive answers `{folder, folders, files}` — two kinds in one answer, and a folder carries the
    number of things in it. Flattened into rows a model reads without knowing the app."""
    rows = []
    for f in (out or {}).get("folders") or []:
        rows.append({"name": f.get("name"), "kind": "folder", "size": "", "items": f.get("count"),
                     "modified": f.get("last") or "", "path": f.get("path") or ""})
    for f in (out or {}).get("files") or []:
        rows.append({"name": f.get("name"), "kind": f.get("type") or f.get("kind") or "file",
                     "size": f.get("size") or "", "items": "",
                     "modified": f.get("modified") or f.get("created") or "",
                     "path": f.get("path") or ""})
    return rows


def drive_read(path: str, limit: int = 60000) -> dict:
    """A text file's beginning. `limit` is a BOUND and it is stated in the answer, so a truncated
    read is never mistaken for a whole document."""
    q = urllib.parse.urlencode({"path": path})
    blob = _request("GET", f"{DRIVE}/api/fs/content?{q}", raw=True)
    head = blob[:limit]
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError:
        raise OfficeError(f"'{path}' is not a text file (or not UTF-8) — open it as a file, "
                          f"not as text")
    return {"path": path, "text": text, "bytes": len(blob), "truncated": len(blob) > len(head),
            "read_bytes": len(head)}


def drive_search(query: str, limit: int = 30) -> dict:
    """Name search through the drive's own search (newest first) — never a walk of the tree."""
    q = urllib.parse.urlencode({"q": query})
    out = _request("GET", f"{DRIVE}/api/search?{q}") or {}
    rows = [{"name": f.get("name"), "kind": "file", "path": f.get("path") or "",
             "size": f.get("size") or ""} for f in out.get("files") or []]
    rows += [{"name": f.get("name"), "kind": "folder", "path": f.get("path") or "", "size": ""}
             for f in out.get("folders") or []]
    return {"query": query, "rows": rows[:limit], "count": len(rows)}


def web_search(query: str, limit: int = 10) -> dict:
    """A web search through the DGO's own engine (SearXNG's JSON). The engines that did not answer come back with
    why ([[engine, why], …]); no results while engines refused is an error that names them, never a bare «nothing»."""
    q = urllib.parse.urlencode({"q": query, "format": "json"})
    t = time.time()
    try:
        out = _request("GET", f"{WEB_SEARCH}/search?{q}", timeout=12) or {}
    except OfficeError as e:
        # only a door that is not there gets the hint; an HTTP answer (414, 429, 500) is said as itself
        hint = " — is the app web-search up on this DGO?" if "did not answer" in str(e) else ""
        raise OfficeError(f"the DGO's web search: {e}{hint}")
    seen, rows = set(), []
    for r in out.get("results") or []:
        url = str(r.get("url") or "")
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        seen.add(url)
        rows.append({"url": url, "title": r.get("title") or "", "snippet": (r.get("content") or "")[:400],
                     "engines": r.get("engines") or []})
    refused = [p for p in out.get("unresponsive_engines") or [] if isinstance(p, list) and len(p) >= 2]
    # nothing found is an error only when EVERY web engine of the door refused: duckduckgo refuses on each search, so
    # «some engine refused» would make each true «nothing found» an error (the second reader, DGO-4351)
    if not rows and refused:
        engines = _web_engines()
        if not engines or {str(p[0]) for p in refused} >= set(engines):
            raise OfficeError("the DGO's web search found nothing: every engine refused ("
                              + "; ".join(f"{p[0]}: {p[1]}" for p in refused) + ")")
    return {"query": query, "rows": rows[:limit], "count": len(rows), "took_ms": int((time.time() - t) * 1000),
            "unresponsive": refused}


_ENGINES = {"at": 0.0, "names": None}


def _web_engines():
    """The door's web engines (its /config: enabled, category general), read again every 10 minutes; None when it
    does not say — then any refusal of an empty answer counts as all."""
    if time.time() - _ENGINES["at"] < 600:
        return _ENGINES["names"]
    try:
        conf = _request("GET", f"{WEB_SEARCH}/config", timeout=4) or {}
        names = [str(e.get("name")) for e in conf.get("engines") or []
                 if isinstance(e, dict) and e.get("enabled") and "general" in (e.get("categories") or [])] or None
    except OfficeError:
        names = None
    _ENGINES.update(at=time.time(), names=names)
    return names


# ── Plane: the work items ───────────────────────────────────────────────────────────────────────

_TOKEN = {"at": 0.0, "value": ""}
_PROJECTS = {"at": 0.0, "rows": []}
_ISSUES = {}


def plane_token() -> str:
    """The office's own Plane key, read from the credential plane at call time — never stored in
    this app's own state, never printed, never handed to a caller."""
    env = os.environ.get("PLANE_LOCAL_API_TOKEN")
    if env:
        return env
    if _TOKEN["value"] and time.time() - _TOKEN["at"] < 300:
        return _TOKEN["value"]
    last = ""
    for slug in (os.environ.get("MCP_PLANE_ACCOUNT") or "local", "azaria"):
        try:
            sec = _request("GET", f"{CONNECTIONS}/api/instances/plane_local_api_token-{slug}/secret")
            token = ((sec or {}).get("secret") or {}).get("token") or ""
            if token:
                _TOKEN.update(at=time.time(), value=token)
                return token
        except OfficeError as e:
            last = str(e)
    raise OfficeError(f"no Plane account behind the credential plane ({last}) — the office's key is "
                      f"`plane_local_api_token-local`, made by ./dgo project-pln onboard")


def _plane(method: str, path: str, body=None, token: str = ""):
    key = token or ("" if PLANE_LINKED else plane_token())
    headers = {"X-API-Key": key} if key else {}
    return _request(method, f"{PLANE}/api/v1/workspaces/{WORKSPACE}{path}", body, headers,
                    timeout=max(TIMEOUT, 60))


def _page(path: str, token: str = "", limit: int = 20, per_page: int = 50) -> list:
    """Up to `limit` pages of a list endpoint, by cursor (Plane's own pagination)."""
    out = []
    sep = "&" if "?" in path else "?"
    url = f"{path}{sep}per_page={per_page}"
    for _ in range(max(1, limit)):
        chunk = _plane("GET", url, token=token)
        if isinstance(chunk, list):
            return out + chunk
        out.extend((chunk or {}).get("results") or [])
        if not (chunk or {}).get("next_cursor") or not (chunk or {}).get("next_page_results"):
            return out
        url = f"{path}{sep}per_page={per_page}&cursor={chunk['next_cursor']}"
    return out


def projects(fresh: bool = False) -> list:
    if not fresh and _PROJECTS["rows"] and time.time() - _PROJECTS["at"] < 300:
        return _PROJECTS["rows"]
    rows = _page("/projects/")
    _PROJECTS.update(at=time.time(), rows=rows)
    return rows


def project(ident: str) -> dict:
    for p in projects():
        if str(p.get("identifier") or "").upper() == (ident or "").upper():
            return p
    ids = ", ".join(sorted(str(p.get("identifier")) for p in projects() if p.get("identifier")))
    raise OfficeError(f"no project '{ident}' in workspace {WORKSPACE} — it has: {ids}")


_META = {}


def project_meta(pid: str) -> dict:
    hit = _META.get(pid)
    if hit and time.time() - hit["at"] < 600:
        return hit["value"]
    value = {"states": {s["id"]: s for s in _page(f"/projects/{pid}/states/")},
             "labels": {l["id"]: l.get("name") for l in _page(f"/projects/{pid}/labels/")}}
    _META[pid] = {"at": time.time(), "value": value}
    return value


def issues(pid: str, per_page: int = 50, max_pages: int = 2, fresh: bool = False) -> list:
    """A project's NEWEST work items, with their state/label names resolved.

    BOUNDED ON PURPOSE. DGO holds 1 700+ items and one page of them costs ~7 s under load; a tool
    that paged the whole project per call would stall every connector. Plane orders by
    `-created_at`, so the newest items — the ones a person means — are the first page, and the
    answer says how many were looked at.
    """
    key = (pid, per_page, max_pages)
    hit = _ISSUES.get(key)
    if hit and not fresh and time.time() - hit["at"] < 60:
        return hit["rows"]
    meta = project_meta(pid)
    rows = []
    for it in _page(f"/projects/{pid}/issues/?expand=labels,assignees&order_by=-created_at",
                    limit=max_pages, per_page=per_page):
        st = meta["states"].get(it.get("state")) or {}
        rows.append({
            "id": it.get("id"), "sequence_id": it.get("sequence_id"),
            "name": it.get("name") or "",
            "state": st.get("name") or "", "group": st.get("group") or "",
            "priority": it.get("priority") or "none",
            "labels": [meta["labels"].get(l if isinstance(l, str) else l.get("id"), "")
                       for l in (it.get("label_ids") or it.get("labels") or [])],
            "assignees": [(a.get("display_name") or a.get("email") or "") if isinstance(a, dict)
                          else "" for a in (it.get("assignees") or [])],
            "updated_at": it.get("updated_at") or "",
        })
    _ISSUES[key] = {"at": time.time(), "rows": rows}
    return rows


def task(ref: str, fresh: bool = False) -> dict:
    """One work item by its ref (`DGO-1687`): the project's identifier and the sequence number."""
    ref = (ref or "").strip().upper()
    if "-" not in ref:
        raise OfficeError(f"'{ref}' is not a work item ref — they look like DGO-1687")
    ident, _, num = ref.rpartition("-")
    p = project(ident)
    for row in issues(p["id"], max_pages=6, fresh=fresh):
        if str(row.get("sequence_id")) == num:
            ident_full = p.get("identifier")
            return dict(row, project_id=p["id"], project_identifier=ident_full,
                        ref=f"{ident_full}-{row['sequence_id']}")
    raise OfficeError(f"no work item {ref} among the newest items of {ident} — this office reads the "
                      f"newest 300 by creation; open the project's own screen for an older one")


def task_body(row: dict) -> dict:
    """The item AS A PERSON READS IT: its words, its acceptance, then where it stands."""
    detail = _plane("GET", f"/projects/{row['project_id']}/issues/{row['id']}/")
    comments = _page(f"/projects/{row['project_id']}/issues/{row['id']}/comments/") or []
    import html as _html
    import re as _re

    def text(blob: str) -> str:
        if not blob:
            return ""
        flat = _re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", blob)
        return _html.unescape(_re.sub(r"<[^>]+>", "", flat)).strip()

    return dict(row,
                description=text((detail or {}).get("description_html") or ""),
                comments=[{"at": c.get("created_at"), "text": text(c.get("comment_stripped")
                          or c.get("comment_html") or "")[:4000]}
                          for c in comments[-20:]])


def task_open(ident: str, name: str, description: str = "", priority: str = "none") -> dict:
    p = project(ident)
    if not (name or "").strip():
        raise OfficeError("a work item needs a name — that is the item's title")
    body = {"name": name.strip(), "priority": priority if priority in
            ("urgent", "high", "medium", "low", "none") else "none",
            "description_html": plane_html(description)}
    out = _plane("POST", f"/projects/{p['id']}/issues/", body)
    _ISSUES.clear()
    seq = (out or {}).get("sequence_id")
    return {"ref": f"{p.get('identifier')}-{seq}", "id": (out or {}).get("id"),
            "name": (out or {}).get("name"), "project": p.get("identifier")}


def plane_html(text: str) -> str:
    """Plain words as the HTML Plane keeps: escaped — a `<` Azaria writes is a character, never a tag — one <p> a line,
    a newline between them, which HTML does not draw and Plane's comment_stripped keeps for every reader (the rule of
    project-pln's tasks.py para(), DGO-3783). Until 2026-12-19 the text went in raw (DGO-3786)."""
    return "\n".join(f"<p>{html.escape(ln, quote=False)}</p>" for ln in (text or "").replace("\r\n", "\n").split("\n"))


def task_comment(row: dict, text: str) -> dict:
    body = {"comment_html": plane_html(text)}
    out = _plane("POST", f"/projects/{row['project_id']}/issues/{row['id']}/comments/", body)
    return {"ref": row.get("ref"), "comment_id": (out or {}).get("id")}


def task_move(row: dict, group: str) -> dict:
    """Move an item into a state GROUP (backlog/unstarted/started/completed/cancelled) — the first
    state of that group is the one Plane's own board would use."""
    meta = project_meta(row["project_id"])
    wanted = [s for s in meta["states"].values() if s.get("group") == group]
    if not wanted:
        raise OfficeError(f"the project has no state in group '{group}'")
    target = sorted(wanted, key=lambda s: s.get("sequence") or 0)[0]
    _plane("PATCH", f"/projects/{row['project_id']}/issues/{row['id']}/", {"state": target["id"]})
    _ISSUES.clear()
    return {"ref": row.get("ref"), "state": target.get("name"), "group": group}
