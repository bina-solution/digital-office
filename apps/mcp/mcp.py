""": mcp — the office's tool set, and the ONE place a tool is defined.

A tool is: a name a model picks, a description a model reads before it picks it, a JSON Schema of its
arguments, and a handler that answers with CONTENT (what the model reads) plus STRUCTURED data (what a
model that can read structure uses). Nothing here reaches into another app's files or database: every
handler calls the app that owns that data, through `office.py`.

Read tools answer plainly. A WRITE tool changes the office, so it declares `confirm: true` in its
schema and refuses to act without it — and when it refuses, its answer says what WOULD have happened.
That is the difference between a model with a menu and a model with a hand: the caller has to have
meant it, in a field, not in a paragraph.

Language: names, descriptions and annotations are English (a model selects on them), while the
office's own Hebrew names travel through untouched.
"""
import json
import os
import time
import urllib.error
import urllib.request

import kept_language
import office

WRITES_ON = (os.environ.get("MCP_WRITES") or "on").lower() not in ("off", "0", "false", "no")


class ToolError(Exception):
    """What a handler raises when the request cannot be answered — reported as a tool error, so a
    model can read the sentence and try something else instead of getting a stack trace."""


def _confirm(args: dict, sentence: str) -> str:
    """'' when the caller confirmed, else the sentence describing what it did NOT do."""
    if args.get("confirm") is True:
        return ""
    return (f"Not done: {sentence}\n\nThis is a CHANGE to the office. Call it again with "
            f"`\"confirm\": true` to actually do it.")


CONFIRM_SCHEMA = {"confirm": {
    "type": "boolean",
    "description": "true only when the person has asked for this change in their own words. "
                   "Without it the call changes nothing and says what it would have done."}}


def _text(value: str) -> dict:
    return {"type": "text", "text": value}


def _table(rows: list, columns: list) -> str:
    """A small aligned table — a model reads it as well as a person does, and a JSON blob of 40 apps
    costs the caller's context three times as much."""
    if not rows:
        return "(none)"
    head = " | ".join(columns)
    out = [head, "-" * len(head)]
    for r in rows:
        out.append(" | ".join(str(r.get(c, "") if not isinstance(r.get(c), list)
                                   else ",".join(str(x) for x in r.get(c) or []))[:60]
                              for c in columns))
    return "\n".join(out)


# ── read tools ───────────────────────────────────────────────────────────────────────────────────

def office_status(args: dict, ctx: dict) -> dict:
    rows = office.apps(fresh=True)
    live = [r for r in rows if not r.get("archived")]
    enabled = [r for r in live if r.get("enabled")]
    broken = [r for r in live if r.get("enabled") and r.get("health") not in ("healthy", "")]
    stopped = [r for r in live if r.get("enabled") and not row_running(r)]
    lines = [f"# Office {ctx.get('office') or ''}".strip(),
             f"apps: {len(live)} known, {len(enabled)} enabled, "
             f"{sum(1 for r in live if row_running(r))} running"]
    if broken:
        lines.append("unhealthy: " + ", ".join(f"{r['id']}({r.get('health')})" for r in broken))
    if stopped:
        lines.append("enabled but not running: " + ", ".join(r["id"] for r in stopped))
    caps = sorted({c.get("name") for r in live for c in (r.get("capabilities") or [])
                   if isinstance(c, dict) and c.get("name")})
    if caps:
        lines.append("capabilities: " + ", ".join(caps))
    return {"content": [_text("\n".join(lines))],
            "structuredContent": {"apps": len(live), "enabled": len(enabled),
                                 "running": sum(1 for r in live if row_running(r)),
                                 "unhealthy": [r["id"] for r in broken]},
            "summary": f"status: {len(enabled)} enabled, {len(broken)} unhealthy"}


def row_running(row: dict) -> bool:
    state = str(row.get("state") or "").lower()
    if state:
        return state in ("running", "up", "started")
    return bool(row.get("running")) and row.get("running") == row.get("total")


