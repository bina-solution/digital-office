#!/usr/bin/env python3
#: commands — what the owner types in the group that the office does BY ITSELF, before any agent reads it (DGO-1329):
#:   «משימה: <מילים>»              a work item now: DGO-n and the link he opens, as a reply, within seconds
#:   «מצב»                          the office as one table — the herd, the work, the meetings, «כל מקביל», שליטה ובקרה,
#:                                  stability, his open requests, the agents — in about 20 seconds
#:   «קדימה» alone                 no command of the relay's: his message, with the operative it stands for (FORWARD)
#:   «חסום <כתובת>», or «חסום» as a reply to a notice that offered it   the truth of what the office that saw the
#:                                  address does with a ban: enforcing, or only watching
#:   «@<ספק או מודל> <מילים>»       the message to a session on the model he named, its answer as the reply (route.py)
#:   «/model [שם]»                  the group's own model (DGO-2861): alone, the names that route now; with a name, every
#:                                  plain message of the group goes to it as if it began «/<שם>»; «/model off» undoes it
#:   «הגדר מאמץ <רמה>»             the level a new session starts on when none is named (DGO-3976: Extra when nothing is
#:                                  chosen); «… לכל השיחות» after it, or after «הגדר מודל», the running ones too
#
# WHY A PARSER BEFORE THE AGENT (the owner, 2026-11-03 12:40, group): «תבנה אוטומציות שבעצם מאפשרות ניהול מלא דרך הקבוצה
# יצירת משימות וגם פקודת קדימה … כל פעם שip חדש פונה אלינו … אני יכול גם להגיב אם לחסום»; and 2026-11-04 09:40: «קדימה
# אמור בתכלס לקבל תמונת מצב מלאה על המערכת במקביל … בזמן אמת ובמהירות». Until now each of these went to the answerer, a
# model session: a «משימה» was an item minutes later or never, and «קדימה» was five `dgo` reads one after another
# (the Plane read alone 200 s). A command with a fixed meaning needs no model: it is done here, in seconds, and the
# answerer is told what was done, so it never opens a second item or answers a table it did not make.
#
# WHO, AND WHEN. The owner's own account: the telegram app IS his account, so his messages carry `out: true`; the
# bot's answers and anyone else's do not. And the people the office named (azaria-group → access → people, by their
# Telegram id, read from the app's settings when a message comes, azg-401) — in an office whose group is heard through its bot no
# message is `out`, so without the list nobody could command there. And the herd's owner, written by the office that set
# this one up (herd_owners, DGO-3869): a client office names no one, yet he commands its group. A command's words from anyone else
# get one line (refused): who gives commands here, and where a person is added. «מצב» is a command only when it stands
# alone: as a REPLY to a message («מה המצב?» about that subject) it is the answerer's.
#
# ONCE, AND NEVER LOST (the second reader). The relay delivers at least once, so a command meets its message again
# after a reconnect. «משימה» is idempotent by itself — the item is found by its identity (external_id <chat>:<msg>)
# before one is made, and a POST that failed is looked up again before anything is said — and the reply goes out only
# when the desk holds no answer for the message yet. The table commands take a two-minute lease (SET NX EX) while they
# run and skip a message the desk shows answered. Their hand-over to the answerer is retried for minutes; what still
# fails stays an open request on the desk, and the sweep brings it back.
#
# WHAT IS NEVER DONE HERE. Nothing that changes another office: a linked office may read a security app and never write
# to it (platform-base/security guard_write), so «חסום» reads the mode of the office that saw the address and says
# what is true; the ban itself is that office's own act. An internal address is never posted: say_group's patterns
# mask it in place (the rest of the line still goes out).
#
# Environment: PLANE_URL (http://project-pln:80) PLANE_WORKSPACE (bina) GROUP_PLANE_PROJECT (DGO)
#              CONSOLE_PUBLIC_URL (herd.yaml's hub_console, over https) CONSOLE_PLANE_MODULE (plane.hp-laptop)
#              DASHBOARD_URL (http://dashboard:80) CONNECTIONS_URL (http://connections:8990) GROUP_TZ (Asia/Jerusalem)
import datetime
import ipaddress
import json
import os
import re
import shlex
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import language
try:
    import desk
except ImportError:              # the relay says it once; a command without the ledger still answers
    desk = None
try:
    import say_group
except ImportError:
    say_group = None
try:                             # «@<provider> …» — the message to a model he names (route.py, DGO-2753); without the
    import route                 # file such a message is the answerer's, as before
except ImportError:
    route = None

PLANE = os.environ.get("PLANE_URL", "http://project-pln:80").rstrip("/")
PLANE_WS = os.environ.get("PLANE_WORKSPACE", "bina")
PROJECT = os.environ.get("GROUP_PLANE_PROJECT", "DGO")
#: an office that names its project files there or nowhere; one that names none files in DGO where it has one, else in
#: its own first project (Plane.project, DGO-3822)
PROJECT_DECLARED = bool((os.environ.get("GROUP_PLANE_PROJECT") or "").strip())
#: The console a person reaches from anywhere: apps/computers/herd.yaml's `hub_console` (DGO-1433). Read from the herd
#: file where it is there; written here too because the group's relay runs as a container with this folder alone
#: (DGO-1904), where it is not. test_commands holds the two equal, so this copy cannot stay on a name the office
#: left — it did, on console.staging…, after vps1 moved (DGO-2013).
HUB_CONSOLE = "https://console.bina-solutions.digital-office.co.il"


def _hub_console():
    herd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "computers", "herd.yaml")
    try:
        with open(herd, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"^hub_console:\s*([A-Za-z0-9.-]+)", line)
                if m:
                    return "https://" + m.group(1)
    except OSError:
        pass
    return HUB_CONSOLE


def own_console(env=None) -> str:
    """THIS office's console as its people reach it: CONSOLE_PUBLIC_URL where the office names one (the HP: the hub's),
    else its own CONSOLE_BASE_URL when that is a public name — a client's office, whose screens the hub's console does
    not have (DGO-4559: «Update all» in a client's group opened «no such screen» there). A `.localhost` name or a port
    opens on nobody's phone: the hub's, as before."""
    env = os.environ if env is None else env
    said = (env.get("CONSOLE_PUBLIC_URL") or "").strip().rstrip("/")
    if said:
        return said if "://" in said else "https://" + said
    host = (env.get("CONSOLE_BASE_URL") or "").strip().split("://")[-1].split("/")[0].lower()
    if re.fullmatch(r"(?!.*\.localhost$)[a-z0-9-]+(\.[a-z0-9-]+)+\.[a-z]{2,}", host):
        return "https://" + host
    return _hub_console().rstrip("/")


CONSOLE = own_console()


def herd_owners() -> set:
    """The herd owner's Telegram ids (GROUP_HERD_OWNER_IDS, comma separated): he commands this office's group like a
    person its «ניהול גישה» named (DGO-3869: on Examplex, a client office we set up, nobody could — GROUP_OWNER_IDS empty,
    access.people [] and a group heard through the bot, so no message of his is `out`). Never typed here: the office
    that set this one up writes it into its .env at every converge, from its own GROUP_OWNER_IDS (dgo-extend
    converge.ENV_MERGE) — a fact of the herd, as the office's id is. An office nobody set up has none: nobody."""
    return {x.strip() for x in (os.environ.get("GROUP_HERD_OWNER_IDS") or "").split(",") if x.strip()}


#: the Plane tile an item's link opens: the HP's on the hub's console; on an office's own console, its own (DGO-4559)
PLANE_MODULE = os.environ.get("CONSOLE_PLANE_MODULE") or ("plane.hp-laptop" if CONSOLE == _hub_console() else "plane")
DASHBOARD = os.environ.get("DASHBOARD_URL", "http://dashboard:80").rstrip("/")
#: An address the office NAMED for its control centre; unnamed, the card reads the dashboard app on this office's own
#: network, which an office that does not run it (Exampleu: not in its platform.state.yaml) has no name for (DGO-2026)
DASHBOARD_NAMED = bool(os.environ.get("DASHBOARD_URL"))
VAULT = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
BOT_API = os.environ.get("TELEGRAM_BOT_API", "https://api.telegram.org").rstrip("/")
LEASE = "dgo:desk:cmd:%s:%s"
LEASE_TTL = 300                  # a command running (Plane's retries included); after this a replay may run it again
TITLE_MAX = 200
SNAPSHOT_TIMEOUT = 25            # the snapshot's own parts are cut at 18 s; the table is due within 30 s
HAND_OVER = (0, 10, 20, 40, 60, 90)   # seconds before each try of a thread's hand-over to the answerer (~3.5 min)
RLM, LRI, PDI = "‏", "⁦", "⁩"   # a line that starts with «DGO-n» or an address stays right-to-left
LRM = chr(0x200E)                # … and an English line left-to-right

# @i18n-ok — the command words he types, as the code listens for them (TASK, STATUS, BAN, SET_MODEL)
TASK = re.compile(r"^\s*משימה(?:\s+חדשה)?\s*[:：\-–]\s*(?P<words>\S.*)$", re.S)
STATUS = re.compile(r"^\s*(?:מה\s+ה)?מצב\s*[?!.]*\s*$")  # @i18n-ok
#: «קדימה» alone is no command: the message goes where every message of his goes, with one line — the operative it stands
#: for, read and done by whoever answers (the owner, msg 7401, DGO-4004: «לא צריך לבנות לזה משהו מיוחד … כשאני אומר קדימה
#: זה קורא את האופרטיב ועושה מה שכתוב פה»). With words after it, or as a reply, it is a word like any other.
FORWARD = re.compile(r"^\s*(?:ו?יאללה\s+)?קדימה\s*[!.]*\s*$")  # @i18n-ok
FORWARD_SAYS = ("commands: «קדימה» is the operative `office.forward` — read it now "  # @i18n-ok: the word he typed
                "(`./dgo ops show office.forward`) and do what it says.")
BAN = re.compile(r"^\s*חסום(?![\w])\s*[:\-–]?\s*(?P<ip>\S+)?\s*$")  # @i18n-ok
#: «הגדר מודל אופוס» / «set model opus» (msg 4613, DGO-2753; DGO-3338, msg 4718): the one setting for who answers
#: the group, as «/model opus» — the only words that change it; «היי <מודל>» routes one message and keeps it as it was.
#: Alone, it lists the models. «תגדיר מודל X», «הגדר את מודל X», «הגדר מודל לX», «set model to X», «set the model X»
#: too (the second reader): a miss would go on as a plain message and he would believe the model was set.
SET_MODEL = re.compile(r"^\s*(?:הגדר|תגדיר|קבע|תקבע|set)\s+(?:את\s+ה?|the\s+)?(?:מודל|model)(?![\w])\s*[:\-–]?\s*"  # @i18n-ok
                       r"(?:to\s+|ל(?=\S))?(?P<name>דיפ סיק|[^\s.!?]*(?:\s+(?:אופן\s+ראוטר|(?:קלוד\s+)?[^\s.!?]+))?)"  # @i18n-ok
                       r"\s*[.!?]*\s*$", re.I)  # DGO-3908: «הגדר מודל אופוס claude-platform» — a model and its provider
