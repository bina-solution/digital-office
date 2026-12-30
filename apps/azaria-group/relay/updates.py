"""azaria-group's item updates (DGO-3317, the owner's msg 4661): every event of the office's work items — opened, a
status, a comment, a file — told in the group in short lines, at most one message in `window` minutes, managed in the
app under «עדכונים» (settings → updates: the screen, `./dgo azaria-group set updates.…`, the API — one file).

No model: it reads the items' own stream (dgo:flow:project-pln, project-pln's events) and, for the items that moved,
Plane through the relay's own client (commands.Plane — the office's key, the one `dgo project-pln` uses), so it goes on
while the door is down. Before it, no route at all carried an item's event to the group: 128 that day, none posted
(issues/item-events-reach-the-group-by-no-route-128-today-and-none-was-posted.yaml).

THE RULES (the plan and simulation on DGO-3317, 2026-12-13 13:31Z — its spec, ported):
- a window: the first event of a kind that is on opens it; `window` minutes later ONE message goes out with all it
  gathered — one line per item, in the order it first moved, its ref a hidden link to /go/<ref> on the main console
  (never the event's own link: 43 of 1,002 carried console.localhost, measured 2026-12-14);
- the pictures attached in the window go with it as one album (at most 10), the text its caption when it fits; a
  picture is told by its first bytes, never its declared type (the group's own photos are stored as octet-stream);
- Plane is read for the items that moved, so a file written past the stream (DGO-3314's three, 12-13) is in it;
- ONCE: each event, comment and file is kept by its own key (the stream's id, Plane's id) the moment its message is
  about to go — never told again, whatever comes after. A part whose answer was lost counts as sent (reports.py's
  MaybeSent), and one a restart cut in the middle too: a missing line is better than two (DGO-2147: «📌 DGO-2146 ·
  נפתח» went out five times after a timeout);
- no emoji (msg 3903); on Shabbat everything is gathered and goes out when it ends.
"""
import datetime
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import language
import reports

STREAM = "dgo:flow:project-pln"
#: the screen's copy of what the next message holds and what the last one did (the relay's store keeps it in updates.json)
STATE_KEY = "dgo:azaria-group:updates"
STATE_TTL_S = 2 * 24 * 3600

#: the kinds, in the order a line tells them, and the stream's types of each (project-pln's events: all ten seen on
#: the HP, 2026-12-14)
KINDS = (("created", ("task.created",)),
         ("status", ("task.in_progress", "task.done", "task.cancelled", "task.taken")),
         ("comment", ("task.commented",)),
         ("files", ("task.attached",)),
         ("edits", ("task.edited", "task.labelled", "task.linked")))
KIND_IDS = tuple(k for k, _ in KINDS)
#: as an office starts (server.py's DEFAULTS["updates"] is this): on, one message in an hour at most, on an item that
#: moved. It was one in 5 minutes on every kind (msg 4661), and was most of what the group read from Azaria with nobody
#: asking; the owner, msg 9222: «ישמור על מינימליות כשלא פונים אליו» (DGO-4636). The screen turns each kind back on
DEFAULT = {"on": True, "window": 60, "photos": False,
           "kinds": {"created": False, "status": True, "comment": False, "files": False, "edits": False}}
MAX_WINDOW = 60
STATE_TYPES, EDIT_TYPES = dict(KINDS)["status"], dict(KINDS)["edits"]
MAX_LINES, MAX_ALBUM = 12, 10
CAPTION, TEXT = 1024, 4096           # Telegram's limits, counted as it counts them: UTF-16 units
GRACE_S = 20                         # a write at the window's edge (a file a second after its comment) is still in it
EARLY_S = 120                        # Plane's write comes BEFORE its event: what was written this long before it is in
KEEP_S = 3 * 86400                   # how long a key that went out is kept
TRIES, RETRY_S = 5, 60               # a message Telegram refused, or never reached, is tried again — this many times
PHOTO_MAX = 10 * 1024 * 1024         # Telegram's limit for a photo; a bigger one is counted as a file
READ_MAX = 500                       # stream events read in one tick
RLM, LRM, FSI, PDI = "\u200f", "\u200e", "\u2068", "\u2069"
#: the state words this file and the screen (static/app.js) compare — the reports' own, kept as they are
SENT, MAYBE = reports.SENT, reports.MAYBE
#: What the message itself says, in the DGO's language (the owner, msg 4834, DGO-3486: everything the DGO says is in
#: its language): Examplef's group is English and read «עדכוני משימות». `mark` opens each line — one character in
#: either language, so the entities' offsets are the same.
WORDS = {
    "he": {"task.in_progress": "בתהליך", "task.done": "הושלמה", "task.cancelled": "בוטלה",
           "task.taken": "נלקחה לעבודה", "task.edited": "נערכה", "task.labelled": "תוויות שונו",
           "task.linked": "קושרה", "created": "נפתחה", "comment": "תגובה", "comments": "%d תגובות",
           "last": "האחרונה", "photo": ("צילום", "צילומים"), "file": ("קובץ", "קבצים"),
           "files_came": "צורפו קבצים", "head": "עדכוני משימות", "more": ("ועוד משימה אחת", "ועוד %d משימות"),
           "mark": RLM,
           # what the screen shows when a message did not go out (the reports' «not sent: …» is reports.WORDS')
           "failed": "נכשל: %s", "retry": "נכשל: %s — ננסה שוב", "no_pictures": "לא נקראו שוב"},
    "en": {"task.in_progress": "in progress", "task.done": "done", "task.cancelled": "cancelled",
           "task.taken": "taken up", "task.edited": "edited", "task.labelled": "labels changed",
           "task.linked": "linked", "created": "opened", "comment": "a comment", "comments": "%d comments",
           "last": "the last", "photo": ("a photo", "photos"), "file": ("a file", "files"),
           "files_came": "files attached", "head": "Task updates", "more": ("and one more item", "and %d more items"),
           "mark": LRM,
           "failed": "failed: %s", "retry": "failed: %s — it will be tried again",
           "no_pictures": "they could not be read again"},
}


