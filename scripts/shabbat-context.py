#!/usr/bin/env python3
"""The Shabbat's one-shot context: everything the owner ever said to an LLM, every work item, and the office's core
context, in ONE file of about 500k tokens that the protocol's hundred slices go over again and again.

The owner, 2026-12-04 (DGO-2855): «we should have our entire dgo context extracted into a 500k token shabbat-context
file filled with real things i said and everything relevant. Its kinda the most optimal next 500k token prompt … all
2.5k workitems and all messages i ever sent to an llm (all, ever) in this one shot context file that you will go over
and over on in prespective of the shabat timeslut».

    python3 scripts/shabbat-context.py extract <dir>… --out <lines.jsonl>   # his typed lines + group relays from
                                                                           # Claude transcript folders (*/*.jsonl)
    python3 scripts/shabbat-context.py build --notes <N> [--lines <lines.jsonl>…] [--budget 500000]

`build` writes <N>/shabbat-context.md and prints each part's size. Sources, in order of weight:
  1. his words, all of them, oldest first, each once: context/private/docs/OWNER-MESSAGES-FULL.md, the group desk's
     records (sender ED), the group messages relayed into sessions («TG: ED … msg N»), the lines he typed into Claude
     sessions (`extract`), and what he said in meetings (the «מה נאמר» quotes of apps/project-pln/plans/meeting-*.yaml);
  2. every work item of every Plane project — one line each, and the open ones with the start of their description
     (read from Plane's own database in one query);
  3. the office's core context (AGENTS.md, the protocol, the architecture, the herd, the plan) and this week's review.
Tokens are estimated (Hebrew ≈ 2 characters a token, everything else ≈ 4); the budget trims the item descriptions
first and never his words.

Any office runs it (context/dgo/shabbat-protocol.md): DGO_SHABBAT_OWNER is the owner's sender name in the group
(default ED), DGO_SHABBAT_PROJECTS the Plane projects that are this office's (comma-separated; default all), and
Plane's database is `plane-db-<DEPLOYMENT_NAME>` — an office that runs none reads its items through `bbox
project-pln tasks list` (names only) and has no meetings part.
"""
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# A secret pasted into a session never reaches a file this writes: 17efd86e1 pushed a GitHub token, an API key and SSH
# private keys from context-src/ and shabbat-context.md into hp-dgo (DGO-2906). Tokens by their published shapes; a
# private key whole — up to its END line, or (cut off) its base64 body only, so an unterminated one never swallows the
# text after it. `sk-` keys carry a `-`-joined kind (ant-api03, proj, svcacct) and `_`; a letter before `sk-` is a word,
# unless it ends an escaped line break (`\n` in JSON-escaped text).
SECRET = re.compile(r"ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"
                    r"|(?:(?<![A-Za-z0-9])|(?<=\\[nrt]))sk-[A-Za-z0-9_-]{20,}"
                    r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|\b[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}"
                    r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]*"
                    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.{0,8000}?-----END [A-Z ]*PRIVATE KEY-----"
                    r"|[A-Za-z0-9+/=\s]{0,8000})", re.S)


def redact(t):
    return SECRET.sub("[REDACTED]", t)
HEB = re.compile(r"[\u0590-\u05FF]")
REMINDER = re.compile(r"<(system-reminder|command-[a-z-]+|local-command-[a-z-]+)>.*?</\1>", re.S)
RELAY = re.compile(r"^TG: (?P<who>.+?) (?P<hm>\d\d:\d\d) UTC msg (?P<msg>\d+) (?P<text>.*?)(?:\ndesk:|\Z)", re.S)
# a user turn that is the office talking to a session, not the owner typing
NOT_HIS = ("Background (from the session", "Note from the office", "DESK SWEEP", "Another Claude session sent",
           "<cross-session-message", "Stop hook feedback", "Shabbat manager tick", "You are the BACKUP",
           "You are the office's Shabbat", "From the Shabbat", "<task-notification", "This session is being continued",
           "[Request interrupted", "Caveat:", "Lane ", "Lane:", "[relay]", "Base directory for this skill",
           "<pasted_content", "From the ", "BRIEF", "# ", "## ", "Brief:", "[from ", "Continue from where you left off",
           "Desk change", "You carry", "You are ", "Your ", "Reply with", "בדיקה של", "ועכשיו ענה",
           "Current runtime context", "Time sampled", "הדופק של הלשכה", "Runtime context", "ping from",
           "Background subagent", "[model changed", "הודעה מלשכת", "Background command", "Background agent")
