#!/usr/bin/env python3
"""build — the owner's requests in the group as a dataset, one row per request (DGO-3282).

WHY. The owner, msg 4614 (2026-12-12): «מחקר עומק מלא על כל הבקשות שלי בחודש האחרון מיפוי מלא של מה ביקשתי אם קיבלתי
תגובה מהמודל בפחות מ0.3s פחות מ1s או יותר וכמה פקודות הריץ, האם קיבל את הקונטקסט הנכון האם ידע להגיע לקונטקסט הנכון ?
מה עשה בתכלס ? ומה הכי טוב שהיה יכול להיות … צריך לבנות את הדאטה סט הזה להוסיף ולנתח אותו כל הזמן ולהציע שיפורים כדי
שנוכל לאמן עליו בהמשך את המודל של עזריה». Nothing held those answers in one place: the desk knows the request and its
answers, redis knows when each message was posted, and what the agent did is in the session that took it — a bina-ds
session (the group's answerer, or a «/model» route) or a Claude Desktop session (engine claude, «@opus»).

WHAT IT DOES. Three stages, each re-runnable:
  facts   every request of the owner since --since (30 days) with what the office recorded about it: its words, the
          message it replied to, the door and model that took it, the time to its first answer in the group, the
          commands the agent ran for it (from the session's own log), what the agent wrote, the desk's end state
          → <work>/facts.jsonl
  batches the facts cut into judging batches (<work>/batches/NN.jsonl; --new: only settled rows no judge has read): a
          reader judges each row — was the right context given, did the agent reach it, what it actually did, the best
          answer — into <work>/judged/NN.jsonl
  check   each judged daily batch against its batch (the same messages, in order; the rubric's keys and values)
  merge   facts + judgments + the last merge's rows → <work>/requests.jsonl.gz and owner-requests.csv, and the counts
          printed. The dataset grows: a row the records no longer re-derive keeps what it had, and a judged row the
          facts it was judged on. The rows go to the office's drive (README), never into the tree.
  stats   the measures of a window of requests (--report: since the last report — the item's daily line)
DAILY.md is the daily run of them all.

WHERE THE FACTS COME FROM (read-only, nothing is written anywhere but --work, or --out):
  desk       `./dgo telegram desk list --all --json` — the owner's requests and their answers' numbers
  times      redis `dgo:desk:msgs:<chat>` — every group message by number with the time it was posted (the bot's with
             ms; the owner's is Telegram's date, whole seconds, so the latency's t0 is the desk's receipt, ms)
  routes     redis `dgo:desk:route-session` (message → its session and model), `route-ans`, `route-ack` (the opening)
  sessions   bina-ds-hp:/data/dsh/sessions/*/<sid>/session.v4.jsonl.zstd, streamed (the door's /v1/sessions/<id>/
             messages serves a reduced form and does not know Claude sessions); Claude Desktop transcripts in
             ~/.claude/projects/*/<uuid>.jsonl. A message reaches a session as «TG: <sender> HH:MM UTC msg N …»
             (relay_group.line_for); everything the agent did until the next message it was handed is that request's.
The logs are never copied out whole: the HP's C: was at 19 GB free when this was written, and the logs are 283 MB
compressed — each is streamed and only the lines named in KEEP are parsed.

Secrets: every text that leaves a log passes scrub() — a token, key or password shape is replaced before it is written.
"""
import argparse
import csv
import datetime
import glob
import gzip
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
CHAT = "-1001234567890"
OWNER_ID = 249080408                 # ED, the owner — by Telegram id, never by a name
REDIS = "redis-hp"
DS = "bina-ds-hp"
DS_SESSIONS = "/data/dsh/sessions"
CLAUDE_PROJECTS = os.path.expanduser("~/.claude/projects")
TG = re.compile(r"TG: (?P<who>[^\n]{1,40}?) (?P<hm>\d\d:\d\d) UTC msg (?P<msg>\d+)")
#: a desk lane's worker is handed its request in other words (lanes.brief), with the same item's other open messages
LANE = re.compile(r"the owner's request msg (\d+) in «")
LANE_MORE = re.compile(r"^- msg (\d+) \(", re.M)
#: the event types of a bina-ds log this reads; the rest (tool results, request headers: most of the bytes) are skipped
#: by their first characters, unparsed
KEEP = ('{"type":"user/message"', '{"type":"tool/call"', '{"type":"assistant/message"', '{"type":"model/selection"',
        '{"type":"turn/end"')
BUCKETS = ((0.3, "<0.3s"), (1.0, "<1s"))
FINE = ((0.3, "<0.3s"), (1, "<1s"), (5, "<5s"), (30, "<30s"), (120, "<2m"), (600, "<10m"), (3600, "<1h"))

#: the index's own shape: a cached index of another version is read again (a fix to scrub() or heard() reaches the rows)
VERSION = 2


def _random_run(m):
    """a long run of letters and digits is a key nobody named — unless it is words joined (a slug, a file's name):
    every part between - and _ all letters or all digits, three parts or more"""
    parts = re.split(r"[-_]", m.group(0))
    if len(parts) >= 3 and all(p.isalpha() or p.isdigit() or not p for p in parts):
        return m.group(0)
    return "«redacted»"


