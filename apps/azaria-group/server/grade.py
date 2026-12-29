#!/usr/bin/env python3
"""grade — the office's group channel in one look: the ONE grader of `./dgo azaria-group status` (its server imports
it) and of `./dgo telegram channel status` (which asks azaria-group). Written as apps/telegram/channel.py for DGO-2501;
moved here with azaria-group (DGO-2504), so the channel has one grader in one app.

WHY. From 2026-11-23 ~09:25Z the owner's group was deaf for two days: the session that answered it had a full context
window and its door refused every message. The relay knew (its log said so every 13 minutes) and the group was told
twice — but nothing the office's health check reads said a word, so nobody who watches the office saw it. This is
that word: the account that hears the group, the relay that hands its messages on, the session that answers, and the
owner's requests on the desk — graded, with an exit code a health round can count on.

Input: the relay's own JSON from redis (relay_group.Status, `dgo:telegram:relay:status`; None when there is none) and
the telegram app's `status` (its /api/status; None when it did not answer) — read by server.py, which passes
`account_known=False` where this office has no telegram app to ask (a group heard through its bot is not «down» for
want of an account). Where the office hears its group through its own bot, server.py passes that bot's reader's state
instead (`bot`, relay/botsource.py) and the account is not graded at all. `main` reads the same two as RELAY_STATUS / ACCOUNT_STATUS, for a look by hand. Nothing here
reaches Telegram, redis or a door.

Exit: 0 the channel works · 1 it works but something waits (a refusal, a silent session, the account) · 2 it is down
(no relay, a relay that stopped writing, no account).
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

STALE_S = 120          # the relay writes at least once a minute (or says when it will next): 60 + 120 s = a relay
                       # that stopped is graded down within 3 minutes (v040-218's acceptance)
PASS_GRACE_S = 30      # …and one that missed its minute by more than this is not «works» meanwhile (DGO-3822: Examplen's
                       # read «✅ works» off a status 2 minutes old, its relay stopped and its session gone)
REFUSING_S = 600       # a refusal this long is said (the relay renews a dead session at 600 s: one still refusing is
                       # one a new session did not cure — busy for long, another page, the door down)
SILENT_S = 3600        # the owner's message delivered, no reply of the bot since


def parse(s) -> float:
    try:
        return datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def ago_he(seconds: float) -> str:
    """`ago` in the screen's words (msg 2253: the owner's screen spoke the CLI's English)."""
    s = max(0, int(seconds))
    if s < 120:
        return "%d שנ׳" % s
    if s < 7200:
        return "%d דק׳" % (s // 60)
    if s < 172800:
        return "%d שע׳" % (s // 3600)
    return "%d ימים" % (s // 86400)


def at_he(s) -> str:
    """An ISO time as the owner reads it: Israel's clock, «16:05 · 29.11»."""
    t = parse(s)
    if not t:
        return "—"
    try:
        from zoneinfo import ZoneInfo
        d = datetime.fromtimestamp(t, ZoneInfo("Asia/Jerusalem"))
    except Exception:  # noqa: BLE001 — no zone data: the UTC clock, said as such
        return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M · %d.%m UTC")
    return d.strftime("%H:%M · %d.%m")


#: where the bot sits in the group, in the screen's words
MEMBER_HE = {"administrator": "מנהל בקבוצה", "creator": "יוצר הקבוצה", "member": "חבר בקבוצה",
             "restricted": "מוגבל בקבוצה", "left": "יצא מהקבוצה", "kicked": "הוצא מהקבוצה"}


def why_he(why) -> str:
    """Why the door did not take a message — the door's code, never its raw answer (HTTP and JSON on his screen)."""
    w = str(why or "")
    if '"locked"' in w or "driving the app" in w:
        return "Claude מקליד ברגע זה הודעה אחרת"
    if '"busy"' in w or "mid-turn" in w:
        return "השיחה באמצע תור"
    if "HTTP 5" in w or "did not answer" in w or "timed out" in w:
        return "הדלת של Claude לא ענתה"
    return "הדלת של Claude לא לקחה אותה"


def ago(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 120:
        return "%ds" % s
    if s < 7200:
        return "%dm" % (s // 60)
    if s < 172800:
        return "%dh" % (s // 3600)
    return "%dd" % (s // 86400)


def load(raw: str):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


BOT_STALE_S = 180     # the bot's reader writes its state after every poll (≤ 35 s) and every slice of a wait (60 s)


def bot_error_he(error) -> str:
    """The bot reader's refusal (relay/botsource.py) in the owner's words, by what it is — each says what to do; one
    this does not know is said as before."""
    e = str(error or "")
    if "holds no bot token" in e:
        return "אין ללשכה טוקן של בוט — מדביקים אותו בכרטיס «להפעיל את עזריה בקבוצה» בראש המסך"
    if "does not know this bot's token" in e:
        return "טלגרם לא מכיר את הטוקן של הבוט — צריך את הטוקן הנוכחי שלו מ-@BotFather"
    if "another reader holds" in e:
        return "הבוט כבר נקרא במקום אחר (webhook או לשכה אחרת) — טלגרם מוסר הודעות של בוט לקורא אחד בלבד"
    if "did not answer" in e:
        return "טלגרם לא ענה לבוט — מנסים שוב"
    return "הבוט לא נשמע: טלגרם לא מוסר לו הודעות"


def bot_error_en(error) -> str:
    """The same refusal for the screen of an English DGO (DGO-3313)."""
    e = str(error or "")
    if "holds no bot token" in e:
        return "This DGO has no bot token — paste it in the card “Start Azaria in the group” at the top of the screen"
    if "does not know this bot's token" in e:
        return "Telegram does not know the bot's token — it needs its current one from @BotFather"
    if "another reader holds" in e:
        return "The bot is already read elsewhere (a webhook or another DGO) — Telegram hands a bot's messages to one reader only"
    if "did not answer" in e:
        return "Telegram did not answer the bot — trying again"
    return "The bot is not heard: Telegram does not hand it its messages"


def stuck_lines(dk: dict) -> tuple:
    """(English, Hebrew): the desk's requests «working» with nothing new for over a day (relay_group.stuck), by name —
    «msg 3412 (3.2 d, DGO-3061)» — and how many more."""
    named = [s for s in (dk.get("stuck_named") or []) if isinstance(s, dict)]
    more = max(0, int(dk.get("stuck") or 0) - len(named))

    def one(s):
        items = ", ".join(str(i) for i in (s.get("items") or [])[:2])
        return "msg %s (%s d%s)" % (s.get("msg"), s.get("days"), ", " + items if items else "")
    en = "desk: %s «working» with nothing new for over a day: %s%s" % (
        dk.get("stuck"), "; ".join(one(s) for s in named), " · and %d more" % more if more else "")
    he = "דלפק: %s בקשות «בעבודה» בלי שום דבר חדש יותר מיום: %s%s" % (
        dk.get("stuck"), "; ".join(one(s) for s in named), " · ועוד %d" % more if more else "")
    return en, he


def grade(relay, account, now: float, account_known: bool = True, bot=None, bot_matters: bool = False,
          mode: str = "all", idle=None):
    """→ (code, title, lines, facts). code 0 / 1 / 2 as the module says; `facts` is the --json body. With
    `account_known` False the account is not graded (this office has no telegram app to ask). With `bot_matters` the
    group is heard through the office's own bot (relay/botsource.py, azg-201): its reader's state `bot` is graded
    instead of the account — and «every message» (`mode` all) needs a bot that hears every message. `idle` is the
    relay's own word on why it does not run (relay/run.py tell_idle: {why, he}, fresher than its status): said as
    that, never «not running here» (DGO-2790), and the bot is then only who it is — no group to sit in yet."""
    lines, worst = [], 0
    # `he`: the same lines in the screen's words, for the owner's screen (msg 2253) — the CLI keeps its own
    facts = {"relay": relay, "account": None, "bot": bot, "problems": [], "he": []}
    he = facts["he"]

    def problem(level: int, text: str, text_he: str = ""):
        nonlocal worst
        worst = max(worst, level)
        facts["problems"].append({"level": level, "text": text, "he": text_he or text})
        lines.append(("❌ " if level == 2 else "⚠️ ") + text)
        he.append(("❌ " if level == 2 else "⚠️ ") + (text_he or text))

    if bot_matters:
        if not bot:
            if not idle:                    # idle: the relay's own reason, below, is why the reader does not run
                problem(2, "the office's bot is not read (its reader wrote no state — is azaria-group-relay running?)",
                        "הבוט של הלשכה לא נקרא — הקורא שלו לא כתב מצב")
        elif idle:
            # the setup's look at the bot (botsource.peek): who it is, and a refusal — nothing of a group not chosen yet
            if bot.get("error"):
                problem(2, "the bot: %s" % str(bot.get("error"))[:200], bot_error_he(bot.get("error")))
            elif bot.get("bot"):
                n = len(bot.get("chats") or [])
                lines.append("bot: @%s · in %d groups" % (bot["bot"], n))
                # a count of one is said as one (G89's rule; the owner's screen read «בקבוצות: 1», msg 2959)
                he.append("בוט: @%s · %s" % (bot["bot"], "עוד לא נוסף לקבוצה" if not n else "בקבוצה אחת" if n == 1
                                              else "ב-%d קבוצות" % n))
        else:
            if now < parse(bot.get("conflict_until")):
                # another reader holds the bot: said as that, whatever the age (the reader waits it out — the second
                # reader: a stale-first rule turned it into «stopped?» after three minutes)
                problem(2, "the bot is not heard: %s (waiting it out until %s)"
                        % (str(bot.get("error") or "another reader holds this bot")[:200], bot.get("conflict_until")),
                        "הבוט לא נשמע: קורא אחר מחזיק אותו (מחכים עד %s)" % at_he(bot.get("conflict_until")))
            elif now - parse(bot.get("at")) > BOT_STALE_S:
                problem(2, "the bot's reader last wrote %s ago (stopped?)" % ago(now - parse(bot.get("at"))),
                        "הקורא של הבוט כתב לאחרונה לפני %s (נעצר?)" % ago_he(now - parse(bot.get("at"))))
            elif bot.get("error"):
                # no token, a token Telegram does not know, Telegram away: nothing reaches the relay
                problem(2, "the bot is not heard: %s" % str(bot.get("error"))[:200], bot_error_he(bot.get("error")))
            member = str(bot.get("member") or "")
            if member in ("left", "kicked"):
                problem(2, "the bot is not in the group (%s) — add it again" % member,
                        "הבוט לא בקבוצה (%s) — צריך להוסיף אותו שוב" % MEMBER_HE.get(member, member))
            elif member.startswith("unknown"):
                problem(1, "the bot's place in the group is not known (%s)" % member[:120], "לא ידוע איך הבוט יושב בקבוצה")
            if bot.get("bot") and bot.get("reads_all") is False and mode == "all":
                problem(1, "the bot hears only what is said to it (Telegram's privacy mode) — «every message» needs it "
                        "to be an admin of the group, or privacy off at @BotFather (/setprivacy)",
                        "הבוט שומע רק מה שנאמר לו — כדי לשמוע כל הודעה הוא צריך להיות מנהל בקבוצה")
            lines.append("bot: @%s · %s · last poll %s"
                         % (bot.get("bot") or "?", bot.get("member") or "membership unknown",
                            ago(now - parse(bot.get("polled_at"))) + " ago" if bot.get("polled_at") else "—"))
            # WHICH platform, and WHICH account (the owner, msg 2184: «שיהיה ברור באיזה פלטפורמה הוא משתמש ואיזה
            # חשבון … כי כרגע זה לא כזה ברור מה הולך»). One line, said in both languages the screen keeps.
            lines.append("platform: Telegram · speaks as @%s (the office's bot)" % (bot.get("bot") or "?"))
            he.append("פלטפורמה: טלגרם · חשבון: @%s (הבוט של הלשכה)" % (bot.get("bot") or "?"))
            he.append("בוט: @%s · %s · בדק הודעות %s"
                      % (bot.get("bot") or "?", MEMBER_HE.get(str(bot.get("member") or ""), "מקומו בקבוצה לא ידוע"),
                         "לפני " + ago_he(now - parse(bot.get("polled_at"))) if bot.get("polled_at") else "—"))
    elif account is None and not account_known:
        lines.append("account: not graded here (no telegram app answered — the group is heard by its bot)")
        he.append("החשבון: לא נבדק כאן — הקבוצה נשמעת דרך הבוט")
    elif account is None:
        problem(1, "the telegram app did not answer `status` (is it enabled and up?)", "יישום הטלגרם לא ענה")
    else:
        acc = account.get("data") if isinstance(account.get("data"), dict) else account
        connected = bool(acc.get("connected"))
        facts["account"] = {"connected": connected, "reason": acc.get("reason") or ""}
        if connected:
            who = acc.get("me") or acc.get("account") or {}
            name = (who.get("name") or who.get("username") or "") if isinstance(who, dict) else str(who)
            lines.append("account: connected%s" % (" as %s" % name if name else ""))
            he.append("החשבון: מחובר%s" % (" — %s" % name if name else ""))
        else:
            problem(2, "the account that hears the group is not connected (%s) — nothing reaches the relay"
                    % (acc.get("reason") or "no reason given"),
                    "החשבון ששומע את הקבוצה לא מחובר — שום הודעה לא מגיעה%s"
                    % (" (%s)" % acc.get("reason") if acc.get("reason") else ""))
        flow = acc.get("flow") if isinstance(acc.get("flow"), dict) else {}
        if flow.get("error"):
            problem(1, "the app does not write the office's stream (%s) — the relay hears nothing"
                    % str(flow.get("error"))[:160], "היישום לא כותב לזרם של הלשכה — המאזין לא שומע כלום")

    title = "?"
    if idle:
        title = (relay or {}).get("chat") or (relay or {}).get("chat_id") or "?"
        problem(2, "the relay does not run: %s" % str(idle.get("why") or "")[:200],
                "המאזין עוד לא מקשיב: %s" % str(idle.get("he") or idle.get("why") or "")[:200])
    elif relay is None:
        problem(2, "no relay status: the group's relay is not running here, or runs code older than DGO-2501",
                "אין מצב מהמאזין — הוא לא רץ כאן")
    else:
        title = relay.get("chat") or relay.get("chat_id") or "?"
        age = now - parse(relay.get("at"))
        # it writes at least once a minute, or says beforehand when it will next (a refused round's pause, a slow door)
        expected = max(parse(relay.get("at")) + 60, parse(relay.get("next_write_by")))
        if now - expected > STALE_S:
            problem(2, "the relay last wrote its status %s ago (stopped?)" % ago(age),
                    "המאזין כתב מצב לאחרונה לפני %s (נעצר?)" % ago_he(age))
        elif now - expected > PASS_GRACE_S:
            problem(1, "the relay's status is %s old: it missed its minute (stopping, or stuck?)" % ago(age),
                    "המאזין לא כתב מצב כבר %s — פספס סבב (עוצר, או תקוע?)" % ago_he(age))
        # a promise (`pending-…`, a door at its cap) is a session only once it starts: one still a promise this long
        # after its renewal reaches nobody (DGO-2613: four hours graded ✅ while every message went nowhere)
        # (a relay that restarted since keeps no renewals: its start is the latest the promise can be from)
        ren = relay.get("renewals") or []
        born = parse(ren[-1].get("at")) if ren else parse(relay.get("since"))
        if str(relay.get("session") or "").startswith("pending-") and born and now - born >= REFUSING_S:
            problem(2, "the answering session is still a promise %s after its renewal (%s) — no session took the "
                    "group's messages" % (ago(now - born), relay.get("session")),
                    "השיחה שעונה בקבוצה עוד לא התחילה, %s אחרי שהוחלפה — אף שיחה לא לוקחת את ההודעות" % ago_he(now - born))
        if (relay.get("unproven") or 0) > 1:
            problem(1, "the session was renewed %s times in a row and none took a message — the door itself refuses"
                    % relay.get("unproven"),
                    "השיחה הוחלפה %s פעמים ברצף ואף אחת לא לקחה הודעה — הדלת של Claude עצמה מסרבת" % relay.get("unproven"))
        lines.append("relay: status %s old · session %s%s · up since %s"
                     % (ago(age), relay.get("session") or "?", " (renewed)" if relay.get("kept") else "",
                        relay.get("since") or "?"))
        he.append("המאזין: עדכני (לפני %s) · %s · רץ מאז %s"
                  % (ago_he(age), ("שיחה פעילה, הוחלפה" if relay.get("kept") else "שיחה פעילה") if relay.get("session")
                     else "אין שיחה", at_he(relay.get("since"))))
        ren = relay.get("renewals") or []
        if ren:
            last = ren[-1]
            lines.append("renewals: %d kept · last %s ago: %s -> %s (%s)"
                         % (len(ren), ago(now - parse(last.get("at"))), last.get("old"), last.get("new"),
                            (last.get("why") or "")[:120]))
            he.append("החלפות שיחה: %d · האחרונה לפני %s" % (len(ren), ago_he(now - parse(last.get("at")))))
        li, ld, lr = relay.get("last_in") or {}, relay.get("last_delivered") or {}, relay.get("last_reply") or {}
        lines.append("last in: %s · last delivered: %s · last reply of the bot: %s"
                     % ("msg %s %s ago" % (li.get("msg"), ago(now - parse(li.get("at")))) if li else "—",
                        "msg %s %s ago" % (ld.get("msg"), ago(now - parse(ld.get("at")))) if ld else "—",
                        "msg %s → %s, %s ago" % (lr.get("msg"), lr.get("to"), ago(now - parse(lr.get("at"))))
                        if lr else "—"))
        he.append("נכנסה אחרונה: %s · נמסרה אחרונה: %s · תשובה אחרונה של הבוט: %s"
                  % ("הודעה %s לפני %s" % (li.get("msg"), ago_he(now - parse(li.get("at")))) if li else "—",
                     "הודעה %s לפני %s" % (ld.get("msg"), ago_he(now - parse(ld.get("at")))) if ld else "—",
                     "להודעה %s לפני %s" % (lr.get("to"), ago_he(now - parse(lr.get("at")))) if lr else "—"))
        ref = relay.get("refusing")
        if ref:
            long_ = now - parse(ref.get("since"))
            text = ("the answering session refuses msg %s for %s (%s rounds): %s"
                    % (ref.get("msg"), ago(long_), ref.get("rounds"), (ref.get("why") or "")[:160]))
            text_he = ("השיחה שעונה לא לוקחת את הודעה %s כבר %s (%s ניסיונות): %s"
                       % (ref.get("msg"), ago_he(long_), ref.get("rounds"), why_he(ref.get("why"))))
            try:
                behind = int(ref.get("waiting") or 1) - 1    # the relay reads on: the rest wait WITH it (DGO-2805)
            except (TypeError, ValueError):
                behind = 0
            if behind > 0:
                text += " — %d more wait with it, and go together" % behind
                text_he += " · עוד %d מחכות איתה, ויימסרו יחד" % behind
            if long_ >= REFUSING_S:
                problem(1, text, text_he)
            else:
                lines.append("refusing (short so far): " + text)
                he.append("מסרבת לרגע: " + text_he)
        one = relay.get("apart")                 # the others go in, and the session is well: this one alone waits (DGO-4003)
        if one and now - parse(one.get("since")) >= REFUSING_S:
            problem(1, "msg %s stands apart: the answering session refuses it for %s while it takes the others: %s"
                       % (one.get("msg"), ago(now - parse(one.get("since"))), (one.get("why") or "")[:160]),
                    "הודעה %s עומדת בצד: השיחה שעונה לא לוקחת אותה כבר %s, ואת האחרות כן: %s"
                    % (one.get("msg"), ago_he(now - parse(one.get("since"))), why_he(one.get("why"))))
        # the relay's own rule (silent_now): a REQUEST it handed on that is still open and unanswered — a «תודה» or
        # members talking leave nothing awaiting (the second reader: graded on any message, this said ⚠️ for nothing)
        aw = relay.get("awaiting") or {}
        if aw and now - parse(aw.get("since")) >= SILENT_S:
            problem(1, "request msg %s went to the session %s ago and is still open with no answer"
                    % (aw.get("msg"), ago(now - parse(aw.get("since")))),
                    "הבקשה בהודעה %s עברה לשיחה לפני %s ועדיין פתוחה בלי תשובה" % (aw.get("msg"), ago_he(now - parse(aw.get("since")))))
        dk = relay.get("desk")
        if dk:
            lines.append("desk: %s open · %s nobody answered · %s overdue promises · %s due now · oldest %s days"
                         " · %s done, live and seen"
                         % (dk.get("open"), dk.get("unanswered"), dk.get("overdue"), dk.get("due_now"),
                            dk.get("oldest_days"), dk.get("done_unconfirmed", "?")))
            he.append("דלפק: %s פתוחות · %s בלי מענה · %s הבטחות באיחור · %s לביצוע עכשיו · הוותיקה בת %s ימים"
                      % (dk.get("open"), dk.get("unanswered"), dk.get("overdue"), dk.get("due_now"), dk.get("oldest_days")))
            if dk.get("stuck"):
                # named, not graded (DGO-3094 fix 3): a request «working» with nothing new for a day is the owner's
                # ask left standing — which one, how long, under which item, so whoever reads the status can take it
                en_, he_ = stuck_lines(dk)
                lines.append(en_)
                he.append(he_)
        else:
            lines.append("desk: not counted yet (the relay counts it every sweep window, 10 min)")
            he.append("דלפק: עוד לא נספר (נספר כל 10 דקות)")
        ln = relay.get("lanes")
        if ln:
            # the desk's parallel workers (relay/lanes.py, DGO-2620): open requests with every lane idle is the stall
            # this app was built against, and it is said as one
            lines.append("lanes: %s of %s working%s" % (ln.get("busy"), ln.get("lanes"),
                                                        " · on msg " + ", ".join(ln.get("carrying") or [])
                                                        if ln.get("carrying") else ""))
            he.append("נתיבים: %s מתוך %s עובדים%s" % (ln.get("busy"), ln.get("lanes"),
                                                     " · על הודעות " + ", ".join(ln.get("carrying") or [])
                                                     if ln.get("carrying") else ""))
            if ln.get("waiting"):
                problem(1, "desk lanes: " + str(ln["waiting"]), "נתיבי הדלפק מחכים")
            elif ln.get("takeable") and not ln.get("busy"):
                # only what a lane MAY take: a request waiting for the owner or resting is not a stall
                problem(1, "%s requests a lane could take and no desk lane working" % ln.get("takeable"),
                        "%s בקשות שנתיב יכול לקחת, ואף נתיב לא עובד" % ln.get("takeable"))
    return worst, title, lines, facts


def main(argv) -> int:
    verb = argv[1] if len(argv) > 1 else ""
    if verb != "status":
        print("grade: only `status` — RELAY_STATUS=… ACCOUNT_STATUS=… python3 grade.py status [--json]", file=sys.stderr)
        return 2
    relay, account = load(os.environ.get("RELAY_STATUS", "")), load(os.environ.get("ACCOUNT_STATUS", ""))
    code, title, lines, facts = grade(relay, account, time.time())
    if "--json" in argv[2:]:
        facts["grade"] = ["ok", "waits", "down"][code]
        print(json.dumps(facts, ensure_ascii=False, indent=1))
        return code
    print("telegram · «%s» — %s" % (title, ["✅ works", "⚠️ works, something waits", "❌ down"][code]))
    for line in lines:
        print("  " + line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