NOT_HIS_RE = re.compile(r"^DGO-\d+ [A-Za-z ]*(proof|test)\b|^DGO-\d+\s*[—:-]|ענה במילה אחת|^(OK|ok|ping)$")
MARK = re.compile(r"\[(\d+):(\d\d)\]\s*")
# the rest of context/ is in the repo, one search away; these three are what every slice needs whole
CORE = ["AGENTS.md", "context/private/docs/shabbat-protocol.md", "context/dgo/dgo-architecture-2026.md"]
OWNER = os.environ.get("DGO_SHABBAT_OWNER") or "ED"
PROJECTS = [p.strip() for p in (os.environ.get("DGO_SHABBAT_PROJECTS") or "").split(",") if p.strip()]
STATE = {"backlog": "B", "unstarted": "U", "started": "S", "completed": "D", "cancelled": "X", "triage": "T"}


def not_his(t: str) -> bool:
    """A user turn that is the office talking (a brief, a relay wrapper, a notice), not the owner typing."""
    return (len(t) < 2 or t.startswith(NOT_HIS) or t.startswith("/") or t.startswith("<")
            or bool(NOT_HIS_RE.search(t)) or (t.startswith("You") and len(t) > 300))


def tokens(s: str) -> int:
    h = len(HEB.findall(s))
    return h // 2 + (len(s) - h) // 4


def text_of(content):
    if isinstance(content, str):
        return content
    out = []
    for p in content or []:
        if not isinstance(p, dict):
            continue
        if p.get("type") == "tool_result":
            return None
        if p.get("type") == "text":
            out.append(p.get("text", ""))
        elif p.get("type") == "image":
            out.append("[תמונה]")
    return "\n".join(out)


def extract_azaria(d, w):
    """Azaria's own sessions (bina-ds, the DeepSeek harness: */session-*/session.v4.jsonl.zstd): the lines a person
    typed to her directly — the office's wrappers around a group message (already in the desk) are skipped."""
    n = 0
    for f in glob.glob(os.path.join(d, "*", "session-*", "session.v4.jsonl.zstd")):
        sid = f.split("session-")[1][:8]
        raw = subprocess.run(["zstdcat", f], capture_output=True).stdout.decode("utf-8", "replace")
        for line in raw.splitlines():
            if '"user/message"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t = text_of((r.get("data") or {}).get("content")) or ""
            t = REMINDER.sub("", t).strip()
            ts = dt.datetime.fromtimestamp(r.get("time", 0) / 1000, dt.timezone.utc).isoformat()
            m = RELAY.match(t)
            if m:
                if m["who"].strip() == OWNER:
                    body = re.sub(r"\s*chat_id=-?\d+ message_id=\d+.*", "", m["text"]).strip()
                    w.write(json.dumps({"ts": ts, "kind": "group", "msg": int(m["msg"]), "text": redact(body)},
                                       ensure_ascii=False) + "\n")
                    n += 1
                continue
            if (len(t) < 2 or t.startswith(NOT_HIS) or t.startswith("<") or NOT_HIS_RE.search(t)
                    or t.startswith(("You are Azaria", "background job", "Status only", "Correction to"))
                    or "This session is that message's own" in t):
                continue
            if not HEB.search(t) and len(t) >= 200:    # agents drive her too (`dgo agent send`): long English briefs
                continue
            w.write(json.dumps({"ts": ts, "kind": "session", "sid": "az-" + sid, "text": redact(t)[:4000]},
                               ensure_ascii=False) + "\n")
            n += 1
    return n


