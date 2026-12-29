"""release_news — a new public release told in the group, once (DGO-3510, the owner's msg 4989: «כל הלשכות מקבלות עדכון
על הגרסה כולל עדכון בעזריה בקבוצה ובקשת אישור לעדכן … ההודעה גם תכלול אינפורמציה על הגרסת ליבה וכל היישומים
שמתעדכנים … ויציע לעדכן הכל או מה שרוצים בעזריה בקבוצה > עדכונים»).

No second reader of GitHub: it asks the card's own module (server/release.py — the same state, the same 15-minute keep)
what this DGO is on and what the latest public release brings, and says it in the group in the office's language: the
version, the core, each base tree and each app the release changes (its release.json), and a button to the card under
«עזריה בקבוצה › עדכונים», where the office chooses «עדכן הכל», only the apps it wants, or «אחר כך». The choice and
applying it stay the card's (and DGO-3540's): this file only tells.

THE RULES:
- ONCE per version: the version is marked BEFORE its message goes. A lost answer counts as sent (reports.MaybeSent), and
  so does a message a restart cut in the middle: a missing message is better than two (updates.py's rule, DGO-2147).
  A refusal is tried again, RETRY_S apart, TRIES times; «no group» or «no bot» waits and counts no try.
- An office's first look records the latest release without a word: a release that was out before this office could
  tell it is not news. A release that WAITS for this office is told even then — it has not been offered here yet.
- The list (release.json) is attached by push-public after the release is made: a release is told once its list is
  read, or LIST_WAIT_S after it was published without one — then it says the list was not attached.
- An office on the release line (the HP, the Dell, vps1: release.state «line») is never offered a release: it is told
  that the version went out, where, and what it changes — every DGO on a public version is offered it in its own group.
  An office already on it (it took the version by itself, «current») is told it was updated.
- Shabbat: nothing goes out (the office's clock, reports.in_shabbat); it is told when Shabbat ends. No emoji (msg 3903).
- «אחר כך» on the card: the release stays (scripts/follow.sh reads the choice, DGO-3510 step 5b), and ONE reminder goes
  out the next day at 09:00 of the office's clock (_remind) while that «later» stands.
"""
import calendar
import datetime
import json
import os
import time

import language
import reports

EVERY_S = 300                        # a look every 5 minutes; GitHub is read at most every 15 (release.KEEP)
LIST_WAIT_S = 3600                   # how long a release waits for its release.json before it is told without it
TRIES, RETRY_S = 5, 600
SHOWN = 6                            # apps named in the message; the rest are «ועוד N» — all of them are on the card
BEFORE = "before"                    # the release this office found on its first look: never told
SENT, MAKING, MAYBE = reports.SENT, reports.MAKING, reports.MAYBE
DONE = (SENT, MAKING, MAYBE, BEFORE)
RLM, LRM, FSI, PDI = "‏", "‎", "⁨", "⁩"

