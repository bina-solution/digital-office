"""dgo azaria — the office agent from the terminal, over agent.v1 (context/dgo/agent-contract.md).
`dgo agent` is the same command under its old name (DGO-3965).

Everything the office UI can do with a session is a verb here, with the same words:

  dgo azaria list                                the sessions (running / idle, title, goal)
  dgo azaria new  [-t title] [-p preset] [--model provider/model[@effort]] [-f file]… [-F] <text|->
      a session, first message sent — on the office's model unless --model names another (DGO-3700)
  dgo azaria send [--steer] [-f file]… [-F] <id> <text|->           queue a message (or steer into the running turn)
  dgo azaria follow <id> [--history N] [--thinking] [-v]            live: tool calls, results, text as they happen
  dgo azaria watch                               every session live, one screen
  dgo azaria show <id> · log <id> [-n N] · wait <id> [--timeout S]
  dgo azaria cancel <id> · rename <id> <title> · fork <id> [--at-seq N]
  dgo azaria cmd <id> "/command …" · commands <id>         the harness's slash commands
  dgo azaria goal <id> [get|set <objective> [--rounds N]|pause|resume|clear|complete]
  dgo azaria model <id> [--set provider/model[@effort] [--default]] · models · presets · preset <id> <name>
      --set is for that session; the office's default model (new sessions) stays, unless --default
  dgo azaria upload <id> <file> · subagents <id> · search <query>
  dgo azaria orphans                             uncommitted files whose writing session left every door, with
      its item — the Claude door's (`--app bina-claude` by default; DGO-3671)
  dgo azaria login [--force] · whoami · doctor   the connection, and a hop-by-hop trace with timings

A LINKED office's agent, over the link (DGO-32) — the offices are the owner's, and the agent of one
drives the other exactly as the local one does:
  dgo azaria --office macbook list               the MacBook's sessions, reached through the tunnel
  dgo azaria --office macbook send <id> "…"      …every verb below, with the same semantics
  The office must appear in this office's `remote:`/`serve:` block (`platform.state.yaml`, written by
  dgo-extend on converge) and the credential comes from the vault; `--url`/`--token` still win.
  An office with NO link here, one of this office's computers (`dgo computers ssh list`): the same
  command runs on its machine over ssh, in its own checkout, with its own token (DGO-1684):
  dgo azaria --office exampleu --app bina-claude list   Exampleu's Claude, until its link exists

ANOTHER agent app of this office, by id (DGO-1074) — every verb, the same contract:
  dgo azaria --app bina-claude list              the Claude desktop app's sessions (apps/bina-claude)
  dgo azaria list --everything                   every conversation Azaria's app lists under «הכל», by engine
  dgo azaria --app bina-claude new -F "…"        a question to Claude, followed to the end of the turn

The agent's work items live in the office's project tool (Plane, apps/project-pln) and are his:
  dgo azaria tasks [list|show|start|done|comment|take] …   his tasks — `dgo project-pln tasks --as <agent>`, one implementation
  dgo azaria do <DGO-12> [more words] [-s <id>] [--model …] [-F]   hand him a work item: "complete task @project-pln/DGO-12" (a new session, or -s into one)
An agent's name may come first (`dgo azaria <name> tasks list`); it selects whose tasks — default: the office agent.

<id> may be a unique prefix (a10c). "-" reads the text from stdin so a long brief keeps its lines:
  dgo azaria new -t "vps1" -F - < brief.md
--json on any read verb prints the contract's JSON; piped output is plain lines; Ctrl-C detaches
(the session keeps running) unless --cancel-on-interrupt.

Exit codes: 0 ok · 1 error · 2 usage · 3 unreachable/timeout · 4 not found · 5 auth · 6 ambiguous · 130 interrupted
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from .client import CONFIG_PATH, REPO, AgentError, Client, provider, remote_provider
from .over_computer import run_there
from .render import TTY, Renderer, bold, cyan, dim, fmt_dur, green, one_line, red, yellow


def out(*a) -> None:
    print(*a)
    sys.stdout.flush()


def jout(obj) -> None:
    out(json.dumps(obj, ensure_ascii=False, indent=2))


#: This run read its text from stdin, so the same command cannot be run a second time (main).
piped_text_read = False


def text_arg(words: list) -> str:
    global piped_text_read
    t = " ".join(words) if words else ""
    if t == "-" or (not t and not sys.stdin.isatty()):
        t = sys.stdin.read()
        piped_text_read = True
    if not t.strip():
        raise AgentError("the message text is empty (pass text, or - to read stdin)", 2)
    return t


def when(iso: Optional[str]) -> str:
    if not iso:
        return "—"
    try:
        # The contract's timestamps are UTC. `mktime` reads a struct_time as LOCAL time and applies
        # whatever DST it guesses, so the old `mktime(...) - time.timezone` corrected the offset
        # twice wherever summer time is in force: every row read exactly one hour older than it was,
        # and a session that had just answered printed "1h 00m ago" — which reads as "stuck".
        # `timegm` is the inverse of gmtime and needs no correction at all.
        t = calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
        age = time.time() - t
        return f"{fmt_dur(age)} ago" if age < 86400 * 2 else iso[:10]
    except ValueError:
        return iso[:16]


FULL_ID = re.compile(r"^(session-)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def sid_of(c: Client, given: str) -> str:
    """The session id to address: a complete id is used as-is (no list call); a prefix is resolved
    by the provider, which is the one place that knows the sessions."""
    return given if FULL_ID.match(given) else c.session(given)["id"]


def waited(s: dict) -> str:
    """How long a turn has waited on a person (bina-claude's `waiting_since`, DGO-3597), or ""."""
    try:
        return fmt_dur(time.time() - calendar.timegm(time.strptime(s["waiting_since"][:19], "%Y-%m-%dT%H:%M:%S")))
    except (KeyError, TypeError, ValueError):
        return ""


def state_of(s: dict) -> str:
    stopped = s.get("stopped") if isinstance(s.get("stopped"), dict) else None
    if stopped:                            # cut by the account's limit, or killed mid-turn — even when a killed
        # process's file still says «busy» (process_gone): never running, never idle (bina-claude, DGO-3646)
        return yellow(f"stopped ({stopped.get('kind') or '?'})")
    hung = s.get("hung") or {}
    if s.get("running") and hung:          # no step for a while (bina-claude, DGO-3169): not counted, cancelled later
        return yellow(f"hung {fmt_dur(60 * (hung.get('idle_min') or 0))}")
    if s.get("running") and s.get("waiting_for"):   # on a question or an approval, not working (DGO-3597)
        return yellow(f"waiting {waited(s)}".strip())
    if s.get("running"):
        return green("running")
    if s.get("blank"):
        return dim("blank")
    return dim("idle")


# ── verbs ───────────────────────────────────────────────────────────────────────
def claude_apps() -> list:
    """This office's Claude apps (bina-claude and its instances), from its compiled registry — `bina-claude` alone
    when the registry cannot be read."""
    try:
        rows = json.loads((REPO / ".generated/registry/office.apps.json").read_text(encoding="utf-8")).get("apps") or []
    except (OSError, ValueError, AttributeError):
        rows = []
    ids = [str(r.get("alias")) for r in rows if isinstance(r, dict) and r.get("alias")
           and (r.get("app") == "bina-claude" or str(r.get("alias")).startswith("bina-claude"))]
    return ids or ["bina-claude"]


def every_session(c: Client, a, door=None) -> tuple:
    """`list --everything`: every conversation Azaria's app lists under «הכל» — Azaria's door and each Claude app's,
    each row marked with its engine and app (msg 5735: «הרשימה של השנים זה כל מה שרואים ביישום עזריה > הכל»; the app's
    own merge is /ui/sessions, which takes a person's sign-in, not this token, DGO-3676). A Claude app that does not
    answer is said and left out, never the whole list's end. This office's only: its registry names the Claude apps,
    and a far office's token cache keeps one entry per office (the second reader). → (rows, partial, said)."""
    if c.office:
        raise AgentError("list --everything is this office's own list: on another office, `list` and "
                         "`--app bina-claude list` one by one", 2)
    # a Claude door waits at most 30 s here: the app's own screen gives it 4 (ui.mjs sessions)
    door = door or (lambda app: Client(url=None, token=None, timeout=min(c.timeout, 30.0), office="", app=app))
    q = "?fresh=1" if a.fresh else ""
    r = c.call("GET", "/v1/sessions" + q)
    partial, said, claude = bool(r.get("partial")), [], {}
    for app in claude_apps():
        try:
            got = door(app).call("GET", "/v1/sessions" + q)
        except (AgentError, OSError, ValueError) as e:
            said.append(f"{app}: not listed ({one_line(getattr(e, 'message', '') or str(e), 80)})")
            continue
        for s in got.get("sessions") or []:
            if not s.get("archived"):
                claude[str(s.get("id"))] = dict(s, engine="claude", app=app)
        partial = partial or bool(got.get("partial"))
    # an office whose default engine is Claude already lists that app's sessions in Azaria's door (bina-ds engine.mjs
    # list): each once, the Claude door's row first, and an archived one as the app's screen leaves it out
    rows = [dict(s, engine=s.get("engine") or "azaria", app=s.get("app") or "azaria") for s in r["sessions"]
            if str(s.get("id")) not in claude and not (s.get("engine") == "claude" and s.get("archived"))]
    return rows + list(claude.values()), partial, said


def cmd_list(c: Client, a, door=None) -> int:
    said = []
    if getattr(a, "everything", False):
        sessions, partial, said = every_session(c, a, door)
    else:
        r = c.call("GET", "/v1/sessions" + ("?fresh=1" if a.fresh else ""))
        sessions = r["sessions"]
        partial = bool(r.get("partial"))
    if not a.all:
        sessions = [s for s in sessions if not s.get("blank")]
    for line in said:                    # a Claude app that did not answer: said first, on stderr, the list goes on
        sys.stderr.write(f"agent: {line}\n")
    if a.json:
        jout(sessions); return 0
    if not sessions:
        out(dim("no sessions yet" + (" — the harness is still listing; retry, or --fresh to wait for it" if partial else ""))); return 0
    everything = getattr(a, "everything", False)
    # running sessions first, then most recently active — the harness hands the list back in its own
    # (creation) order, which put tonight's live lanes at the bottom of 107 rows, below the idle ones,
    # and read as "every session idle" to anyone who looked at the top
    sessions.sort(key=lambda s: s.get("updated_at") or "", reverse=True)
    sessions.sort(key=lambda s: 0 if s.get("running") else 1)
    for s in sessions:
        goal = s.get("goal") or {}
        gtxt = f" ◎ {goal.get('phase')} {goal.get('rounds', 0)}/{goal.get('max_rounds', '?')}" if goal else ""
        q = f" ✉{s['queue']}" if s.get("queue") else ""
        # a count only where the door has one: bina-ds's list rows carry none (null), never a made-up 0 (DGO-3645)
        turns = dim(f"  {s['turns']} turns") if s.get("turns") is not None else ""
        stuck = f"  last: {one_line(s['hung'].get('last_tool') or '?', 70)}" if s.get("running") and s.get("hung") \
            else f"  for: {one_line(s['waiting_for'], 40)}" if s.get("running") and s.get("waiting_for") else ""
        engine = dim(f"{s.get('engine') or '?':<7}") if everything else ""   # --everything: whose conversation it is
        out(f"{engine}{cyan(s['id'][:20])}  {state_of(s):<18} {when(s.get('updated_at')):>12}  {bold(one_line(s.get('title') or '(untitled)', 60))}"
            f"{turns}{dim(gtxt)}{yellow(q)}{dim(' ?') if s.get('stale') else ''}{yellow(stuck)}")
    if partial:
        out(dim("(partial: the harness is still listing its cold sessions — `--fresh` waits for the full list)"))
    return 0


def cmd_show(c: Client, a) -> int:
    s = c.session(a.id, fresh=True)
    if a.json:
        jout(s); return 0
    out(f"{bold(s['id'])}")
    out(f"  title       {s.get('title') or '(untitled)'}")
    # a promise of a door's line (bina-claude `pending-…`): waiting, starting, or what the line made of it — never read
    # as a fresh session's «idle (blank)», which hid a drop and its time (DGO-3670)
    promise = str(s.get("id") or "").startswith("pending-")
    gave_up = promise and s.get("failed") and not s.get("starting")
    state = (f"waiting {waited(s)} for {s['waiting_for']}".replace("  ", " ") if s.get("running") and s.get("waiting_for")
             else "running" if s.get("running")
             else f"queued #{s.get('queue') or '?'} in the line" if promise and s.get("queued")
             else "starting" if promise and s.get("starting")
             else ("may have started — not known" if s.get("maybe") else "never started") if gave_up
             else "idle")
    out(f"  state       {state}{'  (blank)' if s.get('blank') and not promise else ''}   updated {when(s.get('updated_at'))}")
    if gave_up:
        at = str(s.get("failed_at") or "")
        at = f" at {at[:10]} {at[11:19]}Z" if len(at) >= 19 else ""
        said = (f"its start ended «{s['failed']}»{at} — may have been delivered, never started again: look for its session"
                if s.get("maybe") else f"dropped from the line: {s['failed']}{at}, never started — nothing was sent")
        out(f"  start       {said}")
        if s.get("error"):
            out(f"              {dim(one_line(s['error'], 120))}")
    q = s.get("question") or {}
    if q:                                  # what it asks, read off its page (bina-claude, DGO-3597)
        out(f"  question    {one_line(q.get('question') or '', 120)}")
        for o in q.get("options") or []:
            out(f"    {'▸' if o.get('chosen') else '·'} {o.get('label')}{dim(' — ' + one_line(o['description'], 80)) if o.get('description') else ''}")
    out(f"  turns       {s['turns'] if s.get('turns') is not None else '—'}    queued messages {s.get('queue', 0)}")
    if s.get("preset") or s.get("permissions"):
        out(f"  preset      {s.get('preset') or '—'}    permissions {s.get('permissions') or '—'}")
    m = s.get("model") or {}
    if m:
        out(f"  model       {m.get('provider')}/{m.get('model')}{'@' + m['reasoningEffort'] if m.get('reasoningEffort') else ''}")
    g = s.get("goal")
    if g:
        out(f"  goal        [{g.get('phase')}] {one_line(g.get('objective', ''), 120)}  ({g.get('rounds')}/{g.get('max_rounds')} rounds)")
    t = s.get("tokens") or {}
    if t:
        out(f"  tokens      in {t.get('uncachedInputTokens', 0):,} · out {t.get('outputTokens', 0):,} · cache read {t.get('cacheReadTokens', 0):,}")
    todos = s.get("todos") or []
    if todos:
        out("  todos")
        for td in todos[:20]:
            mark = {"completed": green("✓"), "in_progress": yellow("▸")}.get(td.get("status"), dim("·"))
            out(f"    {mark} {one_line(td.get('content', ''), 110)}")
    out(f"  cwd         {s.get('cwd') or '—'}")
    return 0


def counted(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def cmd_orphans(c: Client, a) -> int:
    """The checkout's uncommitted files whose last writing session is in no door any more (the Claude door's
    `/v1/orphans`): by session, with its item — what the desk found on 2026-12-18 only by searching transcripts by hand
    after an account switch (DGO-3642, DGO-3671)."""
    o = c.call("GET", "/v1/orphans")
    if a.json:
        jout(o); return 0
    rows = o.get("orphans") or []
    out(f"{bold(counted(len(rows), 'uncommitted file', 'uncommitted files'))} in {o.get('checkout') or '?'} whose writing "
        f"session left every door — of {o.get('changed', 0)} changed: {o.get('held', 0)} written by a session this door "
        f"holds, {o.get('unknown', 0)} by no session's file tool in the last {counted(o.get('days') or 0, 'day', 'days')}"
        + (f", {o['later']} changed after their last file-tool write (a shell, git, another app) or gone"
           if o.get("later") else ""))
    if not o.get("caught"):
        out(yellow(f"  the door is still reading its transcripts ({o.get('transcripts', 0)} so far): the list may be short"))
    by = {}
    for r in rows:
        by.setdefault(r.get("cli") or "?", []).append(r)
    for cli_id, files in by.items():                      # newest write first: the door sorts its rows so
        f = files[0]
        who = f.get("session") or f"transcript {cli_id}"
        acct = f"  account {str(f['account'])[:8]}" if f.get("account") else ""
        out(f"\n{cyan(f.get('item') or 'no item')}  {who}  {bold(one_line(f.get('title') or '(untitled)', 60))}"
            f"{dim(acct + '  last write ' + when(f.get('at')))}")
        for x in files:
            out(f"  {x.get('status') or '??':>2} {x.get('path')}")
    if rows:
        out(dim("\nGive each to its item (a note there for whoever carries it next) or commit it on its item; "
                "never revert it blind."))
    return 0


def _upload_all(c: Client, sid: str, files: list) -> list:
    refs = []
    for f in files or []:
        p = Path(f).expanduser()
        if not p.is_file():
            raise AgentError(f"no such file: {f}", 2)
        r = c.upload(sid, p)
        refs.append({"attachment": r["attachment"], "receipt": r.get("receipt")})
        if not getattr(c, "quiet", False):
            out(dim(f"  ↑ {p.name} ({p.stat().st_size:,} bytes)"))
    return refs


def _through_line(c: Client, sent, sid: str, follow: bool) -> Optional[str]:
    """A provider at its cap of running turns (bina-claude: BINA_CLAUDE_MAX_TURNS, DGO-2126) answers a message with
    `queued`, its place in the line, the line's id for it (`qid`) and a note: the note is said (stderr). A follower
    waits — asking every 3 s — until the line has sent it: a promise (`pending-…`) answers with its session's own id;
    a session's summary stops listing the message's id in its `line`. None: the line will not send it — its session is
    gone (nothing was sent), or it may have been delivered (never send it again blind); its summary says which."""
    if not (isinstance(sent, dict) and sent.get("queued")):
        return sid
    print(yellow(sent.get("note") or f"queued: #{sent.get('queue')} in line"), file=sys.stderr)
    if not follow:
        return sid
    pending = str(sid).startswith("pending-")
    qid = sent.get("qid")
    if not pending and not qid:
        return sid                                     # a provider that names no id: its stream is the answer
    try:
        while True:
            time.sleep(3)
            s = c.call("GET", f"/v1/sessions/{sid}")
            if not isinstance(s, dict):
                continue
            if pending:
                if s.get("failed"):
                    print(red(f"the line could not start it ({s['failed']}) — " +
                              ("it may have been delivered: look at the app before sending it again"
                               if s.get("maybe", True) else "nothing was sent")), file=sys.stderr)
                    return None
                if s.get("id") and s.get("id") != sid:
                    sid, pending = s["id"], False      # started: a later message of ours may still wait in its line
                    if not qid:
                        return sid
                continue
            if qid in (s.get("line") or []):
                continue
            gave_up = next((f for f in (s.get("line_failed") or []) if isinstance(f, dict) and f.get("qid") == qid), None)
            if gave_up:
                print(red(f"the line could not send it ({gave_up.get('code')}) — " +
                          ("it may have been delivered: look at the app before sending it again" if gave_up.get("maybe")
                           else "nothing was sent")), file=sys.stderr)
                return None
            return sid
    except KeyboardInterrupt:
        print(dim(f"detached — it stays in line and goes by itself (dgo azaria show {sid} says where it is)"), file=sys.stderr)
        raise


def model_spec(spec: str, flag: str) -> dict:
    """`provider/model[@effort]` — the one spelling of `model --set` and `new`/`do --model` → {provider, model, effort?}."""
    effort = None
    if "@" in spec:
        spec, effort = spec.rsplit("@", 1)
    if "/" not in spec:
        raise AgentError(f"{flag} takes provider/model[@effort]", 2)
    prov, model = spec.split("/", 1)
    return {"provider": prov, "model": model, **({"effort": effort} if effort else {})}


def _open(c: Client, body: dict, spec) -> dict:
    """POST /v1/sessions, on the model `--model` names (DGO-3700) — none: the door's, which is the office's model. The
    Claude door takes it in the same call (its first message starts the session on it); a door whose session exists at
    once (the harness) has it selected before the first message. A model the door's catalog does not list is refused
    here: a door drops a model it does not know, and the session would open on another in silence."""
    want = model_spec(spec, "--model") if spec else {}
    app_ids = harness_ids = set()
    if want:
        try:
            doc = c.call("GET", "/v1/models") or {}
        except AgentError:
            doc = {}                               # not read: the door decides
        app_ids = {m.get("id") for m in doc.get("models") or [] if isinstance(m, dict)} - {None}
        harness_ids = {m.get("id") for g in doc.get("groups") or [] if isinstance(g, dict)
                       for m in g.get("models") or [] if isinstance(m, dict)} - {None}
        if (app_ids or harness_ids) and want["model"] not in app_ids | harness_ids:
            raise AgentError(f"{want['model']!r} is not a model of this door (`dgo azaria models` lists them)", 2)
        if want["model"] in harness_ids - app_ids:
            # a harness's model is said with its engine: a door whose default engine is the Claude app opened the
            # session there, on a model that app does not have, and its first turn ended «model_not_found» (DGO-4396)
            body = {"engine": "azaria"} | body
    # A session the office opens starts on bypassPermissions and never waits at the app's permission prompt
    # (DGO-3863; the owner, msg 6397: «חייב להתחיל תמיד על bypass permissions ושאף פעם לא יצתרכו להכנס לקלוד»).
    # A door whose screen cannot set a mode keeps the app's own record for the folder (desktop/drive
    # folder_mode_ensure). DGO_AGENT_MODE="" asks none.
    mode = os.environ.get("DGO_AGENT_MODE", "bypassPermissions")
    r = c.call("POST", "/v1/sessions", body | want | ({"mode": mode} if mode else {}))
    if want and str(r.get("id") or "").startswith("pending-"):
        # a promise: the Claude app opens it at its first message, and drops a model it does not have — a harness's, on a
        # door whose engine is the Claude app (the reader). Refused here: nothing was sent
        if app_ids and want["model"] not in app_ids:
            raise AgentError(f"this door opens the session in the Claude app, which has no {want['model']!r} — "
                             "nothing was sent", 2)
    elif want:
        c.call("POST", f"/v1/sessions/{r['id']}/model", want)
    return r


def cmd_new(c: Client, a) -> int:
    text = text_arg(a.text)
    body = {"cwd": a.cwd} if a.cwd else {}
    if a.title:
        body["title"] = a.title
    if a.preset:
        body["preset"] = a.preset
    if getattr(a, "engine", None):
        body["engine"] = a.engine
    r = _open(c, body, a.model)
    sid = r["id"]
    files = _upload_all(c, sid, a.file)
    first = {"text": text, "files": files}
    # --lane owner: the door's owner lane (bina-claude server.mjs `ownerOf`) never waits behind workers' turns for the
    # cap — the office's own run manager opens in it, as the owner's word started that run (DGO-3703)
    if getattr(a, "lane", None):
        first["lane"] = a.lane
    sent = c.call("POST", f"/v1/sessions/{sid}/messages", first)
    # A provider whose sessions only exist once they have a message (bina-claude: the desktop app's
    # sessions, DGO-1298) answers the first one with the session's real id.
    sid = (sent.get("id") if isinstance(sent, dict) else None) or sid
    if a.json:
        jout({"id": sid, "preset": r.get("preset")} | ({"queued": True, "queue": sent.get("queue")} if isinstance(sent, dict) and sent.get("queued") else {}))
    else:
        out(sid)
    sid = _through_line(c, sent, sid, a.follow)
    if sid is None:
        return 3
    return _follow(c, sid, until_idle=True, thinking=a.thinking, verbose=a.verbose) if a.follow else 0


def cmd_send(c: Client, a) -> int:
    text = text_arg(a.text)
    sid = sid_of(c, a.id)
    files = _upload_all(c, sid, a.file)
    sent = c.call("POST", f"/v1/sessions/{sid}/messages", {"text": text, "steer": bool(a.steer), "files": files})
    if not a.follow:
        out(f"{'steered into' if a.steer else 'queued for'} {sid}")
    if _through_line(c, sent, sid, a.follow) is None:
        return 3
    return _follow(c, sid, until_idle=True, thinking=a.thinking, verbose=a.verbose) if a.follow else 0


def _follow(c: Client, sid: str, until_idle: bool = False, history: int = 0, thinking: bool = False, verbose: bool = False,
            raw: bool = False, since: int = -1, cancel_on_interrupt: bool = False, as_json: bool = False) -> int:
    path = f"/v1/sessions/{sid}/events?history={history}&since={since}" + ("&raw=1" if raw else "")
    r = Renderer(show_thinking=thinking, verbose=verbose)
    saw_turn = False
    try:
        for m in c.events(path):
            if as_json:
                out(json.dumps({"event": m["event"], "id": m["id"], "data": m["data"]}, ensure_ascii=False))
                if until_idle and m["event"] == "turn.end":
                    return 0
                continue
            r.event(m["event"], m["data"])
            if m["event"] == "turn.start":
                saw_turn = True
            if until_idle and m["event"] == "turn.end" and saw_turn:
                r.stop()
                return 0
            if m["event"] in ("end", "error"):
                r.stop()
                return 0 if m["event"] == "end" else 1
    except KeyboardInterrupt:
        r.stop()
        if cancel_on_interrupt:
            c.call("POST", f"/v1/sessions/{sid}/cancel", {})
            out(yellow("cancelled the running turn"))
            return 130
        out(dim("detached — the session keeps running (dgo azaria follow to re-attach; --cancel-on-interrupt to stop it)"))
        return 130
    finally:
        r.stop()
    return 0


def cmd_follow(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    return _follow(c, sid, until_idle=a.until_idle, history=a.history, thinking=a.thinking, verbose=a.verbose,
                   raw=a.raw, since=a.since, cancel_on_interrupt=a.cancel_on_interrupt, as_json=a.json)


def cmd_log(c: Client, a) -> int:
    """Recent history = the opening snapshot of the live stream (the harness pages a log only
    against a cursor its follow frame hands out, so the stream is the one source that is always
    consistent); the stream is closed as soon as the snapshot has been rendered."""
    sid = sid_of(c, a.id)
    ren = Renderer(show_thinking=a.thinking, verbose=a.verbose)
    got = []
    for m in c.events(f"/v1/sessions/{sid}/events?history={a.n}"):
        if m["event"] == "snapshot":
            got = (m["data"] or {}).get("events") or (m["data"] or {}).get("records") or []
            break
        if m["event"] in ("error", "end"):
            if m["event"] == "error":
                raise AgentError(str((m["data"] or {}).get("message") or "stream error"), 1)
            break
    if a.json:
        jout({"id": sid, "events": got}); return 0
    for e in got:
        ren.event(e.get("type", ""), e)
    ren.stop()
    return 0


def cmd_wait(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    end = time.time() + a.wait_for
    started = time.time()
    while True:
        s = c.session(sid, fresh=True)
        if not s.get("running"):
            break
        if time.time() > end:
            raise AgentError(f"{sid} still running after {a.wait_for:.0f}s", 3)
        if TTY and not a.quiet:
            sys.stdout.write(f"\r\033[2K{dim(f'running … {fmt_dur(time.time() - started)}')}")
            sys.stdout.flush()
        time.sleep(5)
    if TTY and not a.quiet:
        sys.stdout.write("\r\033[2K")
    r = c.call("GET", f"/v1/sessions/{sid}/messages?limit=6")
    last = next((e for e in reversed(r.get("events") or []) if e.get("type") == "assistant"), None)
    if a.json:
        jout({"id": sid, "running": False, "answer": last.get("text") if last else None})
    else:
        out(last.get("text") if last else dim("(no answer text)"))
    return 0


def cmd_watch(c: Client, a) -> int:
    board = {}

    def draw():
        if not TTY:
            return
        sys.stdout.write("\033[H\033[2J")
        out(bold(f"office agent — {len(board)} sessions   ") + dim(time.strftime("%H:%M:%S")))
        for s in sorted(board.values(), key=lambda x: (not x.get("running"), x.get("updated_at") or ""), reverse=False):
            goal = s.get("goal") or {}
            turns = dim(f"{s['turns']} turns") if s.get("turns") is not None else ""
            queue = yellow(f"  ✉{s['queue']}") if s.get("queue") else ""
            phase = dim(f"  ◎ {goal.get('phase')}") if goal else ""
            out(f"{cyan(s['id'][:20])}  {state_of(s):<18} {bold(one_line(s.get('title') or '(untitled)', 50)):<52} {turns}{queue}{phase}")
        out(dim("\nCtrl-C to leave"))

    try:
        for m in c.events("/v1/watch"):
            ev, d = m["event"], m["data"] or {}
            if a.json:
                out(json.dumps({"event": ev, "data": d}, ensure_ascii=False)); continue
            if ev == "baseline":
                board.clear()
                for s in d.get("sessions") or []:
                    if not s.get("blank"):
                        board[s["id"]] = s
                draw()
            elif ev == "update" and d.get("id") in board:
                s = board[d["id"]]
                key, val = d.get("key"), d.get("value")
                if key == "title":
                    s["title"] = val
                elif key == "goal":
                    g = (val or {}).get("goal") or {}
                    s["goal"] = {"objective": g.get("objective"), "phase": g.get("phase"), "rounds": (val or {}).get("roundsStarted"), "max_rounds": g.get("maxGoalRounds")} if g else None
                elif key == "sessionStats":
                    s["turns"] = (val or {}).get("turns")
                elif key == "turnOutline":
                    s["turns"] = len(val or [])
                elif key == "sessionListMetadata":
                    s["blank"] = bool((val or {}).get("blank"))
                s["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                draw()
            elif ev == "queue" and d.get("id") in board:
                board[d["id"]]["queue"] = len(d.get("items") or []); draw()
            elif ev == "jobs" and d.get("id") in board:
                board[d["id"]]["running"] = any(j.get("status") == "running" for j in d.get("jobs") or []) or board[d["id"]].get("running")
                draw()
            elif ev == "error":
                raise AgentError(f"{d.get('code')}: {d.get('message')}", 1)
    except KeyboardInterrupt:
        if TTY:
            out("")
        return 130
    return 0


def cmd_cancel(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    c.call("POST", f"/v1/sessions/{sid}/cancel", {})
    out(f"cancel requested for {sid}"); return 0


def cmd_rename(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    r = c.call("POST", f"/v1/sessions/{sid}/rename", {"title": " ".join(a.title)})
    out(f"{sid}: {r['title']}"); return 0


def cmd_archive(c: Client, a) -> int:
    """`archive` / `unarchive` (DGO-1250): the harness's own archive, and what it holds afterwards. An adapter
    from before this verb answers «no route» (404) by name."""
    sid = sid_of(c, a.id)
    verb = "unarchive" if a.unarchive else "archive"
    r = c.call("POST", f"/v1/sessions/{sid}/{verb}", {})
    ok = bool(r.get("archived")) != bool(a.unarchive)   # the end state the verb asked for
    if getattr(a, "json", False):
        out(json.dumps(r, ensure_ascii=False))
    else:
        out(f"{sid}: {'archived' if r.get('archived') else 'not archived'} ({len(r.get('archived_ids') or [])} in the archive)")
    return 0 if ok else 1


def cmd_delete(c: Client, a) -> int:
    """`delete` (DGO-4614): its files, for good. Only one already in the archive, and only with --yes: nothing brings it back."""
    sid = sid_of(c, a.id)
    if not a.yes:
        out(f"{sid}: not deleted. Nothing brings a deleted conversation back; say it with --yes"); return 2
    r = c.call("DELETE", f"/v1/sessions/{sid}")
    if getattr(a, "json", False):
        out(json.dumps(r, ensure_ascii=False)); return 0
    gone, waits = r.get("deleted") or [], r.get("waiting") or []
    out(f"{sid}: {len(gone)} deleted" + (f"; {len(waits)} still open in the harness, shown no more, and deleted once it is closed" if waits else ""))
    return 0


def cmd_fork(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    r = c.call("POST", f"/v1/sessions/{sid}/fork", {"at_seq": a.at_seq} if a.at_seq is not None else {})
    out(r["id"] if not a.json else json.dumps(r)); return 0


def cmd_cmd(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    line = " ".join(a.line)
    if not line.startswith("/"):
        line = "/" + line
    receipts = [r["receipt"] for r in _upload_all(c, sid, a.file) if r.get("receipt")]
    r = c.call("POST", f"/v1/sessions/{sid}/command", {"line": line, "receipts": receipts})
    if a.json:
        jout(r)
    else:
        res = r.get("result")
        out(dim("ok") if res is None else (res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, indent=2)))
    return 0


def cmd_commands(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    r = c.call("GET", f"/v1/sessions/{sid}/commands")
    if a.json:
        jout(r); return 0
    for x in r.get("commands") or []:
        hint = (x.get("input") or {}).get("hint")
        out(f"  {bold('/' + x['name']):<28} {x.get('description', '')}{dim('  ' + hint) if hint else ''}")
    return 0


def cmd_goal(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    act = a.action or "get"
    if act == "get":
        r = c.call("GET", f"/v1/sessions/{sid}/goal")
    elif act == "set":
        if not a.objective:
            raise AgentError("goal set needs the objective text", 2)
        r = c.call("POST", f"/v1/sessions/{sid}/goal", {"objective": " ".join(a.objective), **({"max_rounds": a.rounds} if a.rounds else {})})
    else:
        r = c.call("POST", f"/v1/sessions/{sid}/goal/{act}", {})
    if a.json:
        jout(r); return 0
    g = r.get("goal")
    if not g:
        out(dim("no goal")); return 0
    out(f"[{g.get('phase')}] {g.get('objective')}  ({g.get('roundsStarted', g.get('rounds', 0))}/{g.get('maxGoalRounds', g.get('max_rounds', '?'))} rounds)")
    if g.get("blockedReason"):
        out(yellow(f"  blocked: {g['blockedReason'].get('message')}"))
    return 0


def cmd_model(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    if a.set:
        want = model_spec(a.set, "--set")
        prov, model, effort = want["provider"], want["model"], want.get("effort")
        # The harness's selection also rewrites the office's default model; a current adapter keeps the harness from
        # saving it unless --default (DGO-3645), and says what the harness names after. An older adapter put back only
        # the file («restored») or said nothing, so the default is read here before and after as well (DGO-1731).
        was = _office_default(c)
        r = c.call("POST", f"/v1/sessions/{sid}/model", {"provider": prov, "model": model,
                                                          **({"effort": effort} if effort else {}),
                                                          **({"default": True} if a.default else {})})
        # Claude's door named no provider in this answer until DGO-3976: the model was set, and this line raised over it
        out(f"{sid}: {r.get('provider') or prov}/{r.get('model') or model}{'@' + r['effort'] if r.get('effort') else ''}")
        said, why, od = r.get("default"), r.get("why"), r.get("office_default")
        now = f"{od.get('provider')}/{od.get('model')}" if isinstance(od, dict) and od.get("provider") else _office_default(c)
        if said in ("kept", "restored") and was is not None and now is not None and now != was:
            # the door's word against its own reading — examplen's said «kept» beside the new model, and the office's
            # new sessions started on it (DGO-3099): what is read wins
            out(yellow(f"  the office's default model moved too, {was} → {now}, though the agent door said «{said}» "
                       f"(new sessions start on it; --set {was} --default puts it back)"))
        elif said == "kept":
            out(dim(f"  the office's default model stays {now or was or '(none)'}"))
        elif said == "restored":
            out(dim(f"  the office's default model stays {now or was or '(none)'} (the harness moved it to this selection; put back)"))
        elif said == "changed" and why == "asked":
            out(f"  the office's default model is now {now or '(unread)'} too (--default)")
        elif said == "changed":
            out(yellow(f"  the office's default model is {now or '(unread)'} (was {was or '(unread)'}): {why}"))
        elif said == "unknown":
            out(yellow(f"  the office's default model could not be checked: {why}"))
        elif was is not None and now is not None and now != was:
            out(yellow(f"  this office's agent door is older: the office's default model moved too, {was} → {now} "
                       "(new sessions start on it; take dgo-stable there)"))
        return 0
    if a.default:
        raise AgentError("--default goes with --set provider/model[@effort]", 2)
    s = c.session(sid, fresh=True)
    m = s.get("model") or {}
    if a.json:
        jout(m); return 0
    out(f"{m.get('provider')}/{m.get('model')}{'@' + m['reasoningEffort'] if m.get('reasoningEffort') else ''}" if m else dim("default model"))
    return 0


def _office_default(c: Client):
    """The office's default model as provider/model, or None when it cannot be read."""
    try:
        d = (c.call("GET", "/v1/models") or {}).get("default") or {}
    except AgentError:
        return None
    return f"{d.get('provider')}/{d.get('model')}" if d.get("provider") and d.get("model") else None


def cmd_models(c: Client, a) -> int:
    r = c.call("GET", "/v1/models")
    if a.json:
        jout(r); return 0
    d = r.get("default") or {}
    out(f"default: {d.get('provider')}/{d.get('model')}")
    for g in r.get("groups") or []:
        out(bold(g.get("name", g.get("id"))))
        for m in g.get("models") or []:
            efforts = ",".join(e["id"] for e in (m.get("reasoning") or {}).get("efforts") or [])
            out(f"  {g.get('id')}/{m['id']:<32} {dim(m.get('name', ''))}{dim('  efforts: ' + efforts) if efforts else ''}")
    for f in r.get("failures") or []:
        out(red(f"  ✗ {f.get('id')}: {f.get('message')}"))
    return 0


def cmd_timeline(c: Client, a) -> int:
    """The agent's spans as «כל מקביל» draws them (GET /v1/timeline/spans, DGO-1250): the last --hours, the
    newest --tail of them, one line each — its state, how long, its row and its name."""
    # the route answers the newest `limit` (it sorts by start): in text mode the --tail shown is all it asks for
    limit = max(1, a.limit if a.json else min(a.limit, a.tail))
    q = f"?limit={limit}" + (f"&hours={a.hours}" if a.hours else "")
    r = c.call("GET", "/v1/timeline/spans" + q)
    if a.json:
        jout(r); return 0
    spans = (r.get("spans") if isinstance(r, dict) else r) or []
    for s in spans[-max(1, a.tail):]:
        if s.get("e") is None:
            took = "running"
        else:
            try:
                took = fmt_dur((float(s["e"]) - float(s.get("s") or 0)) / 1000)
            except (TypeError, ValueError):
                took = "?"
        name = s.get("title") or s.get("name") or s.get("label") or s.get("id") or ""
        out(f"  {str(s.get('status') or ''):<9} {took:>8}  {dim(str(s.get('svc') or ''))}  {name}")
    total = r.get("total") if isinstance(r, dict) else None
    out(dim(f"  {len(spans)} span(s) shown" + (f" of {total}" if total is not None else "")))
    return 0


FACES = ("default", "chat", "widget", "press", "group", "live")


def face_choice(words: list) -> dict:
    """`provider/model[@effort]` on the harness, `<claude app>/claude-…[@effort]` or a Claude app alone, or `default`."""
    spec = " ".join(words)
    if spec == "default":
        return {"follow": True}
    app, _, rest = spec.partition("/")
    if re.fullmatch(r"(bina-claude|claude-code)(-[A-Za-z0-9_.-]+)?", app):
        model, _, effort = rest.partition("@")
        return {"engine": "claude", "app": app, **({"model": model} if model else {}), **({"effort": effort} if effort else {})}
    return {"engine": "azaria", **model_spec(spec, "faces")}


def cmd_faces(c: Client, a) -> int:
    """The model of each face of Azaria (DGO-4344), as her settings show it; `faces <face> <choice>` sets one."""
    if a.choice:
        doc = c.call("PUT", "/v1/faces", {"face": a.face} | face_choice(a.choice))
    else:
        doc = c.call("GET", "/v1/faces")
    if a.face:
        doc = {a.face: doc.get(a.face)}
    if a.json:
        jout(doc); return 0
    for name, f in doc.items():
        if not f:
            out(f"{name:<8} {dim('not here')}"); continue
        said = "/".join(x for x in (f.get("app") or f.get("provider"), f.get("model")) if x)
        out(f"{name:<8} {said}{'@' + f['effort'] if f.get('effort') else ''}{dim('  (as the default)') if f.get('follow') else ''}")
    return 0


def cmd_presets(c: Client, a) -> int:
    r = c.call("GET", "/v1/presets")
    if a.json:
        jout(r); return 0
    for p in r.get("presets") or []:
        out(f"  {bold(p['id']):<24} {p.get('name') or ''}{' (default)' if p.get('isDefault') else ''}{dim('  ' + p['description']) if p.get('description') else ''}{red('  broken: ' + p['broken']) if p.get('broken') else ''}")
    return 0


def cmd_preset(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    r = c.call("POST", f"/v1/sessions/{sid}/preset", {"preset": a.preset})
    out(f"{sid}: preset {r['preset']}"); return 0


def cmd_upload(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    refs = _upload_all(c, sid, [a.file])
    jout(refs[0]) if a.json else out(f"receipt {refs[0].get('receipt')}  ({(refs[0]['attachment'] or {}).get('attachmentId')})")
    return 0


def cmd_subagents(c: Client, a) -> int:
    sid = sid_of(c, a.id)
    r = c.call("GET", f"/v1/sessions/{sid}/subagents")
    jout(r) if a.json else out(json.dumps(r.get("subagents"), ensure_ascii=False, indent=2))
    return 0


def cmd_search(c: Client, a) -> int:
    from urllib.parse import quote
    r = c.call("GET", f"/v1/search?q={quote(' '.join(a.query))}")
    if a.json:
        jout(r); return 0
    for it in r.get("items") or []:
        out(f"{cyan(str(it.get('sessionId', ''))[:20])}  {one_line(it.get('snippet') or it.get('title') or json.dumps(it, ensure_ascii=False), 120)}")
    return 0


# ── the agent's work items (the project tool's verb, one implementation) ────────
AGENT_NAMES = {"azaria": "azaria", "azarya": "azaria", "עזריה": "azaria", "bina": "azaria", "בינה": "azaria"}
DEFAULT_AGENT = "azaria"
TASK_REF = re.compile(r"^[A-Z][A-Z0-9]{1,9}-\d+$")


def cmd_tasks(c: Client, a) -> int:
    """`dgo agent tasks …` = `dgo project-pln tasks --as <agent> …`: the project tool owns the
    tasks and the one implementation of listing/moving them; this is the agent's view of it."""
    hook = REPO / "apps/project-pln/hooks/tasks"
    if not hook.exists():
        raise AgentError("the project tool has no `tasks` verb yet (work item DGO-8 — apps/project-pln/hooks/tasks); "
                         "until it lands: dgo project-pln plan dgo-dev, and the items at http://plane.localhost:8080/", 4)
    words = list(a.words or [])
    if not words:
        words = ["list"]
    cmd = [str(REPO / "dgo"), "project-pln", "tasks", *words]
    if "--as" not in words:
        cmd += ["--as", a.agent]
    # the project the agent's work lives in: the office's dev project unless told otherwise
    # (DGO_AGENT_PROJECT, or --project on the line); `show DGO-12` needs none
    if "--project" not in words and not any(TASK_REF.match(w.upper()) for w in words):
        cmd += ["--project", os.environ.get("DGO_AGENT_PROJECT") or os.environ.get("BBOX_AGENT_PROJECT") or "DGO"]   # until cli-108
    if a.json and "--json" not in words:
        cmd.append("--json")
    try:
        return subprocess.run(cmd).returncode
    except FileNotFoundError:
        raise AgentError("dgo is not runnable from here", 3)


def cmd_board(c: Client, a) -> int:
    """`dgo azaria board`: the board of Azaria as a product, read by the app's own verb (apps/azaria/hooks/board,
    DGO-4430) — every row from its source, now."""
    cmd = [str(REPO / "apps/azaria/hooks/board")]
    if a.aspect is not None:
        cmd += ["--aspect", str(a.aspect)]
    cmd += [flag for flag, on in (("--json", a.json), ("--record", a.record), ("--models", a.models)) if on]
    try:
        return subprocess.run(cmd).returncode
    except FileNotFoundError:
        raise AgentError("this checkout has no board (apps/azaria/hooks/board)", 3)


def cmd_contract(c: Client, a) -> int:
    """`dgo azaria contract`: one suite of agent.v1 against every provider that is up here, reading only, by the app's
    own verb (apps/azaria/hooks/contract, DGO-3360)."""
    try:
        return subprocess.run([str(REPO / "apps/azaria/hooks/contract"), *a.apps, *(["--json"] if a.json else [])]).returncode
    except FileNotFoundError:
        raise AgentError("this checkout has no contract suite (apps/azaria/hooks/contract)", 3)


def cmd_costs(c: Client, a) -> int:
    """`dgo azaria costs`: what the conversations spent between two times, by the app's own verb (apps/azaria/hooks/costs,
    DGO-3507). The verb was there and this command refused it: «azaria» is this CLI's name, so no hook of hers is reached
    unless it is named here (DGO-3360). Unsaid, the window is the last seven days."""
    since = a.since or time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(time.time() - 7 * 86400))
    cmd = [str(REPO / "apps/azaria/hooks/costs"), "--since", since, "--top", str(a.top)]
    cmd += (["--until", a.until] if a.until else []) + (["--json"] if a.json else [])
    try:
        return subprocess.run(cmd).returncode
    except FileNotFoundError:
        raise AgentError("this checkout has no costs verb (apps/azaria/hooks/costs)", 3)


def cmd_do(c: Client, a) -> int:
    """Hand the agent a work item. The message is the convention the plane-tasks skill teaches him:
    `complete task @project-pln/<REF>` — he reads the item, works, and moves it to done himself."""
    ref = a.ref.upper()
    if not TASK_REF.match(ref):
        raise AgentError(f"{a.ref!r} is not a work item reference (like DGO-12)", 2)
    text = f"complete task @project-pln/{ref}"
    if a.text:
        text += "\n" + " ".join(a.text)
    if a.session:
        if a.model:
            raise AgentError("--model is for a new session (a going one: dgo azaria model <id> --set …)", 2)
        sid = sid_of(c, a.session)
        sent = c.call("POST", f"/v1/sessions/{sid}/messages", {"text": text, "steer": False, "files": []})
        if not a.json:
            out(f"queued for {sid}: {text.splitlines()[0]}")
    else:
        r = _open(c, {"title": ref} | ({"preset": a.preset} if a.preset else {}), a.model)
        sid = r["id"]
        sent = c.call("POST", f"/v1/sessions/{sid}/messages", {"text": text, "files": []})
        sid = (sent.get("id") if isinstance(sent, dict) else None) or sid
        if not a.json:
            out(f"{sid}  ← {text.splitlines()[0]}")
    if a.json:
        jout({"id": sid, "ref": ref, "text": text} | ({"queued": True, "queue": sent.get("queue")} if isinstance(sent, dict) and sent.get("queued") else {}))
    sid = _through_line(c, sent, sid, a.follow)
    if sid is None:
        return 3
    return _follow(c, sid, until_idle=True, thinking=a.thinking, verbose=a.verbose) if a.follow else 0


def cmd_login(c: Client, a) -> int:
    r = c.login(force=a.force)
    jout(r) if a.json else out(f"logged in to {r['provider']} at {r['url']}  (token cached in {r['config']})")
    return 0


def cmd_whoami(c: Client, a) -> int:
    prov = c.provider_cache or provider(c.office)
    info = {"url": c.url, "provider": prov["app"], "token": "present" if c.token else "none", "token_source": c.token_source, "config": str(CONFIG_PATH)}
    if c.office:
        info["office"] = c.office
    if prov.get("served_by"):
        info["served_by"] = prov["served_by"]
    jout(info) if a.json else out("\n".join(f"{k:<13} {v}" for k, v in info.items()))
    return 0


def cmd_doctor(c: Client, a) -> int:
    """Every hop from this terminal to the harness, with a number on it."""
    rows = []

    def row(name, ok, ms, note=""):
        rows.append((name, ok, ms, note))
        if not a.json:
            mark = green("ok ") if ok else red("BAD")
            out(f"  {mark} {name:<34} {dim(f'{ms:>7.0f} ms') if ms is not None else '':>12}  {note}")

    if not a.json:
        out(bold("dgo azaria — connection trace"))
    t = time.time()
    try:
        prov = c.provider_cache or provider(c.office)
        row("provider manifest", True, (time.time() - t) * 1000, f"{prov['app']} → {prov['service']}:{prov['port']}"
            + (f" (office {c.office})" if c.office else ""))
    except AgentError as e:
        row("provider manifest", False, None, e.message); prov = None
    row("token", bool(c.token), 0, f"source: {c.token_source}" + ("" if c.token else " — run: dgo azaria login"))
    host, port = c.url.split("://", 1)[1].split("/")[0].rsplit(":", 1) if ":" in c.url.split("://", 1)[1] else (c.url.split("://", 1)[1], "80")
    t = time.time()
    try:
        with socket.create_connection((host, int(port)), timeout=5):
            row(f"tcp {host}:{port}", True, (time.time() - t) * 1000)
        tcp_ok = True
    except OSError as e:
        row(f"tcp {host}:{port}", False, (time.time() - t) * 1000, f"{e} — the provider is not published on this host's loopback")
        tcp_ok = False
    h = {}
    if tcp_ok:
        t = time.time()
        try:
            h = c.health()
            row("GET /v1/health (adapter)", bool(h.get("ok")), (time.time() - t) * 1000,
                f"adapter up {fmt_dur(h.get('uptime_s', 0))}, harness {h.get('harness')} in {h.get('harness_ms')} ms, stream {'yes' if h.get('stream') else 'NO'}" if h.get("harness") else h.get("error", ""))
        except AgentError as e:
            row("GET /v1/health (adapter)", False, (time.time() - t) * 1000, e.message)
        if c.token:
            t = time.time()
            try:
                hd = c.call("GET", "/v1/health?deep=1", timeout=a.timeout or 240)
                row("session list (harness, deep)", bool(hd.get("ok")), (time.time() - t) * 1000, f"{hd.get('sessions', '?')} sessions, list {hd.get('list_ms', '?')} ms" if hd.get("sessions") is not None else hd.get("list_error", ""))
            except AgentError as e:
                row("session list (harness, deep)", False, (time.time() - t) * 1000, e.message)
            t = time.time()
            try:
                c.call("GET", "/v1/sessions", timeout=a.timeout or 240)
                row("GET /v1/sessions (cached)", True, (time.time() - t) * 1000)
            except AgentError as e:
                row("GET /v1/sessions (cached)", False, (time.time() - t) * 1000, e.message)
    if not tcp_ok and prov:
        if sys.platform == "darwin" and not (os.environ.get("DGO_IN_GUEST") or os.environ.get("BBOX_IN_GUEST")):
            t = time.time()
            try:
                st = subprocess.run(["bash", str(REPO / "packaging/macos/engine.sh"), "status"], capture_output=True, text=True, timeout=60).stdout.strip()
                row("macOS engine", st == "Running", (time.time() - t) * 1000, st or "not created")
            except (OSError, subprocess.TimeoutExpired) as e:
                row("macOS engine", False, None, str(e))
        out(yellow(f"  → the {prov['app']} container must publish {port} on the docker host's loopback (docker-compose.yml `ports`);"
                   f" a container created before that line needs one recreate: dgo run {prov['app']}"))
    if a.json:
        jout([{"hop": n, "ok": o, "ms": m, "note": x} for n, o, m, x in rows])
    return 0 if all(o for _, o, _, _ in rows) else 1


# ── argument parsing ────────────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="dgo azaria", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--url", help="provider URL (default: cached, else http://127.0.0.1:3081)")
    ap.add_argument("--token", help="action token (default: cached; obtained through the engine on first use)")
    ap.add_argument("--office", help="a LINKED office: talk to ITS agent over the link "
                                     "(e.g. --office macbook list) — resolves through this office's "
                                     "`remote:`/`serve:` block, token from the vault")
    ap.add_argument("--app", help="another agent app of THIS office, by id (e.g. --app bina-claude list): "
                                  "any app whose capability speaks agent.v1")
    ap.add_argument("--timeout", type=float, default=None, help="seconds per call (default 240)")
    ap.add_argument("-q", "--quiet", action="store_true")
    # the global flags are accepted after the verb too (`dgo agent list --json`): each subparser
    # carries copies whose default is SUPPRESS, so an unset copy never overwrites the global value
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    common.add_argument("-q", "--quiet", action="store_true", default=argparse.SUPPRESS)
    common.add_argument("--office", default=argparse.SUPPRESS)
    common.add_argument("--app", default=argparse.SUPPRESS)
    common.add_argument("--timeout", type=float, default=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", parser_class=lambda **kw: argparse.ArgumentParser(parents=[common], **kw))

    def sid(p):
        p.add_argument("id", help="session id or unique prefix")

    p = sub.add_parser("list", aliases=["ls"], help="the sessions"); p.add_argument("--all", action="store_true", help="include blank sessions"); p.add_argument("--fresh", action="store_true"); p.add_argument("--everything", action="store_true", help="every conversation Azaria's app lists under «הכל»: Azaria's and each Claude app's, marked by engine (DGO-3676)"); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("show", help="one session's summary"); sid(p); p.set_defaults(fn=cmd_show)
    p = sub.add_parser("orphans", help="uncommitted files whose writing session left every door, with its item "
                                       "(the Claude door's; DGO-3671)")
    p.set_defaults(fn=cmd_orphans, door_app="bina-claude")
    for name, aliases in (("new", ["ask", "create"]),):
        p = sub.add_parser(name, aliases=aliases, help="a new session, first message sent")
        p.add_argument("-t", "--title"); p.add_argument("-p", "--preset"); p.add_argument("--cwd")
        p.add_argument("--model", help="provider/model[@effort] — else the office's model (DGO-3700)")
        p.add_argument("--engine", choices=["azaria", "claude"],
                       help="who runs it: Azaria's own harness, or a Claude app — else the DGO's default (DGO-4344)")
        p.add_argument("--lane", choices=["owner", "group"],
                       help="the door's lane for the first turn: owner/group never wait behind workers' turns (DGO-3703)")
        p.add_argument("-f", "--file", action="append", default=[], help="attach a file (repeatable)")
        p.add_argument("-F", "--follow", action="store_true", help="stay attached until the turn ends")
        p.add_argument("--thinking", action="store_true"); p.add_argument("-v", "--verbose", action="store_true")
        p.add_argument("text", nargs="*"); p.set_defaults(fn=cmd_new)
    p = sub.add_parser("send", help="queue a message into a session (or --steer into the running turn)"); sid(p)
    p.add_argument("--steer", action="store_true"); p.add_argument("-f", "--file", action="append", default=[])
    p.add_argument("-F", "--follow", action="store_true"); p.add_argument("--thinking", action="store_true"); p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("text", nargs="*"); p.set_defaults(fn=cmd_send)
    p = sub.add_parser("follow", aliases=["attach", "tail"], help="live view of a session"); sid(p)
    p.add_argument("--history", type=int, default=0, help="replay the last N messages first")
    p.add_argument("--since", type=int, default=-1, help="only events after this seq")
    p.add_argument("--until-idle", action="store_true", help="exit when the running turn ends")
    p.add_argument("--thinking", action="store_true", help="show the model's reasoning"); p.add_argument("-v", "--verbose", action="store_true", help="show tool output, not just its first line")
    p.add_argument("--raw", action="store_true", help="the harness's own events, untranslated"); p.add_argument("--cancel-on-interrupt", action="store_true")
    p.set_defaults(fn=cmd_follow)
    p = sub.add_parser("watch", help="every session live, one screen"); p.set_defaults(fn=cmd_watch)
    p = sub.add_parser("log", aliases=["history"], help="recent turns of a session"); sid(p); p.add_argument("-n", type=int, default=20); p.add_argument("--thinking", action="store_true"); p.add_argument("-v", "--verbose", action="store_true"); p.set_defaults(fn=cmd_log)
    p = sub.add_parser("wait", help="block until the running turn ends, print the answer"); sid(p); p.add_argument("--for", dest="wait_for", type=float, default=3600, help="give up after S seconds (default 3600)"); p.set_defaults(fn=cmd_wait)
    p = sub.add_parser("cancel", aliases=["stop"], help="interrupt the running turn"); sid(p); p.set_defaults(fn=cmd_cancel)
    p = sub.add_parser("rename", help="set the title"); sid(p); p.add_argument("title", nargs="+"); p.set_defaults(fn=cmd_rename)
    p = sub.add_parser("archive", help="move it to the harness's archive (idempotent; `unarchive` brings it back)")
    sid(p); p.set_defaults(fn=cmd_archive, unarchive=False)
    p = sub.add_parser("unarchive", help="bring it back from the archive")
    sid(p); p.set_defaults(fn=cmd_archive, unarchive=True)
    p = sub.add_parser("delete", help="delete an archived conversation's files for good, with its helpers' (needs --yes)")
    sid(p); p.add_argument("--yes", action="store_true"); p.set_defaults(fn=cmd_delete)
    p = sub.add_parser("fork", help="fork a session"); sid(p); p.add_argument("--at-seq", type=int, default=None); p.set_defaults(fn=cmd_fork)
    p = sub.add_parser("cmd", aliases=["slash"], help="run a slash command in a session"); sid(p); p.add_argument("-f", "--file", action="append", default=[]); p.add_argument("line", nargs="+"); p.set_defaults(fn=cmd_cmd)
    p = sub.add_parser("commands", help="the slash commands a session offers"); sid(p); p.set_defaults(fn=cmd_commands)
    p = sub.add_parser("goal", help="a session's goal"); sid(p); p.add_argument("action", nargs="?", choices=["get", "set", "pause", "resume", "clear", "complete"]); p.add_argument("--rounds", type=int); p.add_argument("objective", nargs="*"); p.set_defaults(fn=cmd_goal)
    p = sub.add_parser("model", help="a session's model (--set provider/model[@effort]; --default makes it the office's too)"); sid(p)
    p.add_argument("--set"); p.add_argument("--default", action="store_true", help="with --set: the office's default model too"); p.set_defaults(fn=cmd_model)
    p = sub.add_parser("models", help="the model catalog"); p.set_defaults(fn=cmd_models)
    p = sub.add_parser("faces", help="the model of each face of Azaria: default, chat, widget, press, group, live; "
                                     "`faces live claude-code/claude-opus-5-6@xhigh`, `faces widget default`")
    p.add_argument("face", nargs="?", choices=FACES); p.add_argument("choice", nargs="*", help="provider/model[@effort] | <claude app>[/model[@effort]] | default")
    p.set_defaults(fn=cmd_faces)
    p = sub.add_parser("presets", help="the agent presets"); p.set_defaults(fn=cmd_presets)
    p = sub.add_parser("timeline", help="the agent's spans, as «כל מקביל» draws them (DGO-1250)")
    p.add_argument("--hours", type=float, default=0, help="the last H hours (0: the route's own default window)")
    p.add_argument("--limit", type=int, default=20000, help="with --json: how many spans to ask for")
    p.add_argument("--tail", type=int, default=30); p.set_defaults(fn=cmd_timeline)
    p = sub.add_parser("preset", help="switch a session's agent preset"); sid(p); p.add_argument("preset"); p.set_defaults(fn=cmd_preset)
    p = sub.add_parser("upload", help="upload a file into a session (returns a receipt)"); sid(p); p.add_argument("file"); p.set_defaults(fn=cmd_upload)
    p = sub.add_parser("subagents", help="a session's subagents"); sid(p); p.set_defaults(fn=cmd_subagents)
    p = sub.add_parser("search", help="search sessions"); p.add_argument("query", nargs="+"); p.set_defaults(fn=cmd_search)
    p = sub.add_parser("tasks", help="the agent's work items in the project tool (list|show|start|done|comment|take …)")
    p.add_argument("--agent", default=DEFAULT_AGENT, help=argparse.SUPPRESS); p.add_argument("words", nargs=argparse.REMAINDER); p.set_defaults(fn=cmd_tasks)
    p = sub.add_parser("board", help="the board of Azaria as a product: every row read from its source now, by aspect")
    p.add_argument("--aspect", type=int, help="one aspect, by its number")
    p.add_argument("--record", action="store_true", help="keep the reading; a row that stopped being green is notified")
    p.add_argument("--models", action="store_true", help="how each model does in the group, this week beside the one before")
    p.set_defaults(fn=cmd_board)
    p = sub.add_parser("contract", help="the same suite of agent.v1 against every provider that is up here (reads only)")
    p.add_argument("apps", nargs="*", metavar="app", help="only these: azaria, bina-claude, claude-code"); p.set_defaults(fn=cmd_contract)
    p = sub.add_parser("costs", help="what the conversations of her own engine spent, the last 7 days or between two times")
    p.add_argument("--since", help="an ISO time, like 2026-12-15T13:47Z"); p.add_argument("--until", help="an ISO time; now when unsaid")
    p.add_argument("--top", type=int, default=12, help="how many conversations to name"); p.set_defaults(fn=cmd_costs)
    p = sub.add_parser("do", help="hand the agent a work item: complete task @project-pln/<REF>")
    p.add_argument("ref", help="the work item, like DGO-12"); p.add_argument("-s", "--session", help="into this session instead of a new one")
    p.add_argument("-p", "--preset"); p.add_argument("-F", "--follow", action="store_true"); p.add_argument("--thinking", action="store_true"); p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--model", help="provider/model[@effort] — else the office's model (DGO-3700)")
    p.add_argument("text", nargs="*", help="more words for him"); p.set_defaults(fn=cmd_do)
    p = sub.add_parser("login", help="obtain and cache the action token"); p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_login)
    p = sub.add_parser("whoami", help="where this CLI points"); p.set_defaults(fn=cmd_whoami)
    p = sub.add_parser("doctor", help="trace every hop with timings"); p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("health", help="the provider's health"); p.set_defaults(fn=lambda c, a: (jout(c.health(deep=True)), 0)[1])
    return ap


def old_name_notice(argv: list) -> None:
    """One stderr line for whoever typed `agent`: that is how a session learns the name it is taught nowhere else now
    (DGO-3965). `./dgo` says which word was typed. Never beside --json or -q, whose reader may take both streams, and
    never on an office another one is running this on (over_computer: the person there typed the right word)."""
    word, off = os.environ.pop("DGO_AGENT_WORD", ""), os.environ.pop("DGO_AGENT_NOTICE", "") == "off"
    if word == "agent" and not off and not {"--json", "-q", "--quiet"} & set(argv):
        print("dgo agent is now called dgo azaria — the same command", file=sys.stderr)


def main(argv=None) -> int:
    ap = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    typed = list(argv)
    old_name_notice(argv)
    # `dgo azaria raphael tasks list`: the agent's name first selects whose tasks these are
    agent = DEFAULT_AGENT
    if argv and argv[0].lower() in AGENT_NAMES:
        agent = AGENT_NAMES[argv.pop(0).lower()]
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help(); return 2
    if getattr(a, "agent", None) in (None, DEFAULT_AGENT):
        a.agent = agent
    if not a.app and getattr(a, "door_app", None):
        a.app = a.door_app                    # a verb one door answers: `orphans` is the Claude app's (DGO-3671)
    c = None
    try:
        # An office with NO link to this one at all (a client's server before its pair exists): the same command
        # on its own machine, through this office's Computers app (over_computer.py, DGO-1684). A linked office
        # keeps its link — and its refusal, when it serves no such app — and an explicit `--url` still wins.
        if a.office and not a.url and not remote_provider(a.office) and not remote_provider(a.office, a.app or ""):
            return run_there(a.office, typed)
        c = Client(url=a.url, token=a.token, timeout=a.timeout or 240.0, office=a.office or "", app=a.app or "")
        c.quiet = a.quiet
        return a.fn(c, a)
    except AgentError as e:
        # A linked office whose doors refused this caller before anything ran (401 or 405, in every linked office asked
        # on 2026-12-22): the same command, on its own machine. Text piped in was read already and cannot be handed on,
        # so that command keeps the refusal.
        if a.office and c is not None and c.refused_unheard(e) and not piped_text_read:
            try:
                return run_there(a.office, typed, why=f"refused the call on the link ({e.http})")
            except AgentError as there:
                sys.stderr.write(f"agent: {there.message}\n")
        sys.stderr.write(red("agent: ") + e.message + "\n" if TTY else f"agent: {e.message}\n")
        return e.code
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