def extract(dirs, out):
    """His typed lines and the group relays, from every */*.jsonl under each dir (sub-agents' files skipped)."""
    n = 0
    with open(out, "w", encoding="utf-8") as w:
        for d in dirs:
            if glob.glob(os.path.join(d, "*", "session-*", "session.v4.jsonl.zstd")):
                n += extract_azaria(d, w)
                continue
            for f in glob.glob(os.path.join(d, "*", "*.jsonl")):
                sid = os.path.basename(f)[:8]
                try:
                    fh = open(f, encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for line in fh:
                    if '"type":"user"' not in line and '"queued_command"' not in line:
                        continue
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    ts = r.get("timestamp") or ""
                    if r.get("type") == "attachment":
                        a = r.get("attachment") or {}
                        if a.get("type") != "queued_command" or (a.get("origin") or {}).get("kind") != "human":
                            continue
                        t = a.get("prompt")
                        t = t if isinstance(t, str) else text_of(t)
                    else:
                        if r.get("type") != "user" or r.get("isMeta") or r.get("isCompactSummary") or r.get("isSidechain"):
                            continue
                        if (r.get("origin") or {}).get("kind") not in (None, "human") or r.get("promptSource") == "system":
                            continue
                        t = text_of((r.get("message") or {}).get("content"))
                    if not t:
                        continue
                    t = REMINDER.sub("", t).strip()
                    m = RELAY.match(t)
                    if m:
                        if m["who"].strip() != OWNER:
                            continue
                        body = re.sub(r"\s*chat_id=-?\d+ message_id=\d+.*", "", m["text"]).strip()
                        w.write(json.dumps({"ts": ts, "kind": "group", "msg": int(m["msg"]), "text": redact(body)},
                                           ensure_ascii=False) + "\n")
                        n += 1
                        continue
                    if not_his(t):
                        continue
                    w.write(json.dumps({"ts": ts, "kind": "session", "sid": sid, "text": redact(t)[:4000]},
                                       ensure_ascii=False) + "\n")
                    n += 1
    print(f"extract: {n} lines → {out}")


def local(ts: str) -> str:
    try:
        return (dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(
            dt.timezone(dt.timedelta(hours=2)))).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return ts[:16]


SKILL_TEXT = re.compile(r"^# /[\w:-]+ ")                       # a slash command's own instructions («# /loop — …»)
ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)


def his_entries(text: str) -> str:
    """OWNER-MESSAGES-FULL.md, his words only: an entry (`### N — date`) that is a slash command's expansion — the
    skill's own text, «# /loop — schedule a recurring…» — is dropped, and an entry that invoked one keeps only what he
    typed after the name (<command-args>). The 12-11 build read two /loop expansions as his words (DGO-3244, 1.2)."""
    parts = re.split(r"(?m)^(?=### )", text)
    out = []
    for p in parts:
        head, _, body = p.partition("\n")
        if not head.startswith("### "):
            out.append(p)
            continue
        if SKILL_TEXT.match(body.lstrip()):
            continue
        if "<command-name>" in body:
            args = " ".join(a.strip() for a in ARGS.findall(body)).strip()
            if not args:
                continue
            p = head + "\n\n" + args + "\n\n"
        out.append(p)
    return "".join(out)


def his_words(line_files):
    rows, seen_msg, seen_txt = [], set(), set()
    try:
        desk = json.loads(subprocess.run([os.path.join(ROOT, "dgo"), "azaria-group", "desk", "list", "--all",
                                          "--json"], capture_output=True, text=True, timeout=300, cwd=ROOT).stdout)
        recs = desk if isinstance(desk, list) else next((v for v in desk.values() if isinstance(v, list)), [])
    except (ValueError, subprocess.SubprocessError, OSError):
        recs = []
    for r in recs:
        if r.get("sender") == OWNER and r.get("message_id") not in seen_msg:
            seen_msg.add(r.get("message_id"))
            rows.append((r.get("at", ""), f"group #{r.get('message_id')}", (r.get("text") or "").strip() or "[מדיה]"))
    for f in line_files:
        for line in open(f, encoding="utf-8"):
            r = json.loads(line)
            if r["kind"] == "group":
                if r["msg"] in seen_msg:
                    continue
                seen_msg.add(r["msg"])
                rows.append((r["ts"], f"group #{r['msg']}", r["text"]))
            else:
                if not_his(r["text"]):                 # a store extracted under an older filter is held to this one
                    continue
                key = re.sub(r"\s+", " ", r["text"]).strip()[:300]
                if key in seen_txt:
                    continue
                seen_txt.add(key)
                rows.append((r["ts"], f"session {r['sid']}", r["text"]))
    for f in sorted(glob.glob(os.path.join(ROOT, "apps/project-pln/plans/meeting-*.yaml"))):
        name, quotes, date = os.path.basename(f)[8:-5], [], ""
        for ln in open(f, encoding="utf-8"):
            if not date:
                m = re.search(r"\((\d{4}-\d\d-\d\d)", ln)
                date = m[1] if m else ""
            if "«" in ln and ("[" in ln) and ln.strip().startswith("-"):
                quotes.append(ln.strip()[2:])
        if quotes:
            rows.append((date + "T12:00:00Z", f"meeting {name}", "\n".join(dict.fromkeys(quotes))))
    rows.sort(key=lambda r: r[0])
    full = os.path.join(ROOT, "context/private/docs/OWNER-MESSAGES-FULL.md")
    head = his_entries(open(full, encoding="utf-8").read()) if os.path.exists(full) else ""
    body = "\n".join(f"[{local(ts)}] {src}: {t}" for ts, src, t in rows)
    return head + "\n\n## Since then, every channel, oldest first\n\n" + body, len(rows)