def apps_list(args: dict, ctx: dict) -> dict:
    layer = args.get("layer")
    q = (args.get("q") or "").strip().lower()
    running_only = bool(args.get("running_only"))
    rows = []
    for r in office.apps():
        if r.get("archived"):
            continue
        if layer and int(r.get("layer") or 0) != int(layer):
            continue
        if running_only and not row_running(r):
            continue
        if q and q not in json.dumps([r.get("id"), r.get("name"), r.get("name_en"),
                                      r.get("summary")], ensure_ascii=False).lower():
            continue
        s = office.shape_app(r)
        rows.append(s)
    rows.sort(key=lambda r: (r.get("layer") or 9, r.get("id") or ""))
    cols = ["id", "name", "layer", "desired", "running", "health"]
    return {"content": [_text(f"{len(rows)} app(s)\n\n" + _table(rows, cols))],
            "structuredContent": {"apps": rows, "count": len(rows)},
            "summary": f"apps: listed {len(rows)}"}


def app_info(args: dict, ctx: dict) -> dict:
    aid = (args.get("id") or "").strip()
    if not aid:
        raise ToolError("id is required (the app's id, e.g. `drive`)")
    row = office.app(aid)
    shaped = office.shape_app(row)
    body = json.dumps(shaped, ensure_ascii=False, indent=1)
    return {"content": [_text(body)], "structuredContent": shaped, "summary": f"app {aid}: {row.get('state')}"}


def tasks_list(args: dict, ctx: dict) -> dict:
    ident = (args.get("project") or "DGO").strip()
    state = (args.get("state") or "").strip().lower()
    assignee = (args.get("assignee") or "").strip().lower()
    limit = max(1, min(int(args.get("limit") or 25), 100))
    p = office.project(ident)
    rows = []
    for r in office.issues(p["id"]):
        if state and (state not in (r["group"], r["state"].lower())):
            continue
        if assignee and not any(assignee in (a or "").lower() for a in r["assignees"]):
            continue
        rows.append(r)
    rows.sort(key=lambda r: -(int(r.get("sequence_id") or 0)))
    rows = rows[:limit]
    out = [{"ref": f"{p.get('identifier')}-{r['sequence_id']}", "name": r["name"],
            "state": r["state"], "priority": r["priority"],
            "assignees": r["assignees"]} for r in rows]
    return {"content": [_text(f"{len(out)} work item(s) in {p.get('identifier')}\n\n"
                              + _table(out, ["ref", "name", "state", "priority"]))],
            "structuredContent": {"project": p.get("identifier"), "items": out, "count": len(out)},
            "summary": f"tasks: {len(out)} in {ident}"}


def task_show(args: dict, ctx: dict) -> dict:
    ref = (args.get("ref") or "").strip()
    if not ref:
        raise ToolError("ref is required, e.g. `DGO-1687`")
    row = office.task(ref)
    full = office.task_body(row)
    ref_full = f"{full.get('project_identifier')}-{full['sequence_id']}"
    lines = [f"{ref_full}  {full['name']}",
             f"state: {full['state']} ({full['group']})   priority: {full['priority']}"
             + (f"   labels: {','.join(l for l in full['labels'] if l)}" if any(full['labels']) else "")
             + (f"   assignees: {','.join(a for a in full['assignees'] if a)}"
                if any(full['assignees']) else ""),
             ""]
    if full.get("description"):
        lines += ["## What it asks", full["description"]]
    if full.get("comments"):
        lines.append("")
        lines.append(f"## Comments ({len(full['comments'])})")
        for c in full["comments"]:
            lines.append(f"- {c.get('at') or ''}\n{c['text']}")
    return {"content": [_text("\n".join(lines))], "structuredContent": full,
            "summary": f"task {ref_full}: {full['state']}"}


