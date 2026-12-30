#!/usr/bin/env python3
#: desk — every request the owner makes in the group, as a record that moves until it is done:
#:   ./dgo telegram desk list [--all] [--json]          the open requests, oldest first
#:   ./dgo telegram desk show <msg>                      one request, with its items, answers and promises — or any
#:                                                        other message of the group, whole, as the desk keeps it
#:   ./dgo telegram desk take <msg> <DGO-n> [<DGO-m>…]   it is worked on: DGO-n holds it (done waits for it alone),
#:                                                        the others are items it touches                → 👨‍💻
#:   ./dgo telegram desk promise <msg> "<what>" [--hours 24]   a promise made in an answer, to be kept
#:   ./dgo telegram desk keep <msg> --proof "<what he opens or sees>"   the promise owed now is kept, on its proof
#:   ./dgo telegram desk done <msg> --proof "<what he opens or sees>"   live and seen, the item that holds it closed → 💯
#:   ./dgo telegram desk close <msg>                     he has it                                → 🏆
#:   ./dgo telegram desk reopen <msg> ["<why>"]          he says it does not work                 → 👨‍💻
#:   ./dgo telegram desk note <msg> "<what>" [--kind research|progress|incident] [--on DGO-n]   what the work found,
#:                                                        went through or was blocked by — kept on the record AND on
#:                                                        the item that holds it (or the one --on names), once a day
#:   ./dgo telegram desk drop <msg> "<why>"              not a request: a question answered, a thanks → 💯
#:   ./dgo telegram desk drop <msg> "<why>" --answer <M>   a question taken under an item, answered by the bot's
#:                                                        msg M (one of its answers): it ends, its items stay open → 💯
#:   ./dgo telegram desk block <msg> "<what he must do>" --proof "<what shows it is his>"   his step: out of every
#:                                                        sweep and lane until it moves (reopen, done, drop) — DGO-3246
#:   ./dgo telegram desk answer <msg> <answer_msg>       a message of the bot answers it (the relay records
#:                                                        this by itself for an answer sent with `say-group --for`)
#
# WHY IT EXISTS (DGO-1352). Read message by message, the group of 2026-11-03/04 shows one failure in many shapes:
# every message got an answer and almost none got done. The answer was the deliverable — «✍ קיבלתי (DGO-…)», a
# promise («אעדכן כאן כשהכל מושלם»), and the turn ended. Nothing remembered the request after the reply, nothing
# remembered the promise, and the marks said what the answerer wrote, not what happened: 👀 came from the relay and
# ✍ 👌 🏆 never came at all, because the answerer was never told a message's number. Of 45 items the thread named,
# 8 were completed — while delivered work sat in backlog and «started» work had nobody on it.
#
# So a request is a RECORD here, not a reply. The relay writes it when the message arrives (⚡); the answerer moves
# it with the verbs above; the marks on the owner's message follow the record, set by the bot; and the relay's
# sweep reads the records and hands the answerer what is still open — between his messages too, which is the part
# that never happened before (an answerer that only wakes on a new message stops the moment it replies).
#
# THE RULES THE VERBS HOLD (each one is a failure from the thread):
#   * `done` needs `--proof`: what the owner can open or see himself. «נכנס לקוד», «נדחף», «יעלה בבנייה הבאה» are
#     not done (DGO-1323, DGO-1321, DGO-1336 were all «done» that way and none of them reached his phone).
#   * a promise is recorded when it is made and swept until it is kept («the proof screenshot will come here»
#     never came; the security research «חוזר לכאן עם התוכנית» never came back).
#   * `reopen` exists because «זה לא עובד» is a state, not a new request: the record keeps its items and its history.
#
# STORAGE. The office's redis, which the relay already speaks to: one hash, `dgo:desk:requests`, field
# `<chat_id>:<message_id>`, value a JSON record; and `dgo:desk:msgs:<chat_id>`, the group's recent messages by
# number (owner's and bot's), so an answer can quote the message he replied to after the event stream (capped at
# ~1000 events, mostly news channels) has dropped it. Every change of state is also an event on the stream,
# `desk.request`, so the control centre can show the open requests without asking anyone.
#
# BOUNDED, LIKE THE STREAM. Redis is shared, 256 MB, and refuses writes when full (noeviction); its backup hook
# fails an export on any key with no TTL (platform-base/redis/hooks/backup). So every desk key renews a 30-day
# EXPIRE on each write — the same contract the app's own stream keeps — closed records are pruned after 14 days,
# and the remembered messages are capped. A ledger nobody touched for a month is gone, as the stream is.
# Answers live in their own hash (`dgo:desk:answers`), written by the relay alone, so the relay never rewrites a
# record the answerer is editing at the same second; a record is created with HSETNX, never overwritten.
#
# Environment: REDIS_HOST (redis) REDIS_PORT (6379) REDIS_PASSWORD · CONNECTIONS_URL (http://connections:8990)
#              TELEGRAM_BOT_LABEL («בוט טלגרם ראשי») · DESK_CHAT_ID (the group; else the one record that matches)
#              DESK_TTL_SECONDS (2592000) · the stream's cap and TTL are the one publisher's (flowpub.py, DGO-1402),
#              mounted at /opt/dgo/flowpub.py; its event follows the ledger's REDIS_HOST/REDIS_PORT (follow_redis)
# Exit: 0 done · 2 bad usage · 3 redis, the vault or Telegram refused (its own words) · 4 no such request · 6 the words
#       are not in the DGO's language (kept_language.py, DGO-3486), or a note's head says it was written later than
#       the clock (DGO-3829): nothing was stored or queued.
import argparse
import datetime
import json
import os
import re
import sys
import time

import kept_language

REQUESTS = "dgo:desk:requests"
ANSWERS = "dgo:desk:answers"
#: where a request's file went in the office's drive (`media.saved`, DGO-1805) — the relay's alone, like ANSWERS, so
#: it never rewrites a record the answerer is editing; `load` puts it on the record as `media.path`
FILES = "dgo:desk:files"
#: the sender's EDIT of a request (`message.edited`, DGO-1995) — the relay's alone, like FILES: `load` shows the words
#: as they are now and keeps the words at receipt beside them. Without it a request kept the text it arrived with,
#: and an answerer worked from words the sender had replaced (msg 1129: «…ותצרף לאזור חיפה», edited to «…אולי
#: כגליל מערבי»; a worker built the first and was stopped only by reading Telegram itself)
EDITS = "dgo:desk:edits"
MSGS = "dgo:desk:msgs:%s"
STREAM = "dgo:flow:telegram"           # written through flowpub (_event below), which caps it and renews its TTL
TTL = int(os.environ.get("DESK_TTL_SECONDS") or str(30 * 86400))
KEEP_CLOSED_S = 14 * 86400   # a closed or dropped record is kept this long after its last change, then pruned
MSGS_KEEP = 3000            # the group's messages remembered by number; the oldest beyond this are dropped
TEXT_KEEP = 4096            # a request's own words are kept whole: Telegram's own limit for one message (DGO-3354 —
                            # at 1200, msg 4728 reached the desk and every lane cut mid-word). What arrives is cut first
                            # by its source: the bot at botsource.TEXT_MAX (4000), the account at telegram's app.py (2000).
                            # A message someone REPLIES to is kept as whole (remember, relay_group.line_for)

#: A request's states, in order, and the mark each one puts on the owner's message (the bot's reaction).
#: The four marks are the ones the owner asked for (DGO-1316): received, working, finished, delivered and closed.
#: `dropped` is a message that turned out not to be a request — a question answered, a thanks, an approval
#: recorded on its item — finished (💯) without a proof, so it leaves the sweep instead of being nagged forever.
#: `failed` is a request its model never answered — the model's door refused it, its session never opened or broke
#: on the way, its provider refused it (402, 401, a cap): he was told so in one line and nothing took it (msg 4613).
#: It ends there as `dropped` does, but under 💔, never the 💯 of a request finished (msg 4665, DGO-3316:
#: «גם אם ההודעה נכשלה להגיע לסוכן אל תסמן 💯 זה באג ממש חמור אם כבר על כשל שיהיה 💔» — 4661 and 4663 were refused
#: by the door and read 💯).
#: The marks themselves are his choice from the group's reactions (msg 3828, DGO-3140: «תחליף את אייכון של העיניים,
#: והידיים באלה שסימנתי» — 👀 ✍ 👌 became ⚡ 👨‍💻 💯). This table is their one place: the relay and commands read it.
STATES = ("received", "working", "done", "closed", "dropped", "failed")
MARKS = {"received": "⚡", "working": "👨‍💻", "done": "💯", "closed": "🏆", "dropped": "💯", "failed": "💔"}
#: The state as a person reads it, in the office's language (DGO-3313, msg 4834): the stream's title names it —
#: «msg 4675 · working» in English was read in a Hebrew office's telegram tile (the Hebrew direction's baseline).
STATE_HE = {"received": "התקבלה", "working": "בעבודה", "done": "בוצעה", "closed": "נסגרה",
            "dropped": "בוטלה", "failed": "נכשלה"}
try:
    import language    # the office's language, and the language a reply is written in (DGO-3486, msg 4834)
except ImportError:
    language = None


def state_word(state: str) -> str:
    """The state's word in the office's language — Hebrew on a Hebrew office, the state's own name elsewhere."""
    if language is not None and language.office() == "he":
        return STATE_HE.get(state, state)
    return state