def words(code: str = "") -> dict:
    """The message's words in the DGO's language (relay/language.py: its locale.json) — Hebrew where it cannot tell."""
    if not code:
        try:
            import language
            code = language.office()
        except ImportError:
            code = "he"
    return WORDS.get(code) or WORDS["he"]


def more(n: int, w: dict) -> str:
    return w["more"][0] if n == 1 else w["more"][1] % n


def kind_of(etype: str) -> str:
    return next((k for k, types in KINDS if etype in types), "")


def settings_of(doc) -> dict:
    """The office's `updates` choices over DEFAULT — a value of the wrong kind is the default (server.py checks them as
    they are saved; this reads defensively, as reports.py does)."""
    mine = doc.get("updates") if isinstance(doc, dict) else None
    mine = mine if isinstance(mine, dict) else {}
    out = json.loads(json.dumps(DEFAULT))
    for k in ("on", "photos"):
        if isinstance(mine.get(k), bool):
            out[k] = mine[k]
    w = mine.get("window")
    if isinstance(w, int) and not isinstance(w, bool) and 1 <= w <= MAX_WINDOW:
        out["window"] = w
    kinds = mine.get("kinds") if isinstance(mine.get("kinds"), dict) else {}
    for k, v in kinds.items():
        if k in out["kinds"] and isinstance(v, bool):
            out["kinds"][k] = v
    return out


# ── the words of a line (the simulation's spec) ────────────────────────────────────────────────────────────────
def u16(s: str) -> int:
    """Its length as Telegram counts offsets and limits: UTF-16 units."""
    return len(s.encode("utf-16-le")) // 2


def cut(s, n: int) -> str:
    """At most `n` characters, cut by code point at a space when one is near the end, «…» after it."""
    cps = " ".join(str(s or "").split())
    if len(cps) <= n:
        return cps
    head = cps[:n - 1]
    sp = head.rfind(" ")
    return re.sub(r"[\s,;:·—-]+$", "", head[:sp] if sp > n * 0.6 else head) + "…"


def short_name(name, n: int) -> str:
    """An item's name, short: without the request's «msg N · » head."""
    return cut(re.sub(r"^msg\s+\d+\s*·\s*", "", str(name or "")), n)


def gist(text, ref: str) -> str:
    """A comment's gist: a bold head is the gist; a «Progress 12:20Z:» or «מחקר · 2026-12-13 … (הודעה N)» head, the
    item's own ref, a parenthesis with a path or a long aside are dropped; the first sentence, at most 70 characters."""
    t = str(text or "").replace("\r", "").strip()
    bold = re.match(r"^\*\*([^*]+)\*\*", t)
    if bold:
        t = bold.group(1)
    t = re.sub(r"[*`#>]+", "", t).strip()
    t = re.sub(r"^[^:\n]{0,20}?\b\d{1,2}:\d{2}(?::\d{2})?Z?(?:\s*UTC)?\s*:\s+", "", t)
    # the desk's own stamp, a date and a time whose last digit may be «x», with an aside before the colon: «שולחן
    # הקבוצה, 20.12 01:0xZ:», «נמדד 20.12 00:5xZ (סבב השולחן):» — else that head was the whole gist (msg 6227, DGO-3829)
    t = re.sub(r"^[^:\n]{0,24}?\b\d{1,2}\.\d{1,2}\s+\d{1,2}:\d[\dx]Z?(?:\s*UTC)?(?:\s*\([^()\n]{0,40}\))?\s*:\s+", "", t)
    t = re.sub(r"^[^\n·]{0,15}·\s*\d{4}-\d{2}-\d{2}[^\n(]{0,20}(?:\([^)]{0,24}\))?\s*", "", t)
    t = re.sub(r"^" + re.escape(ref) + r"\s*[—–:-]\s*", "", t)
    t = re.sub(r"\s*\((?:[^()]*/[^()]*|[^()]{26,})\)", "", t)
    t = re.sub(r",?\s*\d{4}-\d{2}-\d{2}(?:\s+\d{1,2}:\d{2}(?:\s*UTC|Z)?)?\s*$", "", t)
    t = re.split(r"(?<=[.!?])\s+", t.split("\n")[0])[0]
    return cut(re.sub(r"[.:]$", "", t), 70)          # a heading's colon too: «… round (03:24–04:3xZ):» (measured)