def drive_list(args: dict, ctx: dict) -> dict:
    path = args.get("path") or "/"
    out = office.drive_list(path)
    rows = office.shape_listing(out)
    return {"content": [_text(f"{path} — {len(rows)} entr(ies)\n\n"
                              + _table(rows, ["name", "kind", "items", "size", "modified"]))],
            "structuredContent": {"path": path, "entries": rows, "count": len(rows)},
            "summary": f"drive {path}: {len(rows)} entries"}


def drive_read(args: dict, ctx: dict) -> dict:
    path = (args.get("path") or "").strip()
    if not path:
        raise ToolError("path is required, e.g. `/הקלטות/x — תמלול.md`")
    limit = max(1000, min(int(args.get("limit") or 60000), 200000))
    out = office.drive_read(path, limit)
    note = "\n\n[truncated: the file is longer than the read]" if out["truncated"] else ""
    return {"content": [_text(out["text"] + note)],
            "structuredContent": {"path": path, "bytes": out["bytes"],
                                  "truncated": out["truncated"], "read_bytes": out["read_bytes"]},
            "summary": f"drive read {path}: {out['read_bytes']}B"}


def drive_search(args: dict, ctx: dict) -> dict:
    query = (args.get("query") or "").strip()
    if not query:
        raise ToolError("query is required")
    out = office.drive_search(query, int(args.get("limit") or 30))
    rows = [{"name": e.get("name"), "kind": e.get("kind"), "path": e.get("path")}
            for e in out["rows"] if isinstance(e, dict)]
    return {"content": [_text(f"'{query}' — {out['count']} match(es)\n\n"
                              + _table(rows, ["name", "kind", "path"]))],
            "structuredContent": {"query": query, "rows": rows, "count": out["count"]},
            "summary": f"drive search '{query}': {out['count']}"}


def web_search(args: dict, ctx: dict) -> dict:
    query = (args.get("query") or "").strip()
    if not query:
        raise ToolError("query is required")
    try:
        out = office.web_search(query, int(args.get("limit") or 10))
    except office.OfficeError as e:
        raise ToolError(str(e))
    lines = [f"{i}. {r['title']}\n   {r['url']}" + (f"\n   {r['snippet']}" if r["snippet"] else "")
             for i, r in enumerate(out["rows"], 1)]
    refused = "; ".join(f"{p[0]}: {p[1]}" for p in out["unresponsive"])
    head = f"'{query}' — {out['count']} result(s) in {out['took_ms']} ms" + (f" (did not answer: {refused})" if refused else "")
    return {"content": [_text(head + "\n\n" + "\n".join(lines))],
            "structuredContent": {"query": query, "rows": out["rows"], "count": out["count"],
                                  "took_ms": out["took_ms"], "unresponsive": out["unresponsive"]},
            "summary": f"web search '{query}': {out['count']} in {out['took_ms']} ms"}


# ── write tools ─────────────────────────────────────────────────────────────────────────────────

def app_enable(args: dict, ctx: dict) -> dict:
    aid = (args.get("id") or "").strip()
    if not aid:
        raise ToolError("id is required")
    refusal = _confirm(args, f"enable app '{aid}' on this office — it compiles, starts its containers "
                             f"and publishes its hosts")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": f"app enable {aid}: unconfirmed"}
    row = office.app(aid)
    if row.get("enabled"):
        return {"content": [_text(f"'{aid}' is already enabled ({row.get('state')}). Nothing to do.")],
                "summary": f"app enable {aid}: already on"}
    out = office.lifecycle(aid, "enable")
    after = office.shape_app(office.app(aid))
    return {"content": [_text(f"enabled '{aid}'.\nstate: {after['running']}, health: {after['health']}\n"
                              + json.dumps(out, ensure_ascii=False)[:1200])],
            "structuredContent": after, "summary": f"app enable {aid}: {after['running']}"}