WORDS = {
    "he": {"waiting": "גרסה חדשה של הלשכה הדיגיטלית: %s — הלשכה על %s", "line": "%s פורסמה ברפו הציבורי %s",
           "current": "הלשכה עודכנה ל-%s", "core": "הליבה: %s", "core_same": "הליבה: בלי שינוי",
           "files": ("קובץ אחד", "%d קבצים"), "base": "רכיבי בסיס (%d): %s", "apps": "יישומים שמתעדכנים (%d): %s",
           "removed": "יישומים שיוצאים מהגרסה (%d): %s", "more": ("ועוד אחד", "ועוד %d"), "no_apps": "אין יישום שמשתנה",
           "no_list": "רשימת השינויים של הגרסה לא צורפה אליה, ולכן אפשר רק «עדכן הכל».",
           "partial": "הלשכה דילגה על גרסאות, והרשימה היא רק של הגרסה האחרונה — לכן אפשר רק «עדכן הכל».",
           "ask": "לעדכן הכל, רק את היישומים שבוחרים, או אחר כך — ב«עזריה בקבוצה › עדכונים».",
           "told": "כל לשכה שעל גרסה ציבורית מקבלת הודעה כזו בקבוצה שלה, והצעה לעדכן ב«עזריה בקבוצה › עדכונים».",
           "choose": "עדכן הכל או בחר יישומים", "release": "הגרסה ב-GitHub", "sep": ", ",
           "remind": "תזכורת: %s מחכה לבחירה, והלשכה על %s. לעדכן הכל, רק את היישומים שבוחרים, או שוב אחר כך — "
                     "ב«עזריה בקבוצה › עדכונים»."},
    "en": {"waiting": "A new DGO version: %s — this DGO is on %s", "line": "%s is out on the public repository %s",
           "current": "This DGO was updated to %s", "core": "Core: %s", "core_same": "Core: unchanged",
           "files": ("1 file", "%d files"), "base": "Base parts (%d): %s", "apps": "Apps that update (%d): %s",
           "removed": "Apps the version takes out (%d): %s", "more": ("and 1 more", "and %d more"),
           "no_apps": "No app changes",
           "no_list": "The version came without its list of changes, so only «update all» is offered.",
           "partial": "This DGO skipped versions, and the list is the last version's alone — so only «update all» is "
                      "offered.",
           "ask": "Update everything, only the apps you choose, or later — in «Azaria chat › Updates».",
           "told": "Every DGO on a public version gets this message in its own group, and the offer to update in "
                   "«Azaria chat › Updates».",
           "choose": "Update all, or choose apps", "release": "The release on GitHub", "sep": ", ",
           "remind": "A reminder: %s waits for a choice, and this DGO is on %s. Update everything, only the apps you "
                     "choose, or later again — in «Azaria chat › Updates»."},
}
REMIND_AT = (9, 0)                   # «אחר כך» on the card: reminded the next day at 09:00 of the office's clock


def remind_due(at: float, zone) -> float:
    """When a «later» chosen at `at` is reminded: 09:00 of the office's clock on the day after it."""
    d = datetime.datetime.fromtimestamp(at, zone).date() + datetime.timedelta(days=1)
    return datetime.datetime(d.year, d.month, d.day, *REMIND_AT, tzinfo=zone).timestamp()