def own(s: str) -> str:
    """Words someone else wrote keep their own direction inside the Hebrew line (FSI…PDI): an English gist without it
    scrambles its brackets and puts its «…» on the wrong side (the simulation's shot 2, first build)."""
    return FSI + s + PDI


def plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else "%d %s" % (n, many)


def no_emoji(text: str) -> str:
    try:
        import say_group                  # the group's one rule (msg 3903), when it is here
        return say_group.no_emoji(text)
    except ImportError:
        return text


def file_links(line: str) -> list:
    """The office's files a line names, each with its address in «קבצים» (say_group.file_links, DGO-3660): Telegram
    would otherwise link «follow.sh» to the web site follow.sh (msg 5820, 5821)."""
    try:
        import say_group
        return say_group.file_links(line)
    except Exception:  # noqa: BLE001 — a file's link is never the reason the updates do not go
        return []


def name_of_title(title: str, ref: str) -> str:
    """The item's name as the stream's own title carries it, when Plane did not answer: «נפתח KNST-30: <name>» or
    «DGO-1651 · <name> → בוצע»."""
    t = str(title or "")
    m = re.search(r"\b%s:\s*(.+)$" % re.escape(ref), t) or re.match(r"^%s\s*·\s*(.+?)\s*→" % re.escape(ref), t)
    return m.group(1).strip() if m else ""


def parts_of(it: dict, w: dict | None = None) -> list:
    """[(kind, words)] of one item's line, in the order a line tells them, in the DGO's language."""
    w = w or words()
    out, name = [], it.get("name") or ""
    if it.get("created"):
        out.append(("created", w["created"] + ": " + own(short_name(name, 60)) if name else w["created"]))
    if it.get("state"):
        out.append(("status", it["state"] if it.get("created") or not name else
                    "%s: %s" % (it["state"], own(short_name(name, 50)))))
    n = it.get("n_comments") or 0
    if n:
        g = gist(it["comments"][-1], it["ref"]) if it.get("comments") else ""
        if n > 1:
            out.append(("comment", "%s, %s: %s" % (w["comments"] % n, w["last"], own(g)) if g else w["comments"] % n))
        else:
            out.append(("comment", w["comment"] + ": " + own(g) if g else w["comment"]))
    att = []
    if it.get("images"):
        att.append(plural(it["images"], *w["photo"]))
    if it.get("files"):
        att.append(plural(it["files"], *w["file"]))
    if att:
        out.append(("files", ", ".join(att)))
    elif it.get("attached_unread"):              # Plane did not answer: the stream says files came, not how many
        out.append(("files", w["files_came"]))
    if it.get("edits"):
        out.append(("edits", ", ".join(it["edits"])))
    return out


def compose(items: list, start: float, end: float, link_base: str, zone=None, zone_name: str = "UTC") -> dict:
    """The message: {text, entities, lines, examples} — the header bold, each ref a `text_link` (UTF-16 offsets): the
    address is never shown. A zone that is UTC says so after the hours, so nobody reads them as Israel's."""
    zone = zone or datetime.timezone.utc

    def hm(t):
        return datetime.datetime.fromtimestamp(t, zone).strftime("%H:%M")
    utc = " UTC" if zone_name in ("UTC", "Etc/UTC", "Z") else ""
    w = words()
    mark = w["mark"]
    head = "%s · %s%s–%s%s%s" % (w["head"], LRM, hm(start), hm(end), utc, LRM)
    text = mark + head
    entities = [{"type": "bold", "offset": 1, "length": u16(head)}]
    lines, examples = [], {}
    # the same comment on several items is ONE line with every ref (msg 6227, DGO-3829: one note of the desk on ten
    # items came as ten lines of the same words), where its first item came. Only a line that is one comment and
    # nothing else: an item's status, files or edits stay its own line
    rows = []                                          # [refs, line, parts]
    for it in items:
        parts = parts_of(it, w)
        if not parts:
            continue
        line = " · ".join(s for _, s in parts)
        one = [k for k, _ in parts] == ["comment"]
        same = next((r_ for r_ in rows if one and r_[1] == line and [k for k, _ in r_[2]] == ["comment"]), None)
        if same:
            same[0].append(it["ref"])
        else:
            rows.append([[it["ref"]], line, parts])
    for n, (refs, line, parts) in enumerate(rows):
        row = "\n" + mark + ", ".join(refs) + " " + line
        left = sum(len(r_[0]) for r_ in rows[n + 1:])
        tail = ("\n" + mark + more(left, w)) if left else ""
        if n >= MAX_LINES or u16(text + row + tail) > TEXT:
            text += "\n" + mark + more(sum(len(r_[0]) for r_ in rows[n:]), w)
            break
        at_ref = u16(text) + 2
        for ref in refs:
            entities.append({"type": "text_link", "offset": at_ref, "length": u16(ref), "url": link_base + ref})
            at_ref += u16(ref) + 2                     # «, »
        at = u16(text + row) - u16(line)
        for off, n_, url in file_links(line):          # a file the line names opens in «קבצים» (DGO-3660, msg 5821)
            entities.append({"type": "text_link", "offset": at + off, "length": n_, "url": url} if url else
                            {"type": "code", "offset": at + off, "length": n_})
        text += row
        lines.extend(refs)
        for kind, said_ in parts:
            examples[kind] = "%s %s" % (refs[0], said_)
    return {"text": text, "entities": entities, "lines": lines, "examples": examples}