def app_disable(args: dict, ctx: dict) -> dict:
    aid = (args.get("id") or "").strip()
    if not aid:
        raise ToolError("id is required")
    refusal = _confirm(args, f"disable app '{aid}' — its containers stop and its n8n workflows are "
                             f"removed; its data is KEPT")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": f"app disable {aid}: unconfirmed"}
    out = office.lifecycle(aid, "disable")
    kept = ""
    if isinstance(out, dict) and out.get("required_by"):
        kept = ("\nStill running: another enabled app requires it — "
                + ", ".join(out["required_by"]))
    return {"content": [_text(f"disabled '{aid}'.{kept}\n" + json.dumps(out, ensure_ascii=False)[:1200])],
            "structuredContent": out or {}, "summary": f"app disable {aid}"}


def app_install(args: dict, ctx: dict) -> dict:
    aid = (args.get("id") or "").strip()
    if not aid:
        raise ToolError("id is required (the catalog's app id)")
    refusal = _confirm(args, f"install app '{aid}' from the catalog: its bytes are placed in the "
                             f"office and it is brought up")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": f"app install {aid}: unconfirmed"}
    if any(r.get("id") == aid for r in office.apps()):
        raise ToolError(f"'{aid}' is already in this office — use app_enable to switch it on")
    out = office.install(aid)
    return {"content": [_text(f"installed '{aid}'.\n" + json.dumps(out, ensure_ascii=False)[:1500])],
            "structuredContent": out or {}, "summary": f"app install {aid}"}


def _in_language(what: str, *texts: str) -> None:
    """What a write tool keeps in Plane is in the DGO's language (DGO-3486, the owner's msg 4834): refused as
    project-pln's own door refuses it (kept_language.py, lifted), so a model reads why and writes it again."""
    lang = kept_language.declared()
    for said in texts:                  # each on its own, as the door judges a name and a description
        if kept_language.foreign(said, lang):
            raise ToolError(kept_language.refusal(lang, what, said))


def task_open(args: dict, ctx: dict) -> dict:
    name = (args.get("name") or "").strip()
    _in_language(f"task_open {args.get('project') or 'DGO'}", name, args.get("description") or "")
    refusal = _confirm(args, f"open a work item '{name}' in {args.get('project') or 'DGO'}")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": "task open: unconfirmed"}
    out = office.task_open(args.get("project") or "DGO", name,
                           args.get("description") or "", args.get("priority") or "none")
    return {"content": [_text(f"opened {out['ref']} — {out.get('name')}")],
            "structuredContent": out, "summary": f"task open {out['ref']}"}


def task_comment(args: dict, ctx: dict) -> dict:
    ref = (args.get("ref") or "").strip()
    text = (args.get("text") or "").strip()
    if not (ref and text):
        raise ToolError("ref and text are required")
    _in_language(f"task_comment {ref}", text)
    refusal = _confirm(args, f"comment on {ref}")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": f"task comment {ref}: unconfirmed"}
    row = office.task(ref)
    out = office.task_comment(row, text)
    return {"content": [_text(f"commented on {row.get('ref')}")], "structuredContent": out,
            "summary": f"task comment {row.get('ref')}"}


def task_move(args: dict, ctx: dict) -> dict:
    ref = (args.get("ref") or "").strip()
    group = (args.get("state") or "").strip().lower()
    if not (ref and group):
        raise ToolError("ref and state are required")
    if group not in ("backlog", "unstarted", "started", "completed", "cancelled"):
        raise ToolError("state must be one of backlog, unstarted, started, completed, cancelled")
    refusal = _confirm(args, f"move {ref} to the '{group}' state")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": f"task move {ref}: unconfirmed"}
    out = office.task_move(office.task(ref), group)
    return {"content": [_text(f"{out['ref']} → {out['state']} ({group})")], "structuredContent": out,
            "summary": f"task move {out['ref']} → {group}"}


# ── the DGO's command line, through «דלת לקלוד» (apps/claude-connect, DGO-4062) ─────────────────────
# This app holds no shell and no engine; claude-connect does, and answers only the token it shares with this app.
# The tool is offered only while that token can be had — the connection claude-connect-token, which exists in the
# vault exactly while claude-connect is installed (its app.json contributes it) — so installing claude-connect is
# what gives Claude the command line, with no restart of this app.

