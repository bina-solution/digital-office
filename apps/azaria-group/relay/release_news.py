"""release_news — a new version of the DGO, told in the group and followed there until it runs (DGO-3510, msg 4989:
«כל הלשכות מקבלות עדכון על הגרסה כולל עדכון בעזריה בקבוצה ובקשת אישור לעדכן»; DGO-4559, msg 9045: «שעזריה בקבוצה רק
יתממשק איתו כדי להמשיך את הצעת העדכון בזמן אמת בקבוצה רק בלי כל מה שקשור לעדכון עצמו»).

It knows nothing about versions: it asks the Updates app (server/release.py, one read of its door) what it offers, and
says that in the office's language, with a button to the app «עדכונים» on this office's own console — where the
version, the choice, the history and the settings are.

THE RULES:
- ONCE per version: the version is marked BEFORE its message goes. A lost answer counts as sent (reports.MaybeSent), and
  so does a message a restart cut in the middle: a missing message is better than two (updates.py's rule, DGO-2147).
  A refusal is tried again, RETRY_S apart, TRIES times; «no group» or «no bot» waits and counts no try.
- THE OFFER GOES ON, each step a new message, never an edit (msg 3844): the choice made in «עדכונים» is said once, and
  the version once it runs here. A take that failed, and one in part, are follow's own to say (scripts/follow.sh).
- «waiting» is a new version, which waits for the choice; «patch» a fix, which installs by itself; «line» an office of
  the development line, told that a version went out and never offered it; «current» one that took it before it was told.
- An office's first look records the latest version without a word: one that was out before this office could tell it is
  not news. A version that WAITS for this office is told even then — it has not been offered here yet.
- «לספר בקבוצה» off in «עדכונים › הגדרות»: nothing is told, and nothing is marked.
- Shabbat: nothing goes out (the office's clock, reports.in_shabbat); it is told when Shabbat ends. No emoji (msg 3903).
- «אחר כך»: ONE reminder the next day at 09:00 of the office's clock (_remind), while that «later» stands.
"""
import datetime
import json
import os
import time

import language
import reports

EVERY_S = 60                         # a look every minute, of this office's own Updates: its door, never the internet
TRIES, RETRY_S = 5, 600
SHOWN = 6                            # apps named in the message; the rest are «ועוד N» — all of them are in «עדכונים»
BEFORE = "before"                    # the release this office found on its first look: never told
SENT, MAKING, MAYBE = reports.SENT, reports.MAKING, reports.MAYBE
DONE = (SENT, MAKING, MAYBE, BEFORE)
RLM, LRM, FSI, PDI = "‏", "‎", "⁨", "⁩"