# ── pictures, told by their bytes ──────────────────────────────────────────────────────────────────────────────
def picture(b: bytes):
    """(kind, w, h) of a PNG, JPEG or WebP by its first bytes; None for anything else (a file — a GIF too: Telegram
    makes it a still)."""
    b = b or b""
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24:
        return "png", int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        c = b[12:16]
        if c == b"VP8X" and len(b) >= 30:
            return "webp", 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
        if c == b"VP8 " and len(b) >= 30:
            return ("webp", int.from_bytes(b[26:28], "little") & 0x3FFF, int.from_bytes(b[28:30], "little") & 0x3FFF)
        if c == b"VP8L" and len(b) >= 25:
            bits = int.from_bytes(b[21:25], "little")
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        return None
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m in (0xD8, 0x01, 0xFF) or 0xD0 <= m <= 0xD7:
                i += 1 if m == 0xFF else 2
                continue
            if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                return "jpg", int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
            i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
        return None
    return None


def photo_ok(b: bytes):
    """The picture Telegram takes as a photo — at most 10 MB, width and height 10000 together, a side at most 20 times
    the other (its own limits: one photo past them refuses the whole album) → its kind, else None."""
    p = picture(b)
    if not p or len(b) > PHOTO_MAX:
        return None
    kind, w, h = p
    if w <= 0 or h <= 0 or w + h > 10000 or max(w, h) > 20 * min(w, h):
        return None
    return kind


def maybe_picture(a: dict) -> bool:
    """Worth reading its bytes: declared a picture, named like one, or declared nothing useful (octet-stream)."""
    typ = str(a.get("type") or "").lower()
    name = str(a.get("name") or "").lower()
    return (typ.startswith("image/") or typ in ("", "application/octet-stream")
            or name.endswith((".png", ".jpg", ".jpeg", ".webp"))) and int(a.get("size") or 0) <= PHOTO_MAX


# ── Plane, for the items that moved ────────────────────────────────────────────────────────────────────────────
def _when(iso) -> float:
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _rows(got) -> list:
    rows = got.get("results", got) if isinstance(got, dict) else got
    return [x for x in rows or [] if isinstance(x, dict)]


def comment_text(c: dict) -> str:
    """A comment's words, as `tasks show` reads them (DGO-3310)."""
    return (c.get("comment_stripped") or html.unescape(re.sub(r"<[^>]+>", "", re.sub(
        r"<(br|/p|/li)[^>]*>", "\n", c.get("comment_html") or "")))).strip()


def harvest(plane, ref: str, since: float, until: float, want: set, kept) -> dict:
    """What Plane says of `ref` in [since, until]: {name, comments: [(key, words)…] oldest first, files: [{key, name,
    type, size, pid, iid, aid}…]} — only what `kept(key)` has not told yet."""
    it = plane.call("/work-items/%s/" % ref, timeout=15) or {}
    pid = it.get("project") if isinstance(it.get("project"), str) else (it.get("project") or {}).get("id")
    iid = it.get("id")
    out = {"name": str(it.get("name") or ""), "comments": [], "files": [], "whole": bool(pid and iid)}
    if not out["whole"]:                   # no item to read its comments and files from: the stream's counts stand
        return out
    if "comment" in want:
        rows = _rows(plane.call("/projects/%s/issues/%s/comments/?per_page=20" % (pid, iid), timeout=15))
        for c in sorted(rows, key=lambda c: str(c.get("created_at") or "")):
            key = "comment:%s" % c.get("id")
            if since <= _when(c.get("created_at")) <= until and not kept(key):
                out["comments"].append((key, comment_text(c)))
    if "files" in want:
        rows = _rows(plane.call("/projects/%s/issues/%s/issue-attachments/" % (pid, iid), timeout=15))
        for a in sorted(rows, key=lambda a: str(a.get("created_at") or "")):
            key, at = "file:%s" % a.get("id"), (a.get("attributes") or {})
            if a.get("is_deleted") or a.get("deleted_at") or not (since <= _when(a.get("created_at")) <= until) \
                    or kept(key):
                continue
            out["files"].append({"key": key, "name": str(at.get("name") or ""), "type": str(at.get("type") or ""),
                                 "size": int(at.get("size") or a.get("size") or 0), "pid": pid, "iid": iid,
                                 "aid": a.get("id")})
    return out


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def plane_file(plane, f: dict, timeout: float = 30) -> bytes:
    """A file's bytes: Plane answers its address with a redirect to the store's signed one. The store signed it for the
    host WITHOUT a default port — «project-pln:80» in the Host header is refused (403), «project-pln» is the one it
    signed (measured from the relay, 2026-12-14)."""
    if not getattr(plane, "key", ""):            # the client reads the office's key at its first call
        plane.call("/projects/%s/" % f["pid"], timeout=15)
    url = plane.base + "/projects/%s/issues/%s/issue-attachments/%s/" % (f["pid"], f["iid"], f["aid"])
    loc = ""
    try:
        urllib.request.build_opener(_Stay).open(urllib.request.Request(url, headers={"X-API-Key": plane.key}),
                                                timeout=timeout).close()
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location") or "" if e.code in (301, 302, 303, 307, 308) else ""
        if not loc:
            raise
    if not loc:
        raise RuntimeError("Plane gave %s no address" % f.get("name"))
    u = urllib.parse.urlsplit(loc)
    default = {"http": 80, "https": 443}.get(u.scheme)
    host = u.hostname if u.port in (None, default) else u.netloc
    with urllib.request.urlopen(urllib.request.Request(loc, headers={"Host": host}), timeout=timeout) as r:
        return r.read(PHOTO_MAX + 1)