TERMINAL_URL = (os.environ.get("CLAUDE_CONNECT_URL") or "http://claude-connect:8080").rstrip("/")


def terminal_token() -> str:
    """The shared token: .env's when an office set one, else the vault's lease (cached by office.lease)."""
    return (os.environ.get("CLAUDE_CONNECT_TOKEN")
            or office.lease("claude-connect-token").get("CLAUDE_CONNECT_TOKEN") or "")


def dgo(args: dict, ctx: dict) -> dict:
    token = terminal_token()
    if not token:
        raise ToolError("this office's command line is not installed — «דלת לקלוד» (claude-connect) gives it")
    argv = args.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(w, str) for w in argv):
        raise ToolError("argv must be a non-empty list of words, e.g. [\"apps\", \"list\"]")
    shown = "dgo " + " ".join(argv)
    refusal = _confirm(args, f"run `{shown[:300]}` in this office")
    if refusal:
        return {"content": [_text(refusal)], "isError": False, "summary": f"{shown[:120]}: unconfirmed"}
    timeout = args.get("timeout") or 120
    body = json.dumps({"argv": argv, "person": ctx.get("person") or "", "timeout": timeout}).encode()
    req = urllib.request.Request(TERMINAL_URL + "/api/run", data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout + 15) as r:
            got = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read() or b"{}").get("error") or ""
        except ValueError:
            said = ""
        raise ToolError(f"«דלת לקלוד» refused: {said or e.reason}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ToolError(f"«דלת לקלוד» (claude-connect) did not answer: {getattr(e, 'reason', e)} — is it "
                        f"running? `dgo apps up claude-connect`") from e
    data = got.get("data") or {}
    head = f"$ {shown}\n[exit {data.get('code')}" + (", TIMED OUT" if data.get("timed_out") else "") + \
           (", output cut at 1 MB" if data.get("truncated") else "") + f", {data.get('ms')} ms]\n"
    return {"content": [_text(head + (data.get("out") or ""))],
            "structuredContent": {k: data.get(k) for k in ("code", "timed_out", "truncated", "ms")},
            "isError": not got.get("ok"), "summary": f"{shown[:120]} → {data.get('code')}"}


# ── the registry ────────────────────────────────────────────────────────────────────────────────

READ = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
REMOVE = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False}