WORDS = {
    "he": {"waiting": "גרסה חדשה של הלשכה הדיגיטלית: %s — הלשכה על %s", "patch": "תיקון לגרסה של הלשכה: %s — הלשכה על %s",
           "line": "%s פורסמה ברפו הציבורי %s", "current": "הלשכה עודכנה ל-%s",
           "core": "הליבה: %s", "core_same": "הליבה: בלי שינוי",
           "files": ("קובץ אחד", "%d קבצים"), "base": "רכיבי בסיס (%d): %s", "apps": "יישומים שמתעדכנים (%d): %s",
           "removed": "יישומים שיוצאים מהגרסה (%d): %s", "more": ("ועוד אחד", "ועוד %d"), "no_apps": "אין יישום שמשתנה",
           "no_list": "לא נקרא מה הגרסה משנה ביישומים, ולכן אפשר רק «עדכן הכול».",
           "ask": "לעדכן הכול, רק את היישומים שבוחרים, או אחר כך — ב«עדכונים».",
           "auto": "היא מותקנת לבד בעדכון הבא של הלשכה: «לעדכן בלי לשאול» פועל ב«עדכונים».",
           "fix": "הוא מותקן לבד בעדכון הבא של הלשכה.",
           "held": "העדכונים של הלשכה מושהים, ולכן היא מחכה לסוף ההשהיה: %s",
           "told": "כל לשכה שעל גרסה ציבורית מקבלת הודעה כזו בקבוצה שלה, וההצעה לעדכן ביישום «עדכונים» שלה.",
           "choose": "עדכן הכול או בחר יישומים", "open": "מה משתנה, ב«עדכונים»", "release": "הגרסה ב-GitHub", "sep": ", ",
           "chose_all": "נבחר%s: לעדכן הכול ל-%s. ההתקנה מתחילה תוך חצי שעה, ואכתוב כאן כשהיא מסתיימת.",
           "chose_apps": "נבחר%s: לעדכן ל-%s את הליבה ואת %s. ההתקנה מתחילה תוך חצי שעה, ואכתוב כאן כשהיא מסתיימת.",
           "chose_core": "נבחר%s: לעדכן רק את הליבה ל-%s. ההתקנה מתחילה תוך חצי שעה, ואכתוב כאן כשהיא מסתיימת.",
           "chose_by": " (%s)",
           "remind": "תזכורת: %s מחכה לבחירה, והלשכה על %s. לעדכן הכול, רק את היישומים שבוחרים, או שוב אחר כך — "
                     "ב«עדכונים»."},
    "en": {"waiting": "A new DGO version: %s — this DGO is on %s", "patch": "A fix for this DGO's version: %s — this DGO is on %s",
           "line": "%s is out on the public repository %s", "current": "This DGO was updated to %s",
           "core": "Core: %s", "core_same": "Core: unchanged",
           "files": ("1 file", "%d files"), "base": "Base parts (%d): %s", "apps": "Apps that update (%d): %s",
           "removed": "Apps the version takes out (%d): %s", "more": ("and 1 more", "and %d more"),
           "no_apps": "No app changes",
           "no_list": "What the version changes in the apps was not read, so only «Update all» is offered.",
           "ask": "Update everything, only the apps you choose, or later — in «Updates».",
           "auto": "It installs by itself at this DGO's next update: «Update without asking» is on in «Updates».",
           "fix": "It installs by itself at this DGO's next update.",
           "held": "This DGO's updates are on hold, so it waits for the hold to end: %s",
           "told": "Every DGO on a public version gets this message in its own group, and the offer to update in its app "
                   "«Updates».",
           "choose": "Update all, or choose apps", "open": "What changes, in «Updates»",
           "release": "The release on GitHub", "sep": ", ",
           "chose_all": "Chosen%s: update everything to %s. It starts within half an hour, and I will write here once it is in.",
           "chose_apps": "Chosen%s: update the core and %s to %s. It starts within half an hour, and I will write here once it "
                         "is in.",
           "chose_core": "Chosen%s: update only the core to %s. It starts within half an hour, and I will write here once it "
                         "is in.",
           "chose_by": " (%s)",
           "remind": "A reminder: %s waits for a choice, and this DGO is on %s. Update everything, only the apps you "
                     "choose, or later again — in «Updates»."},
}
REMIND_AT = (9, 0)                   # «אחר כך» in «עדכונים»: reminded the next day at 09:00 of the office's clock


def remind_due(at: float, zone) -> float:
    """When a «later» chosen at `at` is reminded: 09:00 of the office's clock on the day after it."""
    d = datetime.datetime.fromtimestamp(at, zone).date() + datetime.timedelta(days=1)
    return datetime.datetime(d.year, d.month, d.day, *REMIND_AT, tzinfo=zone).timestamp()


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


def message(st: dict, card: str, code: str = "") -> tuple:
    """(the text, its buttons) for the version `st` (server/release.py state) names, in the office's language (or `code`'s)."""
    code = code or language.office()
    w = language.words(WORDS, code)
    kind, doc = st["state"], st.get("list")
    v, on = _iso_ltr("v" + st["version"], code), _iso_ltr("v" + str(st.get("running") or "?"), code)
    lead = RLM if code == "he" else LRM
    head = w[kind] % ((v, on) if kind in ("waiting", "patch") else (v, _iso_ltr(st.get("repo") or "", code))
                      if kind == "line" else v)
    lines = [head, ""]
    if isinstance(doc, dict):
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
    elif kind == "waiting":
        lines.append(w["no_list"])
    if lines[-1]:                      # a line office told without a list has nothing after its head: one blank, not two
        lines.append("")
    if kind in ("waiting", "patch") and st.get("hold"):
        lines.append(w["held"] % _iso_ltr(st["hold"], code))
    elif kind == "waiting":
        lines.append(w["auto"] if st.get("auto") and not st.get("choice") else w["ask"])
    else:
        lines.append(w["fix"] if kind == "patch" else w["told"] if kind == "line" else "")
    text = "\n".join(lead + ln if ln else "" for ln in lines).rstrip()
    buttons = []                       # Telegram refuses the whole message for a button it cannot open: https only
    if kind in ("waiting", "patch") and card.startswith("https://"):
        buttons.append({"text": w["choose" if kind == "waiting" else "open"], "url": card})
    if str(st.get("url") or "").startswith("https://"):
        buttons.append({"text": w["release"], "url": st["url"]})
    return text, ({"inline_keyboard": [[b] for b in buttons]} if buttons else None)


def chosen(st: dict, code: str = "") -> str:
    """The line that carries the offer on once somebody chose in «עדכונים»: what, by whom, and when it starts."""
    code = code or language.office()
    w, c = language.words(WORDS, code), st["choice"]
    v = _iso_ltr("v" + st["version"], code)
    by = w["chose_by"] % _iso_ltr(str(c["by"])[:60], code) if c.get("by") else ""
    lead = RLM if code == "he" else LRM
    if c["choice"] == "all" or not c.get("apps"):
        return lead + w["chose_all" if c["choice"] == "all" else "chose_core"] % (by, v)
    byid = {r.get("id"): r for r in ((st.get("list") or {}).get("apps") or []) if isinstance(r, dict)}
    apps = _names([byid.get(a) or {"id": a} for a in c["apps"]], code, w)
    return lead + w["chose_apps"] % ((by, v, apps) if code == "he" else (by, apps, v))