OPEN = ("received", "working")
ENDED = ("done", "closed", "dropped", "failed")
#: What «proof he can see» looks like on the page: a link he opens, or a picture or file he looks at.
PROOF = re.compile(r"https?://\S+|\S+\.(?:png|jpe?g|webp|gif|mp4|webm|pdf)\b", re.I)

#: A NOTE is the session's own trail, kept where the request is rather than in one conversation: what a search
#: found, what was tried and worked, and what got in the way. The owner, msg 3749 (2026-12-07): «אני מקווה שאתה
#: מדווח כל דבר שאני אומר בפליין וכל מחקר והתקדמות במשימה הקיימת וכל תקלה וסיבוך שאתה נתקל כדי שהמידע לא יישאר
#: רק בסשן. הקלוד כבר היה עושה את זה». Before it, a session's research and its complications died with the
#: session: the next one read the same ground again and the owner was told nothing.
#: THREE KINDS, because they are read differently: `research` (what was measured and where it came from),
#: `progress` (what moved, and what is left), `incident` (a complication that cost a round — it also opens an
#: `issues/` file, AGENTS.md rule 12, so the product's own bug is filed and not only narrated).
NOTE_KINDS = ("research", "progress", "incident")
NOTES_KEEP = 200            # one request's notes, recent ones — the item's comments are the long memory
#: A note's comment goes where its subject is, ONCE (DGO-3835, the owner's msg 6298: «נראה שאתה רק מגיב במלא מקומות
#: אותו דבר ולא באמת מתקדם»). On 2026-12-20 one session noted the same words (v0.4.3's seventh candidate red on time)
#: on three requests that wait on that release, and every note went to every item each request named: seven comments
#: on five items, two of them on DGO-3540 in one minute. So the comment goes to the item that HOLDS the request (and
#: to an item it only touched when the note names it, or to the one `--on` names: a wait several requests share is
#: written once, on the blocker's item); no item gets the same words twice in SAID_S, from any request; and a note
#: that says what the request's last note said, once that one reached its item, is not kept at all.
SAID_S = 24 * 3600
#: the stamps a note carries are not what it says: two notes that differ in them alone say the same thing. A stamp is
#: an ISO time («2026-12-20T09:47:38Z», «2026-12-20 09:47Z») or a time that says it is one, by UTC's «Z» («09:37Z») or a
#: blurred minute («09:4x», «21:1x–21:3xZ»). A «20.12» date is kept — «3.12» may be a version — so the same words on
#: another day are another note; a duration («28:41 of its 30:00», «1:52:03»), a version or a measure is kept too.
STAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?Z?"
                   r"|(?<![\d:.])\d{1,2}:(?:[0-5]\d(?::\d\d)?Z|[0-5xX][xX]Z?)(?![0-9A-Za-z])")