# ── Telegram ──────────────────────────────────────────────────────────────────────────────────────────────────
def multipart(fields: dict, files: list) -> tuple:
    edge = uuid.uuid4().hex.encode()
    out = []
    for k, v in fields.items():
        v = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        out.append(b"--" + edge + b'\r\nContent-Disposition: form-data; name="' + k.encode() + b'"\r\n\r\n' +
                   v.encode("utf-8") + b"\r\n")
    for field, name, data in files:
        out.append(b"--" + edge + b'\r\nContent-Disposition: form-data; name="' + field.encode() + b'"; filename="' +
                   name.encode() + b'"\r\nContent-Type: application/octet-stream\r\n\r\n' + data + b"\r\n")
    out.append(b"--" + edge + b"--\r\n")
    return b"".join(out), "multipart/form-data; boundary=" + edge.decode()


def telegram_send(token_fn, chat_fn, send=None):
    """The poster: (method, fields, files) as the office's bot into the group chosen by ID — reports.telegram_post's
    rules (never say_group.main, Telegram's own words, never the token)."""
    def post(method: str, fields: dict, files=()):
        chat = str(chat_fn() or "")
        if not chat:
            raise reports.Waits(language.words(reports.WORDS)["no_group"])
        tok = token_fn() or ""
        if not tok:
            raise reports.Waits(language.words(reports.WORDS)["no_token"])
        fields = dict(fields, chat_id=chat)
        if files:
            body, ctype = multipart(fields, list(files))
        else:
            body, ctype = json.dumps(fields, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8"
        try:
            got = (send or reports._send)("https://api.telegram.org/bot%s/%s" % (tok, method), body, ctype,
                                          180 if files else 40)
            return (got or {}).get("result") if isinstance(got, dict) else None    # the Message(s) Telegram made
        except reports.MaybeSent as e:
            raise reports.MaybeSent(str(e).replace(tok, "***")[:200]) from None
        except reports.Waits:
            raise
        except Exception as e:  # noqa: BLE001 — said with Telegram's words; the token never leaves
            why = (getattr(e, "description", "") or str(e)).replace(tok, "***")[:200]
            code = getattr(e, "code", None)
            if isinstance(code, int) and code >= 500:
                # Telegram's front answered 502/504 — its back may have posted it already, as a lost answer: never
                # again (the second reader's second look — DGO-2147's own pattern)
                raise reports.MaybeSent(why) from None
            err = RuntimeError(why)
            err.kind = kind_of_failure(code)
            raise err from None
    return post


def kind_of_failure(code) -> str:
    """What a failed call to Telegram means for the message (the second reader): «refused» — 400, the content itself
    (a picture it will not take); «denied» — another 4xx (the bot was removed, no rights): it counts toward TRIES;
    «later» — never reached, or 429 (flood control): nothing went out and nothing is wrong with it, so it is tried
    again without counting. (A 5xx never comes here: it may have gone out — MaybeSent.)"""
    if code == 400:
        return "refused"
    if isinstance(code, int) and 400 < code < 500 and code != 429:
        return "denied"
    return "later"


class NoPictures(Exception):
    """The album's pictures could not be read again (a restart between its build and its send): its words go alone."""


# ── the poster ────────────────────────────────────────────────────────────────────────────────────────────────
def _text(v) -> str:
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v if v is not None else "")


def event_of(eid, fields) -> dict:
    """One stream entry → {id, t, type, ref, title}; t is the stream's own clock (its id), never the writer's."""
    eid = _text(eid)
    f = [_text(x) for x in fields or []]
    d = dict(zip(f[0::2], f[1::2]))
    try:
        data = json.loads(d.get("data") or "{}")
    except ValueError:
        data = {}
    ref = str((data if isinstance(data, dict) else {}).get("ref") or "")
    if not ref:
        m = re.search(r"\b[A-Z][A-Z0-9]*-\d+\b", d.get("title") or "")
        ref = m.group(0) if m else ""
    try:
        t = int(eid.split("-")[0]) / 1000.0
    except ValueError:
        t = 0.0
    return {"id": eid, "t": t, "type": d.get("type") or "", "ref": ref.upper(), "title": d.get("title") or ""}


