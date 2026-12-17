#!/usr/bin/env python3
"""DGO-2981 — «לתקן מהשורש שהקבוצה לא ענתה בשבת»: a session that takes nothing is dead whatever the door calls the
refusal, and the renewal is bounded exactly as every other one is.

    python3 apps/azaria-group/relay/test_deaf.py

Measured on the HP, 2026-12-07 (the owner's bs114, minute 5:13), and this is the measurement these checks pin:
  * the Shabbat of 04–05.12: the group heard his «שבת שלום» at 14:40Z and the answering session took nothing until a
    renewal line at 15:41Z — 61 minutes in which the room was deaf and nothing said so (the relay's log, and the
    stream's `♻️ סוכן הקבוצה עבר לשיחה חדשה`);
  * 2026-12-06, the day after: 236 refusals in a row were «not-focused» (the app showing another page) — a code no
    renewal rule knew — while six of his messages waited behind them.
Both are the same defect: the rules were a vocabulary of the door's words, so every word the relay did not know bought
the group another hour of silence."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import relay_group     # noqa: E402

os.environ["STATE_FILE"] = os.path.join(tempfile.mkdtemp(), "last-id")   # never the machine's own cursor

#: the door's words, as the relay logs them
BUSY = 'the agent door did not take the message: HTTP 409 {"error":"the session is mid-turn (busy); nothing was sent"}'
UNKNOWN = 'the agent door did not take the message: HTTP 502 {"error":"something nobody classified","code":"wibble"}'
AT_CAP = 'the agent door did not take the message: HTTP 429 {"error":"the line is full","code":"at-cap"}'
PROVIDER = 'the agent door did not take the message: HTTP 402 {"error":"Insufficient balance","code":"no-text"}'


class Clock:
    def __init__(self):
        self.t = 2_000_000.0

    def __call__(self):
        return self.t


class DeafTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "session")
        self.clock = Clock()
        self.started = []

    def make(self, given="local_old", **kw):
        def start(text):
            self.started.append(text)
            return "local_new%d" % len(self.started)
        return relay_group.Answerer(given, self.path, start, clock=self.clock, **kw)

    def test_a_busy_session_that_never_ends_is_renewed_after_the_bound(self):
        # «busy» means the session is working, so it renews nothing — until it has been working for the whole bound and
        # the group has taken nothing (the 11-04 / 11-23 / 12-06 shape: a turn that never comes back)
        a = self.make()
        for _ in range(5):                       # 30 minutes of «busy»
            self.assertFalse(a.refused(BUSY), "a busy session is a working session, not a dead one")
            self.clock.t += 360
        self.clock.t += 1                        # …and one second past RELAY_DEAF_SECONDS (1800)
        self.assertTrue(a.refused(BUSY), "30 minutes with nothing taken is a dead session, «busy» or not")

    def test_a_code_nobody_classified_is_cured_too(self):
        a = self.make()
        self.assertFalse(a.refused(UNKNOWN), "a refusal nobody classified renews nothing at the start")
        self.clock.t += relay_group.Answerer.DEAF_S
        self.assertTrue(a.refused(UNKNOWN), "but the session has taken nothing for the bound: it is dead")

    def test_the_renewal_is_bounded_like_every_other(self):
        a = self.make()
        self.clock.t += relay_group.Answerer.DEAF_S
        self.assertTrue(a.refused(UNKNOWN))
        a.renew("the door kept refusing", "why")
        self.clock.t += 1
        self.assertFalse(a.refused(UNKNOWN), "a session renewed a second ago is not renewed again")

    def test_a_session_that_takes_a_message_starts_its_own_clock(self):
        a = self.make()
        self.clock.t += relay_group.Answerer.DEAF_S - 1
        a.ok()                                   # it took one message: alive, whatever it refused before
        self.clock.t += 2
        self.assertFalse(a.refused(BUSY), "the clock runs from the last message it TOOK, not from its birth")

    def test_the_bound_is_the_offices_choice_and_zero_is_never(self):
        a = self.make(deaf_after=0)
        self.clock.t += 30 * 86400
        self.assertFalse(a.refused(BUSY), "RELAY_DEAF_SECONDS=0 is the office saying «never renew for this»")
        b = self.make(deaf_after=60)
        self.clock.t += 61
        self.assertTrue(b.refused(UNKNOWN), "an office that sets a minute gets a minute")

    def test_a_provider_that_ran_out_is_still_a_reason_of_its_own(self):
        # the provider's own words renew at once (DEAD, DGO-2937) — the deafness rule does not change that
        a = self.make()
        self.assertFalse(a.refused(PROVIDER), "the same refusal at once is not yet ten minutes")
        self.clock.t += 600
        self.assertTrue(a.refused(PROVIDER), "a spent balance renews the session, as it always did")

    def test_a_session_at_its_line_is_still_not_renewed_beyond_the_left_ones(self):
        # the door's cap is real (bina-claude holds 8): a session left at its prompt is not multiplied by this rule
        a = self.make(waiting_fn=lambda sid: True)
        a.left = ["local_gone"]
        self.assertFalse(a.refused('{"error":"the session waits on the owner","code":"waiting"}'),
                         "already at MAX_LEFT: the group is told, not multiplied")
        self.clock.t += relay_group.Answerer.DEAF_S
        self.assertFalse(a.refused('{"error":"the session waits on the owner","code":"waiting"}'),
                         "not even after the deafness bound — the cap is the door's, not ours to overflow")


def door(status, code, error="…"):
    return 'the agent door did not take the message: HTTP %d {"error":"%s","code":"%s"}' % (status, error, code)


#: ONE RENEWAL TABLE (DGO-3095, step 6): every refusal the doors give, and when a group that takes nothing renews its
#: session — after ROTATE (600 s of a refusal a new session cures), after DEAF (1800 s: a session that took nothing is
#: dead, whatever the door called it), or NEVER (the office's line out or its vault: a new session asks the same).
ROTATE, DEAF, NEVER = 600, 1800, None
AT_ONCE = 0                 # the sweep says «wedged» only after WEDGED_S of it (DGO-3061): due at its first word
TABLE = [
    # a new session cures it
    ("the composer holds text", door(409, "composer", "the composer is not empty"), ROTATE),
    ("bina-claude: no such session", door(404, "no-session"), ROTATE),
    ("bina-ds: no session", 'the agent door: HTTP 404 {"error":"no session session-1"}', ROTATE),
    ("bina-ds: session/not-found", door(404, "session/not-found"), ROTATE),
    ("a provider's spent balance", door(402, "no-text", "Insufficient Balance"), ROTATE),
    ("a provider's quota", door(429, "no-text", "You exceeded your current quota"), ROTATE),
    ("stopped at a person's prompt", door(409, "waiting", "the session waits on the owner"), ROTATE),
    ("the app shows another page", door(409, "not-focused", "the app shows another page"), ROTATE),
    ("holds a queue and runs no turn (the sweep)", 'the agent door: the session runs no turn and holds 11 queued '
     'message(s), since 12:02 UTC at least "code":"wedged"', AT_ONCE),
    # the session may be working: cured only once it has taken nothing for the bound
    ("busy", 'the agent door did not take the message: HTTP 409 {"error":"the session is mid-turn (busy)"}', DEAF),
    ("busy, as a code", door(409, "busy"), DEAF),
    ("at the door's cap", door(429, "at-cap"), DEAF),
    ("a code nobody classified", door(502, "wibble"), DEAF),
] + [("bina-claude «%s»" % c, door(409, c), DEAF) for c in (
    "no-text", "not-sent", "dropped", "locked", "no-window", "no-app", "no-app-session", "no-exec", "view-crashed")] + [
    # the office's own line out or its vault: a new session would be refused the same way
    ("a wrong AGENT_URL", 'the agent door: HTTP 404 {"code":"no-route"}', NEVER),
    ("the door down", "<urlopen error [Errno 111] Connection refused>", NEVER),
    ("DNS, glibc", "<urlopen error [Errno -3] Temporary failure in name resolution>", NEVER),
    ("DNS, musl (this relay, 12-08/09)", "<urlopen error [Errno -3] Try again>", NEVER),
    ("DNS, musl, no such name", "<urlopen error [Errno -2] Name does not resolve>", NEVER),
    # bina-ds's engine.mjs: the Claude app's name does not resolve — the door is as down as «Connection refused»
    ("DNS, node (bina-ds → the Claude app)", door(502, "no-app", "the Claude app (bina-claude-hp) did not answer "
                                                  "(EAI_AGAIN); nothing was sent"), NEVER),
    ("DNS, node, no such name", door(502, "no-app", "the Claude app (bina-claude-hp) did not answer (ENOTFOUND); "
                                                     "nothing was sent"), NEVER),
    ("no route", "<urlopen error [Errno 113] No route to host>", NEVER),
    ("the door's token refused", "the agent door: HTTP 401 unauthorized", NEVER),
    ("the vault refused the token (12-07, 1,740×)", "the vault did not give bina-ds's token (HTTP 403 only this "
     "office's dgo-extend or a reader the compiler names may read it)", NEVER),
]


class Table(unittest.TestCase):
    """Each refusal, said every minute to a session that took nothing: when is a new session due?"""

    def first_due(self, why, hours=3):
        clock = Clock()
        a = relay_group.Answerer("local_old", os.path.join(tempfile.mkdtemp(), "session"), lambda text: "new",
                                 clock=clock)
        start = clock.t
        for _ in range(hours * 60 + 1):
            if a.refused(why):
                return clock.t - start
            clock.t += 60
        return None

    def test_every_door_refusal_renews_after_its_own_bound_or_never(self):
        for what, why, after in TABLE:
            with self.subTest(what):
                self.assertEqual(self.first_due(why), after, why)

    def test_an_hour_of_refusals_in_the_words_of_a_lost_line_out_starts_no_session(self):
        # The words of 2026-12-08 05:00 → 12-09 13:20 (DNS lost): the relay's own calls out («[Errno -3] Try again», 195
        # lines) and the door's way to the Claude app (engine.mjs «no-app … (EAI_AGAIN)»). The relay renewed nothing in
        # those 32 h — it heard nothing to hand over (Telegram did not resolve either); this pins that a refusal said
        # in those words never starts one. A turn the door TOOK that then failed on DNS (turn.end EAI_AGAIN) is no
        # refusal at all: that is silent()'s case, not this one (the second reader).
        clock, started = Clock(), []
        a = relay_group.Answerer("local_old", os.path.join(tempfile.mkdtemp(), "session"),
                                 lambda text: started.append(text) or "new", clock=clock)
        clock.t += relay_group.Answerer.DEAF_S          # deaf already when the line out went
        for i in range(120):                             # an hour, a refusal every 30 s
            for why in ("<urlopen error [Errno -3] Try again>",
                        door(502, "no-app", "the Claude app (bina-claude-hp) did not answer (EAI_AGAIN); nothing was "
                                            "sent")):
                if a.refused(why):
                    a.renew("brief", why)
            clock.t += 30
        self.assertEqual(started, [], "no session is started through a line out that is down")


class WeeklyLimit(unittest.TestCase):
    """msg 4085 → msg 4089: the Claude app's own English reached the group as the answer — «You've hit your weekly limit ·
    resets Dec 15, 4pm (Asia/Jerusalem)». DGO-2937: the office says WHAT ran out, in Hebrew, and never the provider's text."""

    def test_the_claude_weekly_cap_is_said_in_hebrew(self):
        line = relay_group.limit_of("You've hit your weekly limit · resets Dec 15, 4pm (Asia/Jerusalem)")
        self.assertTrue(line.startswith("⛔"), line)
        self.assertIn("תקרת השימוש", line)
        self.assertIn("Dec 15, 4pm", line)          # when it comes back is worth keeping
        self.assertNotIn("weekly", line.lower())    # the provider's own English is not the office's line

    def test_the_short_caps_are_the_same_kind(self):
        for text in ("You've hit your 5-hour limit · resets 7pm", "You hit your limit",
                     "You've hit your session limit · resets 5pm (Asia/Jerusalem)"):          # msg 4690
            line = relay_group.limit_of(text)
            self.assertIn("תקרת השימוש", line, text)

    def test_an_ordinary_answer_is_not_a_limit(self):
        self.assertEqual(relay_group.limit_of("הנה התוצאה: 42"), "")
        self.assertEqual(relay_group.limit_of("המונה מתאפס כל לילה (it resets nightly)"), "")   # no bare «resets »


if __name__ == "__main__":
    unittest.main(verbosity=2)