def deployment() -> str:
    try:
        for ln in open(os.path.join(ROOT, ".env"), encoding="utf-8", errors="replace"):
            if ln.startswith("DEPLOYMENT_NAME="):
                return ln.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "hp"


def psql(q: str):
    """Rows from Plane's own database on this office, or None when this office runs no Plane."""
    db = f"plane-db-{deployment()}"
    r = subprocess.run(["docker", "exec", "-i", db, "sh", "-c",
                        'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -F "\x1f" -R "\x1e"'],
                       input=q, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        return None
    return [ln.strip("\n").split("\x1f") for ln in r.stdout.split("\x1e") if ln.strip()]


def where_projects() -> str:
    return (" and p.identifier in (" + ",".join("'" + re.sub(r"[^A-Z0-9]", "", p) + "'" for p in PROJECTS) + ")"
            if PROJECTS else "")


def meetings():
    """Every meeting's full text, from its MEET item: the Hebrew pass (ivrit.ai), or Whisper's where that is empty;
    one time mark a minute instead of one every few seconds."""
    rows = psql("select i.sequence_id, i.name, coalesce(i.description_stripped,'') from issues i join projects p "
                "on p.id=i.project_id where p.identifier='MEET' and i.deleted_at is null order by i.sequence_id")
    if rows is None:
        return "(this office runs no Plane: its meetings are on the office that records them)", 0
    parts = []
    for seq, name, d in rows:
        he, _, wh = d.partition("Transcript (Whisper")
        head, _, body = he.partition("תמלול בעברית (ivrit.ai)")
        if len(MARK.findall(body)) < 3:
            body = wh.split(")", 1)[-1] if wh else body
        last, out, pos = None, [], 0
        for m in MARK.finditer(body):
            out.append(body[pos:m.start()])
            if m[1] != last:
                out.append(f" [{m[1]}:00] ")
                last = m[1]
            pos = m.end()
        out.append(body[pos:])
        text = re.sub(r"[ \t]+", " ", "".join(out)).strip()
        parts.append(f"## MEET-{seq} {name}\n{head[:400].strip()}\n\n{text}")
    return "\n\n".join(parts), len(rows)


def items(desc_chars: int):
    q = ("select p.identifier||'-'||i.sequence_id, s.\"group\", coalesce(i.priority,''), "
         "replace(i.name, E'\\n', ' '), to_char(i.updated_at,'YYYY-MM-DD'), "
         "regexp_replace(left(coalesce(i.description_stripped,''), 4000), '\\s+', ' ', 'g') "
         "from issues i join projects p on p.id=i.project_id join states s on s.id=i.state_id "
         "where i.deleted_at is null and p.identifier <> 'MEET'" + where_projects() +
         # an archived project's items are no run's work: XTRT, BINAT and MEETT are migration-test copies archived on
         # 11-17, and 57 of 2,483 share items on 2026-12-20 were XTRT copies of EXX's items. A project the run names
         # itself (PROJECTS) is read as asked.
         ("" if PROJECTS else " and p.archived_at is null") +
         " order by p.identifier, i.sequence_id")
    rows = psql(q)
    if rows is None:                            # no Plane here: the items through the link, names only
        rows = []
        for p in PROJECTS:
            # no `module` here, so none is asked for: filling it reads each of the project's ~205 modules (DGO-3095).
            # A CLI from before the flag (the hub's, through the link) refuses it by name: then once more without it
            cmd = [os.path.join(ROOT, "dgo"), "project-pln", "tasks", "list", "--project", p, "--json"]
            r = subprocess.run(cmd + ["--no-modules"], capture_output=True, text=True, timeout=900, cwd=ROOT)
            if r.returncode and "unknown flag --no-modules" in (r.stderr or ""):
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, cwd=ROOT)
            out = r.stdout
            try:
                for t in json.loads(out).get("tasks", []):
                    rows.append([t["ref"], t.get("group", ""), t.get("priority") or "", t["name"], "", ""])
            except (ValueError, AttributeError):
                continue
    lines, open_n = [], 0
    for f in rows:
        if len(f) < 6:
            continue
        ref, group, prio, name, upd, desc = f
        is_open = group not in ("completed", "cancelled")
        open_n += is_open
        line = (f"{ref} {STATE.get(group, group)}{('/' + prio[0].upper()) if prio and prio != 'none' else ''} "
                f"{name if is_open else name[:90]}")
        if is_open and desc_chars and desc.strip():
            line += f"\n  {desc.strip()[:desc_chars]}"
        lines.append(line)
    return "\n".join(lines), len(lines), open_n