#: `reopen` with no words keeps this reason — in the DGO's language, as all the desk keeps (DGO-3486)
REOPENED = {"he": "הבעלים אומר שזה לא עובד", "en": "the owner says it does not work"}
#: Where the office's Plane writes wait when Plane is slow (`apps/project-pln/outbox.py`). A note is queued there,
#: never sent inline: a note that waited two minutes on Plane would be a note nobody writes. Empty = no checkout
#: beside this file (the relay's container), and then the note lives on the record alone, said in the output.
OUTBOX_DIR = os.environ.get("DGO_OUTBOX_DIR", "")


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_at(s: str) -> float:
    try:
        return datetime.datetime.strptime((s or "")[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return 0.0


def field(chat_id, message_id) -> str:
    return "%s:%s" % (int(chat_id), int(message_id))


# ── the record: pure functions, so the rules are tested without redis or Telegram ─────────────────────────────
def new_record(data: dict, at: str = "") -> dict:
    """A request as it arrives: the message's own words, what it replied to, its file — and «received». Who sent it, by
    id (`sender_id`, `out` for the owner's own account): «only approved» asks it of a request still open when the switch
    is turned on (relay_group.sweep — azg-401, the second reader)."""
    return {"chat_id": data.get("chat_id"), "message_id": data.get("message_id"),
            "at": at or now(), "sender": data.get("sender") or "",
            "sender_id": data.get("sender_id"), "out": bool(data.get("out")),
            "text": (data.get("text") or "").strip()[:TEXT_KEEP],
            "reply_to": data.get("reply_to"), "media": data.get("media") or None,
            "state": "received", "items": [], "answers": [], "promises": [], "proof": "",
            "updated": at or now(), "history": [{"at": at or now(), "state": "received", "by": "relay"}]}


def move(rec: dict, state: str, by: str, note: str = "", at: str = "") -> dict:
    """The one way a record changes state. Returns the record (changed in place) — the caller stores it."""
    if state not in STATES:
        raise ValueError("no such state: %s" % state)
    stamp = at or now()
    rec["state"] = state
    rec["updated"] = stamp
    rec.pop("blocked", None)             # a state change is the move a block waits for (block, DGO-3246)
    entry = {"at": stamp, "state": state, "by": by}
    if note:
        entry["note"] = note[:500]
    rec.setdefault("history", []).append(entry)
    return rec


def refs(values) -> list:
    """Each item once, upper case — «DGO-1805,DGO-2118» is two. A record that kept the pair as ONE item queued its note
    on «DGO-1805,DGO-2118,…», which Plane refuses at every replay, and the outbox holds every later write behind it
    (msg 825, 2026-12-09: ten of the office's Plane writes stood still behind it)."""
    out = []
    for v in values or []:
        for it in re.findall(r"[A-Z][A-Z0-9]*-\d+", str(v).upper()):     # «DGO-1805.» or «(DGO-1805)» is DGO-1805
            if it not in out:
                out.append(it)
    return out


def holders(rec: dict) -> list:
    """The item(s) whose work this request IS (DGO-3363): its `holder` alone, and the rest of its items are items it
    only touched, named and noted but never waited on. A record taken before the holder existed is held by every
    item it carries, as it was (DGO-3116)."""
    items = refs(rec.get("items"))
    held = refs([rec.get("holder")])[:1] if rec.get("holder") else []
    return held if held and held[0] in items else items


def take(rec: dict, items: list, by: str = "answerer", at: str = "") -> dict:
    """The request is worked on under these items: the FIRST one holds it (`holder`, which `done` waits for alone), and
    the others are items it touches. A later take moves the holder to the first item it names, and the earlier holder
    stays as an item it touched. Before, every take only appended, and `done` waited for every item: 10 of 50 open
    requests carried more than one, usually the item that held them beside one they had only touched (DGO-3363)."""
    if rec.get("state") in ENDED:
        raise ValueError("msg %s is %s — `desk reopen` it first, with why it is open again"
                         % (rec.get("message_id"), rec.get("state")))
    was, named = rec.get("holder"), refs(items)
    for it in named:
        if it not in rec.setdefault("items", []):
            rec["items"].append(it)
    if named:
        rec["holder"] = named[0]
    said = "holder: %s; items: %s" % (rec["holder"], ", ".join(rec["items"])) if named else \
        "items: " + ", ".join(rec["items"])
    if rec.get("state") != "working":
        move(rec, "working", by, said, at)
    if named and was and named[0] != was:
        # the holder moved: kept apart from the history (whose «working» entries the reports count as a take), so
        # every such move can be counted
        rec.setdefault("holder_moves", []).append({"at": at or now(), "from": was, "to": named[0], "by": by})
        rec["holder_moves"] = rec["holder_moves"][-NOTES_KEEP:]
    return rec


def note_words(what: str, kind: str) -> str:
    """A note's words as kept (refused when empty, or of no known kind) — asked before anything is compared or kept."""
    what = (what or "").strip()
    if not what:
        raise ValueError("note: what was found, moved or blocked — in the words it would be told")
    if kind not in NOTE_KINDS:
        raise ValueError("note: --kind is one of %s" % ", ".join(NOTE_KINDS))
    return what[:4000]


def note(rec: dict, what: str, kind: str = "progress", by: str = "answerer", at: str = "") -> dict:
    """What the work found, moved or was blocked by — ON the request, so it outlives the session that learned it.

    Kept as a list on the record (read by `desk show`, and by every session the relay wakes) and posted as a comment
    on the item that holds it, through the office's Plane outbox (`to_items`). A note whose words the request's last
    note already says is not kept (`repeats`, asked by the verb before this). `on`, the items its comment went to,
    starts empty: a note no comment was queued for (the relay's own, or one whose posting failed) is on no item."""
    what = note_words(what, kind)
    stamp = at or now()
    rec.setdefault("notes", []).append({"at": stamp, "kind": kind, "text": what, "by": by, "on": []})
    rec["notes"] = rec["notes"][-NOTES_KEEP:]
    rec["updated"] = stamp
    return rec


def one_comment(rec: dict, note_row: dict, whole: str = "") -> str:
    """A note as the item's comment says it: its kind and time first, so the item reads as a log. The request's cost
    so far rides with it when the relay has attributed one (DGO-3507, msg 5002), and so does `whole`, what every
    request its item holds has cost together (say_group.item_total) — the cumulative cost of the task he asked for."""
    head = {"research": "מחקר", "progress": "התקדמות", "incident": "תקלה"}.get(note_row.get("kind"), "הערה")
    cost = (rec.get("cost") or {}).get("text") or ""
    item = str(rec.get("holder") or "")
    whole = whole if item and whole != cost else ""
    import say_group                       # the cost line's words, one table with the group's (G136)
    lang = "en" if language is not None and language.office() == "en" else "he"
    words, all_of = say_group.COST_WORDS[lang], say_group.ITEM_WORDS[lang].format(item=item)
    said = ("\n\n" + words + cost + (" · " + all_of + whole if whole else "") if cost
            else "\n\n" + words.rstrip(": ") + " " + all_of + whole if whole else "")
    return "%s · %s UTC (הודעה %s)\n\n%s%s" % (head, str(note_row.get("at") or "")[:16].replace("T", " "),
                                              rec.get("message_id"), note_row.get("text") or "", said)


def _outbox():
    """(the office's outbox module, its directory) — or (None, "") where this file has no checkout beside it."""
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
    d = OUTBOX_DIR or os.path.join(root, ".state", "outbox", "project-pln")
    path = os.path.join(root, "apps", "project-pln", "outbox.py")
    if not os.path.isdir(d) or not os.path.isfile(path):
        return None, ""
    import importlib.util
    spec = importlib.util.spec_from_file_location("dgo_outbox", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, d


def gist(text: str) -> str:
    """What a note says, its stamps (STAMP) and spacing aside: the words two notes are compared by (DGO-3835)."""
    return " ".join(STAMP.sub(" ", text or "").split())


def posted(rec: dict, n: dict) -> list:
    """The items a kept note's comment was queued for (`on`). A note kept before DGO-3835 recorded none, and went to
    every item its request named."""
    return list(n["on"]) if isinstance(n.get("on"), list) else refs(rec.get("items"))


def reached(rec: dict, n: dict) -> list:
    """The items a kept note's words are on: those it was posted to, and those that had them already (`already`)."""
    on = posted(rec, n)
    return on + [it for it in n.get("already") or [] if it not in on]


def repeats(rec: dict, what: str, on: str = ""):
    """The request's last note when `what` says nothing it did not (only its stamps differ) and its words are already on
    every item this one would go to — a «still waiting» that moved nothing, which is neither kept nor posted; None when
    it says something new, or would reach an item the last one did not (its posting failed there, or `on` names
    another: then it is kept and posted) (DGO-3835)."""
    last = (rec.get("notes") or [None])[-1]
    what = (what or "").strip()[:4000]
    if not isinstance(last, dict) or gist(last.get("text")) != gist(what):
        return None
    want, had = targets(rec, {"text": what}, on), reached(rec, last)
    return last if want and all(it in had for it in want) else None


def targets(rec: dict, note_row: dict, on: str = "") -> list:
    """The items a note is a comment on: the one that holds the request (holders: every item of a record taken before
    the holder existed), and an item it only touched when the note names it; `on` alone when given — a wait that
    several requests share, on the blocker's item (DGO-3835). Before, every item the request named got it (DGO-3363)."""
    if on:
        return refs([on])[:1]
    held = holders(rec)
    named = refs([note_row.get("text")])
    return held + [it for it in refs(rec.get("items")) if it not in held and it in named]


def said_on(records, note_row: dict) -> dict:
    """item → (message, at): the items the same words (gist) were POSTED on in the SAID_S before this note, from any
    request in `records` (read before this note was kept), the earliest for each (DGO-3835). A note that found its
    words there already (`already`) posted nothing, and never moves the day on."""
    g, at = gist(note_row.get("text")), str(note_row.get("at") or "")
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(parse_at(at) - SAID_S))
    out = {}
    for x in records or ():
        for n in x.get("notes") or []:
            when = str(n.get("at") or "") if isinstance(n, dict) else ""
            if not when or when < since or when > at or gist(n.get("text")) != g:
                continue
            for ref in posted(x, n):
                if ref not in out or when < out[ref][1]:
                    out[ref] = (x.get("message_id"), when)
    return out


def to_items(rec: dict, note_row: dict, whole: str = "", records=(), on: str = "") -> list:
    """(one line per item) — the note queued as a comment on the items `targets` gives, but never on one that had the
    same words in the last SAID_S, from any request (`said_on`, read in `records`). The items it went to are kept on
    the note (`on`, and `already` for those that had it), so the next note is measured against what was really posted;
    the same words on another request's item are said, with the way to write a shared wait once (DGO-3835)."""
    want = targets(rec, note_row, on)
    note_row["on"] = []
    if not want:
        return []
    said = said_on(records, note_row)
    out, fresh = [], [ref for ref in want if ref not in said]
    for ref in want:
        if ref in said:
            note_row.setdefault("already", []).append(ref)
            out.append("%s: not posted — the same words are on it since %s UTC (the note of msg %s); once in %dh "
                       "(DGO-3835)" % (ref, said[ref][1][:16].replace("T", " "), said[ref][0], SAID_S // 3600))
    if fresh:
        mod, d = _outbox()
        if mod is None:
            return out + ["not on an item (no checkout here to queue the comment; the note is on msg %s)"
                          % rec.get("message_id")]
        text = one_comment(rec, note_row, whole)
        for ref in fresh:
            try:
                # the words as hooks/tasks keeps them, the verb first: a replay runs `tasks <args>` (DGO-3094)
                waiting = mod.queue(d, "comment", ["comment", ref, "--comment", text], [])
                note_row["on"].append(ref)
                out.append("%s: queued for Plane (%s waiting)" % (ref, waiting))
            except Exception as e:                          # noqa: BLE001 — the note is kept either way, and said
                out.append("%s: NOT queued (%s)" % (ref, str(e)[:120]))
    other = sorted((v[1], ref, v[0]) for ref, v in said.items() if ref not in want and v[0] != rec.get("message_id"))
    if other and not on:
        out.append("the same words are on %s too (the note of msg %s): a wait several requests share is ONE note, on "
                   "the blocker's item — `desk note … --on DGO-n` (DGO-3835)" % (other[0][1], other[0][2]))
    return out


def done(rec: dict, proof: str, by: str = "answerer", at: str = "") -> dict:
    """Finished — and SEEN: the proof is what the owner can open or look at himself, never a commit."""
    proof = (proof or "").strip()
    if not PROOF.search(proof):
        raise ValueError("done needs --proof: the link he opens or the screenshot he sees (a URL, or a .png/.jpg/"
                         ".mp4/.pdf), measured from his side — «committed» or «pushed» is not a proof")
    if not rec.get("items"):
        raise ValueError("done before take: name the item(s) this request was carried under first")
    rec["proof"] = proof[:500]
    end_promises(rec, at)
    return move(rec, "done", by, proof, at)


def end_promises(rec: dict, at: str = "") -> None:
    """A finished request owes no promise any more — but finishing it does not KEEP them: «kept» is a promise's own
    proof (`keep`). Before, `done` wrote kept=True on every promise, so 206 of 338 «kept» (12-04 → 12-09, DGO-3094's
    table) measured nothing but the done."""
    stamp = at or now()
    for p in rec.get("promises") or []:
        if not p.get("kept") and not p.get("ended"):
            p["ended"] = stamp


#: a block lasts a week: nothing he does moves the record by itself (an edit writes only its own hash, a reply is a
#: record of its own), so a block nobody lifted comes back to one sweep then, as the reminder (the second reader)
BLOCK_S = 7 * 86400


def waits_on_him(rec: dict, t: float = None) -> bool:
    """Is this open request blocked on his step, and the block still in its week? Every sweep, lane, «stuck» count and
    «something waits» line asks this one question (DGO-3246)."""
    b = rec.get("blocked")
    if not isinstance(b, dict) or rec.get("state") not in OPEN:
        return False
    t = time.time() if t is None else t
    return t - parse_at(b.get("at")) < BLOCK_S


def block(rec: dict, needs: str, proof: str, at: str = "") -> dict:
    """The next step is HIS (a password, an upload, a decision only he makes): the request leaves every sweep and every
    lane until it moves again — a reopen, a done, a drop (move() clears it). Before, the desk had no such state and the
    same finding was measured again on every sweep (msg 1598, 18 days; his msg 4478: «תעביר למצב מחכה לאימות בעלים כדי
    שלא תצטרך לחזור לזה שוב ושוב», DGO-3246). The promises still owed end: nobody carries it now."""
    needs, proof = (needs or "").strip(), (proof or "").strip()
    if rec.get("state") not in OPEN:
        raise ValueError("block: msg %s is %s — only an open request waits on him" % (rec.get("message_id"),
                                                                                    rec.get("state")))
    if not needs:
        raise ValueError("block: what he must do, in the words he would be told (one line)")
    if not proof:
        raise ValueError("block needs --proof: what was measured that shows the step is his")
    stamp = at or now()
    end_promises(rec, stamp)
    rec["blocked"] = {"needs": needs[:300], "proof": proof[:500], "at": stamp}
    rec.setdefault("history", []).append({"at": stamp, "state": rec.get("state"), "by": "answerer",
                                          "note": ("waits on the owner: " + needs)[:500]})
    return rec


def keep(rec: dict, proof: str, at: str = "") -> dict:
    """The promise owed now (the newest one, not superseded) is KEPT — on what he opens or sees, as `done` needs."""
    proof = (proof or "").strip()
    if not PROOF.search(proof):
        raise ValueError("keep needs --proof: the link he opens or the screenshot he sees — a promise is kept when he "
                         "can see what was promised, not when it is said again")
    owed = [p for p in rec.get("promises") or [] if not p.get("kept") and not p.get("superseded")]
    if not owed:
        raise ValueError("keep: msg %s owes no promise (`desk show` lists them)" % rec.get("message_id"))
    owed[-1].update({"kept": True, "kept_at": at or now(), "proof": proof[:500]})
    return rec


#: An item's state groups in Plane that are finished. DGO-3116 (the owner, 12-09 ~18:00, «unclosed tickets that were
#: already completed»): «The desk marks a message done only when every item it carries is closed. A done on an open item
#: is refused, with the reason.» Measured: 72 of 106 «done» (12-04 → 12-09) pointed at open items. STAGED (AGENTS
#: non-negotiable 8): this step SAYS it and keeps it on the record (`open_items`, which the hour can count); the refusal
#: comes once the callers — the answerer, the lanes (their briefs) — close the item first.
#: «Every item it carries» is the item that HOLDS it since DGO-3363 (holders): an item it only touched never keeps a
#: request open — 10 of 50 open requests waited on one that way.
FINISHED = ("completed", "cancelled")
_PLANE, _STATES = [], {}


def _plane_item(ref: str) -> dict:
    """One item by its key, `/work-items/<ref>/` — one request, as `tasks show` reads it — through the relay's own
    Plane client (the office's key from the vault), its state as {id, name, group}. Measured on the HP 12-09: the route
    gives the state as its id alone, so the project's states are read once (5 of them, 0.1 s) and kept."""
    if not _PLANE:
        from commands import Plane
        _PLANE.append(Plane())
    p = _PLANE[0]
    it = p.call("/work-items/%s/" % ref, timeout=10)     # 0.1–0.4 s at rest, 3–7 s under load (tasks.py find)
    st, pid = it.get("state"), it.get("project")
    if isinstance(st, str) and pid:
        if pid not in _STATES:
            got = p.call("/projects/%s/states/" % pid, timeout=10)
            rows = got.get("results", got) if isinstance(got, dict) else got
            _STATES[pid] = {s["id"]: s for s in rows or [] if isinstance(s, dict) and s.get("id")}
        it["state"] = _STATES[pid].get(st) or st
    return it


def item_groups(items: list, read=None) -> dict:
    """{item: the group of its state in Plane} — "missing" when Plane says there is no such item, "" when it did not
    say (no answer, a state given only by its id)."""
    import urllib.error
    read = read or _plane_item
    out = {}
    for ref in refs(items):
        try:
            st = (read(ref) or {}).get("state")
            out[ref] = str(st.get("group") or "") if isinstance(st, dict) else ""
        except urllib.error.HTTPError as e:
            out[ref] = "missing" if e.code == 404 else ""
        except Exception:                                   # noqa: BLE001 — unknown is said as unknown, never a close
            out[ref] = ""
    return out


def open_items(rec: dict, read=None) -> str:
    """The item a «done» leaves open, kept on the record (`open_items`: {item: group}) and said in one line; "" when the
    item that holds it is finished (holders: an item it only touched is never waited on, DGO-3363)."""
    left = {ref: g for ref, g in item_groups(holders(rec), read).items() if g not in FINISHED}
    if left:
        rec["open_items"] = left
    else:
        rec.pop("open_items", None)
        return ""
    said = ", ".join("%s (%s)" % (ref, {"": "Plane did not say", "missing": "no such item"}.get(g, g))
                     for ref, g in left.items())
    return ("desk done: still open in Plane — %s. A request is done when the item that holds it is closed (DGO-3116, "
            "DGO-3363): "
            "close each with its proof (`./dgo project-pln tasks done <DGO-n> --comment \"<what he sees, the link>\"`). "
            "A message that only asked about the item is not done but dropped, on the answer it got (`./dgo telegram "
            "desk drop`, DESK.md). Refused while Plane names an item open (since 2026-12-13); said when Plane did not "
            "answer." % said)


#: a link back into a Telegram chat — the group's own message, usually the answer that was just sent
CHAT_LINK = re.compile(r"https?://t\.me/(?:c/)?[\w-]+/\d+\S*", re.I)


def only_an_answer(proof: str) -> bool:
    """True when every link and file in a proof is a message of a chat — the answer, not what he sees working. Measured
    2026-12-09 (the 24h run DGO-3095, issue «the desk marks his message done on a link to its own reply»): 101 of his 170
    «done» since 12-02 rested on such a link, and 132 named items still open. Said when it happens, not yet refused (AGENTS
    non-negotiable 8: warn first, then refuse)."""
    found = PROOF.findall(proof or "")
    return bool(found) and all(CHAT_LINK.fullmatch(f) for f in found)


def promise(rec: dict, what: str, hours: float = 24.0, at: str = "", by: str = "") -> dict:
    """`by`: who made it (`lane-2`, `desk`, `worker <sid>`, an office) when the caller says — recorded, not yet read: a
    promise of a lane or of the answerer must never re-arm the request it parks, one of anyone else will (DGO-2685)."""
    what = (what or "").strip()
    if not what:
        raise ValueError("promise: what was promised, in the words it was said")
    stamp = at or now()
    due = datetime.datetime.fromtimestamp(parse_at(stamp) + hours * 3600, datetime.timezone.utc)
    # The newest promise is what the answerer owes now: an earlier open one is superseded, not kept — still in the
    # ledger as said, but no longer swept as overdue (a measured step and its next step, DGO-1878 msg 748)
    for p in rec.get("promises") or []:
        if not p.get("kept"):
            p["superseded"] = stamp
    made = {"what": what[:300], "at": stamp, "due": due.strftime("%Y-%m-%dT%H:%M:%SZ"), "kept": False}
    if (by or "").strip():
        made["by"] = by.strip()[:80]
    rec.setdefault("promises", []).append(made)
    return rec


def answered(rec: dict, answer_id) -> dict:
    try:
        a = int(answer_id)
    except (TypeError, ValueError):
        return rec
    if a not in rec.setdefault("answers", []):
        rec["answers"].append(a)
    return rec


def answers_said(rec: dict) -> str:
    """Its answers as a refusal names them — or, with none recorded, the two ways one gets recorded."""
    msg, answers = rec.get("message_id"), ", ".join(str(a) for a in rec.get("answers") or [])
    if answers:
        return "its answers: " + answers
    return ("none is recorded yet: record the bot's message that answered it, `./dgo telegram desk answer %s <M>`, or "
            "answer it, `./dgo telegram say-group --for %s \"<text>\"`" % (msg, msg))


def answer_route(rec: dict) -> str:
    """The one way out for a question taken under an item that carries more than it (DGO-3357, msg 4572 under
    DGO-2366): `take` only adds items, and `done` is refused while Plane names one open. Said with its own numbers, to
    be copied rather than composed — by drop's refusal only: done's refusal names the verb and never this ready
    command, so a request refused at done is not handed a way around it (the second reader)."""
    return ("`./dgo telegram desk drop %s \"<why>\" --answer <M>`, M the bot's message that answered it (%s); its "
            "items stay open with the work" % (rec.get("message_id"), answers_said(rec)))


def drop(rec: dict, why: str, by: str = "answerer", at: str = "", answer=None) -> dict:
    """Not a request after all — a question answered, a thanks, an approval recorded on its item. Finished
    without a proof, and only with the reason, so «dropped» can be read back and argued with.

    A question already taken under an item ends here only with `answer`: one of the bot's messages recorded as its
    answers, kept on the history entry so every such drop can be counted. Its items stay on it untouched — the item
    is the work, and `done` keeps refusing a request whose item Plane names open (DGO-3116); this message only asked
    about it (DGO-3357: msg 4572, answered in 4727, could never leave the desk)."""
    why = (why or "").strip()
    if not why:
        raise ValueError("drop: why this message is not a request (e.g. «a question, answered in msg N»)")
    a = None
    if answer not in (None, ""):
        a = int(answer) if str(answer).strip().isdecimal() else None
        if a is None or a not in [int(x) for x in rec.get("answers") or [] if str(x).isdecimal()]:
            raise ValueError("drop: --answer «%s» is not one of msg %s's answers (%s)"
                             % (str(answer).strip(), rec.get("message_id"), answers_said(rec)))
    if rec.get("items") and a is None:
        raise ValueError("drop: it is carried under %s — a request whose work is that item ends in done once it is "
                         "closed; a question about it that was answered ends with %s"
                         % (", ".join(holders(rec)), answer_route(rec)))
    end_promises(rec, at)
    move(rec, "dropped", by, why, at)
    if a is not None:
        rec["history"][-1]["answer"] = a
    return rec


def fail(rec: dict, why: str, by: str = "route", at: str = "") -> dict:
    """Its model never answered it — the door refused it, its session never opened or broke, its provider refused it —
    and he was told so. It ends there like a drop, never handed to another model (msg 4613), but as a failure (💔),
    never as a request finished (msg 4665, DGO-3316). Only with the reason, so it can be read back."""
    why = (why or "").strip()
    if not why:
        raise ValueError("fail: why its model never answered it (e.g. «the agent door: HTTP 409 … (msg N)»)")
    end_promises(rec, at)
    return move(rec, "failed", by, why, at)


def overdue(rec: dict, t: float) -> list:
    """The promises of an OPEN record that are past due — a finished record owes nothing more."""
    if rec.get("state") not in OPEN:
        return []
    return [p for p in rec.get("promises") or []
            if not p.get("kept") and not p.get("superseded") and not p.get("ended") and parse_at(p.get("due")) <= t]


def carried(rec: dict, t: float) -> list:
    """The promises of an open record still in force — someone is on it until their due time."""
    if rec.get("state") not in OPEN:
        return []
    return [p for p in rec.get("promises") or []
            if not p.get("kept") and not p.get("superseded") and not p.get("ended") and parse_at(p.get("due")) > t]


#: the session that made a promise, as `--by` declares it for a worker the desk started: «worker <sid>», or the id — a
#: session (`local_…`), or a promise of the Claude door's line (`pending-…`, a worker started at its cap: DGO-3670)
MAKER = re.compile(r"(?:worker\s+)?((?:local_|pending-)[0-9a-f]{8}[0-9a-f-]*)", re.I)
#: a worker of the Claude door's line in a promise's words: «worker pending-53002f31: dgo agent orphans…» (msg 5720)
LINE_PROMISE = re.compile(r"\bworker\s+(pending-[0-9a-f]{8}[0-9a-f-]*)", re.I)
#: every session or promise id the words name: a worker is read from them only when it is the one id they name
ANY_ID = re.compile(r"\b(?:local_|pending-)[0-9a-f]{8}", re.I)


def maker(p: dict) -> str:
    """The session of THIS office that made a promise, when its `by` names one; else a promise of the Claude door's line
    its words name; "" otherwise. A SESSION is never read out of the promise's words: «worker local_c54675c9 on the
    Dell …» (msg 4663) names a session of another office, which this office's doors never held — read against the HP's
    list it looked gone, and it was alive on the Dell (DGO-3534). A promise of the line (`pending-…`) is: it is asked of
    the door by its id, never looked for in a list, and only that door's own «dropped» ends it — an id it never gave
    is unknown, never a death. Msg 5720's promise named its worker in its words only, and the line had dropped it four
    hours before the sweep that still called it «overdue» (DGO-3670). Only as «worker pending-…», and only when it is
    the one id the words name: «pending-53002f31 was dropped; re-sent as worker pending-9a1b…» names the dead one too,
    and is never guessed (the second reader) — a promise that would end at once on its predecessor's drop."""
    if not isinstance(p, dict):
        return ""
    m = MAKER.fullmatch(str(p.get("by") or "").strip())
    if m:
        return m.group(1).lower().rstrip("-")
    what = str(p.get("what") or "")
    w = LINE_PROMISE.search(what)
    if not w or len({i.lower() for i in ANY_ID.findall(what)}) != 1:
        return ""
    return w.group(1).lower().rstrip("-")


def _owed(rec: dict) -> list:
    """The promises of an open record still owed: not kept, superseded or ended, due or not."""
    if rec.get("state") not in OPEN:
        return []
    return [p for p in rec.get("promises") or []
            if isinstance(p, dict) and not p.get("kept") and not p.get("superseded") and not p.get("ended")]


def makers(rec: dict) -> set:
    """The sessions that made the promises an open record still owes — the doors are asked only about these."""
    return {maker(p) for p in _owed(rec)} - {""}


#: one listing that misses a session is no death: the Claude door leaves out a session file it reads mid-write («read
#: again next time»), and an account switch hides the other account's sessions — so a maker missing from every door is
#: ended only when it is missing still this long after it was first missed (the second reader, DGO-3534)
MISSING_S = 3600


def end_gone(rec: dict, gone, at: str = "", wait_s: float = MISSING_S) -> list:
    """The promises still owed whose maker session no longer exists end by themselves, each with its reason
    (`ended_why`): the request is then one nobody carries, handed over when it idles, not «promise overdue» at the
    head of every sweep for ever — the only way out was a new promise, the move the sweep forbids (DGO-3534).
    `gone(sid)`: the reason when the office's doors answered and none holds that session, "" when one does, None when
    they could not say — unknown is never a death, and changes nothing. The first listing that misses it marks it
    (`missing_since`), one `wait_s` later that misses it still ends it, and one that holds it clears the mark. A promise
    of the Claude door's line (`pending-…`) is no listing that may miss: its reason is that door's own «dropped», and
    it ends at once — «the worker never started» (DGO-3670). Returns the promises it ended."""
    stamp, out = at or now(), []
    for p in _owed(rec):
        sid = maker(p)
        if not sid:
            continue
        why = gone(sid)
        if why is None:
            continue
        why = str(why or "").strip()
        if not why:
            p.pop("missing_since", None)
            continue
        if sid.startswith("pending-") or parse_at(stamp) - parse_at(p.setdefault("missing_since", stamp)) >= wait_s:
            p["ended"], p["ended_why"] = stamp, why[:300]
            out.append(p)
    return out


def lane_key(rec: dict) -> str:
    """A request as the lanes key it (lanes.py, dgo:desk:lanes): «chat:message»."""
    return "%s:%s" % (rec.get("chat_id"), rec.get("message_id"))


def lanes_held(r) -> set:
    """The requests a desk lane holds now (lanes.py's hash dgo:desk:lanes: lane → {key, …}), as lane_key — an empty set
    when it cannot be read: then a request reads as nobody's lane, as before."""
    try:
        flat = r.cmd("HGETALL", "dgo:desk:lanes") or []
    except Exception:                         # noqa: BLE001 — a list is still printed
        return set()
    out = set()
    for raw in flat[1::2]:
        try:
            v = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(v, dict) and v.get("key"):
            out.add(str(v["key"]))
    return out


def mover(r, session: str) -> dict:
    """Which session ran this verb, and the lane it is (the newest `session` of dgo:desk:lanes) when it is one: kept on
    the history row, beside `by`, which the relay reads and stays «answerer». Without it nobody could count what the
    lanes close by themselves (DGO-3837: 27 «done» in a day, every one «answerer»). {} when the caller names none."""
    sid = re.sub(r"^(?:local_|session-)", "", str(session or "").strip())[:64]
    if not sid:
        return {}
    out = {"session": sid}
    try:
        flat = r.cmd("HGETALL", "dgo:desk:lanes") or []
    except Exception:                         # noqa: BLE001 — a move is never lost to who made it
        return out
    for name, raw in zip(flat[::2], flat[1::2]):
        try:
            v = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(v, dict) and re.sub(r"^(?:local_|session-)", "", str(v.get("session") or "")) == sid:
            out["lane"] = str(name)
    return out


def sign(r, rec: dict, rows: int) -> None:
    """The rows a verb added to the history (after its first `rows`) say who made them. The hook hands the calling
    session's id (hooks/desk)."""
    moved = (rec.get("history") or [])[rows:]
    who = mover(r, os.environ.get("DESK_SESSION", "")) if moved else {}
    for row in moved:
        row.update(who)


def by_lanes(records: list, held) -> set:
    """The requests the desk's lanes carry, as lane_key: each one a lane holds (`held`, lanes.Lanes.keys_held — read
    from dgo:desk:lanes) and the same item's other open requests (lanes.siblings): those its brief named, answered with
    it, once — and one that joined the item later, which waits for that lane as lanes.candidates keeps it (one lane per
    item); the answerer had it when it came."""
    held = {str(k) for k in held or ()}
    if not held:
        return set()
    import lanes                         # here, not at the top: lanes reads waits_on_him from this module
    out = set(held)
    for r in records:
        if lane_key(r) in held:
            out |= {lane_key(s) for s in lanes.siblings(r, records, OPEN)}
    return out


def open_requests(records: list, t: float, stale_s: float = 1800.0, held=()) -> list:
    """What the sweep hands the answerer: open requests idle for `stale_s` that nobody is carrying, and any
    record with a promise past due — oldest first, the ones nobody answered at all before everything else.
    A promise in force holds a request out of the sweep until it is due: that is how a request carried by a
    worker, another session or another office is followed instead of being handed over again every 30 minutes.
    A request a lane carries (`held`), or carries through its item (by_lanes), is the lane's — never handed over,
    overdue or not: msg 4663 headed every sweep on a dead promise while lane-2 carried its item DGO-3313 through msg
    4658, its brief naming 4663 (DGO-3534)."""
    lane = by_lanes(records, held)
    out = []
    for r in records:
        if waits_on_him(r, t):               # his step: out of the sweep until it moves (block, DGO-3246)
            continue
        if lane_key(r) in lane:
            continue
        late = overdue(r, t)
        idle = t - parse_at(r.get("updated") or r.get("at"))
        if late or (r.get("state") in OPEN and idle >= stale_s and not carried(r, t)):
            out.append(r)
    out.sort(key=lambda r: (bool(r.get("answers")), parse_at(r.get("at"))))
    return out


def age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    if seconds < 172800:
        return "%dh" % (seconds // 3600)
    return "%dd" % (seconds // 86400)


def nobody_carries(rec: dict, t: float, held=()) -> str:
    """Why nobody carries an open request whose carrier died: the reason of the last promise its maker could no longer
    keep (end_gone — the session gone, stopped mid-work, or never started), while no promise is still owed (in force
    or only overdue: its maker is not called dead) and no lane (`held`, lane keys) holds it; "" otherwise. Such a
    request is never shown «working»: on 2026-12-17 fourteen sessions died (two restarts, the weekly limit) and the desk
    showed their requests «working» for hours (DGO-3646)."""
    # a promise still owed (in force, or only overdue) has a maker nobody has called dead: it is not «nobody's»
    if rec.get("state") not in OPEN or _owed(rec) or lane_key(rec) in {str(k) for k in held or ()}:
        return ""
    dead = [p for p in rec.get("promises") or [] if isinstance(p, dict) and p.get("ended_why")
            and not p.get("kept") and not p.get("superseded")]
    return str(dead[-1]["ended_why"]) if dead else ""


def one_line(rec: dict, t: float, width: int = 110, held=()) -> str:
    text = " ".join((rec.get("text") or "").split())
    if len(text) > width:
        text = text[:width - 1] + "…"
    why = "" if overdue(rec, t) else nobody_carries(rec, t, held)
    # «working» is said only while someone works on it: its carrier died → «stopped» (DGO-3646)
    state = "stopped" if why and rec.get("state") == "working" else (rec.get("state") or "?")
    bits = ["msg %s" % rec.get("message_id"), state, age(t - parse_at(rec.get("at")))]
    bits.append(",".join(rec.get("items") or []) or "no item")
    if not rec.get("answers"):
        bits.append("NOT ANSWERED")
    late = overdue(rec, t)
    if late:
        bits.append("promise overdue: «%s»" % late[0]["what"][:60])
    elif why:
        # a promise its maker can no longer keep (end_gone): why nobody carries it — «the worker never started» (DGO-3670)
        bits.append("nobody carries it: «%s»" % why[:90])
    if waits_on_him(rec, t):
        bits.append("WAITS ON HIM: «%s»" % str(rec["blocked"].get("needs") or "")[:60])
    return "  ".join(bits) + "  «" + text + "»"


def sweep_text(recs: list, t: float, limit: int = 8) -> str:
    """The message the sweep sends the answerer. Short, in the order to work, and with the one rule that the
    thread proved is not obvious: a reply is not progress. The relay adds orphans_line under it (DGO-3671)."""
    # No capacity gate here any more: «at most two workers, nothing while the load is above 8» held on a machine that is
    # always above 8, so every request became «waiting for capacity» and nothing moved (DGO-2620, 592 promises on 65
    # requests). The relay's lanes (lanes.py) carry the long work; the lanes' one guard is the machine's free memory.
    lines = ["DESK SWEEP — the owner's requests that are still open (oldest first) and that no desk lane carries. "
             "Take the FIRST one now and DO it in this turn if it is small; a big one is taken by the next free lane "
             "of the relay by itself (`./dgo azaria-group status` shows the lanes) — never write a promise only to "
             "move it out of this list: a promise is not progress. Carry it to «done» with proof he can see on his "
             "phone; a reply is not progress. One request per sweep. Repair nothing by hand: nothing under .git, nothing "
             "another worker started (containers, tabs, files) — a broken tool is a blocker you write on the request, "
             "then go on. When the next step is only HIS (a password, an upload, his decision), say it in one line "
             "and `./dgo telegram desk block <msg> \"<what he must do>\" --proof \"<what shows it>\"` — it leaves "
             "every sweep until it moves, never measured again (DGO-3246)."]
    for r in recs[:limit]:
        lines.append("· " + one_line(r, t))
    if len(recs) > limit:
        lines.append("· … and %s more: ./dgo telegram desk list" % (len(recs) - limit))
    return "\n".join(lines)


def plural(n: int, one: str, many: str) -> str:
    return "%d %s" % (n, one if n == 1 else many)


def orphans_line(orphans) -> str:
    """The sweep's line for the checkout's uncommitted files whose writing session left every door (the Claude door's
    `/v1/orphans`, DGO-3671), by item — "" when there are none or the door could not say. Measured 2026-12-18 (DGO-3642):
    after the account switch the desk found lane-2's, e01fc967's and lane-3's uncommitted work only by searching the
    transcripts by hand."""
    rows = (orphans or {}).get("orphans") if isinstance(orphans, dict) else None
    rows = [o for o in rows if isinstance(o, dict)] if isinstance(rows, list) else []
    if not rows:
        return ""
    by = {}
    for o in rows:
        by.setdefault(str(o.get("item") or "no item"), []).append(o)
    items = sorted(by.items(), key=lambda kv: -len(kv[1]))
    shown = ", ".join("%s (%s)" % (k, len(v)) for k, v in items[:6]) + (", …" if len(items) > 6 else "")
    sessions = {str(o.get("session") or o.get("cli")) for o in rows}
    return ("· UNCOMMITTED WORK NOBODY CARRIES: %s changed by %s that left every door — `./dgo azaria orphans` names "
            "each with its session and item. Give each to its item (a note there, for whoever carries it next) or "
            "commit it on its item; never leave it, never revert it blind (DGO-3671). By item: %s"
            % (plural(len(rows), "file", "files"), plural(len(sessions), "session", "sessions"), shown))


# ── redis (the relay's RESP client, passed in) ────────────────────────────────────────────────────────────────
def _json(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def load(r, chat_id, message_id):
    rec = _json(r.cmd("HGET", REQUESTS, field(chat_id, message_id)))
    if rec is not None:
        rec["answers"] = sorted(set(rec.get("answers") or []) | set(answers_of(r, chat_id, message_id)))
        path = r.cmd("HGET", FILES, field(chat_id, message_id))
        if path:
            rec["media"] = {**(rec.get("media") or {}), "path": path}
        with_edit(rec, _json(r.cmd("HGET", EDITS, field(chat_id, message_id))))
    return rec


def with_edit(rec: dict, ed) -> dict:
    """The record as the sender's words are NOW: `text` is the last edit's, `text_at_receipt` the words it arrived
    with, `edited` when. A record with no edit is returned as it is."""
    if isinstance(ed, dict) and ed.get("text") is not None and ed.get("text") != rec.get("text"):
        rec["text_at_receipt"] = rec.get("text") or ""
        rec["text"] = ed["text"]
        rec["edited"] = ed.get("at") or ""
    return rec


def add_edit(r, chat_id, message_id, text: str, at: str = "") -> bool:
    """The sender edited a request: its words as they are now, written by the relay alone (the record the answerer
    may be editing is never rewritten), renewed like every desk key. False when the words did not change — an
    edit of the media or a link preview alone is not a new ask."""
    text = (text or "").strip()[:TEXT_KEEP]
    rec = _json(r.cmd("HGET", REQUESTS, field(chat_id, message_id)))
    if rec is None or rec.get("kept_out"):
        # kept out by «only approved» (commands.kept_out): an edit of it reaches no one either — the record stays
        # as it was, and the relay tells the answerer nothing (the second reader: an edit was the way around the gate)
        return False
    before = _json(r.cmd("HGET", EDITS, field(chat_id, message_id))) or {}
    if text == (before.get("text") if before else rec.get("text")):
        return False
    r.cmd("HSET", EDITS, field(chat_id, message_id), json.dumps({"text": text, "at": at or now()}, ensure_ascii=False))
    r.cmd("EXPIRE", EDITS, TTL)
    return True


def add_file(r, chat_id, message_id, path: str) -> None:
    """The request's file is in the office's drive now: the answerer opens it from the record — a video, a scan —
    instead of asking Telegram again. The record's state and `updated` do not move (a file saved is not a request
    answered); one field, written by the relay alone, renewed like every desk key."""
    if len(str(path)) > 1000:                             # a cut path is a wrong one: none at all is said instead
        raise ValueError(f"a drive path of {len(str(path))} characters is not recorded")
    r.cmd("HSET", FILES, field(chat_id, message_id), str(path))
    r.cmd("EXPIRE", FILES, TTL)


def _publisher():
    """The office's ONE flow.v1 publisher (platform-base/redis/flowpub.py, DGO-1402): mounted at /opt/dgo where an
    app runs this (it wins), else read from the checkout this file sits in (the desk runs from it, hooks/desk).
    None when neither is there — the ledger is written all the same, the stream hears nothing, and the relay says
    so when it starts (relay_group.main)."""
    for where in ("/opt/dgo", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                                           "platform-base", "redis")):
        if os.path.isfile(os.path.join(where, "flowpub.py")):
            if where not in sys.path:
                sys.path.insert(0, where)
            break
    try:
        import flowpub
        return flowpub
    except ImportError:
        return None


_flowpub = _publisher()


def follow_redis(host: str, port: int) -> None:
    """The event goes to the redis the ledger is written to. flowpub dials REDIS_HOST_INTERNAL (else `redis`), never
    REDIS_HOST; the desk and the relay are told their redis by REDIS_HOST — so where that names another one (a
    tunnel, a test redis) the ledger was written there and its event went to `redis:6379` (the second reader,
    DGO-1732). A REDIS_HOST_INTERNAL the container declares is kept."""
    os.environ.setdefault("REDIS_HOST_INTERNAL", host)
    os.environ.setdefault("REDIS_PORT_INTERNAL", str(port))


def _event(r, rec: dict) -> None:
    """`desk.request` on the app's stream, through the one publisher: capped, its TTL renewed, never in the
    ledger's way (a refused event is counted by flowpub, not raised into the answerer's command)."""
    data = {k: rec.get(k) for k in ("chat_id", "message_id", "state", "items", "proof")}
    if _flowpub is not None:
        _flowpub.emit("telegram", "desk.request",
                      "msg %s · %s" % (rec.get("message_id"), state_word(rec.get("state"))), data)


def create(r, rec: dict) -> bool:
    """A new request — written only if no record by that number exists (HSETNX): a replayed or re-read message
    never resets a record that has moved on. True when this call created it."""
    made = r.cmd("HSETNX", REQUESTS, field(rec["chat_id"], rec["message_id"]), json.dumps(rec, ensure_ascii=False))
    r.cmd("EXPIRE", REQUESTS, TTL)
    if made:
        _event(r, rec)
    return bool(made)


def store(r, rec: dict, event: bool = True) -> None:
    """A record the answerer moved. The answers are not written here — they live in ANSWERS (the relay's)."""
    keep = dict(rec, answers=[])
    if isinstance(rec.get("media"), dict) and "path" in rec["media"]:
        # the path lives in FILES alone (load puts it back): a record stored with it would show it in one listing
        # and not in another
        keep["media"] = {k: v for k, v in rec["media"].items() if k != "path"}
    if "text_at_receipt" in keep:
        # …and the sender's edit lives in EDITS alone (load puts it on): the record keeps the words it arrived with
        keep["text"] = keep.pop("text_at_receipt")
        keep.pop("edited", None)
    r.cmd("HSET", REQUESTS, field(rec["chat_id"], rec["message_id"]), json.dumps(keep, ensure_ascii=False))
    r.cmd("EXPIRE", REQUESTS, TTL)
    if event:
        _event(r, rec)


def _answer_map(r) -> dict:
    """ANSWERS holds one field per answer, `<chat>:<msg>:<answer>` — read once into {<chat>:<msg>: [answers]}."""
    out = {}
    for f in r.cmd("HKEYS", ANSWERS) or []:
        parts = str(f).rsplit(":", 1)
        if len(parts) == 2 and parts[1].isdigit():
            out.setdefault(parts[0], []).append(int(parts[1]))
    return out


def answers_of(r, chat_id, message_id) -> list:
    return sorted(_answer_map(r).get(field(chat_id, message_id), []))


def add_answer(r, chat_id, message_id, answer_id) -> None:
    """The bot's message `answer_id` answers request `message_id`. One field per answer: atomic, idempotent."""
    r.cmd("HSET", ANSWERS, "%s:%s" % (field(chat_id, message_id), int(answer_id)), "1")
    r.cmd("EXPIRE", ANSWERS, TTL)


def all_records(r) -> list:
    flat = r.cmd("HGETALL", REQUESTS) or []
    by = _answer_map(r)
    files = r.cmd("HGETALL", FILES) or []                    # each request's saved file, read once — as load() does
    paths = dict(zip((str(k) for k in files[0::2]), files[1::2]))
    edits = r.cmd("HGETALL", EDITS) or []                    # …and its sender's last edit
    eds = dict(zip((str(k) for k in edits[0::2]), edits[1::2]))
    out = []
    for key, raw in zip(flat[0::2], flat[1::2]):
        rec = _json(raw)
        if rec is None:
            continue
        rec["answers"] = sorted(set(rec.get("answers") or []) | set(by.get(str(key), [])))
        if paths.get(str(key)):
            rec["media"] = {**(rec.get("media") or {}), "path": paths[str(key)]}
        with_edit(rec, _json(eds.get(str(key))))
        out.append(rec)
    return out


def prune(r, t: float) -> int:
    """Finished records (done, closed, dropped, failed) leave 14 days after their last change; answers whose request is
    gone — a bot reply to a message that was never a request — leave with them. Returns how many records went."""
    gone, keep = 0, set()
    for rec in all_records(r):
        key = field(rec["chat_id"], rec["message_id"])
        if rec.get("state") in ENDED and t - parse_at(rec.get("updated")) > KEEP_CLOSED_S:
            r.cmd("HDEL", REQUESTS, key)
            gone += 1
        else:
            keep.add(key)
    for f in r.cmd("HKEYS", ANSWERS) or []:
        if str(f).rsplit(":", 1)[0] not in keep:
            r.cmd("HDEL", ANSWERS, f)
    for f in r.cmd("HKEYS", FILES) or []:                   # a file's path leaves with its request
        if str(f) not in keep:
            r.cmd("HDEL", FILES, f)
    for f in r.cmd("HKEYS", EDITS) or []:                   # …and so does its sender's edit
        if str(f) not in keep:
            r.cmd("HDEL", EDITS, f)
    return gone


def remember(r, data: dict, at: str = "") -> None:
    """One message of the group by its number — the owner's and the bot's — whole, so a reply can be quoted later."""
    if data.get("chat_id") is None or data.get("message_id") is None:
        return
    key = MSGS % int(data["chat_id"])
    r.cmd("HSET", key, str(int(data["message_id"])), json.dumps(
        {"sender": data.get("sender") or "", "at": at or now(), "text": (data.get("text") or "").strip()[:TEXT_KEEP],
         "media": bool(data.get("media")),
         # who, by Telegram id: the screen offers the people who spoke for «ניהול גישה» (azg-401) — never typed by hand
         "sender_id": data.get("sender_id")}, ensure_ascii=False))
    r.cmd("EXPIRE", key, TTL)
    if int(data["message_id"]) % 50 == 0:            # trim now and then, not on every message
        n = r.cmd("HLEN", key) or 0
        if n > MSGS_KEEP:
            ids = sorted(int(x) for x in (r.cmd("HKEYS", key) or []) if str(x).isdigit())
            for old in ids[: n - MSGS_KEEP]:
                r.cmd("HDEL", key, str(old))


def recall(r, chat_id, message_id):
    return _json(r.cmd("HGET", MSGS % int(chat_id), str(int(message_id))))


RECENT_BACK = 40                                 # how far back recent() looks, in message numbers


def recent(r, chat_id, before, n: int = 6, bots=(), sender=None) -> list:
    """The `n` messages the group kept just before `before` — [(message_id, sender, at, text)], oldest first, and the
    bot's own left out (a session does not need to re-read what it said). DGO-3143, the owner's msg 4173: «המודל פשוט
    מדבר שטויות ולא שם לב למה שאני אומר» — every plain message opens a session of its own (his rule, msg 4031), so a
    model that is told only its own line cannot notice what he said a minute earlier. The context is carried with the
    message, and the session still starts fresh.

    `sender`: only that sender's messages — what HE said a moment ago; another member's text, kept for the feed only,
    is never handed on (the second reader, DGO-3244). `bots`: the relay's own names, left out too (RELAY_BOT_USERNAME
    is unset on the HP). Read by number, back from `before`, at most RECENT_BACK of them: never the whole ledger of
    ~3,000 on every message. A redis error is raised: the caller knows a lost socket from a missing ledger."""
    try:
        chat, top = int(chat_id), int(before)
    except (TypeError, ValueError):
        return []
    bot = (os.environ.get("RELAY_BOT_USERNAME") or "").lstrip("@").lower()
    names = {str(b).strip().lstrip("@").lower() for b in bots or ()} | ({bot} if bot else set())
    rows = []
    for mid in range(top - 1, max(top - 1 - RECENT_BACK, 0), -1):
        rec = _json(r.cmd("HGET", MSGS % chat, str(mid)))
        if not rec or not (rec.get("text") or "").strip():
            continue
        who = str(rec.get("sender") or "").strip()
        if who.lstrip("@").lower() in names or (sender is not None and who != str(sender).strip()):
            continue
        rows.append((mid, who, rec.get("at") or "", rec.get("text") or ""))
        if len(rows) == n:
            break
    return rows[::-1]


# ── the bot's mark ─────────────────────────────────────────────────────────────────────────────────────────
def set_mark(token: str, chat_id, message_id, emoji: str) -> None:
    import urllib.request
    body = json.dumps({"chat_id": chat_id, "message_id": int(message_id),
                       "reaction": [{"type": "emoji", "emoji": emoji}]}).encode("utf-8")
    req = urllib.request.Request("https://api.telegram.org/bot%s/setMessageReaction" % token, data=body,
                                 method="POST", headers={"content-type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 200:
            raise ConnectionError("mark: HTTP %s" % resp.status)


# ── the CLI ────────────────────────────────────────────────────────────────────────────────────────────────
def _redis():
    from relay_group import Redis                      # the relay's own client: one RESP reader in this app
    host, port = os.environ.get("REDIS_HOST", "redis"), int(os.environ.get("REDIS_PORT", "6379"))
    follow_redis(host, port)
    r = Redis(host, port, os.environ.get("REDIS_PASSWORD", ""), timeout=30)
    r.connect()
    return r


def _chat_of(r, msg: str, chat: str):
    """`<msg>` alone is the group's: DESK_CHAT_ID, else the one chat that has a request by that number."""
    if chat:
        return int(chat)
    if os.environ.get("DESK_CHAT_ID"):
        return int(os.environ["DESK_CHAT_ID"])
    recs = all_records(r)
    hits = [rec["chat_id"] for rec in recs if str(rec.get("message_id")) == str(msg)]
    if not hits and str(msg).isdigit():                       # no request: the chat that keeps a message by that number
        hits = [c for c in {rec["chat_id"] for rec in recs} if recall(r, c, msg)]
    if len(set(hits)) == 1:
        return hits[0]
    sys.exit("desk: %s — pass --chat <id>" % ("no request numbered %s" % msg if not hits
                                               else "more than one chat has a request numbered %s" % msg))


def _mark(rec: dict, bot: str) -> str:
    held = os.environ.get("DESK_MARK_HELD", "")    # the hook read the office's clock (hooks/desk): in Shabbat, why
    if held:
        return "not marked (%s)" % held
    from relay_group import bot_token
    tok = ""
    try:
        tok = bot_token(bot)
        if not tok:
            return "not marked (no bot token in the vault)"
        set_mark(tok, rec["chat_id"], rec["message_id"], MARKS[rec["state"]])
        return "marked " + MARKS[rec["state"]]
    except Exception as e:                                    # the record moved; the mark is its picture
        return "not marked (%s)" % (str(e).replace(tok, "***") if tok else str(e))[:160]


def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="desk", add_help=True)
    ap.add_argument("verb", choices=["list", "show", "take", "promise", "keep", "done", "close", "reopen", "drop",
                                     "answer", "note", "block"])
    # the words of `note`/`promise`/`drop` come last and read the same whether a flag stands before or after them
    # (`desk note 3749 "…" --kind research` and `desk note 3749 --kind research "…"` are one call)
    ap.add_argument("msg", nargs="?", default="")
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--chat", default="")
    ap.add_argument("--proof", default="")
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--by", default="", help="promise: who made it — a lane writes lane-N and the answerer desk (neither "
                                             "re-arms what it parks); a worker the desk started, worker <sid>; an office, "
                                             "its name (DGO-2685)")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--bot", default=os.environ.get("TELEGRAM_BOT_LABEL", "בוט טלגרם ראשי"))
    ap.add_argument("--kind", default="progress")
    ap.add_argument("--on", default="", help="note: the item it is posted on instead of the request's own — a wait "
                                             "several requests share goes once on the blocker's item (DGO-3835)")
    ap.add_argument("--answer", default="", help="drop: the bot's message that answered it, one of its answers — the "
                                                 "way a question taken under an item ends, its items left open (DGO-3357)")
    a = ap.parse_intermixed_args(argv[1:])      # python 3.11 refuses words that come after a flag otherwise
    # What the desk keeps from a session — a note (queued onto its items), a promise, a proof, a reason — is in the DGO's
    # language (the owner, msg 4834, DGO-3486), refused HERE, synchronously, before anything is stored or queued: the
    # outbox replays a note after the session is gone, and a refusal there would reach nobody. Only the verbs' own words:
    # the relay's calls of note()/drop()/fail() never pass this door.
    words = " ".join(a.rest)
    kept = {"note": [words], "promise": [words], "drop": [words], "reopen": [words], "block": [words, a.proof],
            "keep": [a.proof], "done": [a.proof]}.get(a.verb, [])
    lang = kept_language.declared()
    for said in kept:                   # each on its own: a reason never carries a foreign proof in, nor the reverse
        if kept_language.foreign(said, lang):
            print("desk %s: %s" % (a.verb, kept_language.refusal(lang, "desk %s %s" % (a.verb, a.msg), said)),
                  file=sys.stderr)
            return kept_language.REFUSED
    # …and a note's head never says it was written later than the clock: «20.12 01:0xZ» at 19.12 22:5xZ was Israel time
    # marked Z (msg 6227, DGO-3829). Its comment carries its own UTC time (one_comment); a promise's time to come is no
    # note's, and the relay's own notes never pass this door.
    clock = parse_at(now())
    late = kept_language.stamp_ahead(words, clock) if a.verb == "note" else None
    if late:
        print("desk note: %s" % kept_language.stamp_refusal(lang, "desk note %s" % a.msg, late, clock),
              file=sys.stderr)
        return kept_language.REFUSED
    try:
        r = _redis()
    except (ConnectionError, OSError) as e:
        print("desk: redis did not answer (%s)" % e, file=sys.stderr)
        return 3
    t = datetime.datetime.now(datetime.timezone.utc).timestamp()

    if a.verb == "list":
        recs = sorted(all_records(r), key=lambda x: parse_at(x.get("at")))
        if not a.all:
            recs = [x for x in recs if x.get("state") in OPEN or overdue(x, t)]
        held = lanes_held(r)
        if a.json:
            for x in recs:                    # what the line says, for a reader of the JSON too (DGO-3646)
                why = nobody_carries(x, t, held)
                if why:
                    x["nobody_carries"] = why
            print(json.dumps(recs, ensure_ascii=False, indent=1))
        else:
            print("\n".join(one_line(x, t, held=held) for x in recs) or "nothing open")
        return 0

    if not a.msg.isdigit():
        print("desk %s: which message? its number (msg N in the TG: line)" % a.verb, file=sys.stderr)
        return 2
    chat = _chat_of(r, a.msg, a.chat)
    rec = load(r, chat, a.msg)
    if rec is None and a.verb == "show":                      # a quote's rest is read here (relay_group.line_for)
        kept = recall(r, chat, a.msg)
        if kept:
            print("msg %s · %s · %s\n%s" % (a.msg, kept.get("sender") or "?", kept.get("at") or "", kept.get("text") or ""))
            return 0
    if rec is None:
        print("desk: no request msg %s in chat %s (only the owner's messages the relay delivered are requests)"
              % (a.msg, chat), file=sys.stderr)
        return 4

    rows = len(rec.get("history") or [])
    try:
        if a.verb == "show":
            print(json.dumps(rec, ensure_ascii=False, indent=1))
            return 0
        if a.verb == "take":
            if not a.rest:
                raise ValueError("take: the item(s) — DGO-n — this request is carried under")
            take(rec, a.rest)
        elif a.verb == "promise":
            promise(rec, " ".join(a.rest), a.hours, by=a.by)
            store(r, rec)
            print("msg %s: promise recorded, due %s" % (a.msg, rec["promises"][-1]["due"]))
            return 0
        elif a.verb == "note":
            if a.on and not refs([a.on]):
                raise ValueError("note --on: the blocker's item, DGO-n")
            same = repeats(rec, note_words(" ".join(a.rest), a.kind), a.on)
            if same:                       # a «still waiting» that moved nothing: no record, no comment (DGO-3835)
                print("msg %s: nothing new — its note of %s UTC says it already; not kept, not posted (DGO-3835)"
                      % (a.msg, str(same.get("at") or "")[:16].replace("T", " ")))
                return 0
            records = []
            try:                           # every request's notes, read BEFORE this one is stored: what was posted
                records = all_records(r)
            except Exception:              # noqa: BLE001 — a note is never lost to a read; then it is posted
                pass
            row = note(rec, " ".join(a.rest), a.kind)["notes"][-1]
            store(r, rec)
            print("msg %s: note kept (%s)" % (a.msg, a.kind))
            whole = ""
            try:                           # the item's total is extra: it never costs the note its comment
                import say_group           # beside this file: the total as the answer's cost line says it
                whole = say_group.item_total(records or all_records(r), str(rec.get("holder") or ""))
            except Exception:              # noqa: BLE001
                pass
            for line in to_items(rec, row, whole, records, a.on):
                print("  " + line)
            try:                           # where it went (`on`), for the next note's measure; the note is kept already
                store(r, rec, event=False)
            except (ConnectionError, OSError) as e:
                print("  (where it was posted is not kept: redis refused, %s)" % e, file=sys.stderr)
            return 0
        elif a.verb == "block":
            block(rec, " ".join(a.rest), a.proof)
            sign(r, rec, rows)
            store(r, rec)
            print("msg %s: waits on the owner — out of every sweep and lane until it moves (reopen, done, drop)"
                  % a.msg)
            return 0
        elif a.verb == "keep":
            keep(rec, a.proof)
            store(r, rec)
            print("msg %s: promise kept, on %s" % (a.msg, a.proof.strip()[:120]))
            return 0
        elif a.verb == "done":
            # REFUSED now, not only said (DGO-3116's second stage): an item Plane NAMES as open keeps the request
            # «working». Measured 2026-12-13: 228 of 524 «done» records carried open items after the warning stage
            # (issues/the-desk-closes-a-request-done-while-its-item-stays-in-backlog-with-no-commit.yaml). An item
            # Plane did not answer for ("") is not refused: an outage never holds the desk; nor one Plane says does not
            # exist ("missing", a typo or a deleted item): no verb removes an item from a request, so a refusal there
            # would hold it «working» for good (the second reader). Plane is read ONCE for both the check and the line,
            # and only for the item that holds it: an item it only touched never keeps it open (DGO-3363)
            groups = item_groups(holders(rec))
            seen = lambda ref: {"state": {"group": groups.get(ref, "")}}                       # noqa: E731
            if any(g not in FINISHED and g not in ("", "missing") for g in groups.values()):
                raise ValueError(open_items(rec, seen).replace("desk done: ", "", 1))
            done(rec, a.proof)
            if only_an_answer(a.proof):
                print("desk done: the proof is only a message of the chat — an answer, not what he sees working. "
                      "Add the link to the thing itself (the page, the shot, the measure) — DGO-3095's desk finding.",
                      file=sys.stderr)
            left = open_items(rec, seen)
            if left:
                print(left, file=sys.stderr)
        elif a.verb == "close":
            if rec.get("state") != "done":
                raise ValueError("close comes after done: the proof he can see is recorded first")
            move(rec, "closed", "answerer")
        elif a.verb == "reopen":
            move(rec, "working", "answerer", " ".join(a.rest) or REOPENED.get(lang) or REOPENED["he"])
            rec["proof"] = ""
        elif a.verb == "drop":
            drop(rec, " ".join(a.rest), answer=a.answer or None)
        elif a.verb == "answer":
            if not a.rest or not a.rest[0].isdigit():
                raise ValueError("answer: the number of the bot's message that answers it")
            add_answer(r, rec["chat_id"], rec["message_id"], a.rest[0])
            print("msg %s: answered by msg %s" % (a.msg, a.rest[0]))
            return 0
    except ValueError as e:
        print("desk %s: %s" % (a.verb, e), file=sys.stderr)
        return 2
    sign(r, rec, rows)
    store(r, rec)
    print("msg %s → %s · %s" % (a.msg, rec["state"], _mark(rec, a.bot)))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main(sys.argv))