TOOLS = [
    {"name": "office_status", "title": "Office status",
     "description": "What this office IS right now: how many apps are known, enabled and running, "
                    "which enabled app is unhealthy or not running. Start here.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": READ, "handler": office_status},
    {"name": "apps_list", "title": "List apps",
     "description": "Every app in this office with its declared state and its RUNNING state. "
                    "Filter by layer (3 = installable apps), by a text query, or to running only.",
     "inputSchema": {"type": "object", "properties": {
         "layer": {"type": "integer", "minimum": 1, "maximum": 3},
         "q": {"type": "string", "description": "text matched against id, name and summary"},
         "running_only": {"type": "boolean"}}, "additionalProperties": False},
     "annotations": dict(READ, idempotentHint=True), "handler": apps_list},
    {"name": "app_info", "title": "One app",
     "description": "One app's record: layer, kind, version, desired state, running state, health.",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string", "description": "app id, e.g. drive"}},
         "required": ["id"], "additionalProperties": False},
     "annotations": READ, "handler": app_info},
    {"name": "tasks_list", "title": "List work items",
     "description": "The office's work items (Plane) in a project — ref, name, state, priority, "
                    "assignees. Filter by state group or assignee.",
     "inputSchema": {"type": "object", "properties": {
         "project": {"type": "string", "description": "project identifier, default DGO"},
         "state": {"type": "string", "description": "backlog|unstarted|started|completed|cancelled"},
         "assignee": {"type": "string"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
         "additionalProperties": False},
     "annotations": READ, "handler": tasks_list},
    {"name": "task_show", "title": "Show a work item",
     "description": "One work item in full: its description (the acceptance), its labels, its "
                    "assignees and its comments. Use the ref, e.g. DGO-1687.",
     "inputSchema": {"type": "object", "properties": {
         "ref": {"type": "string"}}, "required": ["ref"], "additionalProperties": False},
     "annotations": READ, "handler": task_show},
    {"name": "drive_list", "title": "List a folder",
     "description": "What is in one folder of the office's drive, by PATH (never by id). "
                    "The root is `/`.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"}}, "additionalProperties": False},
     "annotations": READ, "handler": drive_list},
    {"name": "drive_read", "title": "Read a text file",
     "description": "A text file's beginning from the office's drive, by path. Bounded (default "
                    "60 kB) and the answer says whether it was truncated.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "limit": {"type": "integer", "minimum": 1000, "maximum": 200000}},
         "required": ["path"], "additionalProperties": False},
     "annotations": READ, "handler": drive_read},
    {"name": "drive_search", "title": "Search the drive",
     "description": "Find files in the office's drive by a text in their name.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
         "required": ["query"], "additionalProperties": False},
     "annotations": READ, "handler": drive_search},
    {"name": "web_search", "title": "Search the web",
     "description": "Search the web through the DGO's own search engine (SearXNG, several engines at once, no key): "
                    "results with url, title and snippet, in about a second. When engines refuse, the answer "
                    "names them and why. Use it for any web search; open a result with a fetch or the office browser.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "the words to search for, in any language"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
         "required": ["query"], "additionalProperties": False},
     "annotations": dict(READ, openWorldHint=True), "handler": web_search},
    {"name": "app_enable", "title": "Enable an app (change)",
     "description": "Switch an app ON in this office: compile, start its containers, publish its "
                    "hosts. Needs \"confirm\": true and the person's own go-ahead.",
     "inputSchema": {"type": "object", "properties": dict(
         {"id": {"type": "string"}}, **CONFIRM_SCHEMA), "required": ["id"],
         "additionalProperties": False},
     "annotations": WRITE, "handler": app_enable},
    {"name": "app_disable", "title": "Disable an app (change)",
     "description": "Switch an app OFF: stop its containers and remove its workflows. Its DATA IS "
                    "KEPT. Needs \"confirm\": true.",
     "inputSchema": {"type": "object", "properties": dict(
         {"id": {"type": "string"}}, **CONFIRM_SCHEMA), "required": ["id"],
         "additionalProperties": False},
     "annotations": REMOVE, "handler": app_disable},
    {"name": "app_install", "title": "Install an app (change)",
     "description": "Place an app from the office's catalog and bring it up. Needs \"confirm\": true.",
     "inputSchema": {"type": "object", "properties": dict(
         {"id": {"type": "string"}}, **CONFIRM_SCHEMA), "required": ["id"],
         "additionalProperties": False},
     "annotations": WRITE, "handler": app_install},
    {"name": "task_open", "title": "Open a work item (change)",
     "description": "Open a new work item in a project — the office's rule is that a request becomes "
                    "an item first. Needs \"confirm\": true.",
     "inputSchema": {"type": "object", "properties": dict(
         {"project": {"type": "string", "description": "identifier, default DGO"},
          "name": {"type": "string"}, "description": {"type": "string"},
          "priority": {"type": "string", "enum": ["urgent", "high", "medium", "low", "none"]}},
         **CONFIRM_SCHEMA), "required": ["name"], "additionalProperties": False},
     "annotations": WRITE, "handler": task_open},
    {"name": "task_comment", "title": "Comment on a work item (change)",
     "description": "Add a comment to a work item. Needs \"confirm\": true.",
     "inputSchema": {"type": "object", "properties": dict(
         {"ref": {"type": "string"}, "text": {"type": "string"}}, **CONFIRM_SCHEMA),
         "required": ["ref", "text"], "additionalProperties": False},
     "annotations": WRITE, "handler": task_comment},
    {"name": "task_move", "title": "Move a work item (change)",
     "description": "Move a work item into a state group (backlog, unstarted, started, completed, "
                    "cancelled). Needs \"confirm\": true.",
     "inputSchema": {"type": "object", "properties": dict(
         {"ref": {"type": "string"},
          "state": {"type": "string", "enum": ["backlog", "unstarted", "started", "completed",
                                              "cancelled"]}}, **CONFIRM_SCHEMA),
         "required": ["ref", "state"], "additionalProperties": False},
     "annotations": REMOVE, "handler": task_move},
]