#: «הגדר ספק אופוס» / «set provider opus» (msg 5961, DGO-3681): the group's own lines call who answers «הספק», so he
#: says it too — and it went on as a plain message, the miss above. But «ספק» is a supplier as well («הגדר ספק פז», in
#: an office of invoices), so with this word only his fixed words for a model (model_word) are the command; anything
#: else — «הגדר ספק גוגל», «הגדר ספק» alone — stays his plain message, never a names line in its place.
SET_PROVIDER = re.compile(r"^\s*(?:הגדר|תגדיר|קבע|תקבע|set)\s+(?:את\s+ה?|the\s+)?(?:ספק|provider)(?![\w])\s*[:\-–]?\s*"  # @i18n-ok
                          r"(?:to\s+|ל(?=\S))?(?P<name>דיפ סיק|[^\s.!?]*)\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: «הגדר ספק אופוס claude-platform» (DGO-3908): the provider a model's name goes to when none is said — kept in
#: `azaria.providers`, the same setting the app's screen shows. «ללא»/«none»/«default» takes it away.
SET_MODEL_PROVIDER = re.compile(r"^\s*(?:הגדר|תגדיר|קבע|תקבע|set)\s+(?:את\s+ה?|the\s+)?(?:ספק|provider)(?![\w])\s*"  # @i18n-ok
                                r"[:\-–]?\s*(?:ל(?=\S))?(?P<model>דיפ סיק|[^\s.!?]+)\s+(?:ל(?!לא\b)|to\s+)?"  # @i18n-ok
                                r"(?P<prov>אופן\s+ראוטר|(?:קלוד\s+)?[^\s.!?]+)\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: «הגדר אופוס אנטרופיק» / «set opus anthropic» (msg 6690: «מגדיר את המודל בקבוצה לאופוס בapi»): «מודל» left out — only a
#: model AND a provider of it, nothing more (bare_model). A model alone is no command here: «תגדיר את קלוד לכולם», «set
#: claude for all» are talk, and set the whole group to Sonnet (the second reader, DGO-3916)
SET_BARE = re.compile(r"^\s*(?:הגדר|תגדיר|set)\s+(?P<name>[^\s.!?]+(?:\s+[^\s.!?]+){1,2})\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: «ספקים אופוס» / «providers opus» (msg 6690): who has this model. «ספקים» is suppliers as well — «ספקים פז», «ספקים
#: גוגל», «ספקים של גלם» in an office of invoices — so in Hebrew only his fixed words for a model are the command
#: (route.said_model), and «ספקים» alone stays his plain message
PROVIDERS_OF = re.compile(r"^\s*(?:ה?ספקים|providers)\s+(?:של\s+|of\s+|for\s+|ל(?=\S))?(?:ה?מודל\s+)?"  # @i18n-ok
                          r"(?P<name>דיפ סיק|[^\s.!?]+)\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: «הגדר מאמץ אקסטרה» / «set effort extra» (DGO-3976, msg 7139): `azaria.effort`, the level a new session starts on when
#: its caller names none; «ברירת מחדל» takes the choice away. One word: «הגדר מאמץ גדול יותר לשרת» stays his plain message.
SET_EFFORT = re.compile(r"^\s*(?:הגדר|תגדיר|קבע|תקבע|set)\s+(?:את\s+ה?|the\s+)?(?:מאמץ|effort)(?![\w])\s*[:\-–]?\s*"  # @i18n-ok
                        r"(?:to\s+|ל(?=\S))?(?P<name>ברירת\s+מחדל|[^\s.!?]*)\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: …and «לכל השיחות» / «for all sessions» after it, or after «הגדר מודל …»: the running ones too, in the same act
EVERY = re.compile(r"\s+(?:לכולם|לכל\s+ה?(?:שיחות|סשנים)(?:\s+(?:ה|ש)רצ(?:ות|ים))?(?:\s+עכשיו)?"  # @i18n-ok
                   r"|(?:for|on|in|to)\s+all(?:\s+(?:the\s+)?(?:running\s+)?(?:sessions|conversations|chats))?)"
                   r"\s*[.!?]*\s*$", re.I)
#: «מודלים» / «models» alone — the list «/model» gives (DGO-3908); «מודלים אנטרופיק», «מודלים של גלם»: one provider's, whole
#: — of a provider connected here only (route.provider_called): «מודלים חדשים יצאו» is his message
MODELS = re.compile(r"^\s*(?:מודלים|models)(?:\s+(?:של\s+|of\s+)?(?P<name>[^\s.!?][^\n]{0,40}?))?\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: «עזרה» / «help» / «/help» alone (the owner, 2026-12-21, DGO-3908: «תמיד כשאני כותב עזרה זה צריך לשלוח לי הסבר
#: מלא על השימוש בקבוצה»): the whole guide, WORDS' «help» in the DGO's language (DGO-3520: G136), plus the group's
#: model now
HELP = re.compile(r"^\s*/?(?:עזרה|help)\s*[.!?]*\s*$", re.I)  # @i18n-ok
#: What the commands say, in the DGO's language (DGO-3486, msg 4834) — never the language of the command word, which
#: is Hebrew whatever the DGO's language (TASK…SET_MODEL), so a line about one quotes it as he typed it. `mark` opens a
#: reply's line; `open` opens a line that had no mark (none in Hebrew; in English an LRM, so a line that holds a Hebrew
#: word — the settings' own refusal — stays left-to-right: rtl_lines leaves a marked line alone). `door_moves` is said under the model's line when the model he set runs through another door
#: (route.door_of): the relay starts again between messages (run.py watch, every 30 s) — nothing of his is lost, and
#: the model is never erased by it.
WORDS = {
    "he": {"mark": RLM, "open": "",
           "door_moves": "עזריה בקבוצה עוברת ל־%s — מתחילה מחדש בין הודעות, תוך דקה.",
           "door": {"claude": "Claude Desktop", "ds": "יישום עזריה"},
           "internal": "[כתובת פנימית]", "secret_link": "‹קישור כניסה — לא נשלח לקבוצה›",
           "task_src": "מהקבוצה «%s», הודעה %s של %s, %s UTC (נפתח מ«משימה:» בלי סוכן — commands.py).",
           "task_file": " ההודעה באה עם קובץ — הוא בקבוצה, בהודעה הזאת.", "task_ref": "הודעה %s",
           "no_item": "⚠️ לא נפתח פריט: Plane לא ענה עכשיו. הבקשה עברה לסוכן, והוא יפתח אותו.",
           "centre_empty": "(מרכז הבקרה ענה בלי שורות)", "centre_none": "🖥 מרכז הבקרה לא רץ בלשכה הזו",
           "centre_down": "🖥 מרכז הבקרה לא ענה: %s",
           "desk_none": "💬 הקבוצה: אין בקשה פתוחה", "desk_open": "💬 הקבוצה: %s%s · הוותיקה: הודעה %s, לפני %s",
           "requests": "%d בקשות פתוחות", "unanswered": " (%d בלי תשובה)", "desk_unread": "💬 הקבוצה: לא נקראה — %s",
           "agents_down": "🤖 סוכנים: לא ענה", "agents_busy": "🤖 סוכנים: %d עובדים עכשיו",
           "agents_day": " · %d עבדו ב-24 השעות האחרונות", "agents_err": "🤖 סוכנים: לא ענה — %s",
           "snapshot": "📸 תמונת מצב", "snapshot_at": "📸 תמונת מצב · %s",
           "ban_none": "לא מצאתי כתובת לחסום: ההודעה שענית עליה לא הציעה «חסום». אפשר לכתוב «חסום <כתובת>».",
           "this_dgo": "הלשכה הזאת",
           "ban_observe": "🛡 %s: האבטחה של %s במצב צפייה — היא רושמת, ולא חוסמת אף כתובת בפועל. "
                          "כדי שחסימה תעבוד צריך להעביר אותה לאכיפה (DGO-1329).",
           "ban_enforce": "🛡 %s: %s אוכף חסימות, אבל לשכה מקושרת לא כותבת לאבטחה של לשכה אחרת (כך היא בנויה) — "
                          "הבקשה נרשמה, והחסימה נעשית מ-%s עצמו (DGO-1329).",
           "ban_unread": "🛡 %s: לא הצלחתי לקרוא את מצב האבטחה של %s עכשיו — הבקשה נרשמה (DGO-1329).",
           "cli_down": "לא הגעתי לשורת הפקודה של הלשכה: %s",
           "model_off": "המודל של הקבוצה: עזריה", "model": "המודל של הקבוצה: ",
           "provider_set": "✅ מעכשיו «היי %s» הולך לספק %s", "provider_none": "✅ %s חזר לספק ברירת המחדל שלו",
           "provider_unknown": "⚠️ לא מצאתי ספק שיש בו את %s.",
           "effort": "מעכשיו כל שיחה חדשה מתחילה במאמץ %s.",
           "effort_now": "המאמץ של שיחה חדשה: %s.",
           "effort_unknown": "אין רמת מאמץ בשם «%s».",
           "effort_levels": "לשנות: «הגדר מאמץ <רמה>» — נמוך (Low), בינוני (Medium), גבוה (High), אקסטרה (Extra) או מקס "
                            "(Max). עם «לכל השיחות» בסוף, גם השיחות שרצות עכשיו.",
           "effort_not_done": "%s לא בוצע — ההגדרות של הקבוצה לא ענו. המאמץ לא השתנה.",
           "every_going": "מחליף גם בשיחות שרצות עכשיו, אחת אחרי השנייה.",
           "every_done": "השיחות שרצות עכשיו: %d הוחלפו, %d כבר היו כך.", "every_failed": "לא הוחלפו: %s",
           "every_none": "אין עכשיו שיחה של Claude שרצה, ולכן לא היה מה להחליף.",
           "every_down": "השיחות שרצות לא הוחלפו: הנתב של Claude לא ענה.",
           "every_other": "המודל הזה לא רץ ביישום של Claude, ולכן השיחות שרצות נשארו כמו שהן.",
           "not_saved": "⚠️ %s לא נשמר — %s",
           "not_done": "⚠️ %s לא בוצע — הקטלוג או ההגדרות של הקבוצה לא ענו. המודל של הקבוצה לא השתנה.",
           "refused": "זו פקודה, ובקבוצה הזאת נותנים פקודות רק: %s. להוסיף אדם: «ניהול גישה» — %s",
           "refused_none": "זו פקודה, ובקבוצה הזאת עוד אין מי שנותן פקודות. להוסיף אדם: «ניהול גישה» — %s",
           "who_owner": "בעל הלשכה", "who_herd": "מנהל העדר", "who_more": ("אדם נוסף אחד", "%d אנשים נוספים")},
    "en": {"mark": LRM, "open": LRM,
           "door_moves": "Azaria in the group moves to %s — it starts again between messages, within a minute.",
           "door": {"claude": "Claude Desktop", "ds": "the Azaria app"},
           "internal": "[internal address]", "secret_link": "‹a sign-in link — not sent to the group›",
           "task_src": "From the group «%s», message %s from %s, %s UTC (opened from «משימה:» with no agent — "
                       "commands.py).",
           "task_file": " The message came with a file — it is in the group, in this message.",
           "task_ref": "message %s",
           "no_item": "⚠️ No item was opened: Plane did not answer just now. The request went to an agent, who will "
                      "open it.",
           "centre_empty": "(the control centre answered with no lines)",
           "centre_none": "🖥 The control centre does not run in this DGO",
           "centre_down": "🖥 The control centre did not answer: %s",
           "desk_none": "💬 The group: no open request", "desk_open": "💬 The group: %s%s · the oldest: message %s, %s ago",
           "requests": ("%d open request", "%d open requests"), "unanswered": " (%d unanswered)",
           "desk_unread": "💬 The group: not read — %s",
           "agents_down": "🤖 Agents: no answer", "agents_busy": "🤖 Agents: %d working now",
           "agents_day": " · %d worked in the last 24 hours", "agents_err": "🤖 Agents: no answer — %s",
           "snapshot": "📸 Snapshot", "snapshot_at": "📸 Snapshot · %s",
           "ban_none": "I found no address to ban: the message you replied to offered no «חסום». You can write "
                       "«חסום <address>».",
           "this_dgo": "this DGO",
           "ban_observe": "🛡 %s: the security of %s is in watch mode — it records, and does not actually ban any "
                          "address. For a ban to work it has to be switched to enforce mode (DGO-1329).",
           "ban_enforce": "🛡 %s: %s enforces bans, but a linked DGO never writes to another DGO's security (it is "
                          "built that way) — the request is recorded, and the ban is made from %s itself (DGO-1329).",
           "ban_unread": "🛡 %s: I could not read the security mode of %s just now — the request is recorded "
                         "(DGO-1329).",
           "cli_down": "I could not reach the DGO's command line: %s",
           "model_off": "The group's model: Azaria", "model": "The group's model: ",
           "provider_set": "✅ From now on «hi %s» goes to %s", "provider_none": "✅ %s is back on its default provider",
           "provider_unknown": "⚠️ I found no provider that has %s.",
           "effort": "From now on every new session starts at effort %s.",
           "effort_now": "A new session's effort: %s.",
           "effort_unknown": "There is no effort level named «%s».",
           "effort_levels": "To change it: «set effort <level>» — low, medium, high, extra or max. With «for all "
                            "sessions» at the end, the running ones too.",
           "effort_not_done": "%s was not done — the group's settings did not answer. The effort did not change.",
           "every_going": "Changing the sessions that run now too, one after another.",
           "every_done": "The sessions that run now: %d changed, %d were on it already.", "every_failed": "Not changed: %s",
           "every_none": "No Claude session runs now, so there was nothing to change.",
           "every_down": "The running sessions were not changed: Claude's driver did not answer.",
           "every_other": "This model does not run in the Claude app, so the running sessions stay as they are.",
           "not_saved": "⚠️ %s was not saved — %s",
           "not_done": "⚠️ %s was not done — the group's catalog or settings did not answer. The group's model did "
                       "not change.",
           "refused": "This is a command, and in this group only %s give commands. To add a person: the group app's "
                      "access screen — %s",
           "refused_none": "This is a command, and no one gives commands in this group yet. To add a person: the group "
                           "app's access screen — %s",
           "who_owner": "the DGO's owner", "who_herd": "the herd's owner",
           "who_more": ("one more person", "%d more people")},
}
#: «עזרה»'s guide (HELP): the command words are quoted as he types them, whatever the DGO's language (WORDS' note)
HELP_WORDS = {"he": """📘 עזריה בקבוצה — איך משתמשים

💬 לדבר
• הודעה רגילה — הולכת למודל של הקבוצה.
• תגובה (reply) להודעה של מודל — ממשיכה את אותה שיחה.
• היי <מודל> … — ההודעה הזאת למודל, בספק ברירת המחדל שלו: «היי אופוס תבדוק את השרת».
• היי <מודל> <ספק> … — למודל בספק שנאמר: «היי אופוס אנטרופיק …», «היי אופוס דסקטופ …».
• היי <מודל> <ספק> <רמה> … — גם ברמת החשיבה שנאמרה: «היי אופוס אנטרופיק מקס …».
• אפשר גם ‎@opus או ‎/opus בתחילת ההודעה.

🧠 מודלים וספקים
• מודלים — המודלים של כל ספק, עם הציון, הטוב ביותר ראשון.
• מודלים <ספק> — כל המודלים של ספק אחד, עם השם המדויק: «מודלים אנטרופיק».
• ספקים <מודל> — אצל מי המודל הזה נמצא: «ספקים אופוס».
• הגדר מודל <מודל> — מודל הקבוצה, בספק ברירת המחדל שלו: «הגדר מודל אופוס».
• הגדר <מודל> <ספק> — מודל הקבוצה בספק הזה: «הגדר אופוס אנטרופיק».
• הגדר ספק <מודל> <ספק> — לאן «היי <מודל>» הולך כשלא נאמר ספק: «הגדר ספק אופוס אנטרופיק».
• הגדר ספק <מודל> ללא — חזרה לספק ברירת המחדל של המודל.
• ‎/model off — הקבוצה חוזרת לעזריה עצמה.
• הגדר מאמץ <רמה> — המאמץ של כל שיחה חדשה: נמוך, בינוני, גבוה, אקסטרה או מקס. בלי בחירה הוא אקסטרה.
• … לכל השיחות — בסוף «הגדר מודל» או «הגדר מאמץ»: גם השיחות שרצות עכשיו.
הכל נשמר במקום אחד — גם במסך «עזריה בקבוצה» ← הגדרות.

🗂 עבודה
• משימה: <מה לעשות> — פותח פריט בניהול פרויקטים ומחזיר קישור.
• מצב — מצב הלשכה: בקשות פתוחות, סוכנים, מרכז הבקרה.
• קדימה — סורקים את כל המשימות ומסדרים לפי נושאים מה נשאר.
• חסום <כתובת> — בקשת חסימה לאבטחה.
• dgo <פקודה> — פקודה ללשכה (לבעלים בלבד).

❓ עזרה — ההודעה הזאת.""", "en": """📘 Azaria in the group — how to use it

💬 Talking
• A plain message — goes to the group's model.
• A reply to a model's message — carries on that conversation.
• «היי <model> …» — this one message goes to that model, at its default provider: «היי אופוס check the server».
• «היי <model> <provider> …» — to the model at the provider named: «היי אופוס anthropic …».
• «היי <model> <provider> <level> …» — at the thinking level named, too: «היי אופוס anthropic max …».
• @opus or /opus at the start of a message works too.

🧠 Models and providers
• «מודלים» or «models» — each provider's models with their score, the best rated first.
• «models <provider>» — every model of one provider: «models anthropic».
• «providers <model>» — who has this model: «providers opus».
• «set model <model>» — the group's model, at its default provider: «set model opus».
• «set <model> <provider>» — the group's model at that provider: «set opus anthropic».
• «set provider <model> <provider>» — where «היי <model>» goes when no provider is said.
• «set provider <model> none» — back to the model's default provider.
• /model off — the group goes back to Azaria herself.
• «set effort <level>» — every new session's effort: low, medium, high, extra or max. With no choice it is extra.
• «… for all sessions» — at the end of «set model» or «set effort»: the sessions that run now too.
All of it is kept in one place — the «Azaria in the group» screen's settings show it too.

🗂 Work
• «משימה: <what to do>» — opens an item in project management and answers with its link.
• «מצב» — the DGO's state: open requests, agents, the control centre.
• «קדימה» — goes over every task and sorts what is left by subject.
• «חסום <address>» — a block request for security.
• dgo <command> — a command to the DGO (its owner only).

❓ «עזרה» or «help» — this message."""}
WORDS["he"]["help"], WORDS["en"]["help"] = HELP_WORDS["he"], HELP_WORDS["en"]
HELP_TEXT = HELP_WORDS["he"]                                                # the Hebrew one, by its old name
DOOR_MOVES, DOOR_SAID = WORDS["he"]["door_moves"], WORDS["he"]["door"]     # the Hebrew ones, by their old names
# «dgo <words>» — the office's command line, its output as the reply (DGO-2858): one line, the word as typed (a sentence
# that starts «DGO …» is prose, the answerer's)
DGO = re.compile(r"^[ \t]*(?:\./)?dgo(?:[ \t]+(?P<args>[^\n]*?))?[ \t]*$")
# a link that carries a one-time code or a key (forward-auth's enter-link, a pickup link): never posted in the group
SECRET_LINK = re.compile(r"https?://\S*[?&](?:code|token|key|secret|pickup|otp|sig|signature|password)=\S*", re.I)


def log(msg: str) -> None:
    print("[commands] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def lost(e: Exception) -> bool:
    """A redis connection that is GONE (the loop must reconnect and read the message again) — as opposed to a redis that
    answered with a refusal (full, read-only), which is the ledger's problem and never the message's."""
    if isinstance(e, ConnectionError) and str(e).startswith("redis refused"):
        return False
    return isinstance(e, (ConnectionError, OSError))


def ltr(s) -> str:
    """An address or an id inside a Hebrew line, kept left-to-right without turning the line around."""
    return LRI + str(s) + PDI


# ── what a message is ─────────────────────────────────────────────────────────────────────────────────────────
def is_ip(s: str) -> bool:
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def model_word(name) -> bool:
    """Is the word one of his fixed words for a model (SET_PROVIDER)? route.HEBREW_MODELS — «אופוס», «סונט», «דיפ סיק»,
    «ג'מיני», «opus», «gemini», «ds»… (route.named) — or «off»/«עזריה». Never the catalog: its names are a company's as
    often as a model's — «הגדר ספק גוגל» is heard as «google» and would move the whole group to Gemini (the second
    reader, DGO-3681), and a local route's words are a client's («exampleu»). A provider connected later is set by
    «הגדר מודל <שם>», which asks the catalog. No network, no catalog state: parse runs for every message."""
    n = str(name or "").strip().lstrip("/@＠").rstrip(".:,;!?")
    if not n or route is None:
        return False
    return bool(route.named(n)) or n.lower() in route.OFF or n in route.OFF


#: a provider's names whether it is connected or not, so «הגדר אופוס אנטרופיק» on a DGO with no such key gets the line that
#: says who is connected, never a model's guess that it was set
PROVIDER_SAID = ("אנטרופיק", "anthropic", "אופן ראוטר", "אופן-ראוטר", "openrouter", "בינה נט", "bina net", "bina-net",  # @i18n-ok
                 "דסקטופ", "desktop")  # @i18n-ok


def bare_model(name) -> bool:
    """Is all of «הגדר <name>» a model and a provider of it, either order (SET_BARE)? The model is a name one has — his fixed
    words, the catalog's own, heard or written — never a word of talk a gateway's hundreds of ids happen to hold («set
    openrouter auto»), and never the app's own name («set claude desktop»). No network."""
    if route is None:
        return False
    doc, words = route._CACHE["doc"], str(name or "").split()
    for k in (1, 2):                             # the provider's words at the end, or at the start
        for said, rest in ((words[-k:], words[:-k]), (words[:k], words[k:])):
            said, rest = " ".join(said).lower(), " ".join(rest)
            if not rest or rest.lower() in ("קלוד", "claude") and route.short_provider(said, doc) == route.CLAUDE:  # @i18n-ok
                continue
            if (said in PROVIDER_SAID or route.provider_id(said, doc, exact=True) or route.short_provider(said, doc)) and (
                    route.said_model(rest, doc) or route.heard(rest, doc) or route.heard_model(rest, doc)):
                return True
    return False


def a_model(name) -> bool:
    """Does the name before «לכל השיחות» mean a model — a fixed word of his (model_word), a model with its provider, or a
    name the catalog last read routes? No network: parse runs for every message."""
    doc = route._CACHE["doc"]
    return bool(model_word(name) or route.split_pick(name, doc)[1] or (doc and route.resolve(route.word(name), doc)))


def access() -> tuple:
    """(the Telegram ids of the people the office named, «only approved people talk to Azaria») — azaria-group's own
    settings (access), read when a message comes: a person added or a switch turned on the screen counts at once, no
    restart. (set(), False) where the office has none (a test; a relay run by hand reads a copy, hooks/relay): then only
    the owner's own account commands, and everyone talks to Azaria, as before. A read that breaks in ANY way is the LAST
    GOOD reading — never the loop's end (a crash would replay the same message forever), never the gate turned off by an
    error (the reader) — and a file that is there but cannot be read or parsed is such a break, never «no settings»
    (load_settings alone would make it the defaults: «only approved» off, said nowhere — the second reader)."""
    try:
        server_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
        if server_dir not in sys.path:
            sys.path.insert(0, server_dir)
        import server                            # the app's ONE reader of its settings (beside this folder)
        if os.path.exists(server.SETTINGS) and not isinstance(server._json(server._read(server.SETTINGS)), dict):
            raise ValueError("settings.json is there but is not settings (unreadable, or not JSON)")
        acc = server.load_settings()["access"]
        _ACCESS["last"] = (set(server.people_ids(acc)), bool(acc.get("only_approved")))
        _ACCESS["people"] = [str(p) for p in acc.get("people") or []]     # «<id> <name>»: who, for the refusal line
        _ACCESS["said"] = False
    except Exception as e:  # noqa: BLE001 — see above: the last good reading, said once
        if not _ACCESS["said"]:
            _ACCESS["said"] = True
            log("the office's access settings were not read (%s): the last reading stays in force" % type(e).__name__)
    return _ACCESS["last"]


_ACCESS = {"last": (set(), False), "said": False, "people": []}


def commanders() -> set:
    return access()[0]


def may_command(data: dict, ids=None) -> bool:
    """His own account's message (`out`) or his declared id (owns), or one of a person the office named — by id, never by
    a name anyone can take. In a group heard through the bot nothing is `out`: with no one named, his «מצב» and «משימה»
    went to the answerer as plain words (the HP's group, 2026-12-05: msg 3130 out=false, access.people empty). And the
    herd's owner (herd_owners), in every office of the herd: a client office names no one (DGO-3869)."""
    if owns(data):
        return True
    sid = data.get("sender_id")
    if sid is None:
        return False
    return str(sid) in herd_owners() or str(sid) in (commanders() if ids is None else ids)


def owns(data: dict) -> bool:
    """The office's owner: his own account's message (`out`), or his Telegram id in GROUP_OWNER_IDS (.env, comma
    separated) — in a group heard through the bot no message is `out` (DGO-2858)."""
    if data.get("out"):
        return True
    sid = data.get("sender_id")
    return sid is not None and str(sid) in {x.strip() for x in os.environ.get("GROUP_OWNER_IDS", "").split(",") if x.strip()}


def kept_out(r, data: dict):
    """«רק אנשים מאושרים מדברים עם עזריה» (azg-401): with the switch on, a message of someone the office did not name never
    reaches the answerer — its desk record (the relay made it a moment ago) is dropped with the reason, so no sweep hands
    it over later. None when the message may go on (the switch is off, or the sender is the owner or a named person).
    The sweep asks the same of a request still open from before the switch (relay_group.sweep — the second reader)."""
    ids, only = access()
    if not only or may_command(data, ids):
        return None
    if desk is not None:
        try:
            rec = desk.load(r, data.get("chat_id"), data.get("message_id"))
            if rec and rec.get("state") in desk.OPEN:
                # dropped by the one state change the desk has (desk.move — a record with items is no exception here),
                # and marked: an EDIT of it is never told either (desk.add_edit — the second reader)
                rec["kept_out"] = True
                desk.store(r, desk.move(rec, "dropped", "relay",
                                        "not one of the people the office approved (access → only approved)"))
        except Exception as e:  # noqa: BLE001 — the message is kept out whatever the ledger says (the reader)
            if isinstance(e, OSError) and not str(e).startswith("redis refused"):
                raise                            # a lost socket (the relay's own rule): it reconnects and reads this again
            log("msg %s: kept out, but its desk record was not dropped (%s) — a sweep may hand it on"
                % (data.get("message_id"), str(e)[:160]))
    log("msg %s: kept from the answerer — %s is not one of the people the office approved"
        % (data.get("message_id"), data.get("sender_id")))
    # the desk's own mark for «dropped» (never the ⚡ «taken» the relay set when it recorded the message)
    return {"mark": (desk.MARKS.get("dropped") if desk is not None else "") or "", "note": "", "deliver": False,
            "kept_out": True}            # the relay then neither counts it delivered nor logs it as «a command»


def parse(data: dict):
    """(verb, argument) for a command of the owner's or of a person the office named (azg-401), or None. A message he
    forwarded from someone else commands nothing: its words are the other's (DGO-4353)."""
    if not data or data.get("forwarded_from"):
        return None
    text = (data.get("text") or "").strip()
    s = route.slash(text, os.environ.get("RELAY_BOT_USERNAME") or "") if route is not None else None
    if s and s[0] == "dgo":                      # «/dgo …» from the group's «/» menu (DGO-2861) is «dgo …»
        text = ("dgo " + s[1]).strip()
    m = DGO.match(text)
    if m:
        # the whole command line is the OWNER's (the second reader: `dgo reset --force` wipes the office) — his own
        # account, or his id as the office declares it; a person the office named commands only the words below
        return ("dgo", (m.group("args") or "help").strip()) if owns(data) else None
    text = (route.MARKS.sub("", text) if route is not None else text).strip()      # a line copied from our own list
    if not text or not may_command(data):
        return None
    if s and s[0] == route.MODEL:                # «/model [name]» (DGO-2861, msg 3242): the group's own model
        return "model", s[1]
    every = EVERY.search(text) if route is not None else None      # «… לכל השיחות»: the running sessions too (DGO-3976)
    core = text[:every.start()] if every else text
    m = SET_EFFORT.match(core)
    # a level's word or nothing after «מאמץ»: «קבע מאמץ משותף», «set effort estimates for all» are his message
    if m and route is not None and (not m.group("name") or route.efforts.known(m.group("name"))):
        return "effort_all" if every and m.group("name") else "effort", m.group("name")
    m = SET_MODEL.match(core)
    if every and m and not a_model(m.group("name")):              # «קבע מודל חדש לכולם», «set model access for all»: read
        every, m = None, SET_MODEL.match(text)                    # whole, as before «לכל השיחות» was a word here
    if m and route is not None and (len(m.group("name").split()) < 2 or m.group("name") == "דיפ סיק"  # @i18n-ok
                                    or route.split_pick(m.group("name"), route._CACHE["doc"])[1]
                                    or bare_model(m.group("name"))):     # …or a provider not connected: told so
        # «הגדר מודל <שם>» / «set model <name>» (msg 4613): the same; two words only when one is a provider
        # (DGO-3908) — «הגדר מודל חדש לשרת» stays his plain message, as before
        return "model_all" if every and m.group("name") else "model", m.group("name")
    m = SET_PROVIDER.match(text)
    if m and model_word(m.group("name")):        # «הגדר ספק אופוס» (msg 5961): the same, for a model's name only
        return "model", m.group("name")
    m = SET_MODEL_PROVIDER.match(text)
    if m and route is not None and model_word(m.group("model")):   # «הגדר ספק אופוס claude-platform» (DGO-3908)
        return "provider", "%s %s" % (m.group("model"), m.group("prov"))
    m = SET_BARE.match(core)
    if m and not data.get("reply_to") and bare_model(m.group("name")):      # «הגדר אופוס אנטרופיק» (msg 6690)
        return "model_all" if every else "model", m.group("name")
    m = PROVIDERS_OF.match(text)
    if m and route is not None and route.said_model(m.group("name").strip("«»\""), route._CACHE["doc"]):
        # «ספקים אופוס» (msg 6690)
        return "providers", m.group("name").strip("«»\"")
    m = MODELS.match(text)
    if m and route is not None and not m.group("name"):           # «מודלים» alone: every model by its provider (DGO-3908)
        return "model", ""
    if m and route is not None and route.provider_called(m.group("name"), route._CACHE["doc"]):      # «מודלים אנטרופיק»
        return "models_of", m.group("name").strip("«»\"")
    if (HELP.match(text) or (s and s[0] == "help" and not s[1])) and route is not None:   # «עזרה» (DGO-3908)
        return "model", "\x00help"
    m = TASK.match(text)
    if m:
        return "task", m.group("words").strip()
    reply = bool(data.get("reply_to"))
    if STATUS.match(text) and not reply:
        return "status", ""
    m = BAN.match(text)
    if m:
        ip = (m.group("ip") or "").strip().rstrip(".!")
        if ip and not is_ip(ip):
            return None
        if ip or reply:
            return "ban", ip
    return None


#: The commands whose words, from someone who may not command, are answered in ONE line (DGO-3869): who gives commands
#: in this group, and where a person is added — never plain words to a model, which can only pretend it set the model or
#: opened the item (Examplex, 2026-12-20: «הגדר מודל גמיני» went to a Claude door that refused it for ten minutes, and
#: nothing told him the command was not heard). «מצב» only alone: «מה המצב?» from a member is a greeting, the
#: answerer's as before; «קדימה» is «go ahead» in any talk and «חסום» a word of one; the `dgo …` line is the owner's.
REFUSED = ("model", "model_all", "models_of", "providers", "effort", "effort_all", "task", "status")
BARE_STATUS = re.compile(r"^\s*מצב\s*[?!.]*\s*$")  # @i18n-ok — the command word alone (STATUS)
PERSON_ID = re.compile(r"[0-9]{3,20}")            # a person's Telegram id (server.PERSON): a group or channel is nobody


def refused(data: dict):
    """The verb («model», «task», «status») of a message shaped like one of REFUSED's commands from a person who may not
    command, or None — for a command, a message of anyone who may (parse), one with no person's id, and words."""
    if not data or data.get("out") or not PERSON_ID.fullmatch(str(data.get("sender_id") or "")):
        return None
    cmd = parse(dict(data, out=True))            # what it would be from someone who may: the same words, one parser
    if not cmd or cmd[0] not in REFUSED:
        return None
    if cmd[0] == "status" and not BARE_STATUS.match(data.get("text") or ""):
        return None
    return None if may_command(data) else cmd[0]


def refusal_line() -> str:
    """refused's one line, in the DGO's language: who gives commands in this group — the office's owner (his account,
    where the group is heard through it, or GROUP_OWNER_IDS), the herd's owner, the people «ניהול גישה» named, by their
    names — and the screen's address, where a person is added."""
    w = language.words(WORDS)
    access()                                     # read now: a person added a moment ago is named
    owners = {x.strip() for x in os.environ.get("GROUP_OWNER_IDS", "").split(",") if x.strip()}
    who, names, unnamed, named = [], [], 0, set()
    if owners or os.environ.get("RELAY_SOURCE") != "bot":
        who.append(w["who_owner"])
    for p in _ACCESS["people"]:
        parts = p.split(None, 1)
        if not parts:
            continue
        named.add(parts[0])
        if len(parts) > 1 and parts[1].strip():
            names.append(parts[1].strip())
        else:
            unnamed += 1
    if set(herd_owners()) - owners - named:      # the herd's owner, unless he is named already
        who.append(w["who_herd"])
    who += names
    if unnamed:
        who.append(language.counted(unnamed, w["who_more"]))
    office = (os.environ.get("DGO_OFFICE_ID") or "").strip().lower()
    link = "%s/go/azaria-group%s/access" % (CONSOLE, "." + office if office else "")
    return w["refused"] % (", ".join(who), link) if who else w["refused_none"] % link


def routed(data: dict, ctx=None, door=None):
    """(name, words) when the message starts with «@<name>» that is not the bot's own (route.parse), else None. With
    `ctx` (the relay's «addressed» mode), only a name a connected provider answers to: a person's @mention at the start
    is not said to her, and is not taken like a command. A «/name» (the group's «/» menu, DGO-2861) is ALWAYS only a
    name a connected provider answers to (`door`, else ctx's): «/ask …», «/help», «/tmp is full» stay what they were —
    the answerer's — never a public «no such provider» line (the second reader). The one exception is a name that can
    only mean a model (route.a_model: «/gemini», «היי ג'מיני»): nothing routing it now is said to him with NO_SWITCH,
    never given to the answerer in silence (msg 4613)."""
    if route is None or not data:
        return None
    text, bot = data.get("text") or "", os.environ.get("RELAY_BOT_USERNAME") or ""
    hit = None if data.get("forwarded_from") else route.parse(text, bot)      # another's «@name» is no choice of his
    if hit is None:
        return replied(data, ctx) or chosen(data, ctx)
    if ctx is not None or route.slash(text, bot):
        door = door or getattr(ctx, "door", None)
        if door is not None and route.known(hit[0], door):
            return hit
        # a model he named that nothing routes now («/gemini …», «היי ג'מיני …») is still his route: _route tells him so
        # and no other model takes it (msg 4613) — never the answerer's in silence
        return hit if door is not None and getattr(route, "a_model", None) and route.a_model(hit[0]) else None
    return hit


def replied(data: dict, ctx):
    """(«provider/model», his words) when a message with no «@<name>» replies to one a model's session answered — THE
    OWNER'S RULE (msg 2994, DGO-2778): «אם מגיבים על הודעה אז זה תמיד ממשיך מהסשן של אותה הודעה», with «@» or without
    (msg 3025); route.continues then finds that session by the same label. None for anything else: no `ctx`, no reply,
    a command of his («מצב», «משימה»… keep their meaning), a message no session answered, or a model no longer connected
    (the message is then the answerer's, as before)."""
    name = replied_name(data, ctx)
    if not name or not route.usable(name, ctx.door):    # a dropped provider: the answerer (DGO-3119)
        return None
    return name, (data.get("text") or "").strip()


def replied_name(data: dict, ctx) -> str:
    """replied's model name by all its rules but whether its provider is on the route; "" for anything else."""
    if route is None or not data or ctx is None or not data.get("reply_to") or parse(data) is not None \
            or refused(data) is not None:        # a command's words, refused: the line, never a session (DGO-3869)
        return ""
    if route.parse(data.get("text") or "", os.environ.get("RELAY_BOT_USERNAME") or "") is not None:
        return ""
    if getattr(ctx, "door", None) is None:
        return ""
    pair = route.session_of(ctx, data.get("chat_id"), data.get("reply_to"))
    return str(pair[1]) if pair and pair[1] else ""


def chosen(data: dict, ctx):
    """(the group's model, his words) for a plain message in a chat whose model was chosen («/model <name>», DGO-2861,
    msg 3242): routed as if it began «/<name>». None for anything else, which keeps its own rule: no `ctx`; a command
    («מצב», «/model», «dgo …»); a message said to her — opening with «עזריה», or with «@», «＠» or «/» (a route, the
    bot's own name, «/ask»); a recording with no words (route.HEARD); a name no longer connected; nothing said; and
    the relay's «addressed» mode, where only a message said to her is anyone's (relay_group.addressed). A reply to
    the bot's message is this model's too (DGO-3498): a session's message is replied's (asked first, msg 2994), and
    one with no session of its own must not fall to the answerer in silence."""
    name = chosen_name(data, ctx)
    if not name or not route.usable(name, ctx.door):     # a provider that refused the office: the answerer (DGO-3119)
        return None
    return name, (data.get("text") or "").strip()


def chosen_name(data: dict, ctx) -> str:
    """chosen's group model name by all its rules but whether its provider is on the route; "" for anything else."""
    if route is None or not data or ctx is None or getattr(ctx, "door", None) is None:
        return ""
    if (os.environ.get("RELAY_MODE") or "all") != "all":
        return ""
    text = (data.get("text") or "").strip()
    media = data.get("media") if isinstance(data.get("media"), dict) else {}
    if text:
        if text.startswith(("@", "＠", "/")) or text.split(None, 1)[0].rstrip(",:!?.") == route.ANSWERER:
            return ""
    elif not media or media.get("kind") in route.HEARD:
        return ""
    if parse(data) is not None or refused(data) is not None:     # …or a command's words, refused (DGO-3869)
        return ""
    kept = route.kept_model()
    if kept is None or kept == route.OFF_KEPT:          # not read, or «/model off»: the answerer, as before
        return ""
    if kept:                                            # the name he chose: every plain message, as it always was
        # a reply to the bot's own message goes to the group's chosen model too (DGO-3498): a session's message is
        # `replied`'s and was asked first; one whose session was not recorded (a say-group message before its session
        # was known, a report) must never fall to the answerer in silence — the group asked for a model, not for her
        return kept
    # THE DEFAULT (route.DEFAULT_MODEL, msg 4031) takes what his rule names and nothing more: HIS new message, in words
    # or a photo. A reply goes on with whoever owns what it replies to — a route's session (replied, asked first) or
    # else the answerer, never a stranger session (the second reader: a reply to his own message the answerer took, to
    # a report the desk never heard); a recording, a file, a sticker or a place stay the answerer's (voice.py
    # transcribes a recording even sent as a file, with a caption or not); a member's message, and one that names her
    # anywhere («@Bot» mid-text, relay_group.addressed), are hers.
    if data.get("reply_to") or not owns(data) or (media and media.get("kind") != "photo"):
        return ""
    bot = os.environ.get("RELAY_BOT_USERNAME") or ""
    if bot and ("@" + bot.lstrip("@")).lower() in text.lower():
        return ""
    return route.DEFAULT_MODEL


def to_the_bot(data: dict, ctx) -> bool:
    """Does the message reply to one of the bot's own (its sender as the desk remembered it — relay_group.addressed's
    test)? A desk that cannot say counts as yes: the message is then the answerer's, as it was before «/model»."""
    r = None
    try:
        r = ctx.redis_fn()
        q = (desk.recall(r, data.get("chat_id"), data.get("reply_to")) or {}) if desk is not None else {}
        return (q.get("sender") or "") in getattr(ctx, "bot_names", ())
    except Exception as e:                       # noqa: BLE001
        log("msg %s: the message it replies to was not looked up (%s)" % (data.get("message_id"), str(e)[:120]))
        return True
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:                    # noqa: BLE001
                pass


# ── the ledger, best effort ───────────────────────────────────────────────────────────────────────────────────
def answered(r, data) -> list:
    """The bot's answers the desk holds for this message ([] when none, or when the desk cannot say)."""
    if desk is None:
        return []
    try:
        return desk.answers_of(r, data.get("chat_id"), data.get("message_id"))
    except Exception as e:                       # noqa: BLE001
        if lost(e):
            raise
        return []


def ledger(r, what: str, fn):
    """One write of the desk's: done, or logged — a full redis costs the record, never the command's answer. A lost
    connection is raised, so the loop reconnects (the main loop's) or the thread gives up its own."""
    if desk is None:
        return None
    try:
        return fn()
    except Exception as e:                       # noqa: BLE001
        if lost(e):
            raise
        log("the desk did not take %s (%s)" % (what, str(e)[:160]))
        return None


def lease(r, data) -> bool:
    """True when this run may do the table command: no answer on the desk, and no other run of it in the last
    LEASE_TTL seconds. A redis that refuses the write lets it run (once is worth more than never)."""
    if answered(r, data):
        return False
    try:
        return r.cmd("SET", LEASE % (data.get("chat_id"), data.get("message_id")), str(int(time.time())),
                     "NX", "EX", LEASE_TTL) == "OK"
    except Exception as e:                       # noqa: BLE001
        if lost(e):
            raise
        log("msg %s: the lease was not written (%s) — the command runs" % (data.get("message_id"), str(e)[:120]))
        return True


# ── the small things every command needs ──────────────────────────────────────────────────────────────────────
def http_json(url: str, body=None, headers=None, timeout: float = 20, method: str = None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method or ("POST" if data is not None else "GET"),
                                 headers=dict({"content-type": "application/json; charset=utf-8"}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


def vault_secret(instance: str) -> dict:
    got = http_json("%s/api/instances/%s/secret" % (VAULT, urllib.parse.quote(instance)), timeout=15)
    return (got or {}).get("secret") or {}


def local_time(ts: float) -> str:
    """HH:MM where the owner is (Asia/Jerusalem), the zone database's when the image has one."""
    try:
        from zoneinfo import ZoneInfo
        import datetime
        return datetime.datetime.fromtimestamp(ts, ZoneInfo(os.environ.get("GROUP_TZ", "Asia/Jerusalem"))).strftime("%H:%M")
    except Exception:                            # noqa: BLE001 — no zone data in a slim image: Israel's winter time
        return time.strftime("%H:%M", time.gmtime(ts + 2 * 3600))


HEBREW = re.compile(r"[֐-׿]")
STRONG = re.compile(r"[A-Za-z֐-׿]")
FENCE_LINE = re.compile(r"^\s*```")
# an isolate (LRI/RLI/FSI … PDI) does not set its paragraph's direction (Unicode bidi): its letters are not the first
ISOLATE = re.compile("[⁦⁧⁨][^⁩]*⁩")


def rtl_lines(text: str) -> str:
    """A Hebrew line that OPENS with a Latin word gets an RLM before it. Telegram sets each PARAGRAPH's direction by its
    first strong letter, and the route put one RLM before the whole reply only: a later paragraph that opened with a
    commit, an item or a model («8cb98dc55 — הקו…») read left-to-right — 8 of 296 Hebrew answers (the owner's 4519;
    Shabbat queue A9). Only that line is marked: a line that opens in Hebrew is right-to-left already, a line with no
    Hebrew (a command a person copies, a URL) stays left-to-right as it should, a line already marked — either way: an
    English DGO's own line opens with LRM (WORDS) — and a line inside a ``` block are left as written."""
    out, code = [], False
    for line in text.split("\n"):
        if FENCE_LINE.match(line):
            code = not code
            out.append(line)
            continue
        first = STRONG.search(ISOLATE.sub("", line))
        latin_first = bool(first) and not HEBREW.match(first.group(0))
        mark = not code and latin_first and HEBREW.search(line) and not line.startswith((RLM, LRM))
        out.append(RLM + line if mark else line)
    return "\n".join(out)


def clean(text: str, rtl: bool = True) -> str:
    """The reply with every internal address masked in place (say_group's own patterns) — the line still goes out —
    and without emoji: the owner, 2026-12-10 00:41, «אסור להשתמש באימוגים בשום מקום». test_no_emoji said every reply
    passes here, yet the route's ⚠️ lines and the commands' 📌/📸 (older than his rule) went out (DGO-3244, A5).
    And a Hebrew line that opens in Latin right-to-left (rtl_lines) — not for command output shown as written (rtl=False)."""
    if say_group is not None:
        for pattern, _what in say_group.INTERNAL:
            text = pattern.sub(language.words(WORDS)["internal"], text)
        text = say_group.no_emoji(text)
    return rtl_lines(text) if rtl else text


def never_left(e) -> bool:
    """Did this failed send surely never reach the group? urllib wraps in URLError only what breaks while the request is
    being SENT (reports._send's rule), and a 429 is Telegram turning it away unread: both may be sent again. Any other
    HTTP answer is a refusal, a 5xx or an answer that broke while it was read may be in the group already."""
    return e.code == 429 if isinstance(e, urllib.error.HTTPError) else isinstance(e, urllib.error.URLError)


class Bot:
    """The bot's own voice: replies in the group, and the marks. The token from the vault, in memory, re-read hourly."""

    AGAIN_S = 2.0                            # a reply that never left goes once more after this: one reset is no outage
    buttons = True                           # `reply` takes rows of buttons (taps.offer asks)

    def __init__(self, token_fn):
        self.token_fn, self.tok, self.at = token_fn, "", 0.0
        self.last = threading.local()        # how the last reply of THIS thread failed (unreached)

    def token(self) -> str:
        """The bot's token. One held for an hour still answers at once and is read again beside the call: a vault that
        stands still must not stop a reply the held token can send (DGO-2907, msg 9315)."""
        if not self.tok:
            self.tok, self.at = self.token_fn(), time.time()
        elif time.time() - self.at > 3600:
            self.at = time.time() - 3540                 # tried again in a minute unless this read succeeds
            try:
                threading.Thread(target=self._renew, daemon=True, name="bot-token-renew").start()
            except RuntimeError as e:                    # no thread to be had: the held token still answers
                log("the bot's token was not read again (%s)" % e)
        return self.tok

    def _renew(self) -> None:
        try:
            tok = self.token_fn()
        except Exception as e:  # noqa: BLE001 — the held one stands
            log("the bot's token was not read again, the one held stands (%s)" % str(e).replace(self.tok, "***")[:120])
            return
        self.tok, self.at = tok, time.time()             # "" too: a bot taken out of the vault stops speaking

    def unreached(self) -> bool:
        """Did this thread's last reply surely never reach the group (never_left)? The route then waits for the network
        and sends it again (route.once_back, DGO-4017)."""
        return bool(getattr(self.last, "unreached", False))

    def _send(self, message_id, body: dict):
        """sendMessage → Telegram's answer, or None: said in the log without the token, and kept for `unreached`."""
        for more in (True, False):
            self.last.unreached, began = False, time.monotonic()
            try:
                return http_json("%s/bot%s/sendMessage" % (BOT_API, self.token()), body, timeout=30)
            except Exception as e:           # noqa: BLE001 — said without the token
                self.last.unreached = never_left(e)
                log("msg %s: the reply was not sent (%s)" % (message_id, str(e).replace(self.tok or "\0", "***")[:160]))
                if more and isinstance(e, urllib.error.HTTPError) and e.code == 401:
                    self.tok = ""                # replaced since it was read: Telegram took nothing, the vault says the new one
                    continue
                if not (more and self.last.unreached) or isinstance(e, urllib.error.HTTPError) \
                        or time.monotonic() - began > 5:
                    return None
                time.sleep(self.AGAIN_S)

    def reply(self, chat_id, message_id, text: str, keys=None):
        """The message id of the reply, or None. Internal addresses are masked first (clean). `keys`: the rows of buttons
        under it (taps.py).
        A ``` block goes out as ONE `pre` entity and a `**line**` bold (say_group.phone_text), the way the
        say-group CLI already sends — the route's answer used to skip it, so the fences arrived literally (msg 4900)."""
        text = clean(text)[:4000]
        entities = []
        if say_group is not None:
            try:
                text, entities = say_group.phone_text(text)
            except Exception:                # noqa: BLE001 — formatting must never stop the reply
                entities = []
        body = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True,
                "reply_parameters": {"message_id": int(message_id), "allow_sending_without_reply": True}}
        if entities:
            body["entities"] = entities
        if keys:
            body["reply_markup"] = {"inline_keyboard": keys}
        got = self._send(message_id, body)
        if got is None:
            return None
        res = got.get("result") if isinstance(got, dict) else None
        res = res if isinstance(res, dict) else {}
        if os.environ.get("RELAY_SOURCE") == "bot":
            # heard through the bot, which never hears itself: the reply goes on the stream, so the relay remembers it
            # as the bot's (a person's reply to it is then «addressed», as with the account — the second reader)
            try:
                import botsource
                why = botsource.echo(res, chat_id)
            except Exception as e:               # noqa: BLE001 — the reply was sent; only its echo is missing
                why = str(e)[:160]
            if why:
                log("msg %s: the reply was sent, not put on the group's stream (%s)" % (message_id, why))
        return res.get("message_id")

    def reply_pre(self, chat_id, message_id, head: str, body: str):
        """A reply whose `body` is shown as written — monospace, its columns kept (a command's output) — under one line
        `head`. Both masked first (clean), the body cut to what one message holds. The message id, or None."""
        u16 = lambda s: len(s.encode("utf-16-le")) // 2  # noqa: E731 — Telegram counts in UTF-16 units
        head = clean(head)[:200]
        body = SECRET_LINK.sub(language.words(WORDS)["secret_link"], clean(body, rtl=False))   # output shown as written
        room = 3900 - u16(head)
        if u16(body) > room:
            kept = body
            while kept and u16(kept) > room - 40:
                kept = kept[:max(1, len(kept) * 9 // 10)]
            kept = kept.rsplit("\n", 1)[0] or kept
            body = kept + "\n… (%d more lines)" % body[len(kept):].count("\n")
        req = {"chat_id": chat_id, "text": head + "\n" + body, "disable_web_page_preview": True,
               "entities": [{"type": "pre", "offset": u16(head) + 1, "length": u16(body)}],
               "reply_parameters": {"message_id": int(message_id), "allow_sending_without_reply": True}}
        got = self._send(message_id, req)
        if got is None:
            return None
        res = got.get("result") if isinstance(got, dict) else None
        res = res if isinstance(res, dict) else {}
        if os.environ.get("RELAY_SOURCE") == "bot":
            try:
                import botsource
                why = botsource.echo(res, chat_id)
            except Exception as e:               # noqa: BLE001 — the reply was sent; only its echo is missing
                why = str(e)[:160]
            if why:
                log("msg %s: the reply was sent, not put on the group's stream (%s)" % (message_id, why))
        return res.get("message_id")

    # No edit and no delete here: what the bot sent in the group stays as it was sent (the owner, msg 3844: «תבטל לגמרי
    # את כל העניין של עריכת ההודעה בקבוצה פה», DGO-3143). What follows is a new message (route.post).

    def mark(self, chat_id, message_id, emoji: str) -> None:
        """The desk's mark on his message (desk.MARKS) — a courtesy: a failure is logged, never raised."""
        if desk is None or not emoji:
            return
        try:
            desk.set_mark(self.token(), chat_id, message_id, emoji)
        except Exception as e:                   # noqa: BLE001
            log("msg %s: not marked %s (%s)" % (message_id, emoji, str(e).replace(self.tok or "\0", "***")[:80]))


# ── «משימה: …» — a work item, at once ─────────────────────────────────────────────────────────────────────────
class LookupUnanswered(RuntimeError):
    """Plane did not answer whether the message already has its item — nobody may say «there is none»."""


def _when(stamp) -> float:
    """A Plane time (`2026-12-02T19:15:17.05+02:00`) as seconds; one that cannot be read sorts last."""
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return float("inf")


class Plane:
    """Plane's API on the office that runs it, with the office's own key — the one `dgo project-pln` uses."""

    def __init__(self):
        self.key, self.pid, self.ident = "", "", ""
        self.base = "%s/api/v1/workspaces/%s" % (PLANE, PLANE_WS)
        self.pause = time.sleep

    def call(self, path: str, body=None, timeout: float = 20):
        # the office's key is shared (dgo project-pln, the control centre's feed) and Plane allows it 60 requests a
        # minute: a 429 waits what Plane says (at most 10 s) and asks again, twice; a 401 reads the key again, once
        for attempt in range(3):
            if not self.key:
                self.key = str(vault_secret("plane_local_api_token-local").get("token") or "").strip()
                if not self.key:
                    raise RuntimeError("the vault holds no plane_local_api_token-local")
            try:
                return http_json(self.base + path, body, headers={"X-API-Key": self.key}, timeout=timeout)
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    self.key = ""
                    continue
                if e.code != 429 or attempt == 2:
                    raise
                try:
                    wait = min(10.0, float(e.headers.get("Retry-After") or 5))
                except (TypeError, ValueError):
                    wait = 5.0
                time.sleep(wait)
        raise RuntimeError("Plane did not answer")

    def project(self) -> str:
        """The project the group files in, where the office files its work (DGO-3822): GROUP_PLANE_PROJECT when the
        office names one; else DGO, where the workspace has it (the company's own offices); else the workspace's first
        project, the one the office opened first (project-pln's bootstrap gives every office its own). Examplen's office has
        no DGO: its door fault was «not filed in full (no Plane project DGO)» (2026-12-19 23:30:56Z), and its work is
        in GEN. Its identifier is `ident`, the prefix of every ref said (ref)."""
        if not self.pid:
            got = self.call("/projects/")
            rows = [p for p in (got.get("results", got) if isinstance(got, dict) else got) or []
                    if isinstance(p, dict) and p.get("id")]
            hit = next((p for p in rows if p.get("identifier") == PROJECT), None)
            # the oldest only out of the whole list: a page of it may lack DGO and its true oldest (Plane pages its
            # answer; the HP's 20 projects are one page, `next_page_results` false), and never a guess from a part
            whole = not (isinstance(got, dict) and got.get("next_page_results"))
            if hit is None and not PROJECT_DECLARED and rows and whole:
                hit = min(rows, key=lambda p: _when(p.get("created_at")))
            if hit is None:
                raise RuntimeError("no Plane project %s" % PROJECT)
            self.pid, self.ident = hit["id"], str(hit.get("identifier") or PROJECT)
        return self.pid

    def find(self, ext: str, source: str = "telegram"):
        """The item that carries this identity, or None (Plane answers the one item, or 404)."""
        try:
            got = self.call("/projects/%s/issues/?external_source=%s&external_id=%s"
                            % (self.project(), urllib.parse.quote(source), urllib.parse.quote(ext)))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        rows = got.get("results") if isinstance(got, dict) and "results" in got else (
            [got] if isinstance(got, dict) and got.get("id") else got)
        return next((i for i in rows or [] if isinstance(i, dict) and i.get("external_id") == ext), None)

    def item_for(self, chat_id, message_id, title: str, body_html: str) -> tuple:
        """(the item, made_now): the item this message already has, or a new one. Never two items for one message: a
        POST that timed out or failed may have been stored, so it is looked up again before anything else is said
        (plan.py does the same, the reason in its own words)."""
        ext = "%s:%s" % (chat_id, message_id)
        hit = self.find(ext)
        if hit:
            return hit, False
        try:
            made = self.call("/projects/%s/issues/" % self.project(),
                             {"name": title, "description_html": body_html, "priority": "medium",
                              "external_source": "telegram", "external_id": ext}, timeout=30)
            return made, True
        except Exception as e:                   # noqa: BLE001 — stored or not, Plane is asked before we say a word
            self.pause(5)                        # a create that timed out may still be committing
            try:
                hit = self.find(ext)
            except Exception as e2:              # noqa: BLE001
                raise LookupUnanswered("the create failed (%s) and the lookup did not answer either (%s)"
                                       % (str(e)[:80], str(e2)[:80]))
            if hit:
                return hit, True
            raise

    def link(self, item: dict) -> str:
        return "%s/#/m/%s/%s/projects/%s/issues/%s" % (CONSOLE, PLANE_MODULE, PLANE_WS, self.project(), item.get("id"))


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def task_title(words: str) -> str:
    first = " ".join((words.strip().splitlines() or [""])[0].split())
    return first if len(first) <= TITLE_MAX else first[:TITLE_MAX - 1] + "…"


def task_body(words: str, data: dict, at: str) -> str:
    paras = "".join("<p>%s</p>" % esc(p.strip()) for p in words.strip().splitlines() if p.strip())
    # the group the message came from, as the stream names it — never one office's group written in the code (azg-203)
    w = language.words(WORDS)
    src = w["task_src"] % (
        esc(str(data.get("chat") or data.get("chat_id") or "")), data.get("message_id"),
        esc(str(data.get("sender") or "")), at[:16].replace("T", " "))
    if data.get("media"):
        src += w["task_file"]
    return paras + "<p>%s</p>" % src


# ── the context the relay hands in ────────────────────────────────────────────────────────────────────────────
class Context:
    """What a command needs from the relay: a NEW redis connection for a thread (the relay's own socket is the
    loop's alone), the door to the answerer, the bot, and the agents' sessions."""

    def __init__(self, redis_fn, deliver, bot, sessions_fn=None, plane=None, pause=time.sleep, door=None, notify=None,
                 door_events=None, cli=None, bot_names=()):
        self.redis_fn, self.deliver, self.bot = redis_fn, deliver, bot
        # the senders that are the bot itself (relay_group's): a reply to one of its messages is said to her (chosen)
        self.bot_names = set(bot_names)
        # argv -> {code, out, ms, timed_out}: `./dgo <argv>` in the office (the Claude door's /v1/exec, DGO-2858)
        self.cli = cli
        self.sessions_fn = sessions_fn or (lambda: [])
        # (method, path, body) -> the agent door's JSON answer: a «@provider» route opens its own session there (route.py)
        self.door = door
        # path -> the door's live events (SSE, read line by line): the route shows its model's words as they come
        self.door_events = door_events
        # (source_id, title, body, level) -> a notice on the office's board (relay_group.notify)
        self.notify = notify
        self.plane = plane or Plane()
        self.pause = pause

    def hand_over(self, text: str, msg) -> bool:
        """The message to the answerer, tried again for minutes (a send in flight, a door restarting). False when it
        never went: the request stays open on the desk, and the sweep brings it back."""
        for wait in HAND_OVER:
            if wait:
                self.pause(wait)
            try:
                self.deliver(text)
                return True
            except Exception as e:               # noqa: BLE001
                log("msg %s: not handed to the answerer yet (%s)" % (msg, str(e)[:120]))
        log("msg %s: never handed to the answerer — the desk's sweep brings it back" % msg)
        return False


def _record(r, data):
    return ledger(r, "the record", lambda: desk.load(r, data.get("chat_id"), data.get("message_id")))


def _move(r, data, ctx, verb: str, fn, mark: str) -> bool:
    """A record's move (take, drop) stored and marked — best effort. True when it moved."""
    rec = _record(r, data)
    if not rec or rec.get("state") not in desk.OPEN:
        return False
    try:
        fn(rec)
    except ValueError as e:                      # the record's own rule refused it (desk.py): said, not raised
        log("msg %s: %s refused by the desk (%s)" % (data.get("message_id"), verb, e))
        return False
    ledger(r, verb, lambda: desk.store(r, rec))
    ctx.bot.mark(data.get("chat_id"), data.get("message_id"), mark)
    return True


def do_task(r, ev, words: str, ctx) -> dict:
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    title, w = task_title(words), language.words(WORDS)
    try:
        item, new = ctx.plane.item_for(chat, msg, title, task_body(words, data, str(ev.get("at") or "")))
    except Exception as e:                       # noqa: BLE001 — said to him and to the answerer, never swallowed
        why = str(e)[:160]
        # @i18n-ok: «משימה» is the command word he typed (TASK), quoted in the log and in the answerer's note
        log("msg %s: «משימה» — no item (%s)" % (msg, why))
        before = answered(r, data)
        sent = None if before else ctx.bot.reply(chat, msg, w["mark"] + w["no_item"])
        if sent:
            ledger(r, "the answer", lambda: desk.add_answer(r, chat, msg, sent))
        told = ("he already has an answer to this message" if before else
                "he was told Plane did not answer (msg %s)" % sent if sent else "he was NOT told — tell him")
        # what is KNOWN: Plane answered «no such item» only when the lookups themselves answered
        known = isinstance(e, urllib.error.HTTPError) and not isinstance(e, LookupUnanswered)
        # @i18n-ok: «משימה» is the command word he typed (TASK)
        return {"mark": "", "note": "commands: «משימה» — the relay made no item (%s). %s Then open ONE (`./dgo "
                                    "project-pln report`) and `desk take %s DGO-…`; %s." % (
                                        why, "Plane says it holds none for this message." if known else
                                        "Plane did not answer whether this message already has one: look first — the "
                                        "relay writes «%s» in the item's description." % (w["task_ref"] % msg),
                                        msg, told)}
    ref = "%s-%s" % (getattr(ctx.plane, "ident", "") or PROJECT, item.get("sequence_id"))   # where it was filed (DGO-3822)
    sent = None
    if not answered(r, data):                    # a replay of a message already answered says nothing again
        sent = ctx.bot.reply(chat, msg, w["mark"] + "📌 %s · %s\n%s" % (ref, title, ctx.plane.link(item)))
        if sent:
            ledger(r, "the answer", lambda: desk.add_answer(r, chat, msg, sent))
    _move(r, data, ctx, "take", lambda rec: desk.take(rec, [ref], by="commands"), desk.MARKS["working"])
    # @i18n-ok: «משימה» is the command word he typed (TASK)
    log("msg %s: «משימה» → %s (%s)%s" % (msg, ref, "new" if new else "it already had it",
                                          "" if sent else ", no reply sent now"))
    # `<path>` is where the file is SAVED, and the command prints it (msg 3360: the order is never guessed):
    file_note = (" His message came with a file: `./dgo telegram media %s %s <path>` saves it to <path> and prints "
                 "where it went, then `./dgo project-pln tasks attach %s <path>`." % (chat, msg, ref)
                 ) if data.get("media") else ""
    told = ("answered him with its link (msg %s)" % sent) if sent else (
        "he already has an answer to this message" if answered(r, data) else "the reply did NOT go out — tell him DGO-n")
    # @i18n-ok: «משימה» is the command word he typed (TASK)
    return {"mark": desk.MARKS["working"], "note": "commands: the relay ALREADY has %s for this «משימה» and %s. Do not open another item. "
                                 "It is a request of his like any other: do the work, or put a worker on it "
                                 "(DESK.md).%s" % (ref, told, file_note)}


# ── «מצב» — the table ─────────────────────────────────────────────────────────────────────────────────────────
def snapshot_lines() -> tuple:
    """(the dashboard's table — apps/dashboard/snapshot.py — or one line saying why there is none, the owner's offset
    from UTC as the dashboard measured it, or None)."""
    w = language.words(WORDS)
    try:
        got = http_json(DASHBOARD + "/api/snapshot", timeout=SNAPSHOT_TIMEOUT)
        off = got.get("tz_offset")
        return ([str(x) for x in got.get("lines") or []] or [w["centre_empty"]],
                off if isinstance(off, int) else None)
    except Exception as e:                       # noqa: BLE001
        if not_on_this_network(e):
            return [w["centre_none"]], None
        return [w["centre_down"] % str(e)[:120]], None


def not_on_this_network(e: Exception) -> bool:
    """The default control centre's name does not resolve on this office's network: no dashboard runs here (not
    installed, or stopped) — a fact the card says in words, never a raw «[Errno -3] Try again» (DGO-2026). An address
    the office named that does not resolve stays an error, printed as it came."""
    return (not DASHBOARD_NAMED and isinstance(e, urllib.error.URLError)
            and isinstance(getattr(e, "reason", None), socket.gaierror))


def desk_line(r, t: float, this) -> str:
    """His open requests, without the message being answered now."""
    if desk is None:
        return ""
    recs = [x for x in ledger(r, "the open requests", lambda: desk.all_records(r)) or []
            if x.get("state") in desk.OPEN and str(x.get("message_id")) != str(this)]
    w = language.words(WORDS)
    if not recs:
        return w["desk_none"]
    old = min(recs, key=lambda x: desk.parse_at(x.get("at")))
    unanswered = sum(1 for x in recs if not x.get("answers"))
    return w["desk_open"] % (
        language.counted(len(recs), w["requests"]), w["unanswered"] % unanswered if unanswered else "", old.get("message_id"),
        desk.age(t - desk.parse_at(old.get("at"))))


def sessions_line(rows: list, t: float = None) -> str:
    """The agents of this office: who is working now (by title), and how many worked in the last day."""
    w = language.words(WORDS)
    if rows is None:
        return w["agents_down"]
    t = time.time() if t is None else t
    rows = [s for s in rows if isinstance(s, dict) and not s.get("blank")]
    busy = [s for s in rows if s.get("running") or s.get("queue")
            or str(s.get("state") or "").lower() in ("running", "busy", "working")]
    day = sum(1 for s in rows if desk is not None and t - desk.parse_at(s.get("updated_at") or "") < 86400)
    line = w["agents_busy"] % len(busy)
    if busy:
        line += " — " + " · ".join(" ".join(str(s.get("title") or s.get("id") or "").split())[:45] for s in busy[:4])
    if day:
        line += w["agents_day"] % day
    return line


def table(r, ctx, t: float, this=None) -> str:
    lines, off = snapshot_lines()
    w = language.words(WORDS)
    when = time.strftime("%H:%M", time.gmtime(t + off)) if off is not None else local_time(t)
    out = [w["snapshot_at"] % when] + lines
    try:
        line = desk_line(r, t, this)
    except Exception as e:                       # noqa: BLE001 — the thread's own connection: a line, not the table
        line = w["desk_unread"] % str(e)[:60]
    if line:
        out.append(line)
    try:
        out.append(sessions_line(ctx.sessions_fn(), t))
    except Exception as e:                       # noqa: BLE001
        out.append(w["agents_err"] % str(e)[:80])
    # every LINE in the DGO's direction — an entry's own lines too («   • vps1: …» starts with a Latin name)
    return "\n".join(w["mark"] + line for x in out for line in str(x).split("\n"))


def run_table(ev, line_for_agent: str, ctx) -> None:
    """In its own thread, with its own redis: the table as a reply, and «מצב» is answered (💯). Each part apart: a table
    that cannot be built is still a reply that says why, a desk that refuses costs the record, and one that never went
    out is handed to the answerer, tried for minutes."""
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    t0 = time.time()
    r = None
    try:
        r = ctx.redis_fn()
    except Exception as e:                       # noqa: BLE001 — no redis: the table still goes out, without the desk
        log("msg %s: no redis for the table (%s)" % (msg, str(e)[:120]))
    w = language.words(WORDS)
    text = table(r, ctx, t0, msg) if r is not None else "\n".join(
        w["mark"] + str(x).replace("\n", "\n" + w["open"]) for x in [w["snapshot"]] + snapshot_lines()[0])
    sent = ctx.bot.reply(chat, msg, text)
    # @i18n-ok: «מצב» is the command word he typed (STATUS), quoted in the log, the desk and the note
    log("msg %s: «מצב» → the table in %.1f s (%s)" % (msg, time.time() - t0,  # @i18n-ok
                                                    "msg %s" % sent if sent else "NOT sent"))
    try:
        if r is not None and sent:
            ledger(r, "the answer", lambda: desk.add_answer(r, chat, msg, sent))
            _move(r, data, ctx, "drop", lambda rec: desk.drop(
                rec, "«מצב» — the table, answered by the relay (msg %s)" % sent, by="commands"),  # @i18n-ok
                  desk.MARKS["dropped"])
    except Exception as e:                       # noqa: BLE001 — the thread's connection went: the record waits
        log("msg %s: the desk was not updated (%s)" % (msg, str(e)[:120]))
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:                    # noqa: BLE001
                pass
    if not sent:                                 # a table that never went out is the answerer's to answer
        # @i18n-ok: «מצב» is the command word he typed (STATUS)
        ctx.hand_over(line_for_agent + "\ncommands: «מצב» — the relay's table did NOT go out (see its log). "
                      "Answer him with the state yourself.", msg)


# ── «חסום» — the truth of a ban ───────────────────────────────────────────────────────────────────────────────
def offered_ban(reply_to):
    """(ip, office) of the «חסום» a notice in the group offered — dashboard-group keeps every posted notice that has
    answers by its message id (apps/dashboard/group.py, /data/group.json); office "" is the office that posted it.
    None when the message he answered offered no ban."""
    got = http_json(DASHBOARD + "/data/group.json", timeout=15)
    posted = ((got or {}).get("relay") or {}).get("posted") or {}
    n = posted.get(str(reply_to)) or {}
    for a in n.get("actions") or []:
        if a.get("op") == "security.ban" and (a.get("args") or {}).get("ip"):
            return a["args"]["ip"], n.get("office") or ""
    return None


def security_modes() -> dict:
    """{office: mode} of every security app the dashboard reaches ('' = its own office), from the snapshot."""
    got = http_json(DASHBOARD + "/api/snapshot", timeout=SNAPSHOT_TIMEOUT)
    return {x.get("office") or "": x.get("mode") or "?" for x in ((got.get("parts") or {}).get("security") or [])}


def run_ban(ev, ip: str, line_for_agent: str, ctx) -> None:
    """In its own thread (the snapshot it reads takes up to 25 s): the measured truth as a reply, the request carried
    under DGO-1329, then the message to the answerer."""
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    office = None                                # None: typed by him, no notice says which office saw it
    if not ip and data.get("reply_to"):
        try:
            ip, office = offered_ban(data.get("reply_to")) or ("", None)
        except Exception as e:                   # noqa: BLE001
            log("msg %s: the notice it answers was not read (%s)" % (msg, str(e)[:120]))
    w = language.words(WORDS)
    if not ip:
        sent = ctx.bot.reply(chat, msg, w["mark"] + w["ban_none"])
        # @i18n-ok: «חסום» is the command word he typed (BAN)
        ctx.hand_over(line_for_agent + "\ncommands: «חסום» with no address the relay could find — %s." % (
            "he was told so (msg %s)" % sent if sent else "he was NOT told; tell him"), msg)
        return
    try:
        modes = security_modes()
    except Exception as e:                       # noqa: BLE001
        modes = {}
        log("msg %s: the security modes were not read (%s)" % (msg, str(e)[:120]))
    # the office the notice came from; typed by him, the public one — vps1 is where strangers' addresses arrive
    where = office if office is not None else ("vps1" if "vps1" in modes else next(iter(modes), ""))
    mode = modes.get(where, "")
    name = where or w["this_dgo"]
    if mode == "observe":
        text = w["ban_observe"] % (ltr(ip), ltr(name))
    elif mode == "enforce":
        text = w["ban_enforce"] % (ltr(ip), ltr(name), ltr(name))
    else:
        text = w["ban_unread"] % (ltr(ip), ltr(name))
    sent = ctx.bot.reply(chat, msg, w["mark"] + text)
    # @i18n-ok: «חסום» is the command word he typed (BAN)
    log("msg %s: «חסום %s» at %s (%s) — %s" % (msg, ip, where or "?", mode or "unread",
                                               "answered msg %s" % sent if sent else "NOT answered"))
    r = None
    try:
        r = ctx.redis_fn()
        if sent:
            ledger(r, "the answer", lambda: desk.add_answer(r, chat, msg, sent))
        _move(r, data, ctx, "take", lambda rec: desk.take(rec, ["DGO-1329"], by="commands"), desk.MARKS["working"])
    except Exception as e:                       # noqa: BLE001
        log("msg %s: the desk was not updated (%s)" % (msg, str(e)[:120]))
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:                    # noqa: BLE001
                pass
    # @i18n-ok: «חסום» is the command word he typed (BAN)
    ctx.hand_over(line_for_agent + "\ncommands: «חסום %s» — %s the measured truth (%s at %s) and carries it under "
                  "DGO-1329: a linked office never writes to another office's security, so a real ban is that office's "
                  "own act." % (ip, "the relay answered him (msg %s) with" % sent if sent else "his reply did NOT go out; "
                                "tell him", mode or "mode unread", where or "?"), msg)


def run_dgo(ev, args: str, line_for_agent: str, ctx) -> None:
    """«dgo <words>» (DGO-2858, msg 3130: «אם אני כותב dgo זה אוטומטית ממפה את זה ישירות לשורת פקודה … אני יכול להשתמש בכל
    השורת פקודה מהקבוצה»): `./dgo <words>` in the office, its output as his reply, in its own thread. No model reads it:
    the message is dropped on the desk as answered, and the answerer is not handed it. Quotes group words as a shell
    would; nothing is ever run as a shell."""
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    try:
        argv = shlex.split(args)
    except ValueError:                           # an unclosed quote: the words as they stand
        argv = args.split()
    try:
        if ctx.cli is None:
            raise ConnectionError("this relay has no command line (no Claude door)")
        got = ctx.cli(argv or ["help"]) or {}
        out, code = str(got.get("out") or "").strip(), got.get("code")
        head = "dgo %s · %.1f s%s%s" % (" ".join(argv), (got.get("ms") or 0) / 1000.0,
                                        " · exit %s" % code if code not in (0, None) else "",
                                        " · stopped at the time limit" if got.get("timed_out") else "")
    except Exception as e:                       # noqa: BLE001 — he is told; nothing else waits on it
        head, out = "dgo %s · not run" % " ".join(argv), language.words(WORDS)["cli_down"] % str(e)[:200]
    sent = ctx.bot.reply_pre(chat, msg, head, out or "(no output)")
    log("msg %s: «dgo %s» — %s" % (msg, args[:80], "answered msg %s" % sent if sent else "NOT answered"))
    answered_here(ctx, data, sent, "dgo " + args, line_for_agent)


def answered_here(ctx, data, sent, what: str, line_for_agent: str) -> None:
    """A command the relay answered itself: its reply (`sent`) on the desk and the record dropped as answered — no
    model reads it; or, when the reply did not go out, the message handed to the answerer, who tells him."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    r = None
    try:
        r = ctx.redis_fn()
        if sent:
            ledger(r, "the answer", lambda: desk.add_answer(r, chat, msg, sent))
            _move(r, data, ctx, "drop", lambda rec: desk.drop(rec, "answered by the relay: «%s» → msg %s" % (
                what[:84], sent), by="commands"), desk.MARKS["dropped"])
    except Exception as e:                       # noqa: BLE001
        log("msg %s: the desk was not updated (%s)" % (msg, str(e)[:120]))
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:                    # noqa: BLE001
                pass
    if not sent:                                 # his reply did not go out: the answerer tells him
        ctx.hand_over(line_for_agent + "\ncommands: «%s» ran, but its reply did NOT go out; tell him." % what, msg)


def ask_running(ctx, chat, msg, want: dict) -> str:
    """«… לכל השיחות» (DGO-3976): `want` ({"model", "effort"}) asked for every Claude session that runs now → the line of
    WORDS that says so. run.py does it (apply_once), never this thread: a model on another door starts the relay again,
    and minutes of work would end in the middle, unsaid (the second reader)."""
    try:
        r = ctx.redis_fn()
        for cmd in route.efforts.ask(time.time(), want=want, chat=chat, msg=msg)[1]:
            r.cmd(*cmd)
        return "every_going"
    except Exception as e:                       # noqa: BLE001 — said in a fixed line
        log("msg %s: the running sessions were not asked to change (%s)" % (msg, str(e)[:200]))
        return "every_down"


def tell_running(bot, chat, msg, got: dict):
    """What became of it, below his message: how many changed, and the names of those that did not (the log says why)."""
    w = language.words(WORDS)
    changed, same, failed = got.get("changed") or [], got.get("same") or 0, got.get("failed") or []
    if got.get("error"):
        text = w["every_down"]
    elif not (changed or same or failed):
        text = w["every_none"]
    else:
        text = w["every_done"] % (len(changed), same)
        if failed:
            text += "\n" + w["every_failed"] % ", ".join("«%s»" % t for t in failed[:10])
    sent = bot.reply(chat, msg, "\n".join(w["open"] + line for line in text.split("\n")))
    log("msg %s: the running sessions — %s" % (msg, "answered msg %s" % sent if sent else "NOT answered"))


def run_effort(ev, arg: str, line_for_agent: str, ctx, everyone: bool = False) -> None:
    """«הגדר מאמץ <רמה>» (DGO-3976, msg 7139), in its own thread: `azaria.effort`, THE ONE SETTING for the level a new
    session starts on when its caller names none — the screen and the CLI write the same. Alone, or a word that is no
    level: the level now and the words it takes, nothing set. `everyone`: the running sessions too (ask_running)."""
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    asked, w, level = ("הגדר מאמץ " + arg).strip(), language.words(WORDS), route.efforts.setting(arg)  # @i18n-ok
    try:
        if not arg.strip() or level is None:
            text = (w["effort_unknown"] % arg if arg.strip() else w["effort_now"] % ltr(route.efforts.name(route.kept_effort()))
                    ) + "\n" + w["effort_levels"]
        else:
            route.set_group_effort(level)
            text = w["effort"] % ltr(route.efforts.name(level))
            if everyone:
                text += "\n" + w[ask_running(ctx, chat, msg, {"effort": level or route.efforts.DEFAULT})]
    except Exception as e:                       # noqa: BLE001 — one fixed line
        log("msg %s: «%s» failed (%s)" % (msg, asked[:60], str(e)[:200]))
        text = w["effort_not_done"] % ltr(asked)
    sent = ctx.bot.reply(chat, msg, "\n".join(w["open"] + line for line in text.split("\n")))
    log("msg %s: «%s» — %s" % (msg, asked[:60], "answered msg %s" % sent if sent else "NOT answered"))
    answered_here(ctx, data, sent, asked, line_for_agent)


def run_model(ev, arg: str, line_for_agent: str, ctx, provider: bool = False, everyone: bool = False) -> None:
    """«/model» and «הגדר מודל» (DGO-2861, msg 3242; DGO-3338, msg 4718), in its own thread. Alone: the names that
    route now, each with what it runs on, and the group's model. With a name: that name — in Hebrew too («אופוס») —
    resolved exactly like «/name» (route.resolve), kept as `azaria.model`, THE ONE SETTING for who answers: his plain
    messages, the desk's lanes and the group's own session, whose door follows it (route.door_of; run.py starts the
    relay again on the new door between messages, and the model is never erased by that). A name nothing answers to
    gets the names line and sets nothing. «/model off» (or «עזריה») gives plain messages back to the answerer —
    Azaria herself. One reply. `everyone` («… לכל השיחות», DGO-3976): a model of the Claude app is set on its running
    sessions too, with the office's effort — each model's switch may move the level."""
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    words = arg.split()
    # the whole argument, not only its first word: «הגדר מודל דיפ סיק» is one name looked up whole (msg 4613), and
    # «אופוס» is kept as «opus» exactly like «/opus» (route.word)
    name = route.word(arg) if words else ""
    asked, more = ("/model " + arg).strip(), ""
    w = language.words(WORDS)
    try:
        before = route.group_model()
        if name in route.OFF:                    # the settings alone: «off» works while the door is down
            route.set_group_model(route.OFF_KEPT)
            name, text = route.OFF_KEPT, w["model_off"]
        else:
            doc = route.catalog(ctx.door)
            helping = arg == "\x00help"                     # «עזרה» (DGO-3908): the guide, then the models now
            if helping:
                words, arg, asked = [], "", "עזרה"  # @i18n-ok
                text, more = w["help"], route.models_list(before, doc)      # two messages: one would be cut at 4,000
            name = route.word(arg) if words else ""          # again, with the catalog read: «גלם» is heard from it
            model, pid = route.split_pick(arg, doc) if len(words) >= 2 else (name, "")
            if pid:                                          # «אופוס claude-platform» (DGO-3908)
                name = "%s/%s" % (pid, model)
            if helping:
                name = ""
            elif provider == "list":                         # «ספקים אופוס» (msg 6690): asked, nothing is set
                asked, name, text = "ספקים " + arg, "", route.providers_list(arg, doc)  # @i18n-ok: his words
            elif provider == "models":                       # «מודלים אנטרופיק»: asked, nothing is set
                asked, name, text = "מודלים " + arg, "", route.models_list(before, doc, route.provider_called(arg, doc))  # @i18n-ok
            elif provider:                                   # «הגדר ספק אופוס claude-platform»: the model's default
                model, pid = route.split_pick(arg, doc)
                none = words[-1].lower() in ("ללא", "none", "default", "רגיל")  # @i18n-ok
                if none:
                    route.set_model_provider(" ".join(words[:-1]), "")
                    text = w["provider_none"] % route.said_name(route.word(" ".join(words[:-1])))
                elif pid:
                    route.set_model_provider(model, pid)
                    text = w["provider_set"] % (route.said_name(model), route.provider_name(pid, doc)) + "\n" + route.model_line(model, doc)
                else:
                    text = w["provider_unknown"] % ltr(arg) + "\n" + route.providers_line(doc)
                name = ""
            elif not words:
                text = route.models_list(before, doc)
            elif route.resolve(name, doc):
                route.set_group_model(name)
                text = w["model"] + route.model_line(name, doc)
                if everyone:
                    pick = route.resolve(name, doc)
                    on = {"model": pick.get("model"), "effort": route.kept_effort() or route.efforts.DEFAULT}
                    text += "\n" + w[ask_running(ctx, chat, msg, on) if pick.get("provider") == route.CLAUDE else "every_other"]
            else:
                text = route.names_line(name, doc)
                name = ""
        if name and route.door_of(name) != route.door_of(before or route.OFF_KEPT):
            text += "\n" + w["door_moves"] % w["door"][route.door_of(name)]
    except ValueError as e:                      # the settings' own line: what they take
        log("msg %s: «%s» refused by the settings (%s)" % (msg, asked[:60], str(e)[:200]))
        text = w["not_saved"] % (ltr(asked), e)
    except Exception as e:                       # noqa: BLE001 — one fixed line, never the door's own words
        log("msg %s: «%s» failed (%s)" % (msg, asked[:60], str(e)[:200]))
        text = w["not_done"] % ltr(asked)
    sent = ctx.bot.reply(chat, msg, "\n".join(w["open"] + line for line in text.split("\n")))
    if more:
        ctx.bot.reply(chat, msg, "\n".join(w["open"] + line for line in more.split("\n")))
    log("msg %s: «%s» — %s" % (msg, asked[:60], "answered msg %s" % sent if sent else "NOT answered"))
    answered_here(ctx, data, sent, asked, line_for_agent)


def run_refused(ev, verb: str, line_for_agent: str, ctx) -> None:
    """refused's one line, in its own thread: the message is answered by it and no model reads it (DGO-3869); a line
    that did not go out hands the message to the answerer, who tells him (answered_here)."""
    data = ev.get("data") or {}
    chat, msg = data.get("chat_id"), data.get("message_id")
    try:
        line = refusal_line()
    except Exception as e:                       # noqa: BLE001 — never lost: the answerer gets the message (the reader)
        log("msg %s: the refusal line broke (%s) — handed to the answerer" % (msg, str(e)[:160]))
        ctx.hand_over(line_for_agent + "\ncommands: «%s» came from someone who may not give commands here, and the "
                                       "relay's line saying so broke (%s); tell them who may." % (verb, str(e)[:120]),
                      msg)
        return
    sent = ctx.bot.reply(chat, msg, language.words(WORDS)["open"] + line)
    log("msg %s: «%s» from %s, who may not command — %s" % (msg, verb, data.get("sender_id"),
                                                           "answered msg %s" % sent if sent else "NOT answered"))
    answered_here(ctx, data, sent, "%s, from someone who may not command here (the line: who may, and where a person "
                                   "is added)" % verb, line_for_agent)


# ── the one entry the relay calls ─────────────────────────────────────────────────────────────────────────────
def take(r, ev: dict, line_for_agent: str, ctx):
    """None when the message is not a command. Otherwise {"mark": the desk mark to set ("" = leave it), "note": what
    the answerer is told, "deliver": False when the command hands the message over itself, from its thread}."""
    data = ev.get("data") or {}
    out = kept_out(r, data)                      # «only approved» first: a stranger neither commands nor reaches her
    if out is not None:
        return out
    ahead = bool(FORWARD.match(data.get("text") or "")) and not data.get("reply_to")
    if ahead:
        line_for_agent += "\n" + FORWARD_SAYS
    hit = routed(data, door=ctx.door) if getattr(ctx, "door", None) is not None else None
    if hit is None:
        # a plain reply continues the session of its message (msg 2994); any other plain message goes to the group's
        # model when one was chosen («/model», DGO-2861)
        hit = replied(data, ctx) or chosen(data, ctx)
    if hit is not None:
        # a message to a model he names (route.py): whoever may talk to Azaria may choose her model — it is not a
        # command of the office's. Before the commands: «@deepseek מצב» is a question to DeepSeek
        if not route.lease(r, data):
            log("msg %s: «@%s» is routed already (a replay of the stream) — not again" % (data.get("message_id"), hit[0]))
            return {"mark": "", "note": "route: this «@%s» is already routed by the relay (a replay of the stream); "
                                        "nothing to do for it." % hit[0], "deliver": False}
        # A MODEL HE NAMES FOR ONE MESSAGE IS THAT MESSAGE'S (DGO-3338, context/dgo/azaria.md §4.3; the owner's rules,
        # msg 4613, DGO-2753): «היי אופוס», «@opus», «/opus» — and in a reply it wins over the replied-to model
        # (routed() asks the name first). The group's model changes only by «הגדר מודל <שם>» / «set model <name>» /
        # «/model <name>» (run_model), the screen and the CLI — one setting — and his next plain message goes to that
        # setting, never to a stale default (msg 4007's silent switch cannot happen: the setting moves only when he
        # moves it, msg 3979).
        threading.Thread(target=route.run, args=(ev, hit[0], hit[1], line_for_agent, ctx), daemon=True,
                         name="route-%s" % data.get("message_id")).start()
        return {"mark": "", "note": "", "deliver": False}
    cmd = parse(data)
    if cmd is None:
        verb = refused(data)                     # a command's words from someone who may not command: one line (DGO-3869)
        if verb is None:
            return {"mark": "", "note": FORWARD_SAYS} if ahead else None
        cmd = ("refused", verb)
    verb, arg = cmd
    # one run per message at a time (the lease), and none for a message already answered: a replay of the stream
    # meets a command that ran, or is running — never a second item or a second table
    if not lease(r, data):
        log("msg %s: «%s» is answered or running — not again" % (data.get("message_id"), verb))
        return {"mark": "", "note": "commands: this «%s» is already answered or being answered by the relay (a replay "
                                    "of the stream); nothing to do for it." % verb, "deliver": False}
    if verb == "task":
        target, args = run_task, (ev, arg, line_for_agent, ctx)
    elif verb == "ban":
        target, args = run_ban, (ev, arg, line_for_agent, ctx)
    elif verb == "dgo":
        target, args = run_dgo, (ev, arg, line_for_agent, ctx)
    elif verb == "model":
        target, args = run_model, (ev, arg, line_for_agent, ctx)
    elif verb == "model_all":                    # «הגדר מודל אופוס לכל השיחות» (DGO-3976)
        target, args = run_model, (ev, arg, line_for_agent, ctx, False, True)
    elif verb in ("effort", "effort_all"):       # «הגדר מאמץ אקסטרה [לכל השיחות]» (DGO-3976)
        target, args = run_effort, (ev, arg, line_for_agent, ctx, verb == "effort_all")
    elif verb == "provider":                     # «הגדר ספק אופוס claude-platform» (DGO-3908)
        target, args = run_model, (ev, arg, line_for_agent, ctx, True)
    elif verb == "providers":                    # «ספקים אופוס» (msg 6690)
        target, args = run_model, (ev, arg, line_for_agent, ctx, "list")
    elif verb == "models_of":                    # «מודלים אנטרופיק» (DGO-3916)
        target, args = run_model, (ev, arg, line_for_agent, ctx, "models")
    elif verb == "refused":
        target, args = run_refused, (ev, arg, line_for_agent, ctx)
    else:
        target, args = run_table, (ev, line_for_agent, ctx)
    # each command reads Plane or the snapshot (seconds to minutes when they are slow): in its own thread, so the next
    # message is never held behind it; each hands the message to the answerer itself, with what it did
    threading.Thread(target=target, args=args, daemon=True, name="%s-%s" % (verb, data.get("message_id"))).start()
    return {"mark": "", "note": "", "deliver": False}


def run_task(ev, words: str, line_for_agent: str, ctx) -> None:
    """«משימה» in its own thread, with its own redis: the item, the reply, the desk — then the answerer, told what was
    done (do_task's note)."""
    msg = (ev.get("data") or {}).get("message_id")
    r = None
    try:
        r = ctx.redis_fn()
        note = do_task(r, ev, words, ctx)["note"]
    except Exception as e:                       # noqa: BLE001 — the answerer still gets the message
        # @i18n-ok: «משימה» is the command word he typed (TASK)
        log("msg %s: «משימה» failed (%s)" % (msg, str(e)[:200]))
        # @i18n-ok: «משימה» is the command word he typed (TASK); the description's words are task_body's, in WORDS
        note = ("commands: «משימה» — the relay's run broke (%s). Look for an item whose description says «%s» "
                "before opening one." % (str(e)[:120], language.words(WORDS)["task_ref"] % msg))
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:                    # noqa: BLE001
                pass
    ctx.hand_over(line_for_agent + "\n" + note, msg)
