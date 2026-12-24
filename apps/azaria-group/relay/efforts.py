#!/usr/bin/env python3
"""efforts — the thinking levels the group knows, their words and the product's default: ONE vocabulary for the setting
`azaria.effort` (server/server.py), the words said in the group (route.effort_said, commands «הגדר מאמץ …») and a start.

THE DEFAULT IS EXTRA (DGO-3976, msg 7139, 2026-12-22: «זה עדיין פותח סשנים חדשים ב medium חייב שברמת המוצר ברירת מחדל
מתחיל אקסטרה ואפשר לנהל הכל מעזריה»; first said in msg 6712, for Azaria's own sessions). The Claude app keeps the level
per signed-in account and starts a new account on the model's recommended one, Medium; so the level is named on every
start — the one he says, else the office's `azaria.effort`, else DEFAULT — by whoever opens it: the relay here, and the
Claude app's door for every other way in (apps/bina-claude adapter/server.mjs, THE OFFICE'S EFFORT)."""
import json
import time

#: the words he says, by the harnesses' own ids on the right
# @i18n-ok — the words he says, as the code listens for them (compared, never said)
WORDS = {"מקס": "max", "מקסימום": "max", "max": "max", "אקסטרה": "xhigh", "אקסטרא": "xhigh", "xhigh": "xhigh",
         "extra": "xhigh", "גבוה": "high", "high": "high", "בינוני": "medium", "medium": "medium",  # @i18n-ok
         "נמוך": "low", "low": "low", "מינימלי": "minimal", "minimal": "minimal", "כבוי": "off", "off": "off"}  # @i18n-ok
#: from the most to the least; a model without the level asked gets the nearest below it
ORDER = ("max", "xhigh", "high", "medium", "low", "minimal", "off")
#: the product's own, with nothing chosen
DEFAULT = "xhigh"
#: what `azaria.effort` may hold: the levels every Claude model's menu shows, by the names it shows them
NAMES = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra", "max": "Max"}
#: «ברירת מחדל» takes the choice away
NONE = ("ברירת מחדל", "ברירת-מחדל", "רגיל", "default", "none")  # @i18n-ok
#: THE RUNNING SESSIONS, in one act: «… לכל השיחות» in the group, «החל על כולן» on the screen, `dgo azaria-group apply`.
#: Each puts its ask ({id, at, want?, chat?, msg?}) at the end of one line; run.py does them, one at a time and again after
#: a restart that cut one (apply_once), and writes what became of the last ({at, want, changed: [titles], same: n,
#: failed: [titles], error}) — said below his message too when it came from the group (`chat`, `msg`)
APPLY_KEY = "dgo:azaria-group:apply"
APPLIED_KEY = "dgo:azaria-group:applied"
APPLY_TTL_S = 1800


def ask(now: float, **more) -> tuple:
    """(the ask, the redis commands that put it in the line). No `want`: what is set when it is done."""
    a = dict({"id": "%d" % (now * 1000), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}, **more)
    return a, (("RPUSH", APPLY_KEY, json.dumps(a)), ("EXPIRE", APPLY_KEY, str(APPLY_TTL_S)))


def setting(v):
    """A word as `azaria.effort` keeps it: «אקסטרה», «Extra» → «xhigh»; "" or «ברירת מחדל» → "" (DEFAULT); None when it
    is no level a person can choose here."""
    w = said(v) if isinstance(v, str) else None
    if w is None:
        return None
    if not w or w in NONE:
        return ""
    e = WORDS.get(w)
    return e if e in NAMES else None


def said(word: str) -> str:
    """A word as the vocabulary holds it: «אקסטרה,», «ל-גבוה»'s «-גבוה», ««מקס»» without their marks."""
    return " ".join(str(word or "").split()).strip(" .,:;!?-–«»\"'").lower()


def known(word: str) -> bool:
    """Is it a word of the vocabulary at all — «כבוי» too, which is no level to choose here? Any other word after
    «הגדר מאמץ» is his message («קבע מאמץ משותף»), never a command."""
    return said(word) in WORDS or said(word) in NONE


def nearest(want: str, have) -> str:
    """The level to select: `want` when the model has it, else the nearest below it that the model has, else its lowest;
    "" when it lists none (nothing is sent: the harness keeps its own). An unknown word is DEFAULT. «off» only when said."""
    have = [e for e in ORDER if e in (have or ()) and (e != "off" or want == "off")]
    start = ORDER.index(want) if want in ORDER else ORDER.index(DEFAULT)
    return next((e for e in have if ORDER.index(e) >= start), have[-1] if have else "")


def name(e: str) -> str:
    """The level's name as the app shows it («xhigh» → «Extra»); the default's for ""."""
    return NAMES.get(e or DEFAULT, e or DEFAULT)