# A tool LENT by another app — offered only while that app is installed (here: claude-connect's command line). It
# is kept apart from TOOLS, this app's own registry: the manifest's count, and every scope's arithmetic over TOOLS,
# stay what this app alone serves.
LENT = [
        {"name": "dgo", "title": "Run a DGO command (change)",
         "description": "Run ONE command of this office's command line, `./dgo <argv>`, and read its output and "
                        "exit code. The office is run by commands: [\"help\"] lists every verb, [\"<app>\", "
                        "\"help\"] one app's, e.g. [\"apps\", \"list\"], [\"project-pln\", \"tasks\", \"show\", "
                        "\"DGO-1\"]. argv is a list of words, never a shell line. It can change the office, so "
                        "it needs \"confirm\": true. Output is cut at 1 MB; timeout is at most 600 s.",
         "inputSchema": {"type": "object", "properties": dict(
             {"argv": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 64,
                       "description": "the command's words, without the leading `dgo`"},
              "timeout": {"type": "integer", "minimum": 1, "maximum": 600,
                          "description": "seconds, default 120"}}, **CONFIRM_SCHEMA),
             "required": ["argv"], "additionalProperties": False},
         "annotations": dict(REMOVE, openWorldHint=True), "handler": dgo}]

BY_NAME = {t["name"]: t for t in TOOLS + LENT}

# What a token's scope leaves out (store.mint(scope=…); `./dgo mcp token --no-app-changes`). `no-app-changes` is the
# token another office's sessions use (DGO-3062): a change to THIS office's apps goes through this office, so those
# sessions get the task tools and the reads, and never app_enable / app_disable / app_install — nor this office's
# command line (`dgo`, DGO-4062), which is every change at once. "" = every tool.
SCOPES = {"": frozenset(), "no-app-changes": frozenset({"app_enable", "app_disable", "app_install", "dgo"})}


def denied(scope: str) -> frozenset:
    """The tools a scope leaves out; an unknown scope leaves out every change tool (it fails closed)."""
    if scope in SCOPES:
        return SCOPES[scope]
    return frozenset(t["name"] for t in TOOLS + LENT if t["annotations"]["readOnlyHint"] is False)


def lent_refusal(name: str, ctx: dict) -> str:
    """'' when a lent tool may be called with this token, else the sentence why not. The command line is root on the
    engine, so it is an ADMIN's (the token says whether its person was one when it was made, store.mint) — and it
    exists only while claude-connect does."""
    if not ctx.get("admin"):
        return (f"{name} is given only to the DGO's admins: this token's person was not one when it was made "
                f"(an admin connects again to get it)")
    if not terminal_token():
        return "this office's command line is not installed — «דלת לקלוד» (claude-connect) gives it"
    return ""


def wire_tools(scope: str = "", admin: bool = False) -> list:
    """The list a client receives: no handler, no python — exactly the MCP tool shape — less what its scope leaves out,
    and the lent tools only for an admin's token while their app is installed."""
    out = []
    gone = set(denied(scope))
    lent = [t for t in LENT if t["name"] not in gone and not lent_refusal(t["name"], {"admin": admin})]
    for t in TOOLS + lent:
        if t["name"] in gone:
            continue
        out.append({"name": t["name"], "title": t["title"], "description": t["description"],
                    "inputSchema": t["inputSchema"], "annotations": t["annotations"]})
    return out


