"""azaria-group's scheduled reports (azg-502…504, DGO-2504): each report the office switched on in its settings is posted
to the group once a day — or once in its «every» days (DGO-3298) — at its hour, in the office's clock, one at a time,
through the relay's own poster.

Who makes a report's words is its source's business; this file only knows WHEN and WHERE:
- desk        the requests still open on the desk (desk.py — this app's own ledger);
- door-daily  the door's account of the day, made by the security app (GET /api/digest?counted=1 — the counted
              version, nothing in it names a person or an address). Security MAKES it, the group gets it from here:
              one poster of one report (v040-118 — never built twice);
- herd        waits for azg-504 (the herd's own report);
- board-news  waits for azg-503 (Examplex's board news, harvested);
- search      the office's place on Google for each phrase it tracks, read in its own browser (browser42), against the
              goal — place 1 (DGO-1765);
- work        what moved in the projects in a day, what stands, and what stands longest, against the day before
              (project-pln's /timeline/standing; msg 9428: «is there a king who sees that everybody really progresses»).

The rules (security's digest_tick, measured there): the day is marked BEFORE the words are made, so a source that
fails is one line on the screen, not one every tick; a report switched on after its hour today goes out at once (the
office sees it work); the clock is AZARIA_GROUP_TZ, else the container's TZ, else UTC — and the screen prints the zone
beside every hour, so nobody guesses which clock «08:00» is.
"""
import datetime
import http.client
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

import language

try:
    from zoneinfo import ZoneInfo
except ImportError:            # noqa — python < 3.9 has no zoneinfo: the office's clock is then UTC, said on the screen
    ZoneInfo = None

#: the screen's copy of what each report did last (the relay's store keeps the same in reports.json)
STATE_KEY = "dgo:azaria-group:reports"
STATE_TTL_S = 2 * 24 * 3600
#: the outbox's pace: one report a minute at most, whatever is due
GAP_S = 60
SECURITY_URL = os.environ.get("SECURITY_URL", "http://security:8995").rstrip("/")


class Waits(Exception):
    """A report whose source cannot say anything yet — said on the screen, never posted as an error in the group."""


def office_zone(env=None):
    """(tzinfo, its name): AZARIA_GROUP_TZ, else TZ, else UTC — the first one this machine knows."""
    env = os.environ if env is None else env
    for name in (env.get("AZARIA_GROUP_TZ", ""), env.get("TZ", "")):
        name = (name or "").strip().lstrip(":")          # «:Asia/Jerusalem» is glibc's spelling of the same zone
        if name and ZoneInfo is not None:
            try:
                return ZoneInfo(name), name
            except Exception:  # noqa: BLE001 — a zone this machine does not know: the next choice
                continue
    return datetime.timezone.utc, "UTC"


def local_day(now: float, zone) -> tuple:
    """(the day, «HH:MM») of `now` (epoch seconds) in the office's clock."""
    t = datetime.datetime.fromtimestamp(now, zone)
    return t.strftime("%Y-%m-%d"), t.strftime("%H:%M")


#: a report that failed or waited is tried again the same day — TRIES attempts in all, RETRY_S apart (a vault or a
#: network that blinked at 08:00 is not a day without the report). Never again the same day: one that went out, one
#: caught in the middle («בהכנה»), and one whose post may have reached Telegram with its answer lost («אולי נשלח») —
#: a second copy in the group is worse than a missing one (the second reader)
RETRY_S, TRIES = 900, 4
# @i18n-ok — a report's state words, kept as they are: this file and the screen (static/app.js) compare them
SENT = "נשלח"
MAKING = "בהכנה"  # @i18n-ok
MAYBE = "אולי נשלח"  # @i18n-ok
FINAL = (SENT, MAKING)


class MaybeSent(Exception):
    """The request reached Telegram and its answer did not come back (a timeout, a connection cut while reading) —
    it may be in the group already: never tried again today."""


#: the office's Shabbat clock (scripts/shabbat.py, mounted read-only here like flowpub.py): from candle lighting to three
#: stars nothing reaches the owner's phone (context/private/docs/shabbat-protocol.md), so a report due inside it waits and goes out
#: when it ends. No fixed daily hour avoids Shabbat — a morning hour falls on Saturday, an evening one on Friday — so
#: the scheduler asks the clock (the protocol's first Friday: the search report, ON for 07:00, had to be switched off).
SHABBAT_PY = os.environ.get("AZG_SHABBAT_PY", "/opt/dgo/shabbat.py")


def shabbat_window(path: str = SHABBAT_PY):
    """The clock's window(now) → (start, end); None where the file is not mounted or does not load (nothing waits)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("dgo_shabbat", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.window
    except Exception:  # noqa: BLE001 — an office without the clock posts as before
        return None


def in_shabbat(now: float, window) -> bool:
    if window is None:
        return False
    t = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    try:
        # the window's first two: since 2026-12-09 the clock also answers the phases' weights of a declared window
        # (start, end, weights) — unpacked as two, every answer raised, was taken for «not Shabbat», and the reports
        # and the pressure lines would have reached the owner's group inside the 24-hour run (DGO-3095)
        start, end = window(t)[:2]
        return start <= t < end
    except Exception:  # noqa: BLE001 — a clock that cannot say is not Shabbat
        return False


def week_end(now: float, window):
    """The Shabbat that most recently ENDED at or before `now` → (start, end), or None when the clock cannot say or no
    Shabbat has ended yet. `window(t)` answers the week's Shabbat around `t` (the one in progress, else the next), so
    this asks it at `now` and a week either side of it and keeps the latest end not after `now`: inside a Shabbat that
    end is the week before's (the tick posts nothing inside it anyway, and marks nothing), and the moment havdalah
    passes it is this Shabbat's."""
    if window is None:
        return None
    t = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    best = None
    for back in (0, 7, 14):
        try:
            start, end = window(t - datetime.timedelta(days=back))[:2]      # (start, end[, weights]): in_shabbat
        except Exception:  # noqa: BLE001 — a clock that cannot say one week is no reason to lose the other
            continue
        if end <= t and (best is None or end > best[1]):
            best = (start, end)
    return best


def shabbat_key(now: float, zone, window) -> str:
    """The day the end-of-Shabbat report belongs to: the office's own date of the Shabbat that ended (so it is once a
    WEEK, not once a day — the day after it is still that week's), "" when no Shabbat has ended yet."""
    w = week_end(now, window)
    if not w:
        return ""
    return datetime.datetime.fromtimestamp(w[1].timestamp(), zone).strftime("%Y-%m-%d")


def every_of(r: dict) -> int:
    """A report's cadence in days (settings `every`): 1, every day, unless it says a whole number above it."""
    v = r.get("every")
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 1 else 1


def went_of(s: dict) -> str:
    """The day a report last went out: `went` as Reports keeps it — or, in a state written before it was kept, the day
    of its last try when that try sent (or may have). "" when it never did."""
    if s.get("went"):
        return str(s["went"])
    result = str(s.get("result") or "")
    return str(s.get("day") or "") if result == SENT or result.startswith(MAYBE) else ""