class ReleaseNews:
    """tick() is called by the relay's service every few seconds; it looks every EVERY_S and tells each release once.

    state_fn() is server/release.py's state() — what the Updates app offers; post(method, fields) updates.telegram_send's
    poster; `card` the link of the app «עדכונים» on this office's console."""

    def __init__(self, state_fn, post, path: str, card: str = "", clock=time.time, quiet=None, log=print,
                 echo=None, zone=None):
        self.state_fn, self.post, self.path, self.card = state_fn, post, path, card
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
        st = self.state_fn() or {}
        v = st.get("version")
        if not v or st.get("state") not in ("waiting", "patch", "line", "current") or st.get("tell") is False:
            return ""
        said = self._remind(st, v, now) if st["state"] == "waiting" else ""
        said = said or self._go_on(st, v)
        if said:
            return said
        told = self.doc.setdefault("told", {})
        seen = self.doc.get("seen")
        if seen is None:
            self.doc["seen"] = v
            if st["state"] not in ("waiting", "patch"):
                told[v] = {"at": now, "result": BEFORE}
                self._save()
                self.log("release news: v%s was out before this office could tell it — recorded, not told" % v)
                return "%s: %s" % (v, BEFORE)
        elif _vkey(v) is None or _vkey(seen) is not None and _vkey(v) < _vkey(seen):
            return ""                                  # a release taken back is never told, nor an older one again
        rec = told.get(v) or {}
        if rec.get("result") in DONE or int(rec.get("tries") or 0) >= TRIES or float(rec.get("next") or 0) > now:
            return ""
        text, buttons = message(st, self.card)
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
        """«אחר כך» chosen in «עדכונים» for the release that waits (DGO-3510 step 5b): ONE reminder, the next day at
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
            _iso_ltr("v" + v, code), _iso_ltr("v" + str(st.get("running") or "?"), code))
        result = self._line(v, text, w["choose"])
        if result is None:
            rem.pop(v, None)                               # nothing went out: looked at again
            self._save()
            return ""
        self.log("release news: v%s — the «later» reminder: %s" % (v, result))
        return "%s: reminded (%s)" % (v, result)

    def _go_on(self, st: dict, v: str) -> str:
        """The offer this group was told goes on (DGO-4559): the version once it runs here — also when a newer one is out
        already — and the choice made in «עדכונים», once for each choice. Only for a version it was OFFERED (told as
        «waiting» or «patch»). One in part is said by follow, which names its apps. Marked before it goes, as the news
        is; undone when nothing went out."""
        told, code = self.doc.get("told") or {}, language.office()
        offered = lambda ver: (told.get(ver) or {}).get("state") in ("waiting", "patch") \
            and told[ver].get("result") in (SENT, MAKING, MAYBE)
        c, run = st.get("choice") or {}, str(st.get("running") or "")
        if offered(run) and not st.get("in_part") and not told[run].get("installed"):
            v, key, mark = run, "installed", self.clock()
            text = (RLM if code == "he" else LRM) + language.words(WORDS, code)["current"] % _iso_ltr("v" + v, code)
        elif st["state"] in ("waiting", "patch") and offered(v) and c.get("choice") in ("all", "chosen") \
                and not st.get("hold") and told[v].get("chosen") != c.get("at"):
            key, mark, text = "chosen", c.get("at"), chosen(st, code)
        else:
            return ""
        rec = told[v]
        was, rec[key] = rec.get(key), mark
        self._save()
        result = self._line(v, text)
        if result is None:
            rec[key] = was
            self._save()
            return ""
        self.log("release news: v%s — %s: %s" % (v, key, result))
        return "%s: %s (%s)" % (v, key, result)

    def _line(self, v: str, text: str, button: str = ""):
        """One more line about v in the group → what became of it; None when nothing went out (no group, no bot, or a
        «later» from Telegram itself: 429, the network), so it is looked at again."""
        fields = {"text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if button and self.card.startswith("https://"):
            fields["reply_markup"] = {"inline_keyboard": [[{"text": button, "url": self.card}]]}
        try:
            made = self.post("sendMessage", fields)
        except reports.MaybeSent:
            return MAYBE
        except Exception as e:  # noqa: BLE001 — Telegram's own words
            if isinstance(e, reports.Waits) or getattr(e, "kind", "") == "later":
                return None
            return (" ".join(str(e).split())[:160]) or "failed"
        self._after(v, {}, made)
        return SENT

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