def _iso(s: str) -> float:
    try:
        return float(calendar.timegm(time.strptime(str(s or "")[:19], "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return 0.0


def _vkey(v):
    """server/release.py's order of versions, with no import of it here (the tests give their own state)."""
    import release
    return release.vkey(v)


def _iso_ltr(s: str, code: str) -> str:
    """A version or a name in English keeps its own direction inside a Hebrew line."""
    return FSI + s + PDI if code == "he" else s


def _names(rows: list, code: str, w: dict) -> str:
    shown = []
    for r in rows[:SHOWN]:
        t = r.get("title") if isinstance(r.get("title"), dict) else {}
        n = (t.get(code) or t.get("en") or t.get("he") or r.get("id") or "").strip()
        shown.append(_iso_ltr(n, code) if not t.get(code) else n)
    out = w["sep"].join(shown)
    if len(rows) > SHOWN:
        out += w["sep"] + language.counted(len(rows) - SHOWN, w["more"])
    return out


def message(st: dict, doc, list_state: str, card: str, code: str = "") -> tuple:
    """(the text, its buttons) for the release `st` names, in the office's language (or `code`'s)."""
    code = code or language.office()
    w = language.words(WORDS, code)
    rel, mine = st["latest"], st.get("mine") or {}
    v = _iso_ltr("v" + rel["version"], code)
    lead = RLM if code == "he" else LRM
    if st["state"] == "waiting":
        head = w["waiting"] % (v, _iso_ltr("v" + str(mine.get("version") or "?"), code))
    elif st["state"] == "line":
        head = w["line"] % (v, _iso_ltr(st.get("repo") or "", code))
    else:
        head = w["current"] % v
    lines = [head, ""]
    if isinstance(doc, dict) and list_state in ("ok", "partial"):
        core = int((doc.get("core") or {}).get("files") or 0)
        lines.append(w["core"] % language.counted(core, w["files"]) if core else w["core_same"])
        base = [r for r in doc.get("base") or [] if isinstance(r, dict)]
        if base:
            lines.append(w["base"] % (len(base), _names(base, code, w)))
        apps = [r for r in doc.get("apps") or [] if isinstance(r, dict) and not r.get("removed")]
        gone = [r for r in doc.get("apps") or [] if isinstance(r, dict) and r.get("removed")]
        lines.append(w["apps"] % (len(apps), _names(apps, code, w)) if apps else w["no_apps"])
        if gone:
            lines.append(w["removed"] % (len(gone), _names(gone, code, w)))
        if list_state == "partial" and st["state"] == "waiting":
            lines += ["", w["partial"]]
    elif st["state"] == "waiting":
        lines.append(w["no_list"])
    if lines[-1]:                      # a line office told without a list has nothing after its head: one blank, not two
        lines.append("")
    lines.append(w["ask"] if st["state"] == "waiting" else w["told"] if st["state"] == "line" else "")
    text = "\n".join(lead + ln if ln else "" for ln in lines).rstrip()
    buttons = []                       # Telegram refuses the whole message for a button it cannot open: https only
    if st["state"] == "waiting" and card.startswith("https://"):
        buttons.append({"text": w["choose"], "url": card})
    if rel.get("url", "").startswith("https://"):
        buttons.append({"text": w["release"], "url": rel["url"]})
    return text, ({"inline_keyboard": [[b] for b in buttons]} if buttons else None)


class ReleaseNews:
    """tick() is called by the relay's service every few seconds; it looks every EVERY_S and tells each release once.

    state_fn(now) is server/release.py's state(); list_fn(now) its latest(want_list=True) — the list for an office the
    card shows none to (the release line, one already on it); post(method, fields) updates.telegram_send's poster."""

    def __init__(self, state_fn, list_fn, post, path: str, card: str = "", clock=time.time, quiet=None, log=print,
                 echo=None, zone=None):
        self.state_fn, self.list_fn, self.post, self.path, self.card = state_fn, list_fn, post, path, card
        self.clock, self.log = clock, log
        self.zone = zone or reports.office_zone()[0]         # «אחר כך»'s reminder is at 09:00 of the office's clock
        # the message Telegram made, put on the group's stream (run.group_echo, as updates' and the reports'): a bot
        # never hears itself, and without it the feed, `telegram history` and a reply to it miss it (v0.4.0, 17.12)
        self.echo = echo or (lambda message: "")
        if quiet is None:
            window = reports.shabbat_window()
            quiet = lambda t: reports.in_shabbat(t, window)       # noqa: E731
        self.quiet = quiet
        self.doc = self._load()
        self.last = None

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as fh:
                doc = json.load(fh)
            return doc if isinstance(doc, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.doc, fh, ensure_ascii=False)
        os.replace(tmp, self.path)

    def tick(self) -> str:
        """One look: "" when nothing was told, else «<version>: <what happened>»."""
        now = self.clock()
        if self.last is not None and 0 <= now - self.last < EVERY_S:
            return ""
        self.last = now
        if self.quiet(now):
            return ""
        st = self.state_fn(now) or {}
        rel = st.get("latest")
        if not rel or st.get("state") not in ("waiting", "line", "current"):
            return ""
        v = rel["version"]
        if st["state"] == "waiting":
            said = self._remind(st, v, now)
            if said:
                return said
        told = self.doc.setdefault("told", {})
        seen = self.doc.get("seen")
        if seen is None:
            self.doc["seen"] = v
            if st["state"] != "waiting":
                told[v] = {"at": now, "result": BEFORE}
                self._save()
                self.log("release news: v%s was out before this office could tell it — recorded, not told" % v)
                return "%s: %s" % (v, BEFORE)
        elif _vkey(v) is None or _vkey(seen) is not None and _vkey(v) < _vkey(seen):
            return ""                                  # a release taken back is never told, nor an older one again
        rec = told.get(v) or {}
        if rec.get("result") in DONE or int(rec.get("tries") or 0) >= TRIES or float(rec.get("next") or 0) > now:
            return ""
        if st["state"] == "waiting":
            doc, ms = st.get("manifest"), st.get("manifest_state") or ""
        else:
            seen_now = self.list_fn(now) or {}
            same = (seen_now.get("latest") or {}).get("version") == v
            doc, ms = (seen_now.get("manifest"), seen_now.get("manifest_state") or "") if same else (None, "")
        out = _iso(rel.get("at"))
        found = self.doc.setdefault("found", {})       # read without GitHub's API, when it was published is not said:
        if v not in found:                             # the time a read did say, else its first sight here — never
            found[v] = out or now                      # 1970 (no wait at all), and never a later sight (a new wait)
            self._save()
        out = out or float(found[v])
        if ms not in ("ok", "partial") and now - out < LIST_WAIT_S:
            return ""                                  # its list is attached minutes after the release is made
        text, buttons = message(st, doc, ms, self.card)
        tries = int(rec.get("tries") or 0) + 1
        told[v] = {"at": now, "result": MAKING, "tries": tries, "state": st["state"]}
        if _vkey(self.doc.get("seen")) is None or _vkey(v) > _vkey(self.doc["seen"]):
            self.doc["seen"] = v
        self._save()                                   # marked FIRST: a crash while it goes never sends it twice
        fields = {"text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if buttons:
            fields["reply_markup"] = buttons
        made = None
        try:
            made = self.post("sendMessage", fields)
            result = SENT
        except reports.Waits as e:                     # no group, no bot: not a try — said, and looked at again
            told[v] = dict(rec, next=now + EVERY_S)
            result = str(e)[:160]
        except reports.MaybeSent:
            result = MAYBE
        except Exception as e:  # noqa: BLE001 — Telegram's own words; tried again, TRIES times
            result = (" ".join(str(e).split())[:160]) or "failed"
            if getattr(e, "kind", "") == "later":
                # it never reached Telegram, or Telegram said «later» (429): nothing went out and nothing is wrong
                # with it — tried again without counting (updates.kind_of_failure), so an outage never uses the tries
                told[v] = dict(rec, next=now + RETRY_S)
            else:
                told[v].update(next=now + RETRY_S)
        told[v]["result"] = result
        if result == SENT:
            self._after(v, told[v], made)
        self._save()
        if result != rec.get("result"):                # a wait said once, not every look
            self.log("release news: v%s — %s (%s)" % (v, result, st["state"]))
        return "%s: %s" % (v, result)

    def _remind(self, st: dict, v: str, now: float) -> str:
        """«אחר כך» chosen on the card for the release that waits (DGO-3510 step 5b): ONE reminder, the next day at
        09:00 of the office's clock, while the choice is still that «later». Marked by the choice's own time before it
        goes, as the news is: a lost answer counts as sent, and a new «later» is a new reminder. No group or no bot, or
        a «later» from Telegram itself (429, the network): looked at again, the mark undone."""
        c = st.get("choice") or {}
        if c.get("choice") != "later" or c.get("version") != v:
            return ""
        try:
            at = float(c.get("at") or 0)
        except (TypeError, ValueError):
            return ""
        rem = self.doc.setdefault("reminded", {})
        if at <= 0 or rem.get(v) == at or now < remind_due(at, self.zone):
            return ""
        rem[v] = at
        self._save()
        code = language.office()
        w = language.words(WORDS, code)
        text = (RLM if code == "he" else LRM) + w["remind"] % (
            _iso_ltr("v" + v, code), _iso_ltr("v" + str((st.get("mine") or {}).get("version") or "?"), code))
        fields = {"text": text, "link_preview_options": {"is_disabled": True}}
        if self.card.startswith("https://"):
            fields["reply_markup"] = {"inline_keyboard": [[{"text": w["choose"], "url": self.card}]]}
        made, result = None, SENT
        try:
            made = self.post("sendMessage", fields)
        except reports.MaybeSent:
            result = MAYBE
        except Exception as e:  # noqa: BLE001 — Telegram's own words
            result = (" ".join(str(e).split())[:160]) or "failed"
            if isinstance(e, reports.Waits) or getattr(e, "kind", "") == "later":
                rem.pop(v, None)                           # nothing went out: looked at again
                self._save()
                return ""
        if result == SENT:
            self._after(v, {}, made)
        self.log("release news: v%s — the «later» reminder: %s" % (v, result))
        return "%s: reminded (%s)" % (v, result)

    def _after(self, v: str, rec: dict, made) -> None:
        """What the message that WENT leaves behind: its number in the group (the record) and its words on the group's
        stream. Nothing here may raise — it went, and it is never sent again."""
        try:
            if isinstance(made, dict):
                rec["msg"] = made.get("message_id")
                why = self.echo(made)
                if why:
                    self.log("release news: v%s is msg %s in the group, not on its stream (%s)" % (v, rec["msg"], why))
        except Exception as e:  # noqa: BLE001 — only what it left behind is missing, said in the log
            self.log("release news: v%s went, its record did not (%s)" % (v, str(e)[:160]))