SECRET = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S), "«private key»"),
    (re.compile(r"(?<![A-Za-z0-9])(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                r"|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|\d{8,10}:AA[A-Za-z0-9_-]{30,})"),
     "«token»"),
    # a credential inside an address: scheme://user:password@host
    (re.compile(r"(://[^\s/:@]+:)[^\s@/]+@"), lambda m: m.group(1) + "«redacted»@"),
    # a secret-named variable: POSTGRES_PASSWORD=…, TELEGRAM_BOT_TOKEN=…, REDISCLI_AUTH=…
    (re.compile(r"\b([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|AUTH)[A-Z0-9_]*\s*=\s*)(['\"]?)[^\s'\"]{4,}"),
     lambda m: m.group(1) + m.group(2) + "«redacted»"),
    # …and a secret-named key: password: …, "api_key": "…"
    (re.compile(r"(?i)([\"']?(?:password|passwd|secret|token|api[_-]?key)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}«]{6,}"),
     lambda m: m.group(1) + "«redacted»"),
    # his words: «הסיסמה היא Abc123!»
    (re.compile(r"(סיסמה|סיסמא)(\s*[:=]\s*|\s+(?:היא|זה)?\s*)[A-Za-z0-9!@#$%^&*._+-]{6,}"),
     lambda m: m.group(1) + m.group(2) + "«redacted»"),
    (re.compile(r"(?i)(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{16,}"), lambda m: m.group(1) + " «redacted»"),
    (re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]{32,}(?![A-Za-z0-9_-]))(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])"
                r"[A-Za-z0-9_-]{32,}"), _random_run),
]


def scrub(s, cap=None):
    s = "" if s is None else str(s)
    for rx, rep in SECRET:
        s = rx.sub(rep, s)
    if cap and len(s) > cap:
        s = s[: cap - 1] + "…"
    return s


def norm(s):
    """a text as two posts of it compare: no direction marks, one space"""
    return " ".join(re.sub("[‎‏⁦-⁩]", "", str(s or "")).split())