def build(notes, line_files, budget):
    words, n_words = his_words(line_files)
    meets, n_meets = meetings()
    core = "\n\n".join(f"### {p}\n\n" + open(os.path.join(ROOT, p), encoding="utf-8").read()
                       for p in CORE if os.path.exists(os.path.join(ROOT, p)))
    week = "\n\n".join(f"### {p}\n\n" + open(os.path.join(notes, p), encoding="utf-8").read()
                       for p in ("cells.md", "prep.md", "prep/better.md", "readiness.md")
                       if os.path.exists(os.path.join(notes, p)))
    fixed = tokens(words) + tokens(meets) + tokens(core) + tokens(week) + 3000
    desc = 600
    while True:
        its, n_items, n_open = items(desc)
        if fixed + tokens(its) <= budget or desc <= 0:
            break
        desc = max(0, desc - 100)
    start = json.loads(subprocess.run([sys.executable, os.path.join(ROOT, "scripts/shabbat.py"), "--now"],
                                      capture_output=True, text=True).stdout)
    head = f"""# Shabbat context — {start['shabbat_start'][:10]} (built {dt.datetime.now():%Y-%m-%d %H:%M} by scripts/shabbat-context.py)

Read whole, again and again, each time through the perspective of the slice the clock names
(`python3 scripts/shabbat.py --now` → phase.slice; its question in cells.md, part 4 below). The owner's goal for this
Shabbat, in his words: close ALL the work items (part 2 — every one of them, not the newest few hundred), release a
perfect, tested, scanned version that implements everything he ever asked (part 1), and use every one of the hundred
slices in full, in its own perspective, doing the real work.

Parts: 1. his words, all of them ({n_words} entries since the OWNER-MESSAGES file) · 2. every meeting's full text
({n_meets}) · 3. every work item ({n_items}, {n_open} open; open ones with the first {desc} characters of their
description) · 4. the core context · 5. this week's cells, review and readiness.
An item line is `REF STATE[/PRIORITY] name` — B backlog, U to do, S started, D done, X cancelled; U/H/M/L urgent,
high, medium, low. Its whole description: `./dgo project-pln tasks show REF --body`.
"""
    doc = (head + "\n\n# 1. His words — all of them, oldest first\n\n" + words
           + "\n\n# 2. Every meeting, full text\n\n" + meets + "\n\n# 3. Every work item\n\n" + its
           + "\n\n# 4. The core context\n\n" + core + "\n\n# 5. This week\n\n" + week + "\n")
    path = os.path.join(notes, "shabbat-context.md")
    doc = redact(doc)                   # his words carry what he pasted: OWNER-MESSAGES-FULL.md, meetings, the week
    open(path, "w", encoding="utf-8").write(doc)
    print(f"{path}: ~{tokens(doc):,} tokens ({len(doc):,} chars) — words ~{tokens(words):,} · meetings "
          f"~{tokens(meets):,} ({n_meets}) · items ~{tokens(its):,} ({n_items}, {n_open} open, desc {desc}) · core "
          f"~{tokens(core):,} · week ~{tokens(week):,}")


def main(argv):
    if argv[:1] == ["extract"]:
        out = argv[argv.index("--out") + 1]
        extract([a for a in argv[1:argv.index("--out")]], out)
    elif argv[:1] == ["build"]:
        notes = argv[argv.index("--notes") + 1]
        # every file after a --lines, up to the next flag: `--lines <N>/context-src/*.jsonl` is how the protocol and its
        # notes call it, and one-file-per-flag kept only the first — the Windows app's 2.8 MB of his words fell out of
        # the phase-2 rebuild (2026-12-04 19:12, words 423k → 162k tokens)
        lines, take = [], False
        for a in argv:
            if a.startswith("--"):
                take = a == "--lines"
            elif take:
                lines.append(a)
        budget = int(argv[argv.index("--budget") + 1]) if "--budget" in argv else 500_000
        build(notes, lines, budget)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