def days_between(a: str, b: str):
    """Whole days from the office's date `a` to `b` (YYYY-MM-DD), None when either is not a date."""
    try:
        return (datetime.date.fromisoformat(b) - datetime.date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def due(reports: list, now: float, zone, sent: dict, window=None) -> list:
    """The ids of the reports switched on whose hour has come today and that did not go out today — in the screen's
    order. `sent` is {id: {"day", "result", "tries", "t", "went"}} as Reports keeps it.

    A report with `every` N above 1 waits while fewer than N days passed since the day it last went out (`went`): a
    try that failed or waited never moves that day, so it is tried again the next day as a daily one is (DGO-3298).

    The end-of-Shabbat report (`shabbat`) is the one whose day is not «today»: its hour is the Shabbat's own end, so it
    is due from that moment (never inside Shabbat — `Reports.tick` posts nothing then) and once that week, and a week
    it did not go out in (a relay down all evening) is still due the day after. `every` is not its."""
    day, hm = local_day(now, zone)
    tomorrow = (datetime.datetime.fromtimestamp(now, zone) + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    out = []
    for r in reports or []:
        if not (r.get("on") and isinstance(r.get("at"), str)):
            continue
        rid = r.get("id")
        if rid == SHABBAT:
            key = shabbat_key(now, zone, window)
            if not key or r["at"] > hm:
                continue
            day_of = key                        # the Shabbat's day, whichever day of the office's this is
        elif r["at"] <= hm:
            day_of = day
        else:
            continue
        s = sent.get(rid) or {}
        every = every_of(r) if rid != SHABBAT else 1
        if every > 1:
            went = went_of(s)
            gap = days_between(went, day_of) if went and went <= tomorrow else None   # a day run ahead holds nothing
            if gap is not None and gap < every:
                continue
        result = str(s.get("result") or "")
        last = str(s.get("day") or "")
        # a LATER day only: a clock stepped back never sends a day again — but a day beyond tomorrow was written by a
        # clock that ran ahead, and it would hold the report until that date (the second reader): stale, not «sent»
        if last < day_of or last > tomorrow:
            out.append(rid)
        elif (s.get("day") == day_of and result not in FINAL and not result.startswith(MAYBE)
              and int(s.get("tries") or 1) < TRIES and now - float(s.get("t") or 0) >= RETRY_S):
            out.append(rid)
    return out


# ── the sources ────────────────────────────────────────────────────────────────────────────────────────────────
#: a Hebrew line in Telegram takes its direction from its first strong letter: a Latin name first («ED») lays the whole
#: line out left to right and the quote reads jumbled — every line starts with a right-to-left mark (the second reader)
RLM = chr(0x200F)                   # RIGHT-TO-LEFT MARK, written by its number: invisible in the source otherwise
LRM = chr(0x200E)                   # … and an English line's, left to right
#: What the reports say, in the DGO's language (DGO-3486, msg 4834) — in the group, and on the screen (a Waits, a
#: result). `mark` opens every line. A (one, many) pair is language.counted's; one form where the language has one.
WORDS = {
    "he": {"mark": RLM, "more": "· ועוד %d", "unmeasured": "לא נמדד",
           "age_lt1": "פחות משעה", "age_h1": "לפני שעה", "age_h2": "לפני שעתיים", "age_h": "לפני %d שעות",
           "age_d2": "לפני יומיים", "age_d": "לפני %d ימים",
           "desk_none": "📋 השולחן: אין בקשות פתוחות.", "desk_head": "📋 השולחן: ",
           "desk_open": ("בקשה פתוחה אחת", "%d בקשות פתוחות (הוותיקה ראשונה)"), "unanswered": ", לא נענתה",
           "door_theirs": "בוט האבטחה כבר שולח את החשבון לקבוצת השליטה שלו%s",
           "door_down": "האבטחה לא ענתה", "door_empty": "האבטחה ענתה בלי חשבון",
           "herd_down": "יישום המחשבים לא ענה", "herd_none": "אין מחשבים בעדר", "herd_head": "🖥️ העדר: ",
           "herd_count": ("מחשב אחד", "%d מחשבים"), "no_machine": "· %s — בלי שירות המכונה",
           "no_answer": "· %s — לא ענה", "stale": " (לא עדכני)",
           "figs": "· %s%s — מעבד %d%% · זיכרון %d%% · דיסק %d%%%s",
           "no_cmd": "הפקודה לא רצה", "no_git": "אין git ב-%s (%s)", "repo_unread": "המאגר לא נקרא ב-%s",
           "sh_head": "🕯️ סיכום השבת · %s (%s) — מה קרה, מה השתנה ומה נעשה",
           "sh_heard": "📨 מה קרה: %d %s של הבעלים בקבוצה, %d %s נכנסו ל«שולחן».",
           "sh_messages": ("הודעה", "הודעות"), "sh_requests": ("בקשה", "בקשות"),
           "sh_session": "🧵 השיחה של עזריה: %s%s · %s", "sh_renews": " · %d חילופי שיחה בשבת",
           "sh_no_renew": " · בלי חילופי שיחה בשבת", "sh_writing": "הקו כותב", "sh_silent": "הקו לא כתב מאז %s",
           "sh_refusing": "⚠️ הודעה %s נדחית מאז %s (%s)", "sh_renew": "♻️ חילוף שיחה ב-%s — %s",
           "sh_no_session": "🧵 השיחה של עזריה: לא נמדד (אין מצב של הקו ב-redis)",
           "sh_unheard": "⏳ פתוחות ולא נענו: %d — הוותיקה: «%s»", "sh_acts": "✅ פעולות שבוצעו: %d",
           "sh_no_acts": "✅ פעולות שבוצעו: לא נרשמה פעולה ב«שולחן» בשבת הזו.",
           "sh_files_unmeasured": "📝 קבצים שהשתנו: לא נמדד — %s", "sh_files": "📝 קבצים שהשתנו: %d",
           "sh_no_files": "📝 קבצים שהשתנו: אין — לא נכנס קומיט בשבת הזו.",
           "sh_plane": "📋 הלשכה: %s%% מכלל המשימות הושלמו · %s פתוחות · %s זזו בשבוע האחרון",
           "sh_release": "🚀 הגרסה האחרונה: %s", "sh_door_down": "🛡️ האבטחה לא ענתה — לא נמדד",
           "ins_none": "🧭 תובנות: לא נרשמה תובנה חדשה בשבת הזו.", "ins_head": "🧭 תובנות שמופו: %d",
           "insight": (),                          # INSIGHT_WORDS are Hebrew already
           "wait_board": "מחכה לחדשות הלוח (azg-503)",
           "b_full": "הדפדפן של הלשכה מלא (%s לשוניות פתוחות)", "b_many": "יותר מדי",
           "b_unreached": "הדפדפן של הלשכה לא הושג", "b_down": "הדפדפן של הלשכה לא ענה (%s)",
           "b_no_answer": "בלי תשובה",
           "g_challenge": "גוגל ביקש אימות שאני לא רובוט — לא נענה, ולא נשאל שוב היום",
           "g_none": "לא נקראו תוצאות מגוגל", "place": "מקום %d", "not_in": "לא ב-%d הראשונים",
           "w_down": "מערכת הפרויקטים לא ענתה", "w_head": "🧭 סבב העבודה: %s", "w_day": "✅ ביממה האחרונה: %s, %s",
           "w_started": ("משימה אחת בתהליך", "%d משימות בתהליך"), "w_done": ("אחת הסתיימה", "%d הסתיימו"),
           "w_moved": ("אחת זזה", "%d זזו"), "w_none": "👌 אף משימה לא עומדת יותר מ־%s ימים.",
           "w_still": "⏸️ עומדות יותר מ־%s ימים: %d%s", "w_was": " (במדידה הקודמת: %d)", "w_first": "הדחופות שבהן:",
           "w_item": "· ‏%s, %s: %s", "w_silent": ("יום", "%d ימים"), "w_agents": "🤖 שיחות שעובדות עכשיו: %d",
           "s_nothing": "אין ביטויים או אתרים למעקב (הגדרות: search.phrases, search.sites)",
           "s_challenged": "גוגל ביקש היום אימות שאני לא רובוט — לא נשאל שוב עד מחר",
           "s_asked": "גוגל ביקש אימות", "s_time": "נגמר הזמן של הדוח", "s_unmeasured": "· «%s»: לא נמדד — %s",
           "s_was": " (בפעם הקודמת, %s: %s)", "s_first": "· «%s»: 🏆 מקום 1 — %s%s",
           "s_line": "· «%s»: %s%s · במקום 1: %s",
           "s_signed": "מחובר לחשבון גוגל (תוצאות מותאמות לחשבון)", "s_anon": "בלי חשבון",
           "s_head": "🔎 מעקב חיפוש — גוגל בישראל, %s · היעד: מקום 1",
           "no_group": "לא נבחרה קבוצה עם מזהה (במסך: הקבוצה)", "no_token": "אין טוקן לבוט (סודות)",
           "tg_unreached": "טלגרם לא הושג — ננסה שוב", "tg_no_answer": "טלגרם לא ענה אחרי השליחה",
           "r_not_saved": "נכשל: הרישום לא נשמר בדיסק", "r_no_source": "אין לו מקור עדיין",
           "r_not_sent": "לא נשלח: %s", "r_maybe": "%s: %s — לא נשלח שוב היום, שלא יהיה פעמיים",
           "r_failed": "נכשל: %s", "r_unexplained": "תקלה בלי הסבר"},
    "en": {"mark": LRM, "more": "· and %d more", "unmeasured": "not measured",
           "age_lt1": "less than an hour ago", "age_h1": "an hour ago", "age_h2": "2 hours ago", "age_h": "%d hours ago",
           "age_d2": "2 days ago", "age_d": "%d days ago",
           "desk_none": "📋 The desk: no open requests.", "desk_head": "📋 The desk: ",
           "desk_open": ("one open request", "%d open requests (the oldest first)"), "unanswered": ", unanswered",
           "door_theirs": "the security bot already sends the account to its own control group%s",
           "door_down": "security did not answer", "door_empty": "security answered with no account",
           "herd_down": "the computers app did not answer", "herd_none": "there are no computers in the herd",
           "herd_head": "🖥️ The herd: ", "herd_count": ("one computer", "%d computers"),
           "no_machine": "· %s — no machine service", "no_answer": "· %s — did not answer", "stale": " (not fresh)",
           "figs": "· %s%s — CPU %d%% · memory %d%% · disk %d%%%s",
           "no_cmd": "the command did not run", "no_git": "no git in %s (%s)",
           "repo_unread": "the repository in %s was not read",
           "sh_head": "🕯️ Shabbat summary · %s (%s) — what happened, what changed and what was done",
           "sh_heard": "📨 What happened: %d %s from the owner in the group, %d %s came to the «desk».",
           "sh_messages": ("message", "messages"), "sh_requests": ("request", "requests"),
           "sh_session": "🧵 Azaria's session: %s%s · %s",
           "sh_renews": (" · %d session renewal on Shabbat", " · %d session renewals on Shabbat"),
           "sh_no_renew": " · no session renewal on Shabbat", "sh_writing": "the relay reports its status",
           "sh_silent": "the relay has not reported its status since %s",
           "sh_refusing": "⚠️ message %s has been refused since %s (%s)", "sh_renew": "♻️ session renewed at %s — %s",
           "sh_no_session": "🧵 Azaria's session: not measured (no line status in redis)",
           "sh_unheard": "⏳ Open and unanswered: %d — the oldest: «%s»", "sh_acts": "✅ Actions taken: %d",
           "sh_no_acts": "✅ Actions taken: no action was recorded on the «desk» this Shabbat.",
           "sh_files_unmeasured": "📝 Files changed: not measured — %s", "sh_files": "📝 Files changed: %d",
           "sh_no_files": "📝 Files changed: none — no commit came in this Shabbat.",
           "sh_plane": "📋 The DGO: %s%% of all tasks done · %s open · %s moved in the last week",
           "sh_release": "🚀 The latest release: %s", "sh_door_down": "🛡️ Security did not answer — not measured",
           "ins_none": "🧭 Insights: no new insight was recorded this Shabbat.", "ins_head": "🧭 Insights mapped: %d",
           "insight": ("insight", "lessons learned", "lesson learned", "we learned", "conclusion"),
           "wait_board": "waiting for the board news (azg-503)",
           "b_full": "the DGO's browser is full (%s tabs open)", "b_many": "too many",
           "b_unreached": "the DGO's browser was not reached", "b_down": "the DGO's browser did not answer (%s)",
           "b_no_answer": "no answer",
           "g_challenge": "Google asked to check I am not a robot — not answered, and not asked again today",
           "g_none": "no results were read from Google", "place": "place %d", "not_in": "not in the first %d",
           "w_down": "the projects app did not answer", "w_head": "🧭 The work round: %s", "w_day": "✅ In the last day: %s, %s",
           "w_started": ("one task in progress", "%d tasks in progress"), "w_done": "%d finished", "w_moved": "%d moved",
           "w_none": "👌 No task has stood for more than %s days.", "w_still": "⏸️ Standing for more than %s days: %d%s",
           "w_was": " (last measure: %d)", "w_first": "The most urgent of them:", "w_item": "· %s, %s: %s",
           "w_silent": ("one day", "%d days"), "w_agents": "🤖 Conversations working now: %d",
           "s_nothing": "no phrases or sites to track (settings: search.phrases, search.sites)",
           "s_challenged": "Google asked today to check I am not a robot — not asked again until tomorrow",
           "s_asked": "Google asked for a check", "s_time": "the report's time ran out",
           "s_unmeasured": "· «%s»: not measured — %s",
           "s_was": " (last time, %s: %s)", "s_first": "· «%s»: 🏆 place 1 — %s%s",
           "s_line": "· «%s»: %s%s · in place 1: %s",
           "s_signed": "signed in to a Google account (results fitted to the account)", "s_anon": "no account",
           "s_head": "🔎 Search tracking — Google in Israel, %s · the goal: place 1",
           "no_group": "no group with an id is chosen (on the screen: the group)",
           "no_token": "the bot has no token (Secrets)",
           "tg_unreached": "Telegram was not reached — it will be tried again",
           "tg_no_answer": "Telegram did not answer after the send",
           "r_not_saved": "failed: the record was not saved to disk", "r_no_source": "it has no source yet",
           "r_not_sent": "not sent: %s", "r_maybe": "%s: %s — not sent again today, so it is not posted twice",
           "r_failed": "failed: %s", "r_unexplained": "a fault with no explanation"},
}


def age_said(seconds: float, w: dict) -> str:
    hours = int(max(0, seconds) // 3600)
    if hours < 1:
        return w["age_lt1"]
    if hours < 48:
        return {1: w["age_h1"], 2: w["age_h2"]}.get(hours, w["age_h"] % hours)
    days = hours // 24
    return w["age_d2"] if days == 2 else w["age_d"] % days


def age_he(seconds: float) -> str:
    return age_said(seconds, WORDS["he"])


def desk_report(records: list, t: float, chat_id="", open_states=("received", "working"), parse_at=None,
                limit: int = 8) -> str:
    """The requests still open in THIS group (`chat_id`), oldest first — what was asked that nobody finished. The desk's
    ledger is the office's, every chat's: another group's people and words never reach this one (the second reader)."""
    if parse_at is None:
        import desk
        parse_at = desk.parse_at
    recs = sorted((r for r in records if r.get("state") in open_states and str(r.get("chat_id")) == str(chat_id)),
                  key=lambda r: parse_at(r.get("at")) or t)
    w = language.words(WORDS)
    mark = w["mark"]
    if not recs:
        return mark + w["desk_none"]
    lines = [mark + w["desk_head"] + language.counted(len(recs), w["desk_open"])]
    for r in recs[:limit]:
        text = " ".join((r.get("text") or "").split())
        text = text[:80] + "…" if len(text) > 80 else text
        at = parse_at(r.get("at"))
        age = (" — " + age_said(t - at, w)) if at else ""     # a time the record does not hold is not «20,000 days»
        lines.append(mark + "· %s — «%s»%s%s" % (r.get("sender") or "?", text or "…", age,
                                                 "" if r.get("answers") else w["unanswered"]))
    if len(recs) > limit:
        lines.append(mark + w["more"] % (len(recs) - limit))
    return "\n".join(lines)


def door_report(fetch=None, group_title: str = "") -> str:
    """The security app's account of the day, the counted version (nothing in it names a person or an address). Where
    security's own bot already sends it to THIS group (its control group is the office's group — Exampleu's pattern), it
    waits: one copy a day, never two (the second reader), until security leaves the group's reports to this app."""
    get, w = fetch or _get, language.words(WORDS)
    try:
        tg = get(SECURITY_URL + "/api/telegram") or {}
        if tg.get("ready") and tg.get("group"):
            # security's own bot sends the account to its control group. It names that group by title only (none
            # when the group is pinned by id), and this office may know its own group by id only: unless the two
            # titles show two DIFFERENT groups, it may be this one — one copy a day, never two (the second reader)
            theirs = (tg.get("group") or {}).get("title") or ""
            if not (theirs and group_title and theirs != group_title):
                raise Waits(w["door_theirs"] % (" («%s»)" % theirs if theirs else ""))
    except Waits:
        raise
    except Exception:  # noqa: BLE001 — an older security without the bot: the account itself says whether it is there
        pass
    try:
        doc = get(door_digest_url())
    except Exception as e:  # noqa: BLE001 — no security app here, or it is down: the screen says so
        raise Waits(w["door_down"]) from e
    title, body = (doc or {}).get("title") or "", (doc or {}).get("body") or ""
    if not (title or body):
        raise Waits(w["door_empty"])
    return w["mark"] + ("🛡️ %s\n%s" % (title, body) if title else "🛡️ " + body)


def _get(url: str, timeout: float = 20):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


COMPUTERS_URL = os.environ.get("COMPUTERS_URL", "http://computers:8977").rstrip("/")
#: a figure at or above this is marked ⚠️ in the herd's report; a computer's last minute older than STALE_S is «not fresh»
HOT, STALE_S = 90, 900


def herd_report(fetch=None, now=None) -> str:
    """Every computer of the herd (the computers app's /api/herd: this office's and every linked office's) with its
    processor, memory and disk from its machine's last minute — the herd as the computers screen shows it. One that is
    mostly off by its nature (`tier: other`, the owner's msg 7401: «למה שזה יעניין אותי שהמקבוק לא עונה», DGO-4045) and
    gives no figures is not in it at all; one the business stands on (`base`) that does not answer is marked."""
    get, w = fetch or _get, language.words(WORDS)
    now = time.time() if now is None else now
    try:
        herd = get(COMPUTERS_URL + "/api/herd") or {}
    except Exception as e:  # noqa: BLE001 — no computers app here, or it is down: the screen says so
        raise Waits(w["herd_down"]) from e
    rows = [c for c in herd.get("computers") or [] if isinstance(c, dict)]
    if not rows:
        raise Waits(w["herd_none"])
    mark = w["mark"]
    lines = []
    for c in rows:
        name = c.get("label") or c.get("office") or "?"
        if c.get("local") and herd.get("office"):
            name = "%s (%s)" % (name, herd["office"])
        if not (c.get("gives") or {}).get("machine"):
            if c.get("tier") != "other":
                lines.append(mark + w["no_machine"] % name)
            continue
        try:
            ov = get(COMPUTERS_URL + "/api/hosts/%s/machine/api/overview?brief=1"
                     % urllib.parse.quote(str(c.get("where") or ""), safe="")) or {}
            last = (ov.get("history") or [{}])[-1]
            figs = [float(last[k]) for k in ("cpu", "mem", "disk")]
        except Exception:  # noqa: BLE001 — one computer that does not answer is one line, never the report
            if c.get("tier") != "other":
                lines.append(mark + w["no_answer"] % (("🔴 " if c.get("tier") == "base" else "") + name))
            continue
        hot = "⚠️ " if any(v >= HOT for v in figs) else ""
        old = w["stale"] if now - float(last.get("t") or 0) > STALE_S else ""
        lines.append(mark + w["figs"] % ((hot, name) + tuple(figs) + (old,)))
    return "\n".join([mark + w["herd_head"] + language.counted(len(lines), w["herd_count"])] + lines)


# ── the end-of-Shabbat report (DGO-2960, the owner's bs114) ────────────────────────────────────────────────────
#: What happened this Shabbat, which files changed, which actions were taken, and every insight mapped — the office's
#: own account, from what the office ALREADY keeps: the group's stream (what it heard and said), the desk's records
#: and their history (what was asked, taken, answered, closed), the relay's status and its renewals (was the group
#: answering at all — DGO-2981), the checkout's own log (which files changed), bs-group's Plane numbers, and
#: security's counted digest. It goes out after havdalah (`Reports.tick` posts nothing inside Shabbat, so the very
#: shape of it is right): the group that heard nothing since candle lighting gets one page of the week's Shabbat.
SHABBAT = "shabbat"
RELAY_STATUS_KEY = "dgo:telegram:relay:status"  # the relay's own, written every minute (relay_group.Status)
STATUS_S = 1800                               # a status older than this is a relay that stopped writing: said
STREAM = "dgo:flow:azaria-group"              # the group as this app publishes it
TELEGRAM_STREAM = "dgo:flow:telegram"         # …and as the telegram app does (the account hears it, where it does)
BS_GROUP_URL = os.environ.get("BS_GROUP_URL", "http://bs-group:8080").rstrip("/")
DOOR_DIGEST = SECURITY_URL + "/api/digest?hours=24&counted=1"


def door_digest_url() -> str:
    """security's counted digest in the office's language (DGO-15): the group's door report and the end-of-Shabbat
    report ask the same question, and an English office gets the English account."""
    return DOOR_DIGEST + "&lang=" + urllib.parse.quote(language.office(), safe="")


CHECKOUT = os.environ.get("AZG_CHECKOUT", "/checkout")
FILES_SHOWN, ACTIONS_SHOWN = 6, 5             # how many of each are listed; the rest is one «and N more»
#: the bot's own names in the group as the relay spells them (relay_group.DEFAULT_BOT_NAMES, and never imported from
#: there: this file is the scheduler's, imported by it). The office's own are its getMe's (RELAY_BOT_NAMES, DGO-2276)
DEFAULT_BOT_NAMES = ("Azaria",)
#: run.BOT_ME — getMe's last answer, read here too: the report's thread starts before the relay asks getMe, and an idle
#: relay never asks it (the second reader, DGO-2276)
BOT_ME = os.path.join(os.getenv("AZARIA_GROUP_DATA") or "/data", "relay", "bot-me.json")


def kept_bot_names() -> set:
    """The bot's names as its last getMe gave them, {} when none was kept or the file is broken."""
    try:
        with open(BOT_ME, encoding="utf-8") as f:
            me = json.load(f)
    except (OSError, ValueError):
        return set()
    if not isinstance(me, dict):
        return set()
    return {str(n).strip() for n in (me.get("first_name"), me.get("username")) if n and str(n).strip()}
#: «understood» is a word the office writes on a request's note or in the group when it learned something (the
#: owner's bs114: «כל התובנות ממופות») — the report collects those, with what they were about
INSIGHT_WORDS = ("תובנה", "הפקת לקחים", "נלמד", "מסקנה")  # @i18n-ok: the words a line is matched by


def _at(when) -> float:
    """An ISO time (a record's, a status's) as seconds; 0 when it is not one. A stream id («<ms>-<seq>») too."""
    s = str(when or "").strip()
    if not s:
        return 0.0
    if "-" in s and s.split("-")[0].isdigit() and len(s) < 24 and "." not in s and "T" not in s:
        return (int(s.split("-")[0]) / 1000.0)
    try:
        return datetime.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _in(when, start: float, end: float) -> bool:
    t = _at(when)
    return bool(t) and start <= t < end


def _stream(r, name: str, start: float, end: float, count: int = 1000) -> list:
    """The stream's entries inside the window, as {type, at, data} — read by ITS ids, as the relay reads them, so a
    week's report never walks the whole stream."""
    if r is None:
        return []
    try:
        rows = r.cmd("XRANGE", name, "%d-0" % int(start * 1000), "%d-0" % int(end * 1000), "COUNT", str(count)) or []
    except Exception:  # noqa: BLE001 — a stream that does not answer is one line said, never the report
        return []
    out = []
    for _eid, flat in rows:
        f = dict(zip(flat[0::2], flat[1::2]))
        try:
            data = json.loads(f.get("data") or "{}")
        except ValueError:
            data = {}
        out.append({"type": f.get("type") or "", "at": f.get("at") or "",
                    "data": data if isinstance(data, dict) else {}})
    return out


def status_now(r) -> dict:
    """The relay's status as its own relay writes it (`dgo:telegram:relay:status`), {} when redis or it does not have
    one — the one place this report asks «was the group answering»."""
    try:
        doc = json.loads((r.cmd("GET", RELAY_STATUS_KEY) if r is not None else "") or "{}")
    except Exception:  # noqa: BLE001
        return {}
    return doc if isinstance(doc, dict) else {}


def _owner_messages(r, w, bot_names) -> int:
    """How many messages of the owner the group heard inside the window: the stream's own events, from this app and
    from the telegram app, with the bot's own lines and everything `out` left out."""
    n = 0
    start, end = w[0].timestamp(), w[1].timestamp()
    for name in (STREAM, TELEGRAM_STREAM):
        for e in _stream(r, name, start, end):
            d = e.get("data") or {}
            sender = str(d.get("sender") or "")
            # the entry's own time is asked too: a stream's id is when it was WRITTEN, and an event written late
            # carries the older time it happened at (the same reason the relay's cursor is not a message's time)
            if (e["type"] == "message.new" and not d.get("out") and sender and sender not in bot_names
                    and _in(e.get("at"), start, end)):
                n += 1
    return n


def _actions(records, w) -> list:
    """What the office DID in the window, from the desk's own history of each request: (the state it reached, the
    request's words, the proof where it has one). Newest hour first is the stream's order; the list is oldest first."""
    start, end = w[0].timestamp(), w[1].timestamp()
    acts = []
    for x in records or []:
        text = " ".join(str(x.get("text") or "").split())[:70]
        for h in x.get("history") or []:
            if not isinstance(h, dict) or not _in(h.get("at"), start, end):
                continue
            state = str(h.get("state") or "")
            if state not in ("working", "done", "closed"):
                continue
            acts.append((_at(h.get("at")), state, text, " ".join(str(x.get("proof") or "").split())[:90]))
    return sorted(acts)


def _iso(t: float) -> str:
    """A time as git's --since/--until take it: UTC, to the second. _files read it unbound from 12-07 (536126385) on —
    a NameError at the first Shabbat report that ran it; G80 named it on dgo-stable a170cc8ce (DGO-3101)."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _files(w) -> tuple:
    """(the files that changed, or why this office cannot say): the checkout's own log, read-only. The relay's image is
    python:alpine and has no git, and a checkout that is not mounted here (AZG_CHECKOUT) is said as such — never
    guessed."""
    try:
        import subprocess
        out = subprocess.run(["git", "-C", CHECKOUT, "log", "--since=" + _iso(w[0].timestamp()),
                              "--until=" + _iso(w[1].timestamp()), "--name-only", "--pretty=format:@@"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        # G76: the sentence says WHAT happened, in words; the exception's own text is the detail beside it, and its class
        # name (FileNotFoundError, TimeoutExpired) is jargon no reader of the group needs — it never reaches the sentence
        said = language.words(WORDS)                       # never `w`: that is the Shabbat window here
        why = " ".join(str(e).split())[:60] or said["no_cmd"]
        return [], said["no_git"] % (CHECKOUT, why)
    if out.returncode != 0:
        return [], language.words(WORDS)["repo_unread"] % CHECKOUT
    files = [ln.strip() for ln in out.stdout.splitlines() if ln.strip() and not ln.startswith("@@")]
    return sorted(set(files)), ("" if files else "")


def _product(fetch) -> dict:
    """bs-group's own numbers (GET /api/product): the office's work and its release in one answer. {} when it does not
    answer — every line that needs it is then «not measured»."""
    try:
        doc = (fetch or (lambda url: _get(url, timeout=15)))(BS_GROUP_URL + "/api/product") or {}
    except Exception:  # noqa: BLE001
        return {}
    return (doc.get("data") if isinstance(doc.get("data"), dict) else doc) or {}


def shabbat_report(w, zone, records, r=None, status=None, bot_names=None, fetch=None, files_of=None,
                   now=None) -> str:
    """The end-of-Shabbat report for the Shabbat `w` = (start, end): what happened, which files changed, which actions
    were taken, every insight mapped — and the owner's first question, «did the group answer»: how many of his
    messages it heard, how many the desk still holds open without an answer, and every renewal of the answering
    session in the window (DGO-2981). Every part is best-effort and says «not measured» rather than a guess."""
    get = fetch or _get
    now = time.time() if now is None else now
    start, end = w[0].timestamp(), w[1].timestamp()
    day = datetime.datetime.fromtimestamp(end, zone).strftime("%d.%m")
    hours = "%s–%s" % (datetime.datetime.fromtimestamp(start, zone).strftime("%H:%M"),
                       datetime.datetime.fromtimestamp(end, zone).strftime("%H:%M"))
    said = language.words(WORDS)
    rl = said["mark"]
    lines = [rl + said["sh_head"] % (day, hours)]
    if bot_names is None:          # the code's own, and the office's as its getMe gave them (DGO-2276)
        bot_names = set(DEFAULT_BOT_NAMES) | {n.strip() for n in os.environ.get("RELAY_BOT_NAMES", "").split(",")
                                              if n.strip()} | kept_bot_names()
    heard = _owner_messages(r, w, set(bot_names))
    recs = list(records or [])
    mine = [x for x in recs if _in(x.get("at"), start, end)]
    lines.append(rl + said["sh_heard"] % (heard, language.counted(heard, said["sh_messages"]), len(mine),
                                          language.counted(len(mine), said["sh_requests"])))
    # the answering itself: the one thing the owner measured in bs114
    st = status if isinstance(status, dict) else status_now(r)
    ses = str((st or {}).get("session") or "")
    alive = []
    if ses:
        renews = [x for x in (st.get("renewals") or []) if isinstance(x, dict) and _in(x.get("at"), start, end)]
        fresh = bool(st.get("at")) and now - _at(st.get("at")) <= STATUS_S
        alive.append(rl + said["sh_session"] % (
            ses[:28] + ("…" if len(ses) > 28 else ""),
            language.counted(len(renews), said["sh_renews"]) if renews else said["sh_no_renew"],
            said["sh_writing"] if fresh else said["sh_silent"] % (str(st.get("at") or "?")[11:16] or "?")))
        if st.get("refusing"):
            ref = st["refusing"]
            alive.append(rl + said["sh_refusing"] % (
                ref.get("msg") or "?", str(ref.get("since") or "?")[11:16] or "?",
                " ".join(str(ref.get("why") or "").split())[:120]))
        for x in renews[-3:]:
            alive.append(rl + said["sh_renew"] % (str(x.get("at") or "")[11:16],
                                                  " ".join(str(x.get("why") or "").split())[:110]))
    else:
        alive.append(rl + said["sh_no_session"])
    lines += alive
    unheard = [x for x in recs if x.get("state") in ("received", "working") and not x.get("answers")]
    if unheard:
        lines.append(rl + said["sh_unheard"]
                     % (len(unheard), " ".join(str(unheard[0].get("text") or "").split())[:70]))
    # what was done
    acts = _actions(recs, w)
    if acts:
        lines.append(rl + said["sh_acts"] % len(acts))
        for _t, state, text, proof in acts[-ACTIONS_SHOWN:]:
            mark = {"done": "💯", "closed": "🏆", "working": "👨‍💻"}.get(state, "·")      # desk.MARKS (DGO-3140)
            lines.append(rl + "· %s «%s»%s" % (mark, text or "…", (" — " + proof) if proof else ""))
        if len(acts) > ACTIONS_SHOWN:
            lines.append(rl + said["more"] % (len(acts) - ACTIONS_SHOWN))
    else:
        lines.append(rl + said["sh_no_acts"])
    # which files changed
    chg, why = (files_of or _files)(w)
    if why:
        lines.append(rl + said["sh_files_unmeasured"] % why)
    elif chg:
        lines.append(rl + said["sh_files"] % len(chg))
        lines += [rl + "· " + f for f in chg[:FILES_SHOWN]]
        if len(chg) > FILES_SHOWN:
            lines.append(rl + said["more"] % (len(chg) - FILES_SHOWN))
    else:
        lines.append(rl + said["sh_no_files"])
    # the office's numbers, and «is it alive» from the app that owns the door
    prod = _product(get)
    plane = (prod.get("plane") or {}) if isinstance(prod, dict) else {}
    if plane:
        lines.append(rl + said["sh_plane"]
                     % (plane.get("pct") or "?", plane.get("open_count") or "?", plane.get("moved_7d") or "?"))
        rel = prod.get("release") or {}
        if rel.get("tag"):
            lines.append(rl + said["sh_release"] % rel["tag"])
    try:
        doc = (fetch or (lambda url: _get(url, timeout=15)))(door_digest_url()) or {}
        body = " ".join(str((doc or {}).get("body") or "").split())
        title = str((doc or {}).get("title") or "")
        lines.append(rl + "🛡️ " + ((title + " — ") if title else "") + (body[:280] or said["door_empty"]))
    except Exception:  # noqa: BLE001 — a source that does not answer is one line
        lines.append(rl + said["sh_door_down"])
    lines.append(_insights(r, recs, w))
    return "\n".join(x for x in lines if x)


def _insights(r, records, w) -> str:
    """Every insight the office wrote down in the window, mapped to what it was about: the requests' own notes and the
    group's lines that say they learned something (INSIGHT_WORDS). Nothing is invented, and an office that learned
    nothing says so instead of a heading over an empty list. An English DGO's words count too (WORDS «insight», in
    any case), beside the Hebrew ones every DGO keeps."""
    said = language.words(WORDS)

    def learned(text: str) -> bool:
        return any(k in text for k in INSIGHT_WORDS) or any(k in text.lower() for k in said["insight"])
    found = []
    for x in records or []:
        note = " ".join(str(x.get("note") or "").split())
        if note and learned(note):
            found.append((_at(x.get("at")), note[:220]))
    for e in _stream(r, STREAM, w[0].timestamp(), w[1].timestamp()):
        d = e.get("data") or {}
        text = " ".join(str(d.get("text") or "").split())
        if text and learned(text) and len(text) <= 300:
            found.append((_at(e.get("at")), text))
    if not found:
        return said["mark"] + said["ins_none"]
    seen, uniq = set(), []
    for _t, text in sorted(found):
        if text not in seen:
            seen.add(text)
            uniq.append(text)
    lines = [said["mark"] + said["ins_head"] % len(uniq)]
    lines += [said["mark"] + "· " + t for t in uniq[:8]]
    if len(uniq) > 8:
        lines.append(said["mark"] + said["more"] % (len(uniq) - 8))
    return "\n".join(lines)


#: the office's browser, whose agent door (browser42/AGENT.md) reads Google for the search report (b42_door). 536126385
#: dropped this line with the Shabbat report's insert, and every phrase was «not measured — name 'BROWSER42_URL' is not
#: defined» from 2026-12-07 on (DGO-3095)
BROWSER42_URL = os.environ.get("BROWSER42_URL", "http://browser42:8766").rstrip("/")
#: the task runner's token, from the office's vault (DGO-1152): browser42 names this app a reader of it (its app.json
#: `token_readers`). Without it the runner logged this relay as its one caller WITHOUT a token — 76 calls in 72 h,
#: measured 2026-12-11 (DGO-3244) — the last thing keeping BROWSER42_TASK_AUTH at «warn» instead of «refuse».
VAULT_URL = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
RUNNER_SERVICE = "browser42-task-runner"
_RUNNER_TOKEN = {"value": "", "missed_at": 0.0}
TOKEN_MISS_S = 300


def own_container_id() -> str:
    """This container's id — the second factor the vault asks of a reader (platform-base/connections/identity.py),
    read off mountinfo as apps/newsflow/main.py does (an app imports no other app's code)."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    i = line.find(marker)
                    if i != -1:
                        cand = line[i + len(marker):i + len(marker) + 64]
                        if len(cand) == 64 and all(c in "0123456789abcdef" for c in cand):
                            return cand
        except OSError:
            continue
    return ""


def runner_token(fresh: bool = False) -> str:
    """The task runner's token from the vault, kept in memory and asked again when `fresh`; "" when the vault does not
    hand it over (the runner then answers as its BROWSER42_TASK_AUTH says)."""
    if not fresh and (_RUNNER_TOKEN["value"] or time.time() - _RUNNER_TOKEN["missed_at"] < TOKEN_MISS_S):
        return _RUNNER_TOKEN["value"]
    req = urllib.request.Request(f"{VAULT_URL}/api/agent-token/{RUNNER_SERVICE}",
                                 headers={"X-Conn-Container": own_container_id()})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            _RUNNER_TOKEN["value"] = str(json.loads(r.read() or b"{}").get("token") or "").strip()
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        _RUNNER_TOKEN["value"] = ""
    if not _RUNNER_TOKEN["value"]:
        _RUNNER_TOKEN["missed_at"] = time.time()
    return _RUNNER_TOKEN["value"]
#: Google's pages read for a phrase, ten results each: Google ignores `num=` since 2025, so the depth is pages
SEARCH_PAGES = 3
#: the whole report's time: past it the phrases left are «not measured». The service waits only 60 s at its end for a
#: report being made, so a reading that ran on for many minutes would be cut there and its day lost (the second reader).
#: 600, not 240: a phrase not on page 1 reads three pages, about a minute and a half at the HP's load — six phrases in
#: 240 s cut the last three every day (DGO-2146 added three, 2026-11-27)
SEARCH_BUDGET_S, DOOR_TIMEOUT_S = 600, 150
#: a tab's opening waits as long as the runner may take for it (its budget is 300 s): a caller that gave up sooner left
#: the tab open behind it, measured 2026-11-27 19:52Z on an HP at load 25 (the runner's BrokenPipe, one orphan tab)
START_TIMEOUT_S = 330
#: one Google page's results as a person sees them, in order: the host each result shows (its <cite>, since the link
#: itself is Google's own /goto), "" when a result shows none — it still holds its place. Never the ads (#tads).
#: `signed`: the page is signed in to a Google account (its results are then that account's, said in the report).
GOOGLE_HOSTS_JS = r"""() => {
  const sorry = /\/sorry\//.test(location.pathname) || location.hostname.startsWith('consent.')
    || !!document.querySelector('form#captcha-form, iframe[src*="recaptcha"]');
  const signed = !!document.querySelector('a[href*="SignOutOptions"]');
  const ready = !!document.querySelector('#rso');
  const hosts = [...document.querySelectorAll('#rso a h3')].map(h => {
    const a = h.closest('a');
    const c = a && a.querySelector('cite');
    const shown = ((c && c.innerText) || '').trim().split(/[\s›]/)[0];
    if (!shown) return '';
    try { return new URL(/^https?:/.test(shown) ? shown : 'https://' + shown).hostname; } catch (e) { return ''; }
  });
  return {sorry, signed, ready, hosts};
}"""


class GoogleChallenge(RuntimeError):
    """Google asked whether this is a robot: never answered, and Google is not asked again that day."""


class BrowserBusy(RuntimeError):
    """The office's browser opened no tab (full, or not reached): the phrases after it are not tried this time."""


def b42_door(argv: list, timeout: float = DOOR_TIMEOUT_S) -> dict:
    """One step of a browser42 task through its agent door (browser42/AGENT.md), the same words as `dgo b42 task`.
    Always an answer: a refusal over HTTP carries the door's own body, and a door not reached is {"ok": False}."""
    for attempt in (1, 2):                       # a 401 asks the vault once more (a token the runner rotated)
        headers = {"content-type": "application/json"}
        token = runner_token(fresh=attempt == 2)
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(BROWSER42_URL + "/v1/task", data=json.dumps({"argv": argv}).encode("utf-8"),
                                     method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt == 1:
                continue
            try:
                doc = json.loads(e.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            return dict(doc, ok=False, error=doc.get("error") or {"code": "http_%s" % e.code})
        except (OSError, http.client.HTTPException, ValueError):
            # not reached, or its answer lost on the way (a timeout): the step may have happened all the same
            return {"ok": False, "error": {"code": "unreachable"}}
    return {"ok": False, "error": {"code": "unauthorized"}}


def _door_why(doc: dict) -> str:
    err = (doc or {}).get("error") or {}
    code, w = err.get("code") or "", language.words(WORDS)
    if code == "browser_tab_pressure":
        return w["b_full"] % (((doc.get("tabs") or {}).get("openTabs")) or w["b_many"])
    if code == "unreachable":
        return w["b_unreached"]
    return w["b_down"] % (code or w["b_no_answer"])


def _read_results(door, slug: str) -> dict:
    """One page's results; a page whose list is not there yet is given two seconds, once."""
    for attempt in (0, 1):
        read = door(["js", slug, GOOGLE_HOSTS_JS])
        res = read.get("result") if read.get("ok") else None
        if not isinstance(res, dict):
            raise RuntimeError(_door_why(read))
        if res.get("sorry") or res.get("ready") or attempt:
            return res
        door(["wait", slug, "2000"])
    return res


def _close(door, slug: str, log=None) -> bool:
    """browser42 closes a task's tab only at `finish`, it finishes only a task `verify` accepted, and `verify` asks for a
    picture: the three steps, in order (the second reader). One refused leaves the tab to the watchdog — said in the log."""
    for step in (["screenshot", slug], ["verify", slug], ["finish", slug]):
        got = door(step, 60)
        if not got.get("ok"):
            (log or print)("search: %s of %s refused (%s) — the watchdog closes its tab"
                           % (step[0], slug, (got.get("error") or {}).get("code") or "no answer"))
            return False
    return True


def host_is(host: str, site: str) -> bool:
    host, site = host.lower().rstrip("."), site.lower()
    return host == site or host.endswith("." + site)


def google_place(phrase: str, sites: list, door=None, pages: int = SEARCH_PAGES, slug: str = "", log=None) -> dict:
    """Where the first of `sites` stands on Google for `phrase` — Israel, Hebrew, in the office's own browser (browser42,
    signed in to no Google account as measured 2026-11-27: what a stranger in Israel sees). Returns {"place": n or
    None, "site", "first" (place 1's host), "depth", "signed"}: None is «not in the first `depth`». A challenge from
    Google ends the reading and is never answered (GoogleChallenge); a browser that cannot read is a RuntimeError."""
    door = door or b42_door
    slug = slug or "search-rank-%s" % time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    base = "https://www.google.com/search?" + urllib.parse.urlencode({"q": phrase, "hl": "iw", "gl": "il", "pws": "0"})
    opened = True
    try:
        got = door(["start", slug, base, json.dumps({"minimum_extractions": 0, "minimum_records": 0})], START_TIMEOUT_S)
        if not got.get("ok"):
            # a refusal opened no tab; an answer lost on the way may have opened one — that one is closed below
            opened = (got.get("error") or {}).get("code") == "unreachable"
            raise BrowserBusy(_door_why(got))
        seen, first, signed = 0, "", False
        for page in range(pages):
            if page:
                went = door(["goto", slug, base + "&start=%d" % (10 * page)])
                if not went.get("ok"):          # never page 1 read again and counted as places 11–20 (the second reader)
                    raise RuntimeError(_door_why(went))
            res = _read_results(door, slug)
            if res.get("sorry"):
                raise GoogleChallenge(language.words(WORDS)["g_challenge"])
            signed = signed or bool(res.get("signed"))
            hosts = [str(h or "") for h in res.get("hosts") or []]
            if not hosts:
                if not page:                    # no list at all is a page not read, never «not in the first 0»
                    raise RuntimeError(language.words(WORDS)["g_none"])
                break                           # fewer results than the pages asked for: the list ended
            if not page:
                first = hosts[0]
            for i, h in enumerate(hosts, seen + 1):
                mine = next((s for s in sites if h and host_is(h, s)), "")
                if mine:
                    return {"place": i, "site": mine, "first": first, "depth": seen + len(hosts), "signed": signed}
            seen += len(hosts)
        return {"place": None, "site": "", "first": first, "depth": seen, "signed": signed}
    finally:
        if opened:
            _close(door, slug, log)


def _place(m: dict) -> str:
    w = language.words(WORDS)
    if not m:
        return w["unmeasured"]
    if m.get("place"):
        return w["place"] % m["place"]
    return w["not_in"] % m["depth"] if m.get("depth") else w["unmeasured"]


def _history(path: str) -> dict:
    """{phrase: [measure…]} and «_challenge» (the day Google last asked for a check) — what is not that shape is
    dropped on reading, so one bad line in the file never stops the report every day after (the second reader)."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {}
    doc = doc if isinstance(doc, dict) else {}
    out = {k: [h for h in v if isinstance(h, dict)] for k, v in doc.items() if isinstance(v, list)}
    if isinstance(doc.get("_challenge"), str):
        out["_challenge"] = doc["_challenge"]
    return out


def search_report(conf: dict, history_path: str, measure=None, now=None, clock=time.time, log=print) -> str:
    """The office's place on Google for each phrase it tracks (settings → search: phrases, sites), against the goal,
    place 1 — with the place the last measure on an earlier day found. Each measure is kept in `history_path`."""
    phrases = [p for p in (conf or {}).get("phrases") or [] if p]
    sites = [s for s in (conf or {}).get("sites") or [] if s]
    w = language.words(WORDS)
    if not (phrases and sites):
        raise Waits(w["s_nothing"])
    measure = measure or (lambda p, s: google_place(p, s, log=log))
    now = time.time() if now is None else now
    day = local_day(now, office_zone()[0])[0]
    hist = _history(history_path)
    if hist.get("_challenge") == day:
        raise Waits(w["s_challenged"])
    lines, why, signed, end, busy = [], [], False, clock() + SEARCH_BUDGET_S, ""
    for p in phrases:
        if hist.get("_challenge") == day or busy or clock() > end:
            why.append(w["s_asked"] if hist.get("_challenge") == day else busy or w["s_time"])
            lines.append(w["mark"] + w["s_unmeasured"] % (p, why[-1]))
            continue
        try:
            m = measure(p, sites)
        except Exception as e:  # noqa: BLE001 — one phrase that was not measured is one line, never the report
            if isinstance(e, GoogleChallenge):
                hist["_challenge"] = day            # nothing more is asked of Google today, retries included
            why.append(" ".join(str(e).split())[:120] or w["unmeasured"])
            if isinstance(e, BrowserBusy):
                busy = why[-1]                      # a browser that opened no tab is not asked for the next phrase
            lines.append(w["mark"] + w["s_unmeasured"] % (p, why[-1]))
            log("search: «%s» not measured — %s" % (p, why[-1]))
            continue
        log("search: «%s» → %s" % (p, _place(m)))
        signed = signed or bool(m.get("signed"))
        before = next((h for h in reversed(hist.get(p) or []) if h.get("day") != day), None)
        was = w["s_was"] % (before.get("day"), _place(before)) if before else ""
        if m.get("place") == 1:
            lines.append(w["mark"] + w["s_first"] % (p, m["site"], was))
        else:
            where = "%s — %s" % (_place(m), m["site"]) if m.get("place") else _place(m)
            lines.append(w["mark"] + w["s_line"] % (p, where, was, m.get("first") or "?"))
        hist[p] = ((hist.get(p) or []) + [dict(m, day=day, t=int(now))])[-90:]
    if len(why) < len(phrases) or "_challenge" in hist:
        tmp = history_path + ".tmp"
        os.makedirs(os.path.dirname(history_path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(hist, fh, ensure_ascii=False)
        os.replace(tmp, history_path)
    if len(why) == len(phrases):
        raise Waits(why[0])                             # nothing was measured: nothing posted, tried again later
    who = w["s_signed"] if signed else w["s_anon"]
    return "\n".join([w["mark"] + w["s_head"] % who] + lines)


STANDING_URL = os.environ.get("PROJECTS_URL", "http://project-pln:3006").rstrip("/") + "/timeline/standing"
#: how many of the standing tasks are named, and how much of a name: the round is read on a phone
WORK_NAMED, WORK_NAME = 3, 70
#: how long the question may take: 2 to 24 s on the HP at its busiest (load 100, 2026-12-30), and Plane's tables end it at 120 s themselves
STANDING_S = 150


def work_report(history_path: str, fetch=None, sessions=None, now=None) -> str:
    """The daily round of the work (msg 9428): what is in progress, what moved and finished in a day, what stands and the most
    urgent of it, and how many conversations work now. The figures are project-pln's (standing.py) and none is made up here: no
    answer, or one without its figures, is a report that waits. `sessions()` is the agents' list, None where they did not answer.
    Each day's figure is kept in `history_path`, so the round says whether the pile falls."""
    w = language.words(WORDS)
    try:
        doc = (fetch or (lambda url: _get(url, STANDING_S)))(STANDING_URL)
        started, still, moved, done = (int(doc[k]) for k in ("started", "standing", "moved", "done"))
    except Exception as e:  # noqa: BLE001 — no projects app here, it is down, or it is older than this report
        raise Waits(w["w_down"]) from e
    now = time.time() if now is None else now
    day, days = local_day(now, office_zone()[0])[0], "%g" % float(doc.get("days") or 3)
    rounds = [h for h in _history(history_path).get("rounds") or [] if isinstance(h.get("standing"), int)]
    was = next((h["standing"] for h in reversed(rounds) if h.get("day") != day), None)
    out = [w["w_head"] % language.counted(started, w["w_started"]),
           w["w_day"] % (language.counted(done, w["w_done"]), language.counted(moved, w["w_moved"]))]
    if still:
        out.append(w["w_still"] % (days, still, "" if was is None else w["w_was"] % was))
        named = [i for i in doc.get("oldest") or [] if isinstance(i, dict) and i.get("ref")][:WORK_NAMED]
        out += [w["w_first"]] if named else []
        for i in named:
            name = " ".join(str(i.get("name") or "").split())
            name = name[:WORK_NAME].rstrip() + "…" if len(name) > WORK_NAME else name
            out.append(w["w_item"] % (i["ref"], language.counted(int(i.get("days") or 0), w["w_silent"]), name or "…"))
    else:
        out.append(w["w_none"] % days)
    try:
        rows = sessions() if sessions else None
    except Exception:  # noqa: BLE001 — the agents' door did not answer: the round goes out without its line
        rows = None
    if rows is not None:
        out.append(w["w_agents"] % sum(1 for s in rows if isinstance(s, dict) and not s.get("blank") and (
            s.get("running") or str(s.get("state") or "").lower() in ("running", "busy", "working"))))
    rounds = ([h for h in rounds if h.get("day") != day] + [{"day": day, "started": started, "standing": still, "moved": moved, "done": done}])[-90:]
    os.makedirs(os.path.dirname(history_path) or ".", exist_ok=True)
    with open(history_path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"rounds": rounds}, fh, ensure_ascii=False)
    os.replace(history_path + ".tmp", history_path)
    return "\n".join(w["mark"] + line for line in out)


#: a report that waits for its source, and its reason (a key of WORDS)
WAITING = {"board-news": "wait_board"}


def telegram_post(token_fn, chat_fn, send=None, echo=None, log=print):
    """The poster: the office's bot (token_fn — the vault's, through the relay) into the group the office chose by ID
    (chat_fn). Never say_group.main: it ends the process on a refusal, which in a thread is a scheduler that stops
    without a word. Errors carry Telegram's own words, never the token. `echo` puts the Message Telegram made on the
    group's stream (run.group_echo): a bot never hears itself, so the door report of 12-13 07:30Z was missing from the
    feed between 4626 and 4628, the owner's 4628 answering it (DGO-3317)."""
    def post(text: str) -> None:
        chat = str(chat_fn() or "")
        if not chat:
            raise Waits(language.words(WORDS)["no_group"])
        tok = token_fn() or ""
        if not tok:
            raise Waits(language.words(WORDS)["no_token"])
        try:                                # no emoji in the group (msg 3903): say_group's one rule, when it is here
            import say_group
            text = say_group.no_emoji(text)
        except ImportError:
            pass
        body = json.dumps({"chat_id": chat, "text": text[:4000], "link_preview_options": {"is_disabled": True}},
                          ensure_ascii=False).encode("utf-8")
        try:
            got = (send or _send)("https://api.telegram.org/bot%s/sendMessage" % tok, body)
        except MaybeSent as e:
            raise MaybeSent(str(e).replace(tok, "***")[:200]) from None
        except Exception as e:  # noqa: BLE001 — said with Telegram's words; the token never leaves
            why = getattr(e, "description", "") or str(e)
            raise RuntimeError(why.replace(tok, "***")[:200]) from None
        if echo is None:
            return
        try:                                # it went: nothing after this may mark it unsent (updates.py's own guard)
            made = got.get("result") if isinstance(got, dict) else None
            why = echo(made) if isinstance(made, dict) else ""
            if why:
                log("reports: msg %s is in the group, not on its stream (%s)" % (made.get("message_id"), why))
        except Exception as e:  # noqa: BLE001 — the report is in the group; only its place on the stream is missing
            log("reports: the report went, its echo did not (%s)" % str(e).replace(tok, "***")[:160])
    return post


def _send(url: str, body: bytes, ctype: str = "application/json; charset=utf-8", timeout: float = 40) -> dict:
    """One call to the bot (a sendMessage; the updates' pictures as multipart, updates.py) → Telegram's answer ({} when
    it was not JSON). urllib wraps in URLError only what happens while the request is being SENT (the connect, the
    handshake, the write): the request never reached Telegram — a plain error, tried again later. Telegram's refusal
    (an HTTP answer) is one too. What breaks while its ANSWER is read comes out raw — a timeout, a cut, a TLS error:
    the message may be in the group already — MaybeSent (the second reader's second look)."""
    req = urllib.request.Request(url, data=body, method="POST", headers={"content-type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        raise _refusal(e) from None
    except urllib.error.URLError as e:
        # the screen shows these words: plain ones, never an engine's class name (G76)
        raise RuntimeError(language.words(WORDS)["tg_unreached"]) from None
    except (OSError, http.client.HTTPException):
        raise MaybeSent(language.words(WORDS)["tg_no_answer"]) from None
    try:
        doc = json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _refusal(e) -> RuntimeError:
    """Telegram's own words for an HTTP refusal («chat not found», «bot was kicked») — the message did not go out.
    (A connect that times out is counted as MaybeSent above: from here it cannot be told from a lost answer, and a
    missing report is better than two.)"""
    try:
        why = json.loads(e.read().decode("utf-8", "replace")).get("description") or ""
    except (ValueError, OSError):
        why = ""
    err = RuntimeError("Telegram: %s" % (why or e.code))
    err.description = "Telegram: %s" % (why or e.code)
    err.code = e.code                    # updates.py tells a refusal of the content (400) from «later» (429, 5xx)
    return err


# ── the scheduler ──────────────────────────────────────────────────────────────────────────────────────────────
class Reports:
    """tick() is called by the relay's service every few seconds; it posts at most one report per GAP_S."""

    def __init__(self, settings_fn, produce: dict, post, state_path: str, redis_fn=None, clock=time.time,
                 zone=None, log=print, quiet=None):
        self.settings_fn, self.produce, self.post = settings_fn, produce, post
        self.state_path, self.redis_fn, self.clock, self.log = state_path, redis_fn, clock, log
        # the office's Shabbat clock, read once: it says when nothing is posted (quiet) and which Shabbat the
        # end-of-Shabbat report belongs to (due → shabbat_key)
        self.window = shabbat_window()
        if quiet is None:
            quiet = lambda t: in_shabbat(t, self.window)     # noqa: E731
        self.quiet = quiet
        self.zone, self.zone_name = zone if zone is not None else office_zone()
        self.sent = self._load()
        self.last_post = 0.0
        self._mirror()                     # the screen shows the clock before any report was ever due

    def _mirror(self) -> None:
        if self.redis_fn is None:
            return
        try:
            self.redis_fn().cmd("SET", STATE_KEY, json.dumps(dict(self.sent, zone=self.zone_name), ensure_ascii=False),
                                "EX", str(STATE_TTL_S))
        except Exception:  # noqa: BLE001 — the screen's copy; the file is the record
            pass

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
            json.dump(self.sent, fh, ensure_ascii=False)
        os.replace(tmp, self.state_path)
        self._mirror()

    def tick(self) -> str:
        """One report at most: the first one due. Returns its id and result, or "" when nothing was due."""
        now = self.clock()
        if 0 <= now - self.last_post < GAP_S:      # a clock stepped back never holds the outbox until it catches up
            return ""
        if self.quiet(now):                         # Shabbat: nothing is marked, so it is due again the moment it ends
            return ""
        reports = (self.settings_fn() or {}).get("reports") or []
        ids = due(reports, now, self.zone, self.sent, window=self.window)
        if not ids:
            return ""
        rid = ids[0]
        day, hm = local_day(now, self.zone)
        prev = self.sent.get(rid) or {}
        tries = int(prev.get("tries") or 1) + 1 if prev.get("day") == day else 1
        # marked FIRST: a crash while it is made never sends it twice, and a failure is a few lines a day, not a stream
        self.sent[rid] = {"day": day, "at": hm, "result": MAKING, "tries": tries, "t": now}
        went = went_of(prev)               # the day it last went out outlives every try after it (due, «every»)
        if went:
            self.sent[rid]["went"] = went
        said = language.words(WORDS)
        try:
            self._save()
        except OSError as e:
            # the mark is not on disk (a full disk): nothing is made — and the day is NOT lost, the next try comes in
            # RETRY_S (in memory «בהכנה» would have held it all day, the screen showing yesterday — the second reader)
            self.sent[rid]["result"] = result = said["r_not_saved"]
            self.log("report %s: the mark was not saved (%r)" % (rid, e))          # the engine's word: the log
            self._mirror()
            self.log("report %s: %s" % (rid, result))
            return "%s: %s" % (rid, result)
        try:
            if rid in WAITING:
                raise Waits(said[WAITING[rid]])
            if rid not in self.produce:
                raise Waits(said["r_no_source"])
            self.post(self.produce[rid]())
            self.last_post = now
            result = SENT
        except Waits as w:
            result = said["r_not_sent"] % w
        except MaybeSent as e:
            self.last_post = now
            # it starts with MAYBE whatever the language: this file and the screen tell a «maybe» by it
            result = said["r_maybe"] % (MAYBE, " ".join(str(e).split())[:120])
        except Exception as e:  # noqa: BLE001 — a post or a source that broke: said on the screen, tried again later
            result = said["r_failed"] % (" ".join(str(e).split())[:160] or said["r_unexplained"])
            self.log("report %s: %r" % (rid, e))                                   # the engine's word: the log
        self.sent[rid]["result"] = result
        if result == SENT or result.startswith(MAYBE):
            self.sent[rid]["went"] = day
        try:
            self._save()
        except OSError as e:     # what happened is said on the screen and in the log; the file catches up next time
            self._mirror()
            self.log("report %s: its result was not saved (%s)" % (rid, type(e).__name__))
        self.log("report %s: %s" % (rid, result))
        return "%s: %s" % (rid, result)