def _validate(schema: dict, args: dict) -> str:
    """The schema's own refusals, in one sentence — a model that sends `layer: "three"` gets told so,
    and the office is never called with an argument nobody checked."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    props = schema.get("properties") or {}
    unknown = [k for k in args if k not in props]
    if unknown and schema.get("additionalProperties") is False:
        return f"unknown argument(s): {', '.join(unknown)} — this tool takes " \
               f"{', '.join(props) or 'no arguments'}"
    for key in schema.get("required") or []:
        if key not in args:
            return f"missing required argument '{key}'"
    for key, value in args.items():
        spec = props.get(key) or {}
        kind = spec.get("type")
        if kind == "string" and not isinstance(value, str):
            return f"'{key}' must be a string"
        if kind == "boolean" and not isinstance(value, bool):
            return f"'{key}' must be true or false"
        if kind == "array":
            if not isinstance(value, list):
                return f"'{key}' must be a list"
            if spec.get("minItems") is not None and len(value) < spec["minItems"]:
                return f"'{key}' needs at least {spec['minItems']} item(s)"
            if spec.get("maxItems") is not None and len(value) > spec["maxItems"]:
                return f"'{key}' takes at most {spec['maxItems']} items"
            if (spec.get("items") or {}).get("type") == "string" and not all(isinstance(v, str) for v in value):
                return f"every item of '{key}' must be a string"
        if kind == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                return f"'{key}' must be an integer"
            if spec.get("minimum") is not None and value < spec["minimum"]:
                return f"'{key}' must be at least {spec['minimum']}"
            if spec.get("maximum") is not None and value > spec["maximum"]:
                return f"'{key}' must be at most {spec['maximum']}"
        if spec.get("enum") and value not in spec["enum"]:
            return f"'{key}' must be one of {', '.join(spec['enum'])}"
    return ""


def call(name: str, args: dict, ctx: dict) -> tuple[dict, dict]:
    """(result, log_fields). A handler's ToolError becomes a tool-level error: `isError: true` with
    the sentence, which a model reads and can act on — not a JSON-RPC error that kills the call."""
    tool = BY_NAME.get(name)
    started = time.time()
    log = {"tool": name, "person": ctx.get("person") or "", "label": ctx.get("label") or "",
           "client": ctx.get("client_id") or "", "token": ctx.get("token_id") or ""}
    if not tool:
        return ({"content": [_text(f"no tool named '{name}' — this office serves: "
                                  + ", ".join(sorted(BY_NAME)))], "isError": True}, log)
    if name in denied(ctx.get("scope") or ""):
        note = (f"{name} is not given to this token (scope «{ctx.get('scope')}»): a change to this office's apps "
                f"goes through this office")
        return ({"content": [_text(note)], "isError": True}, dict(log, note=note[:200], ok=False))
    if tool in LENT and lent_refusal(name, ctx):
        note = lent_refusal(name, ctx)
        return ({"content": [_text(note)], "isError": True}, dict(log, note=note[:200], ok=False))
    if tool["annotations"]["readOnlyHint"] is False and not WRITES_ON:
        return ({"content": [_text("this office has writes switched off (MCP_WRITES=off): an agent "
                                  "may read here, and nothing more")], "isError": True}, log)
    problem = _validate(tool["inputSchema"], args)
    if problem:
        return ({"content": [_text(problem)], "isError": True}, dict(log, note=problem[:200]))
    try:
        result = tool["handler"](args, ctx)
        result.setdefault("isError", False)
    except (ToolError, office.OfficeError) as e:
        result = {"content": [_text(str(e))], "isError": True}
        log["note"] = str(e)[:200]
    except Exception as e:  # noqa: BLE001 — a handler's bug must reach the caller as a sentence
        result = {"content": [_text(f"this office's MCP server failed inside {name}: "
                                   f"{type(e).__name__}: {e}")], "isError": True}
        log["note"] = f"{type(e).__name__}: {e}"[:200]
    log["ms"] = int((time.time() - started) * 1000)
    log["ok"] = not result.get("isError")
    log["note"] = (log.get("note") or result.get("summary") or "")[:200]
    return result, log