class Updates:
    """tick() is called by the relay's service every few seconds; it posts at most one message per window."""

    def __init__(self, settings_fn, redis_fn, plane_fn, post, state_path: str, link_base: str, clock=time.time,
                 quiet=None, log=print, fetch=None, zone=None, echo=None):
        self.settings_fn, self.redis_fn, self.plane_fn, self.post = settings_fn, redis_fn, plane_fn, post
        self.state_path, self.link_base, self.clock, self.log = state_path, link_base, clock, log
        self.fetch = fetch or plane_file
        # the message Telegram made, put on the group's stream (botsource.echo, as say-group's --announce): a bot never
        # hears itself, so without it the group's own record — the feed, `telegram history`, the desk — misses it
        # (measured on the first live window: msg 4776 between 4775 and 4777, in neither)
        self.echo = echo or (lambda message: "")
        if quiet is None:
            window = reports.shabbat_window()
            quiet = lambda t: reports.in_shabbat(t, window)     # noqa: E731
        self.quiet = quiet
        self.zone, self.zone_name = zone if zone is not None else reports.office_zone()
        self.state = self._load()
        self._bytes, self._plane = {}, None
        w = self.state.get("window")
        for part in ((w or {}).get("parts") or {}).values():
            if part.get("state") == "sending":       # the run that sent it stopped in the middle: it may be in the
                part["state"] = "maybe"              # group already — never sent again
        self._mirror()

    # the record
    def _load(self) -> dict:
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                doc = json.load(fh)
            return doc if isinstance(doc, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        tmp = self.state_path + ".tmp"
        os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh, ensure_ascii=False)
        os.replace(tmp, self.state_path)
        self._mirror()

    def _mirror(self) -> None:
        if self.redis_fn is None:
            return
        w = self.state.get("window")
        nxt = None
        if w:
            nxt = {"open": w["open"], "close": w["close"], "events": len(w.get("events") or []),
                   "items": len({e["ref"] for e in w.get("events") or []})}
        try:
            self.redis_fn().cmd("SET", STATE_KEY, json.dumps(
                {"next": nxt, "last": self.state.get("last"), "examples": self.state.get("examples") or {},
                 "zone": self.zone_name}, ensure_ascii=False), "EX", str(STATE_TTL_S))
        except Exception:  # noqa: BLE001 — the screen's copy; the file is the record
            pass

    def kept(self, key: str) -> bool:
        return key in (self.state.get("kept") or {})

    def _keep(self, keys, now: float) -> None:
        kept = self.state.setdefault("kept", {})
        for k in keys:
            kept[k] = now
        for k in [k for k, t in kept.items() if now - t > KEEP_S]:
            del kept[k]

    # the stream
    def _read(self, r, after: str) -> list:
        got = r.cmd("XRANGE", STREAM, "(" + after, "+", "COUNT", str(READ_MAX)) or []
        return [event_of(e[0], e[1]) for e in got if isinstance(e, (list, tuple)) and len(e) == 2]

    def _end(self, r) -> str:
        got = r.cmd("XREVRANGE", STREAM, "+", "-", "COUNT", "1") or []
        return _text(got[0][0]) if got else "0-0"

    def _gather(self, st: dict, now: float) -> None:
        r = self.redis_fn()
        if not self.state.get("cursor"):
            # the first start begins at the stream's end: the past is on the board, not news
            self.state["cursor"] = self._end(r)
            self._save()
            return
        quiet = self.quiet(now)
        changed = False
        for e in self._read(r, self.state["cursor"]):
            w = self.state.get("window")
            kind = kind_of(e["type"])
            if kind and st["kinds"].get(kind) and e["ref"] and not self.kept("event:" + e["id"]):
                if w and w.get("parts"):
                    break                          # the window is going out: what comes after waits for the next
                if w and e["t"] >= w["close"] and not quiet:
                    break                          # the next window's: it opens once this one went
                if not w:
                    # a window opened by an event already a window old is a BACKLOG (a restart, the machine asleep): all
                    # of it is one message, never one a tick (the second reader: six of them in 90 s)
                    close = e["t"] + st["window"] * 60
                    w = self.state["window"] = {"open": e["t"], "close": now if close <= now else close, "events": []}
                w["events"].append({k: e[k] for k in ("id", "t", "type", "ref", "title")})
                w["end"] = max(w["close"], e["t"])
            self.state["cursor"] = e["id"]
            changed = True
        if changed:
            self._save()

    def tick(self) -> str:
        now = self.clock()
        st = settings_of(self.settings_fn() or {})
        if not st["on"]:
            # switched off: nothing is gathered, and the cursor follows the stream — switching on never posts the past
            r = self.redis_fn()
            end = self._end(r)
            if self.state.get("cursor") != end or self.state.get("window"):
                self.state["cursor"], self.state["window"] = end, None
                self._save()
            return ""
        self._gather(st, now)
        w = self.state.get("window")
        if not w or now < w.get("end", w["close"]) + GRACE_S or now < float(w.get("next_try") or 0):
            return ""
        # at most one message in `window` minutes by the clock it goes out on, too: a window held behind a send that
        # waited (Telegram away, no group yet) never follows it within seconds
        if not w.get("parts") and now < float(self.state.get("went") or 0) + st["window"] * 60:
            return ""
        if self.quiet(now):              # Shabbat: it keeps gathering into this window and goes out when it ends
            return ""
        return self._send(w, st, now)

    # the message
    def _build(self, w: dict, st: dict) -> dict:
        """The window's message, read from Plane for its first MAX_LINES items — each item's read on its own, so one
        that fails is said from the stream's titles and the rest are whole."""
        items, order = {}, []
        for e in w["events"]:
            kind = kind_of(e["type"])
            if not st["kinds"].get(kind):
                continue
            if e["ref"] not in items:
                order.append(e["ref"])
                items[e["ref"]] = {"ref": e["ref"], "name": "", "created": False, "state": "", "n_comments": 0,
                                   "comments": [], "images": 0, "files": 0, "edits": [], "attached": False,
                                   "title_name": ""}
            it = items[e["ref"]]
            it["title_name"] = it["title_name"] or name_of_title(e["title"], e["ref"])
            if kind == "created":
                it["created"] = True
            elif kind == "status":
                it["state"] = words()[e["type"]] if e["type"] in STATE_TYPES else ""
            elif kind == "comment":
                it["n_comments"] += 1
            elif kind == "files":
                it["attached"] = True
            elif kind == "edits" and e["type"] in EDIT_TYPES and words()[e["type"]] not in it["edits"]:
                it["edits"].append(words()[e["type"]])
        want = {k for k in ("comment", "files") if st["kinds"].get(k)}
        since, until = w["open"] - EARLY_S, w.get("end", w["close"]) + GRACE_S
        keys, photos, plane = [], [], None
        for ref in order[:MAX_LINES]:
            it = items[ref]
            try:
                plane = plane or self.plane_fn()
                got = harvest(plane, ref, since, until, want, self.kept)
            except Exception as e:  # noqa: BLE001 — Plane away: this item is said from the stream alone
                self.log("updates: %s was not read from Plane (%s)" % (ref, str(e)[:160]))
                it["name"] = no_emoji(it["title_name"])
                it["attached_unread"] = it["attached"]
                continue
            it["name"] = no_emoji(got["name"] or it["title_name"])
            if not got.get("whole"):
                it["attached_unread"] = it["attached"]
                continue
            if "comment" in want:
                # Plane answered: the comments it has not told yet are the count — an event whose comment went out in
                # the window before (written at its edge) is never a bare «תגובה» again (the second reader)
                it["comments"] = [no_emoji(said_) for _, said_ in got["comments"]]
                it["n_comments"] = len(got["comments"])
                keys += [k for k, _ in got["comments"]]
            for f in got["files"]:
                keys.append(f["key"])
                kind = None
                if st["photos"] and maybe_picture(f) and len(photos) < MAX_ALBUM:
                    try:
                        data = self.fetch(plane, f)
                        kind = photo_ok(data)
                        if kind:
                            self._bytes[f["key"]] = data
                    except Exception as e:  # noqa: BLE001 — a file that did not come is counted, not shown
                        self.log("updates: %s's %s was not read (%s)" % (ref, f["name"], str(e)[:120]))
                if kind:
                    it["images"] += 1
                    photos.append({"key": f["key"], "kind": kind, "pid": f["pid"], "iid": f["iid"], "aid": f["aid"],
                                   "name": f["name"]})
                elif str(f.get("type") or "").startswith("image/") and not st["photos"]:
                    it["images"] += 1
                else:
                    it["files"] += 1
        for ref in order[MAX_LINES:]:                # past the lines a message shows: counted in «ועוד», not read
            items[ref]["name"] = no_emoji(items[ref]["title_name"])
            items[ref]["attached_unread"] = items[ref]["attached"]
        self._plane = plane
        msg = compose([items[r] for r in order], w["open"], w.get("end", w["close"]), self.link_base, self.zone,
                      self.zone_name)
        msg["photos"], msg["keys"] = photos, keys
        return msg

    def _parts(self, msg: dict) -> dict:
        if msg["photos"] and u16(msg["text"]) <= CAPTION:
            return {"album": {"state": "", "caption": True}}
        if msg["photos"]:
            return {"text": {"state": ""}, "album": {"state": "", "caption": False}}
        return {"text": {"state": ""}}

    def _photo_bytes(self, p: dict) -> bytes:
        data = self._bytes.get(p["key"])
        if data is None:                                 # a restart between the build and the send: read again
            self._plane = self._plane or self.plane_fn()
            data = self.fetch(self._plane, p)
        return data

    def _post_part(self, name: str, part: dict, msg: dict):
        """One part → the Message(s) Telegram made (None from a poster that does not say)."""
        if name == "text":
            return self.post("sendMessage", {"text": msg["text"], "entities": msg["entities"],
                                             "link_preview_options": {"is_disabled": True}})
        files, media = [], []
        for p in msg["photos"]:
            try:
                data = self._photo_bytes(p)
            except Exception as e:  # noqa: BLE001 — a picture that cannot be read again is left out, said in the log
                self.log("updates: %s was not read again (%s)" % (p.get("name"), str(e)[:120]))
                continue
            n = len(files)
            files.append(("p%d" % n, "p%d.%s" % (n, p["kind"]), data))
            media.append({"type": "photo", "media": "attach://p%d" % n})
        if not files:
            raise NoPictures(words()["no_pictures"])
        cap = {"caption": msg["text"], "caption_entities": msg["entities"]} if part.get("caption") else {}
        if len(files) == 1:                              # an album is 2–10: one picture is a photo, its file the field
            return self.post("sendPhoto", cap, [("photo",) + files[0][1:]])
        media[0].update(cap)
        return self.post("sendMediaGroup", {"media": media}, files)

    def _send(self, w: dict, st: dict, now: float) -> str:
        if not w.get("parts"):
            msg = self._build(w, st)
            if not msg["lines"]:                         # nothing left to say (all told, or the kinds switched off)
                self._keep(["event:" + e["id"] for e in w["events"]] + msg["keys"], now)
                self.state["window"] = None
                self._save()
                return ""
            w["msg"] = {k: msg[k] for k in ("text", "entities", "lines", "photos")}
            w["parts"] = self._parts(msg)
            self.state["examples"] = dict(self.state.get("examples") or {}, **msg["examples"])
            # KEPT FIRST: every event, comment and file of it is told once, whatever happens to the send (DGO-2147)
            self._keep(["event:" + e["id"] for e in w["events"]] + msg["keys"], now)
            self._save()
        msg = w["msg"]
        for name in ("text", "album"):
            part = w["parts"].get(name)
            if not part or part["state"] in ("sent", "maybe", "dropped"):
                continue
            part["state"] = "sending"
            self._save()
            try:
                made = self._post_part(name, part, msg)
                part["state"] = "sent"
                self._after(name, part, made)
            except reports.MaybeSent as e:
                part["state"], part["why"] = "maybe", " ".join(str(e).split())[:160]
            except reports.Waits as e:
                part["state"] = ""
                w["next_try"] = now + RETRY_S
                return self._done(w, now, language.words(reports.WORDS)["r_not_sent"] % e, final=False)
            except Exception as e:  # noqa: BLE001 — Telegram refused, or was never reached: tried again in a minute
                why = " ".join(str(e).split())[:160] or language.words(reports.WORDS)["r_unexplained"]
                self.log("updates: the %s did not go out (%s)" % (name, why))
                kind = "refused" if isinstance(e, NoPictures) else getattr(e, "kind", "later")
                if name == "album" and kind == "refused":
                    # the pictures themselves were refused, or could not be read again: the words still go, alone
                    part["state"], part["why"] = "dropped", why
                    if part.get("caption") and "text" not in w["parts"]:
                        w["parts"]["text"] = {"state": ""}
                        return self._send(w, st, now)
                    self._save()
                    continue
                part["state"] = ""
                if kind != "later":            # never reached, flood control, Telegram's own fault: not counted
                    part["tries"] = int(part.get("tries") or 0) + 1
                    if part["tries"] >= TRIES:
                        part["state"] = "failed"
                        return self._done(w, now, words()["failed"] % why)
                w["next_try"] = now + RETRY_S
                return self._done(w, now, words()["retry"] % why, final=False)
            self._save()
        states = [p["state"] for p in w["parts"].values()]
        result = SENT if all(s in ("sent", "dropped") for s in states) else MAYBE
        return self._done(w, now, result)

    def _after(self, name: str, part: dict, made) -> None:
        """What a part that WENT leaves behind: its message numbers, and the words on the group's stream (echo). Nothing
        here may raise — a part Telegram took and then counted unsent would be posted again each minute (the second
        reader)."""
        try:
            made = made if isinstance(made, list) else [made] if isinstance(made, dict) else []
            part["msgs"] = [m.get("message_id") for m in made if isinstance(m, dict)]
            if made and (name == "text" or part.get("caption")):         # the part that carries the words
                why = self.echo(made[0])
                if why:
                    self.log("updates: msg %s is in the group, not on its stream (%s)" % (part["msgs"][:1], why))
        except Exception as e:  # noqa: BLE001 — it went; only what it left behind is missing, said in the log
            self.log("updates: the %s went, its record did not (%s)" % (name, str(e)[:160]))

    def _done(self, w: dict, now: float, result: str, final: bool = True) -> str:
        self.state["last"] = {"t": now, "result": result, "lines": len((w.get("msg") or {}).get("lines") or []),
                              "photos": len((w.get("msg") or {}).get("photos") or []),
                              "open": w["open"], "end": w.get("end", w["close"]),
                              # the group's message numbers it went out as — what `telegram history` shows
                              "msgs": [m for p in (w.get("parts") or {}).values() for m in p.get("msgs") or [] if m]}
        if final:
            self.state["window"] = None
            self._bytes.clear()
            if result.startswith((SENT, MAYBE)):
                self.state["went"] = now           # the next message waits a window from here (tick)
        self._save()
        self.log("updates: %s (%d lines, %d pictures)" % (result, self.state["last"]["lines"],
                                                         self.state["last"]["photos"]))
        return result