def iso(t):
    """epoch seconds → ISO, Z"""
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def epoch(s):
    if not s:
        return None
    s = str(s).replace("Z", "+00:00")
    try:
        return datetime.datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def redis(*args):
    """One redis command through the redis container, its password from the container's own environment."""
    cmd = ["docker", "exec", REDIS, "sh", "-c", 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli "$@"', "sh"] + list(args)
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return [x for x in out.split("\n")]


def rhash(key):
    lines = redis("HGETALL", key)
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return {lines[i]: lines[i + 1] for i in range(0, len(lines) - 1, 2)}


def jload(s, default=None):
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default


# ── the sessions ─────────────────────────────────────────────────────────────────────────────────────────────────

class Window:
    """What a session did between the message it was handed and the next one."""

    def __init__(self, store, sid, msgs, t, model, text, kind="message"):
        self.store, self.sid, self.msgs, self.t, self.model, self.kind = store, sid, msgs, t, model, kind
        self.shared = len(msgs)          # handed together with others (a backlog in one message)
        self.brief = text
        self.tools, self.texts, self.models, self.end, self.first_text = [], [], set(), t, None

    def tool(self, t, name, arg):
        self.tools.append((t, name, arg))
        self.end = max(self.end, t)

    def say(self, t, text):
        text = (text or "").strip()
        if text and not (self.texts and self.texts[-1][1] == text):     # a transcript may log one message twice
            self.texts.append((t, text))
            if self.first_text is None:
                self.first_text = t
        self.end = max(self.end, t)

    def row(self):
        got = heard(self.brief)
        every = " \n".join(a for _, _, a in self.tools)          # the signals read every command whole
        return {"store": self.store, "session": self.sid, "kind": self.kind, "t": iso(self.t), "model": self.model,
                # a «/model» route's session is told so first (route.py): its desktop id is not its transcript's, and
                # its route key expires in 7 days, so the window is what still says it was a route
                "route": "chose this model" in self.brief[:600],
                "signals": {k: bool(rx.search(every)) for k, rx in SIGNALS.items()},
                "shared": self.shared, "n_tools": len(self.tools), "work_s": round(self.end - self.t, 1),
                "first_text_s": round(self.first_text - self.t, 1) if self.first_text else None,
                "tools": [[round(t - self.t, 1), n, scrub(a, 220)] for t, n, a in self.tools[:60]],
                "texts": [[round(t - self.t, 1), scrub(x, 1500)] for t, x in self.texts[:3]]
                + ([[round(self.texts[-1][0] - self.t, 1), scrub(self.texts[-1][1], 2500)]]
                   if len(self.texts) > 3 else []),
                # the brief's rules always name the media command: a file is one only on his message's own line
                "brief_has": {"reply_quote": "↩ msg" in self.brief, "recent": "— הקשר" in self.brief,
                              "file": any(h["file"] for h in got.values())},
                "heard": got}


#: where his words end: a line the relay writes after them (line_for: the reply's quote, the last messages, the desk's
#: verb until 2026-12-11), the next message's head, the end of a pasted brief, a sweep glued on, or a blank line before
#: the relay's own English (a route's rules: «\n\n1. Answer him…»). Not any blank line: his words have paragraphs, and
#: the file's command closes the last of them (line_for: his text, then media_line).
WORDS_END = re.compile(r"\n(?:↩ msg |— הקשר|TG: |desk: )|\n\n(?=[A-Za-z0-9])|</pasted_content|DESK SWEEP")


def heard(brief):
    """{msg: {who, hm, text, reply_to, file}} — each message as the session was handed it: his words after its «TG:» head,
    the «↩ msg R» line under them, and whether a file came with it. The desk prunes a closed request after 14 days and
    the group's store keeps 3000 messages; a session's log keeps them all."""
    out = {}
    for m in TG.finditer(brief):
        stop = WORDS_END.search(brief, m.end())
        text = brief[m.end(): stop.start() if stop else None].strip()
        rt = re.match(r"\n↩ msg (\d+)", brief[stop.start(): stop.start() + 30]) if stop else None
        out[m.group("msg")] = {"who": m.group("who"), "hm": m.group("hm"), "text": scrub(text, 1500),
                               "reply_to": int(rt.group(1)) if rt else None, "file": "telegram media" in text}
    return out


def opened(store, sid, t, model, text):
    """The window a message to a session opens: a group message handed on, a desk lane's brief, or none. A number
    handed twice in one message counts once (a sweep of 2026-11-24 held msg 1601 176 times)."""
    got = list(dict.fromkeys(int(m.group("msg")) for m in TG.finditer(text)))
    if got:
        return Window(store, sid, got, t, model, text)
    lane = LANE.search(text)
    if lane:
        more = [int(lane.group(1))] + [int(x) for x in LANE_MORE.findall(text)]
        return Window(store, sid, list(dict.fromkeys(more)), t, model, text, "lane")
    return None


def tool_arg(name, args):
    a = args if isinstance(args, dict) else (jload(args, {}) if isinstance(args, str) else {})
    if not isinstance(a, dict):
        return str(args)[:220]
    for k in ("command", "cmd", "file_path", "path", "pattern", "url", "query", "description", "prompt"):
        if a.get(k):
            return str(a[k])
    return json.dumps(a, ensure_ascii=False)[:220]


def ds_sessions(since):
    """→ [(mtime, path)] of the bina-ds logs written since"""
    out = subprocess.run(["docker", "exec", DS, "find", DS_SESSIONS, "-name", "session.v4.jsonl.zstd", "-newermt",
                          time.strftime("%Y-%m-%d", time.gmtime(since)), "-printf", "%T@ %p\n"],
                         capture_output=True, text=True, check=True)
    return sorted((float(x.split(" ", 1)[0]), x.split(" ", 1)[1]) for x in out.stdout.split("\n") if " " in x)


def claude_sessions(since):
    """→ [(mtime, path)] of the Claude transcripts written since that were handed a group message"""
    out = subprocess.run(["grep", "-rlE", "--include=*.jsonl", r"UTC msg [0-9]+", CLAUDE_PROJECTS],
                         capture_output=True, text=True)
    paths = [p for p in out.stdout.split("\n") if p and "/subagents/" not in p]
    return sorted((os.path.getmtime(p), p) for p in paths if os.path.getmtime(p) >= since)


def scan_ds(path):
    """One bina-ds log, streamed → its windows."""
    sid = path.rstrip("/").split("/")[-2]
    p1 = subprocess.Popen(["docker", "exec", DS, "cat", path], stdout=subprocess.PIPE)
    p2 = subprocess.Popen(["zstd", "-dcq"], stdin=p1.stdout, stdout=subprocess.PIPE)
    p1.stdout.close()
    wins, cur, model = [], None, ""
    for raw in p2.stdout:
        line = raw.decode("utf-8", "replace")
        if not line.startswith(KEEP):
            continue
        e = jload(line)
        if not e:
            continue
        t = (e.get("time") or 0) / 1000.0
        d = e.get("data") or {}
        ty = e["type"]
        if ty == "model/selection":
            model = "%s/%s" % (d.get("provider") or "", d.get("model") or "")
            if cur:
                cur.models.add(model)
        elif ty == "user/message":
            text = " ".join(c.get("text", "") for c in (d.get("content") or []) if c.get("type") == "text")
            if text.startswith(("Time sampled", "<system-reminder>")):
                continue                          # the harness's own notes after a message, not a message
            if cur:
                wins.append(cur)
                cur = None
            cur = opened("bina-ds", sid, t, model, text)
        elif cur and ty == "tool/call":
            cur.tool(t, d.get("name") or "?", tool_arg(d.get("name"), d.get("arguments")))
        elif cur and ty == "assistant/message":
            msg = d.get("message") or {}
            cur.say(t, " ".join(c.get("text", "") for c in (msg.get("content") or []) if c.get("type") == "text"))
        elif cur and ty == "turn/end":
            cur.end = max(cur.end, t)
    if cur:
        wins.append(cur)
    p2.wait()
    p1.wait()
    return wins


def claude_text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None                           # a tool's output, never a message handed to the session
        return " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return None


def scan_claude(path):
    sid = "local:" + os.path.basename(path)[:-6]
    wins, cur = [], None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"type":"user"' not in line and '"type":"assistant"' not in line:
                continue
            e = jload(line)
            # a compaction's summary quotes old «TG:» lines and is no message handed on (second reader: 14 windows
            # closed by one, msgs 1592…2007 opened by one)
            if not e or e.get("isSidechain") or e.get("isMeta") or e.get("isCompactSummary"):
                continue
            t = epoch(e.get("timestamp")) or 0
            m = e.get("message") or {}
            if e.get("type") == "user":
                text = claude_text(m.get("content"))
                # the harness's own notes (a background job ended: 76 windows were closed by one) keep the work going
                if text is None or not text.strip() or text.lstrip().startswith(
                        ("<system-reminder>", "<task-notification>", "[SYSTEM NOTIFICATION")):
                    continue
                if cur:
                    wins.append(cur)
                    cur = None
                cur = opened("claude", sid, t, "", text)
            elif cur and e.get("type") == "assistant":
                if m.get("model") and not cur.model:
                    cur.model = "claude/" + m["model"]
                for b in m.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        cur.tool(t, b.get("name") or "?", tool_arg(b.get("name"), b.get("input")))
                    elif b.get("type") == "text":
                        cur.say(t, b.get("text"))
    if cur:
        wins.append(cur)
    return wins


def index_sessions(work, since, log):
    """msg → [window rows], cached per log in <work>/index/ (a log unchanged since is not read again)."""
    idx_dir = os.path.join(work, "index")
    os.makedirs(idx_dir, exist_ok=True)
    found = {}
    ds, cl = ds_sessions(since), claude_sessions(since)
    paths = [("ds", m, p) for m, p in ds] + [("claude", m, p) for m, p in cl]
    log("sessions to read: %d bina-ds, %d claude" % (len(ds), len(cl)))
    t0 = time.time()
    for i, (kind, mtime, p) in enumerate(paths):
        key = re.sub(r"[^A-Za-z0-9_.-]", "_", p)[-140:] + ".%d.v%d" % (int(mtime), VERSION)
        cache = os.path.join(idx_dir, key + ".json")
        rows = jload(open(cache).read()) if os.path.exists(cache) else None
        if rows is None:
            rows = [[w.msgs, w.row()] for w in (scan_ds(p) if kind == "ds" else scan_claude(p))]
            with open(cache, "w") as f:
                json.dump(rows, f, ensure_ascii=False)
        for msgs, row in rows:
            for m in msgs:
                found.setdefault(m, []).append(row)
        if i % 25 == 0 or i == len(paths) - 1:
            log("read %d/%d logs in %ds — %d messages found in them" % (i + 1, len(paths), time.time() - t0, len(found)))
    return found


# ── the facts ────────────────────────────────────────────────────────────────────────────────────────────────────

def dated(mid, hm, handed, known):
    """When the owner wrote msg `mid`, from the «HH:MM» it was handed on with: the day is the one that puts it between
    the nearest messages the office has a time for (a renewed session is handed days-old messages, so its own clock
    does not give the day); among several, the latest not after it was handed. → epoch seconds"""
    lo = max((t for k, t in known if k < mid), default=None)
    hi = min((t for k, t in known if k > mid), default=None)
    h, m = int(hm[:2]), int(hm[3:])
    # with no earlier time known, from the day before it was handed: «23:50» handed at 00:10 was written the day before
    day = datetime.datetime.fromtimestamp(lo if lo else handed - 86400, datetime.timezone.utc).replace(
        hour=h, minute=m, second=0, microsecond=0)
    fits = []
    while day.timestamp() <= (hi or handed) + 60:
        t = day.timestamp()
        if (lo is None or t >= lo - 60) and t <= handed + 60:
            fits.append(t)
        day += datetime.timedelta(days=1)
    return max(fits) if fits else handed


def bucket(s, table):
    if s is None:
        return "none"
    for lim, name in table:
        if s < lim:
            return name
    return ">=" + table[-1][1][1:] if table is FINE else ">=1s"


SIGNALS = {
    "read_item": re.compile(r"project-pln\s+tasks\s+(show|list|comments)"),
    "read_desk": re.compile(r"telegram\s+desk\s+(show|list)|azaria-group\s+(desk|feed)|telegram\s+chat\b"),
    "read_media": re.compile(r"telegram\s+media\b"),
    "read_docs": re.compile(r"AGENTS\.md|AGENT\.md|context/|BRIEF\.md|DESK\.md|README"),
    "opened_item": re.compile(r"project-pln\s+tasks\s+new"),
    "said_in_group": re.compile(r"say-group|azaria-group\s+say"),
    "desk_verb": re.compile(r"telegram\s+desk\s+(take|promise|done|answer|reopen|drop)"),
    "git_commit": re.compile(r"git\s+commit"),
    "docker_or_dc": re.compile(r"scripts/dc\b|docker\s"),
    "browser": re.compile(r"\bb42\b|browser42"),
}


def facts(args, log):
    since = time.time() - args.days * 86400
    log("desk …")
    # message numbers repeat across chats: every record is this group's, by its chat (desk._chat_of)
    desk = [r for r in json.loads(subprocess.run([os.path.join(REPO, "dgo"), "telegram", "desk", "list", "--all", "--json"],
                                                 capture_output=True, text=True, check=True, cwd=REPO).stdout)
            if str(r.get("chat_id")) == CHAT]
    log("redis …")
    msgs = {int(k): jload(v, {}) for k, v in rhash("dgo:desk:msgs:" + CHAT).items() if k.isdigit()}
    route_sess = {int(k.split(":")[1]): jload(v, {}) for k, v in rhash("dgo:desk:route-session").items()
                  if k.split(":")[0] == CHAT}
    route_ans, route_ack = {}, {}
    for k in [x for x in redis("--scan", "--pattern", "dgo:desk:route-ans:%s:*" % CHAT) if x]:
        v = jload(redis("GET", k)[0], [])     # [[msg, text], …], or one message number
        v = v if isinstance(v, list) else [[v]]
        route_ans[int(k.rsplit(":", 1)[1])] = [a[0] for a in v if isinstance(a, list) and a and isinstance(a[0], int)]
    for k in [x for x in redis("--scan", "--pattern", "dgo:desk:route-ack:%s:*" % CHAT) if x]:
        v = redis("GET", k)[0]
        if v.strip().isdigit():
            route_ack[int(k.rsplit(":", 1)[1])] = int(v)
    log("desk %d records, %d group messages (from msg %d), %d routed" % (len(desk), len(msgs), min(msgs), len(route_sess)))
    found = index_sessions(args.work, since, log)

    # Every message of the owner since: the desk's record while it has one, else the group's store, else the words a
    # session was handed — the desk prunes a closed request after 14 days and the store keeps 3000 messages (from msg
    # 1305, 2026-11-18, when this was written), so the month's first half is only in the sessions' logs.
    owner = lambda sid, name: sid == OWNER_ID or (sid is None and name == "ED")   # an old record has no id: its name
    reqs = {int(r["message_id"]): dict(r, source="desk") for r in desk if owner(r.get("sender_id"), r.get("sender"))}
    for mid, m in msgs.items():
        if mid not in reqs and owner(m.get("sender_id"), m.get("sender")):
            reqs[mid] = {"message_id": mid, "at": m.get("at"), "text": m.get("text"), "source": "group-store",
                         "media": {"kind": "file"} if m.get("media") else None}
    known = sorted([(k, epoch(v.get("at"))) for k, v in msgs.items() if epoch(v.get("at"))]
                   + [(int(r["message_id"]), epoch(r.get("at"))) for r in desk if epoch(r.get("at"))])
    for mid, ws in found.items():
        if mid <= 0 or mid > max(msgs) + 100:
            continue                              # a replay's made-up number (a model comparison ran on 0, 990000…)
        h = next(((w["heard"][str(mid)], w) for w in sorted(ws, key=lambda w: w["t"])
                  if (w.get("heard") or {}).get(str(mid))), None)
        if not h or h[0]["who"] != "ED":
            continue
        r = reqs.get(mid)
        if r is None:
            reqs[mid] = {"message_id": mid, "at": iso(dated(mid, h[0]["hm"], epoch(h[1]["t"]), known)),
                         "text": h[0]["text"].split("DESK SWEEP")[0].strip(), "reply_to": h[0]["reply_to"],
                         "source": "session", "at_precision": "minute",
                         "media": {"kind": "file"} if "telegram media" in h[0]["text"] else None}
        elif r["source"] == "group-store":        # the store keeps 600 characters and no reply; the session has both
            r["reply_to"] = h[0]["reply_to"]
            # a Claude transcript may hold the relay's sweep glued to his words in one message (msg 1601)
            words = h[0]["text"].split("DESK SWEEP")[0].strip()
            if len(words) > len(r.get("text") or ""):
                r["text"] = words
    said = sorted((k, epoch(v.get("at")), norm(v.get("text"))) for k, v in msgs.items()
                  if v.get("sender") == "Azaria" and epoch(v.get("at")))
    # a session handed a message it did nothing with before the next has no model in that window: the session's own
    model_of = {w["session"]: w["model"] for ws in found.values() for w in ws if w.get("model")}

    rows = []
    for mid, r in sorted(reqs.items()):
        t0 = epoch(r.get("at"))
        if not t0 or t0 < since:
            continue
        ans_ids = sorted(set(int(a) for a in (r.get("answers") or []))
                         | set(route_ans.get(mid, [])) | ({route_ack[mid]} if mid in route_ack else set()))
        answers = []
        for a in ans_ids:
            m = msgs.get(a)
            if m and a > mid and epoch(m.get("at")):
                answers.append({"msg": a, "at": m["at"], "s": round(epoch(m["at"]) - t0, 3), "text": scrub(m.get("text"), 600),
                                "by": "desk" if a in (r.get("answers") or []) else "route"})
        rs = route_sess.get(mid) or {}
        routed = r.get("routed") or rs.get("label") or ""
        wins = sorted(found.get(mid, []), key=lambda w: w["t"])
        # the session that took it: a route's own (a bina-ds id; a Claude route's desktop id is not its transcript's,
        # so the Claude window), else the first session that did anything with it (a renewed answerer is handed the
        # backlog again); a desk lane's work on it comes after, and is its own list
        handed = [w for w in wins if w.get("kind", "message") == "message"] or wins
        primary = next((w for w in handed if rs.get("sid") and w["session"] == rs["sid"]), None)
        if primary is None and routed.startswith("claude/"):
            primary = next((w for w in handed if w["store"] == "claude"), None)
        if primary is None and handed:
            primary = next((w for w in handed if w["n_tools"] or w["texts"]), handed[0])
        if primary and not primary.get("model"):
            primary["model"] = model_of.get(primary["session"], "")
        if not routed and primary and primary.get("route"):
            routed = primary["model"]             # a route whose key expired (7 days): its session says it was one
        say = lambda w: [norm(a) for _, _, a in w["tools"] if re.search(r"say-group|azaria-group\s+say", a)
                         and (w["shared"] == 1 or re.search(r"--for\s+%d\b" % mid, a))]
        # The first reply he saw: the desk's link — or one earlier, when the desk linked only a later report (the
        # readers of batches 01 and 02 found such rows) or nothing (a pruned record): the bot's first message, posted
        # while a session handed his message was working, that carries that session's words — its own text (the relay
        # posts a route's words as they are) or its `say-group --for <msg> "…"` command (the group's answerer). A
        # session handed a backlog answers each by its number: there only `--for <msg>` says whose answer it is.
        for w in wins:
            lo = epoch(w["t"])
            hi = lo + (w.get("work_s") or 0) + 120
            starts = [norm(x)[:30] for _, x in w["texts"] if len(norm(x)) >= 12] if w["shared"] == 1 else []
            posted = say(w)
            if not starts and not posted:
                continue
            hit = next((k for k, at, tx in said if k > mid and max(lo - 1, t0 - 1) <= at <= hi
                        and (any(tx.startswith(s) for s in starts)
                             or (len(tx) >= 12 and any(tx[:20] in p for p in posted)))), None)
            if hit and all(a["msg"] != hit for a in answers):
                answers.append({"msg": hit, "at": msgs[hit]["at"], "s": round(epoch(msgs[hit]["at"]) - t0, 3),
                                "text": scrub(msgs[hit].get("text"), 600), "by": "text-match"})
        answers.sort(key=lambda x: x["s"])
        first = answers[0] if answers else None
        if first:
            # the desk counts a reply posted under his message; whether it carries the words of the session that took
            # it says if the first thing he saw was that session's answer or another session's (msg 4614: 4616 was the
            # answerer's reply to the message before, under his). A route's quick «opening» (quick.py: the model's
            # first words, before its session works) is its own kind; a reply with no words (a file) is «other».
            own = [norm(x)[:30] for _, x in (primary or {}).get("texts", []) if len(norm(x)) >= 12]
            head = norm(first["text"])[:30]
            first["kind"] = ("opening" if route_ack.get(mid) == first["msg"] else
                             "session" if len(head) >= 12 and (
                                 any(head.startswith(s) or s.startswith(head) for s in own)
                                 or any(head[:20] in p for p in (say(primary) if primary else [])))
                             else "other")
        unknown = not first and ((ans_ids and min(ans_ids) < min(msgs)) or mid < min(msgs))
        # a time read off a session's «HH:MM» head is up to 59 s early: a latency whose minute crosses a bucket's edge
        # says nothing about that bucket
        late = r.get("at_precision") == "minute" and first
        rt = r.get("reply_to")
        quote = msgs.get(int(rt)) if rt else None
        rows.append({
            "msg": mid, "at": r.get("at"), "at_precision": r.get("at_precision") or "s", "source": r["source"],
            "text": scrub(r.get("text_at_receipt") or r.get("text"), 1500),
            "edited_to": scrub(r.get("text"), 1500) if r.get("text_at_receipt") else None,
            "reply_to": rt, "reply_to_text": scrub((quote or {}).get("text"), 400) if quote else None,
            "reply_to_sender": (quote or {}).get("sender"),
            "media": (r.get("media") or {}).get("kind"),
            "door": ("route:" + routed) if routed else ("answerer:" + (primary or {}).get("model", "?") if primary else "?"),
            "model": routed or (primary or {}).get("model") or "",
            "latency_s": first["s"] if first else None,
            "bucket": "unknown" if unknown or (late and bucket(first["s"] - 60, BUCKETS) != bucket(first["s"], BUCKETS))
            else bucket(first["s"] if first else None, BUCKETS),
            "bucket_fine": "unknown" if unknown or (late and bucket(first["s"] - 60, FINE) != bucket(first["s"], FINE))
            else bucket(first["s"] if first else None, FINE),
            "first_answer": first, "answers_n": len(answers), "answers": answers[:3],
            "commands_n": (primary or {}).get("n_tools", 0),
            "commands_all_sessions": sum(w["n_tools"] for w in wins),
            "work_s": (primary or {}).get("work_s"),
            "session": primary,
            "other_sessions": [{k: w.get(k) for k in ("store", "session", "kind", "t", "model", "n_tools", "work_s", "shared")}
                               for w in wins if w is not primary],
            "lanes_n": sum(1 for w in wins if w.get("kind") == "lane"),
            # what the session that took it did (every command, whole), and what any session handed it did
            "signals": (primary or {}).get("signals") or {k: False for k in SIGNALS},
            "signals_any": {k: any((w.get("signals") or {}).get(k) for w in wins) for k in SIGNALS},
            "desk": {"state": r.get("state"), "items": r.get("items") or [], "proof": scrub(r.get("proof"), 400),
                     "promises": len(r.get("promises") or []),
                     "promises_unkept": sum(1 for p in (r.get("promises") or []) if not p.get("kept") and not p.get("superseded")),
                     "reopened": any(h.get("state") == "reopened" for h in (r.get("history") or [])),
                     "dropped_why": scrub(next((h.get("note") for h in reversed(r.get("history") or [])
                                                if h.get("state") in ("dropped", "failed")), None), 300)},
        })
    rows.sort(key=lambda x: x["msg"])
    os.makedirs(args.work, exist_ok=True)
    with open(os.path.join(args.work, "facts.jsonl"), "w") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    log("facts: %d requests → %s" % (len(rows), os.path.join(args.work, "facts.jsonl")))


# ── judging and the merge ────────────────────────────────────────────────────────────────────────────────────────

JUDGED = ("context_given", "context_found", "did", "best", "verdict", "pattern")


def compact(row):
    """A row as a judge reads it: the facts that decide, short."""
    s = row.get("session") or {}
    texts = [x for _, x in (s.get("texts") or [])]
    first = row.get("first_answer") or {}
    return {"msg": row["msg"], "at": row["at"], "text": row["text"][:900], "edited_to": row.get("edited_to"),
            "reply_to": row["reply_to"], "reply_to_text": (row["reply_to_text"] or "")[:300] or None, "media": row["media"],
            "door": row["door"], "latency_s": row["latency_s"], "first_kind": first.get("kind"),
            "commands_n": row["commands_n"], "lanes_n": row.get("lanes_n"), "brief_has": s.get("brief_has"),
            "commands": [f"{t}s {n}: {a[:120]}" for t, n, a in (s.get("tools") or [])[:20]],
            "agent_texts": ([texts[0][:400]] if texts else []) + ([texts[-1][:600]] if len(texts) > 1 else []),
            "answers": [a["text"][:300] for a in row["answers"][:2]], "desk": row["desk"]}


def previous(out):
    """msg → row of the dataset as the last merge wrote it ({} on the first run). The dataset GROWS: a request older
    than --days, or one the office's records no longer hold (the desk prunes, a session log is deleted), keeps the row
    it had — the owner's msg 4614: «להוסיף ולנתח אותו כל הזמן»."""
    p = os.path.join(out, "requests.jsonl.gz")
    if not os.path.exists(p):
        return {}
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return {r["msg"]: r for r in (jload(x) for x in f) if r}


def judgments(work):
    """msg → (its judged keys, when they were written) from <work>/judged/*.jsonl. The file written LAST wins — a row
    judged again on corrected facts, or by hand — by its time, not its name (`new-…` sorts after `gold`)."""
    judged = {}
    files = sorted(glob.glob(os.path.join(work, "judged", "*.jsonl")), key=lambda p: (os.path.getmtime(p), p))
    for p in files:
        t = os.path.getmtime(p)
        for line in open(p):
            j = jload(line)
            if j and "msg" in j:
                judged[int(j["msg"])] = ({k: scrub(j.get(k), 1200) if isinstance(j.get(k), str) else j.get(k)
                                          for k in JUDGED}, t)
    return judged


def batches(args, log):
    """The facts cut into judging batches — with --new, only the rows no judge has read yet (the daily run's)."""
    rows = [json.loads(x) for x in open(os.path.join(args.work, "facts.jsonl"))]
    d = os.path.join(args.work, "batches")
    os.makedirs(d, exist_ok=True)
    if args.new:
        done = set(judgments(args.work)) | {m for m, r in previous(args.out).items() if r.get("judged")}
        # a request still in flight is not judged: its outcome is not settled (msg 4630 had no reply 15 min in, its
        # answerer's provider refusing), and a judgment stays with its row
        ripe = time.time() - args.settle * 3600
        rows = [r for r in rows if r["msg"] not in done and (epoch(r.get("at")) or 0) <= ripe]
        # an earlier day's batches go: their rows are judged, or they are cut again here (never judged twice)
        for p in glob.glob(os.path.join(d, "new-*.jsonl")):
            os.remove(p)
        # the cut, once: stats --report reads the window this run judged from it, so no day is counted twice or lost
        cut = jload(open(os.path.join(args.work, "cut.json")).read(), {}) if os.path.exists(
            os.path.join(args.work, "cut.json")) else {}
        with open(os.path.join(args.work, "cut.json"), "w") as f:
            json.dump({"cut": ripe, "reported_to": cut.get("reported_to")}, f)
    stem = time.strftime("new-%Y%m%d-%H%M-", time.gmtime()) if args.new else ""
    n = 0
    for i in range(0, len(rows), args.size):
        with open(os.path.join(d, "%s%02d.jsonl" % (stem, i // args.size)), "w") as f:
            for row in rows[i:i + args.size]:
                f.write(json.dumps(compact(row), ensure_ascii=False) + "\n")
        n += 1
    log("%d batches of ≤%d rows (%d rows) → %s/%s*" % (n, args.size, len(rows), d, stem))


CSV = ("msg", "at", "text", "door", "first_reply_s", "bucket", "bucket_fine", "commands", "context_given",
       "context_found", "verdict", "pattern", "did", "best", "items", "desk_state")


def merge(args, log):
    fresh = {r["msg"]: r for r in (json.loads(x) for x in open(os.path.join(args.work, "facts.jsonl")))}
    judged, old = judgments(args.work), previous(args.out)
    # A judged row is kept with the facts it was judged on: re-derived later, a request comes back with LESS (the desk
    # pruned its record after 14 days, the group's store its time after 3000 messages — the second reader), and its
    # judgment would no longer match its facts. A judgment written after the row's own (`judged_at`) replaces it, on
    # the facts of now; a row not judged yet takes the facts of now every day.
    rows = {}
    for m in set(fresh) | set(old):
        prev, j = old.get(m), judged.get(m)
        newer = j and j[1] > ((prev or {}).get("judged_at") or 0)
        if prev and prev.get("judged") and not newer:
            rows[m] = prev
        elif m in fresh:
            rows[m] = dict(fresh[m], judged=j[0] if j else None, judged_at=j[1] if j else None)
        else:                     # gone from the records: its row as it was, with a newer judgment if one came
            rows[m] = dict(prev, judged=j[0], judged_at=j[1]) if newer else prev
    fresh = set(fresh)
    rows = [rows[m] for m in sorted(rows)]
    # gzip: ~8 MB of rows a version is 1.6 MB, and the rows quote the commands the agents ran — data, never code a
    # gate should read as a writer of the office's state (state-writer-lint read two quoted `sed -i` as writers)
    out = os.path.join(args.out, "requests.jsonl.gz")
    with gzip.open(out + ".part", "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(out + ".part", out)
    # …and the same rows' key columns for a spreadsheet: what the owner opens on his phone (whole or not at all: a
    # cut file uploaded with --replace would put the good one in the trash)
    sheet = os.path.join(args.out, "owner-requests.csv")
    with open(sheet + ".part", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CSV)
        for r in rows:
            j = r.get("judged") or {}
            w.writerow([r["msg"], (r.get("at") or "")[:16].replace("T", " "), (r.get("text") or "")[:300], r.get("door"),
                        r.get("latency_s"), r.get("bucket"), r.get("bucket_fine"), r.get("commands_n"),
                        j.get("context_given"), j.get("context_found"), j.get("verdict"), j.get("pattern"),
                        j.get("did"), j.get("best"), " ".join((r.get("desk") or {}).get("items") or []),
                        (r.get("desk") or {}).get("state")])
    os.replace(sheet + ".part", sheet)
    n_judged = sum(1 for r in rows if r.get("judged"))
    log("requests: %d rows (%d judged; %d no longer in the records) → %s"
        % (len(rows), n_judged, sum(1 for r in rows if r["msg"] not in fresh), out))
    count = lambda key: sorted(((v, sum(1 for r in rows if key(r) == v)) for v in {key(r) for r in rows}),
                               key=lambda x: -x[1])
    print(json.dumps({"rows": len(rows), "judged": n_judged,
                      "bucket": count(lambda r: r["bucket"]), "bucket_fine": count(lambda r: r["bucket_fine"]),
                      "door": count(lambda r: r["door"]),
                      "context_given": count(lambda r: (r.get("judged") or {}).get("context_given")),
                      "context_found": count(lambda r: (r.get("judged") or {}).get("context_found")),
                      "verdict": count(lambda r: (r.get("judged") or {}).get("verdict")),
                      "pattern": count(lambda r: (r.get("judged") or {}).get("pattern"))}, ensure_ascii=False, indent=1))


def stats(args, log):
    """The measures he asked for, over the requests written in a window → one JSON object: what the item's daily line
    says. --report (the daily run): from where the last report ended to the cut `batches --new` made — so a late, a
    skipped or a failed day is counted once — and the report's end is recorded. Without it: --days long, ending
    --settle hours ago, and nothing recorded."""
    import statistics
    cutf = os.path.join(args.work, "cut.json")
    cut = jload(open(cutf).read(), {}) if os.path.exists(cutf) else {}
    if args.report and cut.get("cut"):
        hi = cut["cut"]
        lo = cut.get("reported_to") or hi - args.days * 86400
    else:
        hi = time.time() - args.settle * 3600
        lo = hi - args.days * 86400
    rows = [r for r in previous(args.out).values() if lo < (epoch(r.get("at")) or 0) <= hi]
    jj = [r["judged"] for r in rows if r.get("judged")]
    lat = [r["latency_s"] for r in rows if r.get("latency_s") is not None and r.get("bucket") != "unknown"]
    cmd = [r["commands_n"] for r in rows if r.get("session")]
    tally = lambda vals: dict(sorted(((v, vals.count(v)) for v in set(vals)), key=lambda x: -x[1]))
    print(json.dumps({
        "from": iso(lo), "to": iso(hi), "requests": len(rows), "judged": len(jj),
        "bucket": tally([r.get("bucket") for r in rows]),
        "median_first_reply_s": round(statistics.median(lat)) if lat else None,
        "median_commands": statistics.median(cmd) if cmd else None, "requests_30_commands": sum(c >= 30 for c in cmd),
        "door": tally([(r.get("door") or "?").split("/")[0] for r in rows]),
        "context_given": tally([j.get("context_given") for j in jj]),
        "context_found": tally([j.get("context_found") for j in jj]),
        "verdict": tally([j.get("verdict") for j in jj]), "pattern": tally([j.get("pattern") for j in jj]),
        "worst": [r["msg"] for r in rows if (r.get("judged") or {}).get("verdict") in ("bad", "no_answer")],
        "dataset_rows": len(previous(args.out)),
    }, ensure_ascii=False, indent=1))
    if args.report and cut.get("cut"):
        with open(cutf, "w") as f:
            json.dump(dict(cut, reported_to=hi), f)


#: the values RUBRIC.md allows, per judged key
ALLOWED = {"context_given": {"yes", "partial", "no"}, "context_found": {"yes", "partial", "no", "not_needed"},
           "verdict": {"good", "partial", "bad", "no_answer"},
           "pattern": {"slow_first_answer", "wrong_context", "ignored_media", "asked_instead_of_doing",
                       "promise_no_delivery", "over_explored", "claimed_unverified", "misread_request",
                       "provider_failure", "no_answer", "other", "none"}}


def check(args, log):
    """Each judged daily batch against its batch: the same messages in the same order, the keys exactly, the rubric's
    values. A judgment on the wrong row would pass a line count and overwrite another row's (the second reader): a
    file that fails is moved to <work>/rejected/, so its rows are cut again tomorrow. Exit 1 when one failed."""
    bad = 0
    for p in sorted(glob.glob(os.path.join(args.work, "batches", "new-*.jsonl"))):
        want = [json.loads(x)["msg"] for x in open(p)]
        out = os.path.join(args.work, "judged", os.path.basename(p))
        got = [jload(x) for x in open(out)] if os.path.exists(out) else None
        why = ("not judged" if got is None else
               "the messages differ: %s → %s" % (want, [j and j.get("msg") for j in got]) if [j and j.get("msg") for j in got] != want else
               next(("msg %s: %s" % (j["msg"], k) for j in got for k in ("msg",) + JUDGED
                     if set(j) != {"msg", *JUDGED} or (k in ALLOWED and j.get(k) not in ALLOWED[k])
                     or (k in ("did", "best") and not str(j.get(k) or "").strip())), None))
        if why:
            bad += 1
            log("%s: %s" % (os.path.basename(p), why))
            if got is not None:
                os.makedirs(os.path.join(args.work, "rejected"), exist_ok=True)
                os.replace(out, os.path.join(args.work, "rejected", os.path.basename(p)))
        else:
            log("%s: %d rows, judged right" % (os.path.basename(p), len(want)))
    sys.exit(1 if bad else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("stage", choices=("facts", "batches", "check", "merge", "stats"))
    ap.add_argument("--work", required=True, help="a scratch folder: the index, facts and judging batches")
    ap.add_argument("--days", type=float, default=30)
    ap.add_argument("--size", type=int, default=80, help="rows per judging batch")
    ap.add_argument("--new", action="store_true", help="batches: only the rows no judge has read yet")
    ap.add_argument("--settle", type=float, default=12, help="batches --new: hours a request is left to settle first")
    ap.add_argument("--report", action="store_true", help="stats: the window since the last report, and record it")
    # the rows are his words and the agents' transcripts: they live in the office's drive, never in the tree (G92: a
    # conversation is kept in the office's own store), so they are written beside the work, not beside this file
    ap.add_argument("--out", default=None, help="where requests.jsonl.gz goes (default: --work)")
    a = ap.parse_args()
    a.out = a.out or a.work
    log = lambda m: print("[dataset] %s %s" % (time.strftime("%H:%M:%S"), m), file=sys.stderr, flush=True)
    {"facts": facts, "batches": batches, "check": check, "merge": merge, "stats": stats}[a.stage](a, log)


if __name__ == "__main__":
    main()
