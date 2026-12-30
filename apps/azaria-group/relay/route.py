#!/usr/bin/env python3
"""route — «@<provider> <words>» in the group: the message goes to a session on the model he named, not to the group's
answerer, and that session's answer comes back as the reply (DGO-2753).

WHY. The owner, msg 2560 (2026-11-30): «צריך ... לפתח פיצר בעזריה בקבוצה שאוכל לבחור עם איזה ספק / מודל אני רוצה לדבר
ואוכל פשוט במקרים כאלה להגיד @deepseek או כל ספק אחר שמחובר ואז ההודעה תגיע אליו והוא יפעל». That day the group's
answerer, a Claude session, refused steps he wanted, and nothing in the group could hand one message to another model.

WHAT IT DOES. A message whose first word is «@<name>» (or «＠<name>», the full-width at a phone may type) is taken here,
before the answerer. <name> is looked up in the agent door's own catalog (azaria GET /v1/models: the providers the
office has connected NOW, never a list kept here), and the message goes to a session of its own: Azaria's harness
(`engine: azaria`), the office's tools, on that provider's model. The relay follows the session's turn and posts its
last words as the reply. A turn the provider refused (DeepSeek's «402 Insufficient Balance» from 06:52Z on 2026-11-30,
its «401 Authentication Fails» from 12:08Z) is posted as one plain line, never silence. A name no connected provider
answers to gets one line with the names that do, and the message still reaches the answerer (it may be a person's
@mention). Each is a desk record like any other message: held out of the sweep and of the desk's lanes while its
session works (a promise, lanes.hold), answered, then 👌 with the reason; a route that breaks gives it straight back.

A LOCAL MODEL RUNS THE OFFICE'S LOCAL PRESET. Measured on the HP the same day: «@ollama» on the Dell's qwen3:4b with the
office's full preset read its prompt for 17 minutes and ended `max-tokens` with nothing said — that preset's system
message and 26 tools do not fit a 16k context. The office pairs a local route with its lean preset for exactly this
(azaria tools/llm-routes.mjs `presetPairing`, DGO-825/1741: a `dgo-ollama-*` route ↔ `azaria-local`, bash and the file
tools); a route does the same when the door offers that preset. LOCAL_ROUTES and LOCAL_PRESET are that file's own
words, copied because the relay's container has this folder alone — test_route holds the two equal.

THE OFFICE'S DEFAULT MODEL STAYS (DGO-1731). The harness has one way to put a session on a model, `session/selectModel`,
and it saves that model as the office's default too (dsh-api-session-controller: `saveSelection` after every select).
The door's put-back (azaria adapter, «A SESSION'S MODEL IS ITS OWN») still reads settings.yaml, which the harness no
longer writes: 0.2.x keeps the default in cordis.patch.yml. Measured on the HP that morning: sessions started at 06:52Z
ran on DeepSeek, one was switched to the Dell's qwen3:4b at 06:53Z, and the default has named the Dell's qwen3:4b since.
So a route never selects when the model it wants IS the default: a new session starts on it. When it must select, it
reads the default after the select (and after a select that failed: the harness may have saved first), and a default
left on THIS route's model is put back the way it moved: the old default selected on a blank session of its own, then
archived. A default that names anything else is a person's choice since, and it stands. One that could not be kept is
said on the office's board.

ONE MODEL, MORE THAN ONE PROVIDER (DGO-3871, the owner's msg 6480: «שיהיה ברור לאיזה ספק ההודעה הולכת כשיש כמה ספקים
לאותו מודל»). A gateway — OpenRouter, the office's one route to every model it serves — lists other companies' models
by their «author/slug» ids («meta/muse-glimmer-1.5», «anthropic/claude-opus-5.5», «z-ai/glm-5.4») beside the direct
providers, which list theirs bare; Z.ai's pay-per-token route and its Coding Plan list the same GLM models. Two ids are
one model when they are equal without the author, without a word variant («:batch», «:free») and with «.» as «-»
(_model_key). THE ORDER, when a name does not say the provider: the DIRECT provider first — the one whose id or display
name is the model's company («anthropic» is «Anthropic · Claude», «z-ai» is «GLM · Z.ai»: _directs) — and the gateway
only when no direct one serves the model. A name that says the provider is his choice and stands: «@openrouter/glimmer»,
«@openrouter/anthropic/claude-opus-5.5», «@glm-coding/glm-5.4». Inside a named provider a model is found by its id, by
the same model's key, or — words with no number — by its words, the newest that has them all («glimmer» is
meta/muse-glimmer-1.5, never the older muse-glimmer-30b: a size is not a version). A word of a model's product name — its
catalog name up to the version: «Muse Glimmer», «GPT» — that one company's models alone carry («flash» is everyone's, so
nobody's) is a name too (families), and «היי גלימר» is heard by its sound once no provider's name is (heard_model):
g-l-m-r is Glimmer, g-l-m stays GLM. A greeting to a person stays his: a word that says what kind of model (GENERIC:
«max», «pro», «flash»), a name with no version, and a sound of three consonants are never a model («היי מקס», «היי
אסתר», «היי לירון»). A reply whose model
another connected provider serves too, or that goes through a gateway, opens with one line naming both — «Muse Glimmer
1.5 · דרך OpenRouter», «GLM-5.4 · דרך GLM · Z.ai» (via) — in its first message only; a model one provider alone serves
is said with no label line, as before (msgs 2670/2671).

Environment: ROUTE_WAIT_SECONDS (10800: at its end a turn that still works is followed for as long again; one that stood
still for ROUTE_STALL_SECONDS, 3600, is cancelled and he is told — DGO-3990) · ROUTE_POLL_SECONDS (1) · RELAY_BOT_USERNAME (the bot's own @name: a message to the answerer)
"""
import datetime
import difflib
import functools
import json
import os
import queue
import re
import sys
import threading
import time

import efforts
try:
    import desk
except ImportError:              # the relay says it once; a route without the ledger still answers
    desk = None
try:
    import lanes
except ImportError:              # no lanes: nothing to hold the request out of
    lanes = None
try:
    import quick
except ImportError:              # no quick stage: every «@<model>» goes to its harness session, as before
    quick = None
try:
    import dropped
except ImportError:              # no record of refusing providers: a «/model» on one still routes to it, as before
    dropped = None
try:
    import taps
except ImportError:              # no buttons under a refusal: its line alone, as before
    taps = None
try:
    import language            # the office's language, and the language a reply is written in (DGO-3486, msg 4834)
except ImportError:              # no language file: the office's language is Hebrew, as before
    language = None

RLM, LRI, PDI = "‏", "⁦", "⁩"
LRM = chr(0x200E)                # an English line's opening (opening)
#: the first word: «@deepseek», «＠deepseek», «@deepseek-official/deepseek-flash», «@qwen3:1.7b» — a colon that opens a
#: link («@deepseek:https://…») ends it, and so does an address («@user@example.com» is nobody's model)
CALL = re.compile(r"^\s*[@＠](?P<name>[A-Za-z0-9](?:[A-Za-z0-9_.+/-]|:(?![A-Za-z]+://))*)(?P<rest>.*)$", re.S)
#: the names the owner types instead of a provider's long id: `ds` is DeepSeek (the owner, 2026-12-02, «@deepseek תקצר
#: שאוכל להגיד רק @ds»). Matched against the connected provider's own id before every other reading of a name, so a
#: short name never takes a model or a provider that exists — and one that is not connected now answers as before.
#: A «provider/model» value names the model too: `dsp` is DeepSeek's pro model (msg 3158, DGO-2861: «/ds /dsp …»).
ALIASES = {"ds": "deepseek-official", "dsp": "deepseek-official/deepseek-v4-pro",
           # «gemini»: Google Gemini's one pi-ai route is «google-gemini» — the word he says (msg 4282)
           "gemini": "google-gemini/gemini-3.8-flash", "google": "google-gemini/gemini-3.8-flash",
           "claude": "sonnet"}
#: «/ds …», «/ds@BinaSolutionsAgentBot …» — the group's «/» menu (DGO-2861, msg 3158: «צריך להחליף את ה@ ב /»): a
#: Telegram command is the same choice as «@ds …». A command addressed to another bot is not ours, and a word the
#: group's own commands hold («/dgo …», the office's command line — commands.py DGO) is never a model.
SLASH = re.compile(r"^\s*/(?P<name>[A-Za-z0-9_]{1,32})(?:@(?P<bot>[A-Za-z0-9_]+))?(?P<rest>(?:\s.*)?)$", re.S)
#: «/model» (DGO-2861, msg 3242: «/model ds»): the group's own model — a plain message in the chat goes to it as if it
#: began «/<name>» (commands.chosen), «/model off» gives plain messages back to the answerer. The group's word, never a
#: provider's name (resolve).
MODEL = "model"
ANSWERER = "עזריה"               # @i18n-ok — her name: a message that opens with it is said to her (relay_group.CALLS)
OFF = ("off", ANSWERER, "azaria")
#: a recording with no words stays the answerer's: its words are the transcript the bot replies with later (voice.py),
#: which no route ever reads (botsource.MEDIA_FIELD's kinds)
HEARD = ("voice", "audio", "video")
#: What a route SAYS — to the group, and on the office's board — in the DGO's language (the owner, msg 4834, DGO-3486):
#: the «/» menu's own rows, the model lines, a provider's refusal and its limit, and the one line a route that cannot
#: reach its model ends with. Never the language of his own words for a model (HEBREW_MODELS, GREETING, ANSWERER),
#: which the code compares. `rate`…`down` are relay_group.limit_of's WORDS without «⛔ », word for word (limit_line).
#: `unstarted` holds `no_switch` as it is: a request the desk keeps says `kept` in its place (unstarted's replace).
WORDS = {
    "he": {"menu": {"dgo": "שורת הפקודה של הלשכה: dgo <פקודה>",
                    MODEL: "המודל שעונה בקבוצה: /model <שם> לבחירה, /model off חזרה לעזריה"},
           "azaria": "עזריה", "off_line": "%s (לא מחובר עכשיו — ההודעות הולכות לעזריה)",
           "group_model": "המודל של הקבוצה: ", "no_models": "אין עכשיו מודל מחובר לבחירה.",
           "effort_now": "המאמץ של שיחה חדשה: %s", "default_of": "   ברירת המחדל של: %s", "more": " · ועוד %d", "more_of": "ועוד %d: מודלים %s",
           "providers_of": "הספקים של %s:", "the_default": " ← ברירת המחדל",
           "how_of": "להודעה אחת: היי %s %s … · לכל הקבוצה: הגדר %s %s",
           "how_one": "להודעה אחת: היי %s … · לכל הקבוצה: הגדר מודל %s",
           "how": "מי נותן מודל: ספקים %s · חזרה לעזריה: /model off",
           "scored": "בסוגריים: הציון המשוקלל של Artificial Analysis, מ-0 עד 100.",
           "hebrew": True,
           "no_provider": "⚠️ אין עכשיו ספק מחובר שאפשר להפנות אליו הודעה בשם %s.",
           "no_such": "אין ספק מחובר בשם %s. מחוברים עכשיו: %s",
           "error": "שגיאה", "no_answer": "%s לא ענה: %s%s", "is402": " — הספק לא עונה כרגע",
           "is401": " — הספק לא מקבל את המפתח של הלשכה",
           "terms": "הספק חסם את הבקשה לפי תנאי השימוש שלו",
           "terms_next": " השיחה הזאת נסגרה, ותגובה כאן תפתח שיחה חדשה.",
           "rate": "הגבלת קצב של הספק — הוא מבקש להמתין קצת.",
           "cap": "הגעת לתקרת השימוש של הספק לתקופה הזו%s — הוא יתחדש מעצמו.", "resets": ", מתאפס: ",
           "plan_cap": "הגעת לתקרת השימוש של הספק (הגבלת זמן של התוכנית).",
           "down": "הספק לא עונה כרגע — לא התקבלה תשובה עד שהוא יתחדש.",
           "no_picture": "⚠️ השורה שאמרה «הנה התמונה» לא נשלחה עם תמונה — קישור או טקסט בלבד. התמונה עצמה לא יצאה "
                         "מהלשכה; אפשר לבקש אותה שוב.",
           "claims": (),                           # PICTURE_CLAIM is Hebrew already
           "door_down": ("הדלת של הקבוצה לא נפתחת",
                         "קריאת הקטלוג נכשלה %d דקות ברצף — הקבוצה לא מקבלת תשובות עד שזה חוזר: %s"),
           "door_back": ("הדלת של הקבוצה חזרה", "הקבוצה עונה שוב, אחרי %d דקות."),
           "unstarted": "⚠️ השיחה החדשה להודעה הזאת לא נפתחה ביישום של קלוד — ההודעה לא הועברה למודל אחר.",
           "no_switch": " ההודעה לא הועברה למודל אחר.",
           "kept": " הבקשה נשארת פתוחה בשולחן הבקשות, וממשיכים אותה משם.",
           "noend": "%s לא סיים לענות על ההודעה הזאת לפני שההודעה הבאה נכנסה לשיחה.%s",
           "empty": "%s עצר בלי לכתוב תשובה%s.%s", "timeout": "%s לא סיים תוך %d דקות, ועצרתי אותו.%s",
           # the stop itself was refused or not answered: «עצרתי אותו» would be untrue of a session nobody reached
           "timeout_on": "%s לא סיים תוך %d דקות, ולא הצלחתי לעצור אותו. ייתכן שהוא עדיין עובד, אבל התשובה שלו כבר לא "
                         "תגיע לכאן.%s",
           "span": ("%d דקות", "%d שעות"),                   # …and from ten hours on it is told in hours
           "goes_on": "%s עדיין עובד אחרי %s. לא עצרתי אותו, והתשובה תגיע לכאן כשיסיים.",
           "waits_on": "%s עדיין עונה על ההודעה שלפני זו באותה שיחה, וההודעה הזאת מחכה לתורה כבר %s. היא לא "
                       "נזרקה: היא תיכנס לשיחה כשהתשובה ההיא תצא.",
           "cut": "%s נקטע לפני שסיים לענות, ולכן אין כאן תשובה.%s",
           "stopped": "מישהו עצר את העבודה של %s, ולכן אין כאן תשובה סופית.",
           "cut_rest": "%s נקטע לפני שסיים את שאר העבודה אחרי התשובה.%s",
           "gone": "השיחה של %s עם ההודעה הזאת כבר לא קיימת: הדלת שלה עונה שאין שיחה כזאת מאז {since} UTC.",
           "prompt_wait": "⏸️ %s ממתין לאישור הרשאה ביישום של קלוד מאז %s UTC, ואף אחד בלשכה לא לוחץ שם «Allow». "
                          "מי שליד המסך של Claude Desktop עונה שם, או עוצר את השיחה.%s",
           "prompt_mode": " השיחה נפתחה במצב «%s», לא ב«%s» שביקשתי.",
           "effort_off": "%s עובד על ההודעה הזאת במאמץ %s ולא ב-%s: היישום של קלוד לא קיבל את השינוי, גם בניסיון שני.",
           "effort_again": "«הגדר מאמץ %s לכל השיחות» ינסה שוב.",
           "restart_wait": "⚠️ %s: הלשכה הופעלה מחדש בזמן שההודעה הזאת חיכתה לתורה, ולא היה אפשר לוודא "
                           "שנכנסה לשיחה, ולכן לא שלחתי אותה שוב.%s",
           "restart_noend": "%s לא סיים לענות על ההודעה הזאת לפני שההודעה הבאה נכנסה לשיחה, והלשכה הופעלה מחדש באמצע.",
           "behind": "⚠️ %s עוד עבד על ההודעה הקודמת בשיחה הזאת כשהזמן נגמר, וההודעה הזאת לא נכנסה אליו.%s",
           "signin": "קלוד דסקטופ לא מחובר לחשבון, ולכן %s לא יכול לענות כרגע. מתחברים פעם אחת באריח «קלוד דסקטופ» "
                     "בקונסול — «Continue with Google», או «Continue with email» והקוד שבמייל — ומשם כל נתיב קלוד (%s) "
                     "עובד.",
           "signin_stale": "claude.ai דוחה את ההתחברות של קלוד דסקטופ כישנה מדי, ולכן %s לא יכול לענות כרגע — הלשכה "
                           "לא פותחת עליה סשנים, כדי שהיישום לא ינתק את עצמו. מתחברים מחדש באריח «קלוד דסקטופ» בקונסול, "
                           "באותו חשבון (ההתראה בלשכה מציינת אותו), ומשם כל נתיב קלוד (%s) עובד.",
           "broke": "⚠️ %s %s — %s%s", "broke_taken": "לא סיים את הדרך", "broke_unreached": "לא הגיע לספק",
           "door_fault": "תקלה בדלת הסוכנים.", "door_unavailable": "⚠️ %s לא זמין — דלת הסוכנים לא ענתה.%s",
           "fault_item": " הבאג: %s.", "fault_title": "באג: «@%s» לא הגיע לספק — %s",
           "fault_seen": "«@%s», הודעה %s, %s. המילים של הדלת: %s",
           "fault_why": "נפתח אוטומטית על ידי הנתב של הקבוצה (DGO-3627, הודעה 5679). כל הודעה שלא הגיעה לספק מאותה "
                        "סיבה באותו יום נספרת כאן בתגובה, ולא נפתח פריט חדש.",
           "connected": "%s מחובר — כתוב את הבקשה אחרי השם.",
           "via": "%s · דרך %s",
           "default_moved": ("עזריה בקבוצה: מודל ברירת המחדל של הלשכה אולי זז",
                             "«@%s» בחר את %s לשיחה %s, ומודל ברירת המחדל של הלשכה %s. "
                             "בדיקה: ./dgo azaria models (DGO-1731)"),
           "not_returned": "לא הוחזר", "not_read": "לא נקרא לפני הבחירה"},
    "en": {"menu": {"dgo": "the DGO's command line: dgo <command>",
                    MODEL: "the model that answers in the group: /model <name> to choose, /model off back to Azaria"},
           "azaria": "Azaria", "off_line": "%s (not connected now — the messages go to Azaria)",
           "group_model": "The group's model: ", "no_models": "No model is connected right now to choose from.",
           "effort_now": "A new session's effort: %s", "default_of": "   Default for: %s", "more": " · and %d more", "more_of": "and %d more: models %s",
           "providers_of": "The providers of %s:", "the_default": " ← the default",
           "how_of": "One message: היי %s %s … · the whole group: set %s %s",
           "how_one": "One message: היי %s … · the whole group: set model %s",
           "how": "Who has a model: providers %s · back to Azaria: /model off",
           "scored": "In brackets: the Artificial Analysis index, 0 to 100.",
           "hebrew": False,
           "no_provider": "⚠️ No connected provider can take a message by the name %s now.",
           "no_such": "No provider is connected by the name %s. Connected now: %s",
           "error": "error", "no_answer": "%s did not answer: %s%s", "is402": " — the provider is not answering right now",
           "is401": " — the provider does not accept the DGO's key",
           "terms": "the provider blocked the request under its terms of use",
           "terms_next": " This conversation is closed, and a reply here opens a new one.",
           "rate": "The provider's rate limit — it asks to wait a little.",
           "cap": "The provider's usage cap for this period is reached%s — it renews by itself.", "resets": ", resets:",
           "plan_cap": "The provider's usage cap is reached (the plan's time limit).",
           "down": "The provider is not answering right now — no answer will come until it renews.",
           "no_picture": "⚠️ The line that said «here is the picture» went out with no picture — a link or text only. "
                         "The picture itself did not leave the DGO; you can ask for it again.",
           "claims": ("here is the picture", "here's the picture", "here is the photo", "here's the photo",
                      "attached is the picture", "attaching the picture"),
           "door_down": ("The group's door does not open",
                         "Reading the catalog has failed for %d minutes in a row — the group gets no answers until it "
                         "is back: %s"),
           "door_back": ("The group's door is back", "The group answers again, after %d minutes."),
           "unstarted": "⚠️ The new session for this message did not open in the Claude app. The message was not passed "
                        "to another model.",
           "no_switch": " The message was not passed to another model.",
           "kept": " The request stays open on the request desk, and goes on from there.",
           "noend": "%s did not finish answering this message before the next message went into the session.%s",
           "empty": "%s stopped without writing an answer%s.%s",
           "stopped": "Someone stopped %s, so there is no final answer here.",
           "cut": "%s was cut off before it finished answering, so there is no answer here.%s",
           "cut_rest": "%s was cut off before it finished the rest of the work after its answer.%s",
           "timeout": "%s did not finish within %d minutes, and I stopped it.%s",
           "timeout_on": "%s did not finish within %d minutes, and I could not stop it. It may still be working, but its "
                         "answer will no longer come here.%s",
           "span": ("%d minutes", "%d hours"),
           "goes_on": "%s is still working after %s. I did not stop it, and its answer will come here when it finishes.",
           "waits_on": "%s is still answering the message before this one in the same session, and this message has "
                       "waited its turn for %s. It was not dropped: it goes in when that answer is out.",
           "gone": "%s's session for this message no longer exists: its door has answered that there is no such "
                   "session since {since} UTC.",
           "prompt_wait": "⏸️ %s has waited for a permission approval in the Claude app since %s UTC, and nobody in "
                          "the DGO presses «Allow» there. Whoever is at Claude Desktop's screen answers it there, or "
                          "stops the session.%s",
           "prompt_mode": " The session opened in «%s», not in the «%s» it was asked for.",
           "effort_off": "%s works on this message at effort %s, not %s: the Claude app did not take the change, on a "
                         "second try too.",
           "effort_again": "«set effort %s for all sessions» tries again.",
           "restart_wait": "⚠️ %s: the DGO restarted while this message waited its turn, and there was no way to be "
                           "sure it went into the session, so I did not send it again.%s",
           "restart_noend": "%s did not finish answering this message before the next message went into the session, "
                            "and the DGO restarted in the middle.",
           "behind": "⚠️ %s was still working on the previous message in this session when the time ran out, and this "
                     "message did not go in.%s",
           "signin": "Claude Desktop is not signed in to an account, so %s cannot answer right now. Sign in once on the "
                     "«Claude Desktop» tile in the console — «Continue with Google», or «Continue with email» and the "
                     "code in the mail — and from then on every Claude route (%s) works.",
           "signin_stale": "claude.ai refuses Claude Desktop's sign-in as too old, so %s cannot answer right now — the "
                           "DGO opens no session on it, so that the app does not sign itself out. Sign in again on the "
                           "«Claude Desktop» tile in the console, with the same account (the DGO's notice names it), and "
                           "from then on every Claude route (%s) works.",
           "broke": "⚠️ %s %s. %s%s", "broke_taken": "did not get all the way",
           "broke_unreached": "did not reach the provider", "door_fault": "A fault in the agents' door.",
           "fault_item": " The bug: %s.", "fault_title": "Bug: «@%s» did not reach the provider — %s",
           "fault_seen": "«@%s», message %s, %s. The door's words: %s",
           "fault_why": "Opened by the group's route itself (DGO-3627, msg 5679). Every message that did not reach "
                        "its provider for the same reason on the same day is counted here as a comment, never as a "
                        "new item.",
           "door_unavailable": "⚠️ %s is not available — the agents' door did not answer.%s",
           "connected": "%s is connected — write the request after the name.",
           "via": "%s · via %s",
           "default_moved": ("Azaria group: the DGO's default model may have moved",
                             "«@%s» chose %s for session %s, and the DGO's default model %s. "
                             "Check: ./dgo azaria models (DGO-1731)"),
           "not_returned": "was not put back", "not_read": "was not read before the choice"},
}
#: the Hebrew ones by their old names (their callers and tests)
OWN_MENU = tuple(WORDS["he"]["menu"].items())


def dgo_words(code: str = "") -> dict:
    """WORDS in the DGO's language — Hebrew where it cannot tell, and without language.py. (Not `words`: that is a
    request's words throughout this file.)"""
    return language.words(WORDS, code) if language is not None else WORDS["he"]


def opening(text: str) -> str:
    """The mark a route's message opens with. A Hebrew DGO's is RLM, always, as it was. A DGO whose language reads
    left-to-right opens with LRM — or with RLM when the text itself is Hebrew (an answer in the language he wrote in,
    language.reply_code), so neither reads backwards."""
    if language is None or language.office() == "he":
        return RLM
    return RLM if language.reply_code(text, "en") == "he" else LRM
#: azaria tools/llm-routes.mjs: `PREFIX` (an Ollama the office reaches) and `LOCAL_PRESET` — its pairing, DGO-1741
LOCAL_ROUTES = "dgo-ollama-"
LOCAL_PRESET = "azaria-local"
#: «/fable», «/opus», «/sonnet», «/haiku» (DGO-2861, msg 3158: «/fabel»): the newest of that family in the door's `models`
#: — the Claude app's own catalog, which the door lists while the office's engine is «claude» (azaria adapter
#: engine.mjs `models`) — in a session the door opens in that app (`create`: `engine: "claude"`, the rest forwarded).
#: Never a DeepSeek select: the office's default model is the harness's, and a Claude session has its own.
CLAUDE = "claude"
FAMILIES = ("fable", "opus", "sonnet", "haiku")
#: «היי אופוס …», «שלום ג'מיני» — the owner says the model's name in Hebrew, after a greeting, instead of «/opus»
#: (msg 4332: «שאוכל להגיד היי אופוס במקום /opus»). The word is translated to the name the catalog knows, and only a
#: word that RESOLVES reaches a route (commands.routed asks the catalog), so a greeting that names nothing stays talk.
#: The same names in Latin letters too — «היי opus», «היי DeepSeek» (msg 4613: «בפשוט היי מודל») — and every name the
#: «/» menu routes now (spoken: «היי glm», «היי coding»), from the catalog itself, so a provider connected later needs no
#: line here (DGO-3550: «היי glm» went to Opus, msg 5341). Never any other Latin word: «היי Moshe» is a greeting to a
#: person. A Hebrew word is heard by its sound (heard): «היי גלם» is GLM with no line here either (DGO-3551). It routes
#: THAT message; the group's default model changes only by «הגדר מודל <שם>» / «set model <name>» (commands.SET_MODEL),
#: or «הגדר ספק <שם>» with one of the words below (commands.SET_PROVIDER, DGO-3681).
HEBREW_MODELS = {
    "opus": "opus", "sonnet": "sonnet", "fable": "fable", "haiku": "haiku", "claude": "sonnet",
    "gemini": "gemini", "deepseek": "ds", "ds": "ds",
    "אופוס": "opus", "סונט": "sonnet", "פייבל": "fable", "פאבל": "fable", "הייקו": "haiku", "קלוד": "sonnet",  # @i18n-ok
    "ג'מיני": "gemini", "גמיני": "gemini", "דיפסיק": "ds", "דיפסיק\u05f3": "ds", "דיפ סיק": "ds",  # @i18n-ok: his own words for a model
    "ג'יפיטי": "openai",  # @i18n-ok: OpenAI, whose own name is too short to be heard (G137)
}
#: THE OWNER'S RULE, msg 5344 (DGO-3551): «אני לא אמור להגיד לך להוסיף כל פעם כשיש ספק חדש זה צריך להיות ברור ולקרות
#: כחלק מהתהליך של הוספת ספק». «היי גלם» went to Opus (msg 5338) because the Hebrew names were a hand-kept list. A
#: Hebrew word after a greeting is now heard as the catalog's own name it SOUNDS like — the same consonants in the same
#: order (sounds): «גלם» is g-l-m, GLM; «דיפסיק» is DeepSeek; «קודינג» is coding; «מיסטרל» would be Mistral the day
#: it is connected. The names are spoken's: the «/» menu's and each provider's own name in the catalog — a provider's,
#: never a Claude family's, which has his own words above. Only a name of HEARD_MIN consonants or more is heard by
#: sound — «היי פני» must never reach OpenAI (p-n) — only when one provider sounds so, and only when every ו/י/א/ע
#: between two consonants of the word stands where the name has a vowel: «גלם» is GLM, «גלים» and «גולם» are not
#: (the second reader: «בוקר טוב שונית» went to Sonnet, «היי גלים» to GLM). A provider whose names are all shorter is a
#: line in HEBREW_MODELS, and G137 refuses a provider row of the office (azaria OFFERS) that the group could not
#: call. «היי כולם» (k-l-m) is nobody: ק/כ is never ג.
HEARD_MIN = 3
#: each Hebrew letter's sound; «-» says nothing (א ו י ע stand for vowels here), «h» is a ה, which says nothing at the end
_HEBREW_SOUNDS = dict(zip("אבגדהוזחטיכךלמםנןסעפףצץקרשת", "-BGDh-ZHT-KKLMMNNS-PPCCKRST"))  # @i18n-ok: letters, not words
_GERESH = ("'", chr(0x5F3), chr(0x2019))
_LATIN_PAIRS = (("ph", "P"), ("th", "T"), ("sh", "S"), ("ch", "Č"), ("ck", "K"), ("kh", "H"), ("gh", "G"),
                ("tz", "C"), ("ts", "C"), ("ce", "S"), ("ci", "S"), ("cy", "S"))
_LATIN_SOUNDS = dict(zip("bcdfghjklmnpqrstvxz", ["B", "K", "D", "P", "G", "H", "G", "K", "L", "M", "N", "P", "K", "R",
                                                 "S", "T", "B", "KS", "Z"]))


def hebrew(word) -> bool:
    """Whether a word is written in Hebrew letters."""
    return any(c in _HEBREW_SOUNDS for c in str(word or ""))


def sounds(word: str) -> str:
    """A name's consonants as one sound each, in order, whichever script it is written in: «גלם» and «GLM» → GLM,
    «ג'מיני» and «gemini» → GMN, «דיפסיק» and «DeepSeek» → DPSK. Vowels and the letters that stand for them
    (א ו י ע, a final ה) say nothing; a doubled Latin letter is one sound (sonnet → SNT)."""
    return _shape(word)[0]


def _shape(word) -> tuple:
    """(sounds, gaps): its consonants, and for each two that follow one another whether a vowel stands between them —
    in Hebrew a ו/י/א/ע between them, in Latin a vowel letter."""
    w, out, gaps, vowel = str(word or ""), "", [], False

    def add(sound):
        nonlocal out, vowel
        if out:
            gaps.append(vowel)
        out, vowel = out + sound, False
    if hebrew(w):
        for c in w:
            if c in _GERESH and out.endswith("C"):
                out = out[:-1] + "Č"                                         # צ' — «צ'אט»
            elif _HEBREW_SOUNDS.get(c) == "-":
                vowel = True
            elif c in _HEBREW_SOUNDS:
                add(_HEBREW_SOUNDS[c])
        if out.endswith("h"):                                                # a final ה says nothing
            out, gaps = out[:-1], gaps[:-1]
        return out.upper(), tuple(gaps)
    w = re.sub(r"(.)\1", r"\1", re.sub(r"[^a-z]", "", w.lower()))
    while w:
        pair = next((p for p in _LATIN_PAIRS if w.startswith(p[0])), None)
        said, w = (pair[1], w[len(pair[0]):]) if pair else (_LATIN_SOUNDS.get(w[0], ""), w[1:])
        if not said:
            vowel = True
        for s in said:
            add(s)
        if pair and pair[0][0] == "c" and pair[0][1] in "eiy":
            vowel = True
    return out, tuple(gaps)


def sounds_like(word, name) -> bool:
    """A Hebrew word is a Latin name when its sounds are the name's, and each ו/י/א/ע between two of them stands where
    the name has a vowel too (Hebrew may leave a vowel out, never put one in): «גלם», «דיפסיק», «גמיני» are GLM,
    DeepSeek, gemini; «גלים», «גולם» are not GLM."""
    (ws, wg), (ns, ng) = _shape(word), _shape(name)
    return ws == ns and all(n or not w for w, n in zip(wg, ng))


def heard(word: str, doc) -> str:
    """The catalog's provider name a Hebrew word sounds like (sounds_like, HEARD_MIN), as spoken gives it — "" for a Latin
    word, a shorter sound, none, a Claude family (his own words are HEBREW_MODELS'), or two providers that sound so."""
    if not hebrew(word) or len(sounds(word)) < HEARD_MIN:
        return ""
    by = {}
    for n, pid in _providers_named(doc):
        if sounds_like(word, n):
            by.setdefault(pid, n)
    return next(iter(by.values())) if len(by) == 1 else ""


def meant_a_provider(name: str, doc) -> bool:
    """Whether an «@name» nothing routes to was still meant for a model — a provider/model path («@openrouter/x»), a tag
    («@qwen3:9b»), or a word near a connected provider's own («@deepsek», «@bs» for «@ds») — so the names line helps.
    Anything else is a person's @mention (msg 6996, DGO-3970: «@person05» in Exf got «No provider is connected»)."""
    n = (name or "").lower()
    if not n or "/" in n or ":" in n:
        return bool(n)
    # a provider's head word and its whole id, never an id's other fragments («official», «coding», «exampleu» are words
    # and clients — the second reader); a model's id, whole and by its first word
    words = set(ALIASES) | set(FAMILIES) | set(HEBREW_MODELS.values()) | set(MODEL_WORDS)
    for pid, label, models in providers(doc):
        words |= {pid.lower(), pid.lower().split("-")[0]} | set(re.findall(r"[a-z0-9]{3,}", re.split(r"[·(|]", label.lower())[0])[:1])
        for m in models:
            m = m.lower().rsplit("/", 1)[-1]
            words |= {m, m.split("-")[0]}
    for cand in {n, n.split("-")[0]}:
        for w in (w for w in words if w):
            if len(cand) <= 3:
                if len(w) == len(cand) and sum(a != b for a, b in zip(cand, w)) <= 1:
                    return True
            elif abs(len(cand) - len(w)) <= 2 and difflib.SequenceMatcher(None, cand, w).ratio() >= 0.8:
                return True
    return False


#: a model's family words, connected or not: «@gpt», «@qwen» nothing routes still get the names line (the second reader)
MODEL_WORDS = ("gpt", "qwen", "kimi", "mistral", "gemma", "llama", "grok", "glm", "gemini", "deepseek", "claude",
               "openai", "minimax", "phi", "codex", "o3", "o4")


def _providers_named(doc) -> list:
    """[(a spoken name, the provider it routes to)], sorted — never a Claude family's."""
    out = []
    for n in sorted(spoken(doc)):
        pid = resolve(n, doc).get("provider", "")
        if pid and pid != CLAUDE:
            out.append((n, pid))
    return out


def named(word) -> str:
    """HEBREW_MODELS' name for a word however its geresh is typed — ', ׳ or ’ (a phone's keyboard): «ג׳יפיטי»."""
    w = str(word or "")
    plain = w.replace(_GERESH[1], "'").replace(_GERESH[2], "'")
    return HEBREW_MODELS.get(w) or HEBREW_MODELS.get(w.lower()) or HEBREW_MODELS.get(plain) or ""


def unspoken(doc) -> list:
    """The providers that route now and that no Hebrew word reaches — none of their names in the catalog is heard and no
    word of HEBREW_MODELS resolves to them. Never a local route (spoken): its names are a computer's. The relay says
    them where it sets the «/» menu (run.start_menu); G137 keeps the office's own provider rows off this list."""
    if not isinstance(doc, dict):
        return []
    by = {}                                          # a name's sounds → the providers that sound so (heard: one only)
    for n, pid in _providers_named(doc):
        if len(sounds(n)) >= HEARD_MIN:
            by.setdefault(sounds(n), set()).add(pid)
    reached = {next(iter(ps)) for ps in by.values() if len(ps) == 1}
    reached |= {resolve(v, doc).get("provider") for k, v in HEBREW_MODELS.items() if hebrew(k)}
    return [pid for pid, _, _ in providers(doc) if not pid.startswith(LOCAL_ROUTES) and pid not in reached]


def a_model(name: str) -> bool:
    """A name that can only mean a model — his own words for one (HEBREW_MODELS, both sides), the short names of the
    «/» menu (ALIASES: «dsp», «google») or a Claude family. A route to one that nothing routes now is said with NO_SWITCH
    and ends, never handed to the answerer the way a person's @mention is (msg 4613, the second reader of DGO-2753)."""
    return (name or "").lower() in set(HEBREW_MODELS) | set(HEBREW_MODELS.values()) | set(ALIASES) | set(FAMILIES)


#: the marks that set a word's direction (ltr), as a line copied from one of our lists carries them: never part of a name
MARKS = re.compile("[\u200e\u200f\u2066-\u2069]")
# @i18n-ok: the greetings a message is matched by
GREETING = re.compile(r"^\s*(?:היי|הי|שלום|אהלן|בוקר טוב|ערב טוב)[\s,!:]+(?P<word>[^\s,!:]+)(?P<rest>.*)$", re.S)
#: a Claude session in the group does its work end to end, as a desk lane does (the owner, msg 1854: Azaria in the group
#: runs on bypassPermissions — a session that stops at an approval prompt has nobody to answer it)
CLAUDE_MODE = os.environ.get("DESK_LANE_MODE", "bypassPermissions")
#: every message a route puts into its session is the owner's, from the group: a door with a line of turns (bina-claude
#: turn-queue.mjs, DGO-3141) starts it before the workers' turns. On 2026-12-09 his «/sonnet היי» was 6th of 8 behind
#: workers in the HP's Claude app, the oldest waiting 3.4 h. A door with no line (the harness) ignores the word.
LANE = {"lane": "group"}
#: a start the Claude app could not confirm may have begun (typed, its session not seen in the driver's time): the app
#: adopts that session into its promise once it shows it with the same words, up to two minutes after the start ended
#: (bina-claude server.mjs adoptLate, every 5 s) — the promise is looked at that long before the route gives it up
ADOPT_S, ADOPT_EVERY_S = 150, 5
#: the codes of a start the app adopts later (bina-claude server.mjs LATE): only these are worth that window
ADOPTABLE = ("not-confirmed", "unknown")
LEASE = "dgo:desk:route:%s:%s"
#: the door's words for a promise its line still holds (bina-claude: 409 «not-started», «… starts with its first message»)
NOT_STARTED = re.compile(r"not-started|starts with its first message")
WAIT_S = float(os.environ.get("ROUTE_WAIT_SECONDS") or 3 * 3600)
#: A TURN THAT STILL WORKS IS NOT STOPPED BY THE CLOCK (DGO-3990). WAIT_S was the whole rule: at its end the session was
#: cancelled, whatever it was doing, and the clock had started when his message ARRIVED, not when the session took it.
#: 2026-12-22: msg 7139 («חייב שברמת המוצר ברירת מחדל מתחיל אקסטרה…») waited 52 min behind another answer, worked
#: 128 min, and was stopped mid-work at 15:17:48Z — «לא סיים תוך 180 דקות, ועצרתי אותו»; msg 7114 the same at 156 min.
#: Now WAIT_S is how long a route is followed before it is ASKED: a turn whose session acted within STALL_S is followed
#: for WAIT_S more (its lease, hold and flight record renewed, the group told), and only one that stands still is stopped.
STALL_S = float(os.environ.get("ROUTE_STALL_SECONDS") or 3600)
#: What holds a routed request — its lease, the desk's promise, the lanes' hold — outlives the route's time by this much:
#: the question at that time is two calls to the driver and a write, and a hold that ended exactly then left the lanes a
#: gap to put a second worker on a request its session still works on (the second reader of DGO-3990).
SLACK_S = 900
#: A question the driver did not answer is no «it stands still»: it is asked again every ASK_AGAIN_S, for ASK_FOR_S —
#: as long as a turn nobody saw move is given (STALL_S) — and only then does the clock decide. One call that timed out
#: stopped a working turn in the first reader's probe; eight minutes of a driver that did not answer (its container
#: starting again) still did in the second's, with «I stopped it» said of a session nobody had reached. While it is
#: asked, what holds the request is written again at every question that had no answer (goes_on, renew): SLACK_S from then.
ASK_AGAIN_S, ASK_FOR_S = 60.0, STALL_S
#: The presets whose driver watches a running turn's steps itself and says a standstill ON THE SESSION'S ROW. bina-claude
#: (apps/bina-claude/adapter/server.mjs, watchHung, DGO-3169) counts a sub-agent's writes as the turn's steps, writes
#: `hung` on the row of a turn with none for BINA_CLAUDE_HUNG_MIN (20) and cancels it itself at
#: BINA_CLAUDE_HUNG_CANCEL_MIN (60). So a row of this preset that runs and carries no `hung` moved within those
#: minutes, whatever its log's tail says — the tail has no event for a sub-agent's work, and a turn whose sub-agent
#: worked for over an hour was read as standing still (working). A driver not named here is judged by its tail alone.
WATCHED = ("claude-desktop",)
def POSTED_S() -> float:
    """How long a message that just went into a session is followed before the first question about its turn: two
    askings, never longer than the route's own time. A message its place in the line had kept for a moment more
    (wait_on's one more wait) went in with seconds left; the driver shows a delivered turn as running up to 20 s
    after the post (bina-claude, its own comment), so the question found «no turn», and a message just delivered was
    stopped and said as «לא סיים תוך 181 דקות» (the fourth reader's probe). Inside SLACK_S: the holds cover it."""
    return min(2 * ASK_AGAIN_S, WAIT_S)


#: A stop the driver refused is asked once more after this long: a stop that met the driver's hand busy («locked») went
#: in on a retry 13 s later (bina-claude server.mjs, measured 2026-12-15) — said as «could not stop it» after one try,
#: the session went on working beside that line.
STOP_AGAIN_S = 13.0
#: how far the driver's clock and this one may differ (they run on one machine): an event stamped further ahead than
#: this is read as no time at all — «younger than STALL_S» was true of any time in the future.
SKEW_S = 300.0
#: «still works» is said once, and again only when another whole day passed: it promises that the answer will come here,
#: and saying it at every WAIT_S told him nothing more — 14 lines on six requests in one night (2026-12-29), for the
#: desk's sessions work for hours on end. Nothing in the group is edited (msg 3844), so a second line is a new message.
SAY_ON_EVERY_S = 86400.0
# 1 s, not 15 (then 3): the answer goes out when the turn ends, and the time between looks was that much of nothing in
# the group after the model had finished (DGO-2758; GEN-7, Examplen's office: 75–135 s → 1–2 s). One look while the turn
# runs is the session's row and the last few events of its log; the whole log is read once its turn has ended
POLL_S = float(os.environ.get("ROUTE_POLL_SECONDS") or 1)
TAIL = 5                         # the events a look reads while the turn runs: enough to see whether it has ended
CATALOG_S = 600                  # how long a read of the catalog answers «is this a model?» for the «addressed» mode
#: one select (and its put-back, and the first message) at a time: two overlapping ones would each read the other's
#: model as «before», and a session that starts on the default could be told while another route has moved it
_SELECT = threading.Lock()
_CACHE = {"doc": None, "at": 0.0}
#: THE MODEL'S FIRST WORDS, AS SOON AS THEY EXIST (DGO-2758, the owner's msg 2651: «גם פה אני רוצה אות ראשונה בתוך פחות
#: מ 1s»). His «@deepseek היי» at 18:29:45Z waited 7 min 14 s on the stream behind the loop's hand-overs to the Claude
#: app, then 4 min for the last words. So the route starts from the bot's reader (Acker), and the model's first words are
#: the reply the moment the session has them. An immediate «⏳ קיבלתי» was tried and refused by him (msg 2670:
#: «התכוונתי לאות ראשונה מהמודל לא כל המעטפת הזאת»): the bot says nothing of its own before the model does — unless the
#: model cannot: a provider that refused the office opens with that, in words (DGO-3115). ACK holds which reply that is.
ACK = "dgo:desk:route-ack:%s:%s"
ACK_TTL_S = 7 * 86400
#: NOTHING IN THE GROUP IS EVER REWRITTEN OR TAKEN BACK (DGO-3143 — the owner, msg 3844: «תבטל לגמרי את כל העניין של
#: עריכת ההודעה בקבוצה פה … אתה עונה … ואחר כך ממשיך לשלוח עוד הודעות שמעדכנות ומגיבות על ההודעה שלי, בלי עריכה וכל
#: החוסר יציבות שזה מביא»). The answer was written INTO a reply as it grew (DGO-3115: into the one below the opening),
#: rewritten every second, and a step that turned out narration was deleted. Now every part of what follows his message
#: — the opening's first sentence, its rest, each step that is an answer, the end's line — is a NEW message, sent once
#: for what was not said yet (unsaid). ANS is that ledger: every reply below his message, [id, words], in order — so the
#: end of the turn and a restart that takes the route up send only what is new, never the same words twice.
ANS = "dgo:desk:route-ans:%s:%s"
PART = 3500                      # one message's words at most: a longer part is several messages, never cut short
WARM_S = 15                      # the reader's quiet moments, when the catalog, the token and quick's lines are kept warm
#: what the session is told when his reply already opens with its words (quick.py) — and «.», its way to add nothing
#: «do not repeat them» was not enough for a greeting: an opening «שלום ED, מה צריך?» was answered by a session that
#: opened its own part «היי, מה קורה?» — two greetings and two questions for one «הי», which the owner called a bug
#: (msg 3358, 2026-12-06: «השאלה השנייה מיותרת פה זה באג»). So the rule names it: what is already said is SAID.
# @i18n-ok: an English rule for the model, quoting the Hebrew it must not repeat
OPENED = ("\n\nThe group already saw your opening, as a message of its own: «%s». Your answer is the next message: do the "
          "work, then write the rest of the answer — do not repeat those words, and never say a second hello and never "
          "ask a second «מה צריך?»: what they already said is said, and saying it again is the duplicate he called a "
          "bug (msg 3358). If they already said all he needs, your last message is exactly «.».")
#: NO OPENING ASKED, THE SESSION OPENS (msg 5523, 2026-12-17: «אני תמיד אמור לקבל תשובה במהירות גם כשזה עסוק»; msg 2697:
#: «תמיד להתחיל בכמה מילים הסבר»). A provider quick.py opens nothing for — the Claude app, or one whose opener refused —
#: showed its first words only once its session had run all its tools: «@opus» 5765/5776/5763 on 2026-12-18 waited
#: 134/161/547 s. So the session writes its opening first, before any tool, in quick.brief's shape, and Words shows that
#: first line at once (`opening`) — in the reply's language only: an English line about its next tool stays narration
#: (msg 5662).
# @i18n-ok: an English rule for the model, quoting the «.» it ends with
OPEN_FIRST = ("\n\nNothing has answered him yet. So the FIRST words of this turn, before any tool, are the OPENING of your "
              "reply, in %s: one or two short, natural sentences — the answer itself when it is that short, else what "
              "you are about to do or check for him (the one such line rule 1 allows). No greeting line, no promise of "
              "a time, and never a colon at the end: nothing may come under them for a while. He sees them at once, as a "
              "message of their own. Then do the work; your last message is the rest of the answer, never those words "
              "again — if they already said all he needs, your last message is exactly «.».")
OPEN_MAX = 400                   # a longer first line is not an opening: it waits, as every step does
LAST_READ_S = 3                  # once the turn ended, the live words' last read is waited this long at most


def log(msg: str) -> None:
    print("[route] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def ltr(s) -> str:
    """A name or an id inside a Hebrew line, kept left-to-right without turning the line around."""
    return LRI + str(s) + PDI


# ── what the message names ────────────────────────────────────────────────────────────────────────────────────
def slash(text: str, bot_username: str = ""):
    """(word, the words after it as typed) for a «/word» command to this group's bot, or None — and None for «/word@a
    bot» while this bot's own name is not known (getMe failed): it may be another bot's."""
    m = SLASH.match(text or "")
    if not m or (m.group("bot") and m.group("bot").lower() != (bot_username or "").lstrip("@").lower()):
        return None
    return m.group("name"), m.group("rest").strip()


def parse(text: str, bot_username: str = ""):
    """(name, the words after it) when the message starts with «@<name>» or «/<name>»; None otherwise, and None for the
    bot's own @username, which is a message TO the answerer (relay_group.addressed), not a choice of model. A «/name»
    is a route only where a connected provider answers to it (commands.routed asks the catalog)."""
    text = MARKS.sub("", text or "")
    s = slash(text, bot_username)
    if s:
        return None if s[0] in dict(OWN_MENU) else (s[0], re.sub(r"^[\s,:;.!?\-–—]+", "", s[1]).strip())
    # «היי אופוס …» — a greeting, then a model's name in Hebrew (msg 4332)
    g = GREETING.match(text or "")
    if g:
        word = g.group("word").rstrip(".:,;!?/-")
        name = named(word)
        if not name and word.lower() in spoken(_CACHE["doc"]):
            name = word.lower()
        name = name or heard(word, _CACHE["doc"])                       # «היי גלם» — by its sound (DGO-3551)
        if not name and word.lower() in families(_CACHE["doc"]):        # «היי glimmer» — a model's own word, and
            name = word.lower()
        name = name or heard_model(word, _CACHE["doc"])                 # «היי גלימר» by its sound, last (DGO-3871)
        if name:
            rest = re.sub(r"^[\s,:;.!?\-–—]+", "", g.group("rest")).strip()
            name, rest = with_provider(name, rest, _CACHE["doc"])     # «היי אופוס claude-platform …» (DGO-3908)
            return name, rest or (text or "").strip()
    m = CALL.match(text or "")
    if not m or m.group("rest").startswith(("@", "＠")):
        return None
    name = m.group("name").rstrip(".:,;!?/-")
    if not name or (bot_username and name.lower() == bot_username.lstrip("@").lower()):
        return None
    return name, re.sub(r"^[\s,:;.!?\-–—]+", "", m.group("rest")).strip()


def with_provider(name: str, rest: str, doc) -> tuple:
    """(«pid/name», the words after the provider) when his words after a model's name start with a provider's name —
    one word («claude-platform») or two («קלוד דסקטופ») — that has this model; (name, rest) as they were otherwise."""
    words = rest.split()
    for k in (2, 1):
        if len(words) >= k:
            pid = provider_id(" ".join(words[:k]).rstrip(".:,;!?"), doc, exact=True)
            if pid and resolve("%s/%s" % (pid, word(name)), doc):
                return "%s/%s" % (pid, word(name)), " ".join(words[k:])
    # «היי אופוס דסקטופ …», «היי אופוס אופן ראוטר …» (msg 6690: his own forms): a short name right after the model chooses
    # its provider too — and stays in his words, for it may be what he speaks of («היי אופוס דסקטופ קרס», «היי אופוס
    # אופן ראוטר נפל, תבדוק למה»: the second readers of DGO-3908 and DGO-3916)
    for k in (2, 1):
        pid = short_provider(" ".join(words[:k]), doc) if len(words) >= k else ""
        if pid and resolve("%s/%s" % (pid, word(name)), doc):
            return "%s/%s" % (pid, word(name)), rest
    return name, rest


#: words that may stand between a model's name and the level: a provider's, said short, and «מאמץ» itself
BESIDE_LEVEL = ("אנטרופיק", "anthropic", "קלוד", "claude", "דסקטופ", "desktop", "פלטפורם", "platform",  # @i18n-ok
                "אופן", "ראוטר", "בינה", "נט",  # @i18n-ok: openrouter's name is two words, and so is Bina Net's
                "מאמץ", "במאמץ", "ברמת", "effort")  # @i18n-ok
#: English levels that stand before a noun as often as alone: «@opus low disk on the Dell», «/opus high load on the HP»
NOUN_LEVELS = ("low", "medium", "high")


def effort_said(text: str, upto: int = 6) -> str:
    """The thinking level his message names beside the model it opens with («מקס», «xhigh»…; DGO-3924, msg 6712/6723: «היי
    אופוס אנטרופיק מקס» → max), or "". Only right after that name, or after the provider said with it, within the first
    `upto` words: a level's word in what he asks is his word — «המחיר נמוך מדי», «low disk on the Dell», «היי אופוס יש
    עומס גבוה» opened sessions below the default, unsaid (the second reader, DGO-3976). The words, the order and the
    product's default: efforts.py."""
    clean = lambda w: w.strip(".:,;!?()«»\"'-–").lstrip("@/").lower()     # noqa: E731
    g = GREETING.match(text or "")                        # «היי <שם> …»: the word greeted, whoever it names
    # a mark or a version alone («אופוס, מקס», «אופוס 5.5 מקס») is no word between them
    words = [w for w in ("%s %s" % (g.group("word"), g.group("rest")) if g else text or "").split()
             if clean(w) and not re.fullmatch(r"\d+(\.\d+)*", clean(w))]
    if not words or not (g or words[0][:1] in "@/＠" or named(clean(words[0])) or named(" ".join(map(clean, words[:2])))):
        return ""
    n = 2 if named(" ".join(map(clean, words[:2]))) else 1             # «דיפ סיק» is one name
    doc = _CACHE.get("doc")
    for i in range(n, min(len(words), upto)):
        w = clean(words[i])
        if w in efforts.WORDS:
            noun = i + 1 < len(words) and words[i][-1] not in ".:,;!?" and clean(words[i + 1]) != "effort" \
                and clean(words[i - 1]) != "effort"
            return "" if w in NOUN_LEVELS and noun else efforts.WORDS[w]
        if not (w in BESIDE_LEVEL or w in PLATFORM_SAID + DESKTOP_WORDS or heard(w, doc) or provider_id(w, doc, exact=True)):
            return ""
    return ""


def efforts_of(doc, provider: str, model: str) -> list:
    """The thinking levels the catalog gives this model (its `reasoning.efforts`), [] when it lists none."""
    for g in (doc if isinstance(doc, dict) else {}).get("groups") or []:
        if isinstance(g, dict) and g.get("id") == provider:
            for m in g.get("models") or []:
                if isinstance(m, dict) and m.get("id") == model:
                    r = m.get("reasoning") or {}
                    es = r.get("efforts") if isinstance(r, dict) else None
                    return [str(e.get("id") if isinstance(e, dict) else e) for e in es or []]
    return []


def kept_effort() -> str:
    """What `azaria.effort` holds (DGO-3976): the office's level for a session that names none, "" for nothing chosen —
    efforts.DEFAULT — or settings that could not be read. Never raised."""
    try:
        return str(_server().load_settings()["azaria"].get("effort") or "")
    except Exception as e:  # noqa: BLE001
        log("the group's effort was not read (%s)" % str(e)[:120])
        return ""


def set_group_effort(level: str) -> dict:
    """«הגדר מאמץ <רמה>» keeps the level in `azaria.effort`; "" takes the choice away. → the settings now. Raises as
    set_group_model."""
    return _server().save_settings({"azaria": {"effort": level}})


def effort_for(said: str, have: list) -> str:
    """The level to select: what he said when the model has it, else the office's (`azaria.effort`, else efforts.DEFAULT) or
    the nearest below it that the model has; "" when the model lists no levels (nothing is sent: the harness keeps its
    own)."""
    if not have or said in have:
        return said if have else ""
    return efforts.nearest(kept_effort(), have)


def providers(doc) -> list:
    """[(provider id, its display name, [model ids])] the door can route to now, in the catalog's order: its groups, and
    of them only those `routableProviders` names when it names any (a provider whose listing failed is not a group)."""
    doc = doc if isinstance(doc, dict) else {}
    routable = doc.get("routableProviders")
    out = []
    for g in doc.get("groups") or []:
        if not isinstance(g, dict):
            continue
        pid = str(g.get("id") or "")
        models = [str(m["id"]) for m in g.get("models") or [] if isinstance(m, dict) and m.get("id")]
        if pid and models and (not isinstance(routable, list) or pid in routable):
            out.append((pid, str(g.get("name") or pid), models))
    return out


def default_of(doc) -> dict:
    d = (doc if isinstance(doc, dict) else {}).get("default") or {}
    return d if isinstance(d, dict) else {}


def claude_models(doc) -> list:
    """The Claude app's model ids the door lists (`models`), in its order, without the ones its picker refused
    (not_offered); [] when it lists none."""
    doc = doc if isinstance(doc, dict) else {}
    gone = unset_models()
    return [str(m["id"]) for m in doc.get("models") or []
            if isinstance(m, dict) and m.get("id") and str(m["id"]).lower() not in gone]


# ── a model the Claude app lists and its picker does not offer (DGO-3967) ─────────────────────────────────────────────
# The door's catalog is Claude Code's cache (bina-claude catalog()), not the app's model button. On Examplef,
# 2026-12-22 03:30Z, the cache gained claude-opus-5-6 while the app's own ~/.claude.json held «Opus 5.6 (disabled) —
# Update to 2.1.354+»: «opus» resolved to the newest of the family, and every ~80 s the door answered HTTP 409 «the model
# Opus 5.6 could not be set (the button reads 'Model: Opus 5.5 Medium', not 'Model: Opus 5.6')» — the group stood 22
# minutes. The door's refusal is the one word that is the picker's own, so it is kept: a model refused for one of
# NOT_OFFERED's reasons STRIKES times within STRIKE_S leaves claude_models (and the lanes' catalog) for UNSET_S, a
# family then resolves to the newest the picker does set, and after UNSET_S it is tried once again (an app updated
# meanwhile offers it). Twice, not once: the same words come from a read-back the app was slow to show (the tree waits
# 6 s), and one slow moment must not hide a model the app does offer for hours (the second reader). A passing refusal —
# the app's tree not here, a dialog, a bus that timed out — is no verdict on the model and is never counted. The file
# is shared by the relay's processes (the group's first session is opened by run.py, the lanes by the loop).
UNSET_FILE = os.path.join(os.environ.get("AZARIA_GROUP_DATA") or "/data", "models-unset.json")
UNSET_S = 6 * 3600
STRIKES, STRIKE_S = 2, 1800
#: the drive's words for a model the picker does not have (bina-claude/desktop/drive choose_model): its menu has no
#: such name, the button read back another model, or the catalog the drive reads does not name it
NOT_OFFERED = re.compile(r"could not be set \((?:no model named|the button reads)|is not in the app's catalog")
_UNSET = {"at": 0.0, "map": {}, "strikes": {}}


def _unset_file(now: float) -> None:
    """UNSET_FILE into _UNSET ({"unset": {id: until}, "strikes": {id: [when, …]}}), at most every 5 s."""
    if now - _UNSET["at"] > 5 or now < _UNSET["at"]:
        try:
            with open(UNSET_FILE, encoding="utf-8") as f:
                got = json.load(f)
            got = got if isinstance(got, dict) else {}
            _UNSET["map"] = {str(k).lower(): float(v) for k, v in (got.get("unset") or {}).items()}
            _UNSET["strikes"] = {str(k).lower(): [float(x) for x in v] for k, v in (got.get("strikes") or {}).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            pass                                  # none kept, or unreadable: what this process knows stands
        _UNSET["at"] = now


def unset_models(now: float = None) -> dict:
    """{model id (lower case): until} of the models the app's picker refused (not_offered), still in force."""
    now = time.time() if now is None else now
    _unset_file(now)
    return {k: v for k, v in _UNSET["map"].items() if v > now}


def not_offered(mid: str, why: str, now: float = None) -> bool:
    """The door refused to set `mid`: a strike when its words say the picker does not offer it (NOT_OFFERED); at
    STRIKES within STRIKE_S the model is kept aside for UNSET_S — True then, said in the log. False for a first strike
    and for a passing refusal, which counts nothing."""
    mid = str(mid or "").strip().lower()
    if not mid or not NOT_OFFERED.search(str(why or "")):
        return False
    now = time.time() if now is None else now
    _UNSET["at"] = 0.0                            # the file first: another process may have counted one meanwhile
    unset = unset_models(now)
    strikes = {k: [x for x in v if 0 <= now - x < STRIKE_S] for k, v in _UNSET["strikes"].items()}
    strikes[mid] = strikes.get(mid, []) + [now]
    kept = len(strikes[mid]) >= STRIKES
    if kept:
        unset[mid] = now + UNSET_S
        strikes.pop(mid)
    strikes = {k: v for k, v in strikes.items() if v}
    _UNSET.update(map=unset, strikes=strikes, at=now)
    try:
        tmp = "%s.%d.tmp" % (UNSET_FILE, os.getpid())   # its own: two processes never write one temp file
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"unset": unset, "strikes": strikes}, f)
        os.replace(tmp, UNSET_FILE)
    except OSError as e:                          # this process still knows it
        log("the refusal of %s was not written down (%s)" % (mid, str(e)[:80]))
    log(("the Claude app does not offer %s (%s) — its family goes to the newest it sets, for %d h" if kept else
         "the Claude app did not set %s (%s) — once more, then its family goes to the newest it sets")
        % ((mid, " ".join(str(why).split())[:160]) + ((UNSET_S // 3600,) if kept else ())))
    return kept


def newest(family: str, ids) -> str:
    """The newest id of a family, by the version its id's numbers make — claude-fable-5-2 over claude-fable-5-1 and
    claude-fable-5, claude-haiku-5-5 over claude-haiku-4-5-20251001 (a date only breaks a tie); "" when none."""
    def version(i):
        nums = [w for w in i.split("-") if w.isdigit()]
        return tuple(int(w) for w in nums if len(w) < 8), tuple(int(w) for w in nums if len(w) >= 8)
    return max((i for i in ids if family in i.lower().split("-")), key=version, default="")


def _runs(pid: str) -> list:
    """Every run of the id's words, shortest first: dgo-ollama-exampleu → dgo, ollama, exampleu, dgo-ollama, …"""
    w = pid.lower().split("-")
    return ["-".join(w[i:i + n]) for n in range(1, len(w) + 1) for i in range(len(w) - n + 1)]


def _own_words(p) -> set:
    """A provider's own words: its id's, and its display name's head — before any «·», «(» or «|», 3 letters or more:
    «google» / «Google Gemini» → google, gemini; «xai» / «Grok (xAI)» → xai, grok; «GLM · Z.ai · Coding Plan» → glm
    only, so «plan» is never a model's name (the second reader); «Anthropic · Claude» → anthropic, never «claude»."""
    head = re.split(r"[·(|]", p[1].lower())[0]
    return set(p[0].lower().split("-")) | {w for w in re.findall(r"[a-z0-9]+", head) if len(w) >= 3}


def _provider(n: str, provs: list, by_name: bool = False):
    """The provider a name means: its own id first, across all of them; then a run of an id's words; and `by_name`,
    last, a name all of whose words are the provider's own (_own_words). The route id is whatever the office's settings
    wrote («google» from the Models page on Examplex, «google-gemini» on the HP), so «gemini» and «google-gemini» reach
    either (DGO-3866)."""
    return (next((p for p in provs if p[0].lower() == n), None)
            or next((p for p in provs if n in _runs(p[0])), None)
            or (next((p for p in provs if set(n.split("-")) <= _own_words(p)), None) if by_name else None))


# ── one model, more than one provider (DGO-3871: the module's docstring) ──────────────────────────────────────
def gateway(p) -> bool:
    """A provider whose models are other companies' — most of its ids carry their «author/» (OpenRouter's). Never a
    computer's route: an Ollama that pulled «hf.co/…» models serves them itself."""
    return not p[0].startswith(LOCAL_ROUTES) and sum("/" in m for m in p[2]) * 2 > len(p[2])


def _key(word) -> str:
    """A word as names are compared: its letters and digits, lowercase — «Z.ai» and «z-ai» are both zai."""
    return re.sub(r"[^a-z0-9]", "", str(word or "").lower())


@functools.lru_cache(maxsize=8192)     # a gateway's hundreds of ids, asked at every resolve: each worked out once
def _model_key(mid) -> str:
    """One model's key on every provider: without its author, without a word variant, «.» as «-» —
    «anthropic/claude-opus-5.5:batch» and Anthropic's own «claude-opus-5-5» are both claude-opus-5-5."""
    return re.sub(r":[a-z]+$", "", str(mid or "").lower().rpartition("/")[2]).replace(".", "-")


@functools.lru_cache(maxsize=8192)
def _version(mid) -> tuple:
    """The version an id's numbers make, a date only breaking a tie (as newest's): «muse-glimmer-1.5» → (1, 5);
    «qwen3-coder» → (3,), its number glued to its name; «muse-glimmer-30b» says none — a size is not a version (30b,
    a3b, 128k); «gpt-4o-2024-11-20» says (4,): a plain number of four digits or more is a date, and so is what follows
    it («mistral-small-2603», «deepseek-v4.1-flash-1214»), so «gpt-5.6-luna» is the newer. Its author is not read."""
    slug, dated = str(mid).lower().rpartition("/")[2], False
    version, date = [], []
    for m in re.finditer(r"\d+(?:\.\d+)*", slug):
        t = m.group()
        if re.match(r"[bkmt](?![a-z])", slug[m.end():]):      # a size: 30b, a3b, 1.5b, 128k
            continue
        dated = dated or ("." not in t and len(t) >= 4)
        (date if dated else version).extend(int(n) for n in t.split("."))
    return tuple(version), tuple(date)


def _best(ids) -> str:
    """The newest of the ids (_version), a plain one before its variant («:batch»), a shorter before a longer."""
    return max(ids, key=lambda i: (_version(i), ":" not in i, -len(i)), default="")


@functools.lru_cache(maxsize=8192)
def _id_words(mid) -> frozenset:
    """An id's words without its author: «meta/muse-glimmer-1.5» → muse, glimmer, 1, 5."""
    return frozenset(w for w in re.split(r"[^a-z0-9]+", str(mid).lower().rpartition("/")[2]) if w)


def _model_in(m: str, p) -> str:
    """The model of provider p that `m` names: its own id; the same model by its key (_model_key: «claude-opus-5.5» is
    Anthropic's «claude-opus-5-5»); or, for words with no number, the newest whose words are all there («glimmer»,
    «muse-glimmer» → meta/muse-glimmer-1.5). "" when none."""
    m = (m or "").lower()
    want = _id_words(m)
    return (next((i for i in p[2] if i.lower() == m), "")
            or _best([i for i in p[2] if _model_key(i) == _model_key(m)])
            or (_best([i for i in p[2] if want <= _id_words(i)]) if want and not re.search(r"\d", m) else ""))


def _directs(author: str, provs: list) -> list:
    """The direct providers a company's models come from: those whose id or display name has its name as a word —
    «z-ai» is «GLM · Z.ai» (and its Coding Plan), «google» is google-gemini, «anthropic» is «Anthropic · Claude».
    Never a gateway, never a local route."""
    a = _key(author)
    return [p for p in provs if a and not gateway(p) and not p[0].startswith(LOCAL_ROUTES)
            and a in {_key(w) for w in p[0].split("-") + re.split(r"[\s·()|]+", p[1])}]


def _anywhere(n: str, provs: list) -> dict:
    """A model by its company's full «author/slug» id, on the provider that serves it: a direct one first (_directs, the
    same model by its key), else one that lists the id whole — a gateway's («meta/muse-glimmer-1.5»). {} when none."""
    for p in _directs(n.partition("/")[0], provs):
        mid = _best([i for i in p[2] if _model_key(i) == _model_key(n)])
        if mid:
            return {"provider": p[0], "model": mid}
    return next(({"provider": p[0], "model": i} for p in provs for i in p[2] if i.lower() == n), {})


_FAMILIES = {"doc": None, "map": {}}


#: words of a model's name that say what KIND of model it is, not which: a greeting with one of them is to a person
#: («היי מקס» is Max, not Gemini's «Deep Research Max» — the second reader, DGO-3871)
GENERIC = frozenset("""pro max mini nano micro lite flash latest preview plus ultra turbo instruct chat deep research
    thinking think reasoning reasoner beta exp experimental free base vision code coder small medium large air open fast
    online search audio image realtime embedding model new next edge live omni high low premier haiku opus sonnet fable
    distill hybrid sonar light robotics""".split())


def _product(mid, name="") -> set:
    """A model's product name as words: its catalog name's — after its company («Meta: »), without what is in brackets
    — before its version, else its id's: «Meta: Muse Glimmer 1.5» → muse, glimmer; «OpenAI: GPT-5.6 Luna» → gpt;
    «GLM-5.4» → glm. Never what follows the version (a size, a flavour: «Luna», «Nemotron Super 49B» — «היי ספיר» is
    Sapir, not Nvidia's «super»), never a GENERIC word, and nothing from a name with no version: «Deep Research Max
    Preview (04-2026)» and «GPT Astra (latest)» name no product a greeting may say («היי אסתר» is Esther)."""
    text = re.sub(r"^[^:/]{1,40}:\s+", "", str(name)) if name else str(mid).rpartition("/")[2]
    out = set()
    for t in re.split(r"[\s\-_/.,:]+", re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text.lower())):
        if re.search(r"\d", t):
            return {w for w in out if w not in GENERIC}
        if t:
            out.add(t)
    return set()


def families(doc) -> dict:
    """{a word: the «provider/model» it names} — the words of the catalog's model names (their product names, _product)
    and their companies' names that one company's models alone carry: «glimmer» and «muse» are Meta's, «gpt» and
    «openai» OpenAI's; «flash» is everyone's, so nobody's. Each names the newest of that company's models that has it
    (_version), a direct provider's before a gateway's when both serve it. Letters only, three or more (a word heard by
    its sound needs HEARD_MODEL_MIN sounds besides: heard_model); never a Claude family (FAMILIES: «opus» is the Claude app's)
    and never a local route's (a computer's models). Kept for one read of the catalog."""
    if not isinstance(doc, dict):
        return {}
    if _FAMILIES["doc"] is doc:
        return _FAMILIES["map"]
    provs = [p for p in providers(doc) if not p[0].startswith(LOCAL_ROUTES)]
    names = {(str(g.get("id")), str(m.get("id"))): str(m.get("name") or "") for g in doc.get("groups") or []
             if isinstance(g, dict) for m in g.get("models") or [] if isinstance(m, dict)}
    gates = {p[0] for p in provs if gateway(p)}                 # once each: a gateway lists hundreds of models
    direct = [p for p in provs if p[0] not in gates]
    authors = sorted({_key(i.partition("/")[0]) for p in provs if p[0] in gates for i in p[2] if "/" in i})
    owner = {p[0]: next((a for a in authors if p in _directs(a, direct)), p[0]) for p in direct}
    owners, models = {}, {}
    for p in provs:
        for i in p[2]:
            who = _key(i.partition("/")[0]) if p[0] in gates and "/" in i else owner.get(p[0], p[0])
            for w in _product(i, names.get((p[0], i))) | {who}:
                if w.isalpha() and len(w) >= 3 and w not in FAMILIES:
                    owners.setdefault(w, set()).add(who)
                    models.setdefault(w, []).append((p, i))
    out = {}
    for w, who in owners.items():
        if len(who) == 1:
            p, i = max(models[w], key=lambda x: (_version(x[1]), ":" not in x[1], x[0][0] not in gates,
                                                 -len(_model_key(x[1]))))
            out[w] = "%s/%s" % (p[0], i)
    _FAMILIES.update(doc=doc, map=out)
    return out


@functools.lru_cache(maxsize=8192)     # the catalog's words, asked at every greeting: each worked out once
def _sounds_of(name: str) -> str:
    return sounds(name)


#: a model's own word is heard from four sounds: a gateway brings hundreds of them, and three sounds are a name —
#: «אסתר» s-t-r, «לירון» l-r-n, «מקס» m-k-s (the second reader, DGO-3871). A provider's name keeps HEARD_MIN.
HEARD_MODEL_MIN = 4


def heard_model(word: str, doc) -> str:
    """The model's own word (families) a Hebrew word sounds like (sounds_like, HEARD_MODEL_MIN) — asked only once no
    provider's name is (heard): «גלימר» is glimmer (g-l-m-r), «גלם» stays GLM (g-l-m). "" when none, or when the words it
    sounds like name two models."""
    said = sounds(word)
    if not hebrew(word) or len(said) < HEARD_MODEL_MIN:
        return ""
    fam, hits = families(doc), {}
    for w in sorted(fam):
        if _sounds_of(w) == said and sounds_like(word, w):
            hits.setdefault(fam[w], w)
    return next(iter(hits.values())) if len(hits) == 1 else ""


def model_name(pick: dict, doc) -> str:
    """The catalog's name for a pick's model without its company's «Meta: » — «Muse Glimmer 1.5», «GLM-5.4»; its id
    when the catalog gives it no name."""
    for g in (doc if isinstance(doc, dict) else {}).get("groups") or []:
        if isinstance(g, dict) and g.get("id") == pick.get("provider"):
            for m in g.get("models") or []:
                if isinstance(m, dict) and m.get("id") == pick.get("model") and m.get("name"):
                    return re.sub(r"^[^:/]{1,40}:\s+", "", str(m["name"])).strip()
    return str(pick.get("model") or "")


def via(pick: dict, doc) -> str:
    """The line a reply opens with when its model has more than one way in (msg 6480): «Muse Glimmer 1.5 · דרך
    OpenRouter», «GLM-5.4 · דרך GLM · Z.ai» — the pick goes through a gateway, or another connected provider serves the
    same model (_model_key). "" when one provider alone serves it: no label line, as always (msgs 2670/2671)."""
    provs = [x for x in providers(doc) if not x[0].startswith(LOCAL_ROUTES)]   # a computer's model is the office's own:
    p = next((x for x in provs if x[0] == pick.get("provider")), None)         # no line, as the screen's twoWays
    k = _model_key(pick.get("model"))
    if p is None or not k:
        return ""
    if not gateway(p) and not any(x[0] != p[0] and any(_model_key(i) == k for i in x[2]) for x in provs):
        return ""
    line = dgo_words()["via"] % (ltr(model_name(pick, doc)), ltr(p[1]))
    return opening(line) + line           # its own direction: an English DGO's line reads left to right above a Hebrew answer


def resolve(name: str, doc, keep: bool = True) -> dict:
    """{provider, model} the name means, or {} when no connected provider answers to it. In this order: «provider/model»
    (the provider by any name below); a provider's own id; a model's own id (qwen3:1.7b); a run of a provider id's words
    (deepseek, ollama, exampleu); a model's family (qwen3, gemma4); last, a Claude family (FAMILIES) — the newest of it
    in the door's `models`, on provider «claude»; and after all of them a model's own word (families: «glimmer»). A
    «provider/model» finds the model inside it by id, key or words (_model_in), and a company's full id
    («meta/muse-glimmer-1.5») goes to its direct provider first, else to the gateway that lists it (_anywhere). A
    provider alone runs on the office's default model when it holds it — a gateway on that same model through it
    («@openrouter» → z-ai/glm-5.4) — else on its first. A name two providers answer to goes to the one that holds the
    default, then to the first in the catalog."""
    n = (name or "").strip().lower()
    d = default_of(doc)
    provs = sorted(providers(doc), key=lambda p: p[0] != d.get("provider"))    # stable: catalog order otherwise

    def on(p):
        if d.get("provider") == p[0] and d.get("model") in p[2]:
            return {"provider": p[0], "model": d["model"]}
        same = _best([i for i in p[2] if _model_key(i) == _model_key(d.get("model"))]) if gateway(p) else ""
        return {"provider": p[0], "model": same or p[2][0]}
    if not n or not provs or n == MODEL:                   # «/model» is the group's own word (MODEL)
        return {}
    kept = (kept_providers().get(n) or kept_providers().get(word(n))) if keep and "/" not in n else ""
    if kept:                                               # DGO-3908: the provider he set for this model («אופוס» too)
        pick = resolve("%s/%s" % (kept, word(n)), doc)
        if pick:
            return pick
    if n in ALIASES:                                       # «@ds» — the short name he types, before anything else
        t = ALIASES[n]
        if "/" in t:                                       # «@dsp» — a provider's model by its short name
            pick = resolve(t, doc)
            if pick:
                return pick
        else:
            p = next((p for p in provs if p[0] == t), None)
            if p or t in FAMILIES:                         # «claude» → «sonnet»: a family, as before
                return on(p) if p else {}
        # an alias whose target nothing routes here never hides what the word itself names: on Examplex «gemini» pinned
        # «google-gemini» and the office's route is «google», so Gemini's 23 models had no name in the group (DGO-3866).
        # «gemini» then reaches its provider by its own name, below; «dsp» names no provider, so it stays {} (NO_SWITCH)
    if "/" in n:
        pn, _, m = n.partition("/")
        if pn == CLAUDE or pn in DESKTOP_WORDS:            # a Claude session's own label: a reply continues it
            mid = next((mid for mid in claude_models(doc) if mid.lower() == m), "") \
                or (newest(m, claude_models(doc)) if m in FAMILIES else "")      # «claude/opus» (DGO-3908)
            return {"provider": CLAUDE, "model": mid} if mid else {}
        p = _provider(pn, provs, by_name=True)
        mid = _model_in(m, p) if p else ""                 # «openrouter/glimmer», «anthropic/claude-opus-5.5»
        if p and not mid and m in ALIASES:                 # «openrouter/ds»: the model that short name means, there —
            # only these: with every name, «glm/openrouter» was GLM itself, so «set openrouter glm» left OpenRouter
            mid = _model_in(resolve(m, doc, keep=False).get("model", ""), p)
        if p and not mid and gateway(p):                   # «openrouter/openai» («ג'יפיטי»): the company's newest there
            mid = _best([i for i in p[2] if "/" in i and _key(i.partition("/")[0]) == _key(m)])
        return {"provider": p[0], "model": mid} if mid else _anywhere(n, provs)     # «meta/muse-glimmer-1.5»
    exact = next((p for p in provs if p[0].lower() == n), None)
    if exact:
        return on(exact)
    for pid, _, ms in provs:
        for mid in ms:
            if mid.lower() == n:
                return {"provider": pid, "model": mid}
    mid = next((m for m in claude_models(doc) if m.lower() == n), "")
    if mid:                                                # «claude-opus-5-5» — a Claude app model by its own id
        return {"provider": CLAUDE, "model": mid}
    p = _provider(n, provs)
    if p:
        return on(p)
    for pid, _, ms in provs:
        for mid in ms:
            if mid.lower().split(":")[0] == n:
                return {"provider": pid, "model": mid}
    p = _provider(n, provs, by_name=True)                 # «gemini», «grok»: a provider by its display name, after
    if p:                                                  # every reading above (the second reader: «mistral» stays a
        return on(p)                                       # local mistral:7b's family before «Mistral AI»'s route)
    mid = newest(n, claude_models(doc)) if n in FAMILIES else ""
    if mid:
        return {"provider": CLAUDE, "model": mid}
    hit = families(doc).get(n)                             # «glimmer», «openai»: one company's word (DGO-3871)
    return resolve(hit, doc) if hit else {}


def short(pid: str, others) -> str:
    """The id without the words at its ends that other providers' ids share — the office's own prefix (dgo-ollama-exampleu
    → exampleu, dgo-ollama-portable-ubuntu → portable-ubuntu, deepseek-official as it is)."""
    shared = {w for o in others for w in o.lower().split("-")}
    w = pid.lower().split("-")
    while len(w) > 1 and w[0] in shared:
        w.pop(0)
    while len(w) > 1 and w[-1] in shared:
        w.pop()
    return "-".join(w)


def menu(doc) -> list:
    """The group's «/» menu (DGO-2861): [{"command", "description"}] — every short name that routes now, the owner's own
    (ALIASES) first, then the Claude families the door lists (FAMILIES), then each connected provider by its short name
    where Telegram takes it as a command (1–32 of [a-z0-9_]), then the group's own words (OWN_MENU). Each says what it
    runs on, from the catalog."""
    ids = [p[0] for p in providers(doc)]
    out, seen = [], set()

    def add(cmd, desc):
        if cmd not in seen and re.fullmatch(r"[a-z0-9_]{1,32}", cmd):
            seen.add(cmd)
            out.append({"command": cmd, "description": desc[:256]})
    for n in list(ALIASES) + list(FAMILIES) + [short(pid, [o for o in ids if o != pid]) for pid in ids]:
        pick = resolve(n, doc)
        if pick:
            add(n, runs_on(pick, doc))
    for word, desc in dgo_words()["menu"].items():
        add(word, desc)
    return out


def spoken(doc) -> set:
    """The Latin names a greeting may name a model by beyond HEBREW_MODELS: the «/» menu's model names (menu, without the
    group's own words), and each provider's own name — the first word the catalog calls it by, «DeepSeek», «GLM» — when
    that word routes to it (DGO-3551), in the catalog as last read — the reader keeps it warm (Acker.warm); none before
    the first read. Never a local route's (LOCAL_ROUTES): its short name is a computer's or an office's, and «שלום
    Exampleu» is a greeting to it (the second reader of DGO-3550)."""
    if not isinstance(doc, dict):
        return set()
    own = set(dgo_words()["menu"]) | set(dict(OWN_MENU))
    names = {c["command"] for c in menu(doc) if c["command"] not in own
             and not resolve(c["command"], doc).get("provider", "").startswith(LOCAL_ROUTES)}
    for pid, label, _ in providers(doc):
        first = re.match(r"[A-Za-z][A-Za-z0-9]*", label)
        if first and not pid.startswith(LOCAL_ROUTES) and first.group(0).lower() not in own \
                and resolve(first.group(0).lower(), doc).get("provider") == pid:
            names.add(first.group(0).lower())
    return names


def runs_on(pick: dict, doc) -> str:
    """What a pick runs on, as the menu says it: «DeepSeek · deepseek-v4-pro», «Claude · claude-fable-5-2»."""
    labels = {CLAUDE: "Claude", **{p[0]: p[1] for p in providers(doc)}}
    return "%s · %s" % (labels.get(pick["provider"], pick["provider"]), pick["model"])


#: THE ONE SETTING (DGO-3338, context/dgo/azaria.md §4.4; msg 4718): who answers the group is `azaria.model` in the
#: group app's settings — written by «הגדר מודל <שם>» and «/model <name>» here, the screen and the CLI, and read at every
#: message, so «/model fable» follows the newest Fable. The name is kept as he gave it: a short name follows what it
#: means at each message; a full «provider/model» stays put. Everything runs on it: his messages (this file), the desk's
#: lanes (lanes.py) and the group's own session (run.py) — whose door is DERIVED from it (door_of), never chosen. It
#: replaced eight homes that erased one another (§3.3): `azaria.door`, this redis key (LEGACY_KEY: run.py moves it once
#: into the setting and deletes it), the screen's `door-chosen`, `GROUP_DEFAULT_MODEL`.
LEGACY_KEY = "dgo:desk:route-model:%s"
#: THE OWNER'S RULE, msg 4031 (2026-12-10, DGO-3143): «אמרתי מפורש שאין הגבלה על הסשנים אז אם אני שולח הודעה שלא מגיבה על
#: הודעה קיימת זה פשוט יוצר סשן חדש». With no model chosen, a plain message is a route's like any chosen one: a NEW
#: session of its own, answered at once (the door never holds it, `lane: "group"`) — never a line behind the answerer's
#: turn, where his 4031 itself waited. A reply continues the session that answered what it replies to (commands.replied);
#: with no model chosen, a reply to a message no session is recorded for is the answerer's, as before. A model chosen
#: for the group (azaria.model) takes a reply to the bot's own message too — never the answerer in silence (DGO-3498).
#: Nothing chosen is the newest Opus (DEFAULT_MODEL), as it was on the Claude door. «/model off» keeps OFF_KEPT: the
#: answerer — Azaria herself, on her own harness (door_of) — as he chose.
DEFAULT_MODEL = "opus"
OFF_KEPT = "off"


def _server():
    """The group app's ONE reader and writer of its settings (server/server.py, beside this folder), as run.py uses it."""
    srv = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
    if srv not in sys.path:
        sys.path.insert(0, srv)
    import server  # noqa: PLC0415 — late: a route test that never reads the setting needs no settings file
    return server


def word(name) -> str:
    """A model name as the setting keeps it: «/opus», «@Opus», «אופוס» → «opus» (HEBREW_MODELS); «claude» → «sonnet»,
    the family its alias names (a route never took «claude» itself: the menu has no «/claude»)."""
    n = str(name or "").strip().lstrip("/@＠").rstrip(".:,;!?")
    n = named(n) or heard(n, _CACHE["doc"]) or n.lower()
    return ALIASES[n] if ALIASES.get(n) in FAMILIES else n


#: DGO-3908 (2026-12-21: «היי מודל ספק», «הגדר ספק <מודל> <ספק>»): a model's provider is said by the provider's name.
#: The Claude app is a door, not a catalog provider, so it has words of its own; every other provider is the
#: catalog's, by its id or its name (_provider), so a provider connected later needs no line here.
DESKTOP = "דסקטופ"  # @i18n-ok: the app's short name, as he says it (msg 6690)
DESKTOP_WORDS = ("claude-desktop", "claude_desktop", "claude desktop", "desktop", "קלוד-דסקטופ", "קלוד דסקטופ", "דסקטופ")  # @i18n-ok
_KEPT = {"at": 0.0, "map": {}}


#: the Claude app's names said BESIDE a model in a message («היי אופוס קלוד דסקטופ …»): only whole names, never a
#: word his sentence may hold («דסקטופ קרס» — the second reader of DGO-3908)
DESKTOP_SAID = ("claude-desktop", "claude_desktop", "claude desktop", "קלוד-דסקטופ", "קלוד דסקטופ")  # @i18n-ok
#: the owner's name for Anthropic's own API (platform.claude.com), 2026-12-21: «קלוד-פלטפורם» — the catalog calls it
#: «anthropic» («Anthropic · Claude»)
PLATFORM_SAID = ("claude-platform", "claude_platform", "claude platform", "platform.claude.com",
                 "קלוד-פלטפורם", "קלוד פלטפורם", "קלוד-פלטפורמה", "קלוד פלטפורמה")  # @i18n-ok


def provider_id(name, doc, exact: bool = False) -> str:
    """The provider a word names, as a route keeps it: CLAUDE for the Claude app (DESKTOP_WORDS, «claude»), a catalog
    provider's id by its id or name («claude-platform», «glm», «openrouter») — "" for a word that names none. `exact`
    (a provider said inside his sentence): only a whole id or a whole name, never a word of one («platform»)."""
    n = str(name or "").strip().lstrip("/@").rstrip(".:,;!?").lower()
    if not n:
        return ""
    if n in (DESKTOP_SAID if exact else DESKTOP_WORDS + (CLAUDE,)):
        return CLAUDE
    provs = providers(doc)
    if n in PLATFORM_SAID:                                 # «קלוד-פלטפורם»: Anthropic's API, whatever its route id
        p = next((p for p in provs if p[0].lower() == "claude-platform"), None) \
            or next((p for p in provs if p[0].lower() == "anthropic" or "anthropic" in p[1].lower()), None)
        return p[0] if p else ""
    if exact:
        p = next((p for p in provs if n in (p[0].lower(), p[1].strip().lower())), None)
        if not p and hebrew(n) and len(sounds(n)) >= HEARD_MIN:      # «פנה», «אופן» are p-n, as «openai» is (heard's rule)
            # «קלוד-פלטפורם» (the owner's own words, 2026-12-21): a Hebrew name, each part sounding as the id's part,
            # so a provider connected later is said in Hebrew with no line here (msg 5344's rule)
            parts = [x for x in re.split(r"[\s\-_]+", n) if x]
            p = next((p for p in provs if len(parts) == len(p[0].split("-")) and len(parts) > 0
                      and all(sounds_like(a, b) for a, b in zip(parts, p[0].lower().split("-")))), None)
    else:
        p = _provider(n, provs) or _provider(n, provs, by_name=True)
    return p[0] if p else ""


def kept_providers() -> dict:
    """`azaria.providers` — {model word: provider id}, a model's default provider (DGO-3908); {} when unread. Read at
    most every 5 s: resolve asks it at every name."""
    if time.time() - _KEPT["at"] > 5:
        try:
            got = _server().load_settings()["azaria"].get("providers") or {}
            _KEPT["map"] = {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}
        except Exception as e:  # noqa: BLE001
            log("the models' providers were not read (%s)" % str(e)[:120])
        _KEPT["at"] = time.time()
    return _KEPT["map"]


def set_model_provider(model: str, provider: str) -> dict:
    """«הגדר ספק <מודל> <ספק>»: `azaria.providers[model] = provider`; "" provider takes it away (the model's own
    default again). Raises the settings' ValueError / OSError like set_group_model."""
    _KEPT["at"] = 0.0
    return _server().save_settings({"azaria": {"providers": {word(model): provider}}})


def split_pick(arg: str, doc):
    """«אופוס claude-platform» / «claude-platform אופוס» → ("opus", "claude-platform's id"): a model's words and a
    provider said beside them, either order; (word(arg), "") when no word of it names a provider."""
    words = str(arg or "").split()
    n = len(words)
    if short_provider(" ".join(words), doc) == CLAUDE:           # «קלוד דסקטופ» alone names the app and no model: never
        return word(arg), ""                               # «קלוד» (Sonnet) of the desktop (DGO-3949's second reader)
    # the provider's words at the end or at the start, one word or two («קלוד דסקטופ»)
    for lo, hi in ((n - 2, n), (n - 1, n), (0, 2), (0, 1)):
        if lo < 0 or hi - lo >= n:
            continue
        said = " ".join(words[lo:hi])
        # «הגדר מודל אופוס דסקטופ» (msg 6963, DGO-3949): a set command holds names only, never a sentence, so the
        # app's short name counts here; beside a model in a message it still does not (DESKTOP_SAID)
        pid = provider_id(said, doc, exact=True) or short_provider(said, doc)
        rest = " ".join(words[:lo] + words[hi:])
        if pid and rest and resolve("%s/%s" % (pid, word(rest)), doc):
            return word(rest), pid
    return word(arg), ""


def kept_model():
    """What `azaria.model` holds: a name he chose, OFF_KEPT, or "" for nothing chosen — None when the settings could
    not be read (the message is then the answerer's, as before). Never raised."""
    try:
        return str(_server().load_settings()["azaria"].get("model") or "")
    except Exception as e:  # noqa: BLE001
        log("the group's model was not read (%s)" % str(e)[:120])
        return None


def group_model() -> str:
    """The name the group's plain messages go to (`azaria.model`, else DEFAULT_MODEL), "" for the answerer («/model
    off», or settings that were not read). Which plain messages the default takes is commands.chosen_name's: fewer than
    a name he chose."""
    kept = kept_model()
    if kept is None or kept in OFF:                       # «off», «azaria», «עזריה»: Azaria herself
        return ""
    return kept or DEFAULT_MODEL


def set_group_model(name: str) -> dict:
    """«הגדר מודל <שם>» / «/model <name>» keeps the name in `azaria.model` — OFF_KEPT for «/model off» (the answerer);
    "" takes the choice away (DEFAULT_MODEL again). → the settings now. Raises ValueError with the settings' own Hebrew
    line when they refuse it, OSError when the file cannot be written."""
    return _server().save_settings({"azaria": {"model": word(name) if name != OFF_KEPT else OFF_KEPT}})


def door_of(name) -> str:
    """The door the group's own session runs through for a model name — DERIVED, never chosen (DGO-3338 part 1): «claude»
    for a model of the Claude app (a family: «opus», «אופוס», «claude» → sonnet; «claude/<id>»; a «claude-…» id), «ds»
    (Azaria's own harness, which opens every API provider) for anything else, and for OFF_KEPT — Azaria herself. "" is
    DEFAULT_MODEL. A name only: the door's catalog is not asked, so a start never waits on it."""
    n = word(name) or DEFAULT_MODEL
    if n in OFF:
        return "ds"
    n = ALIASES.get(n, n)
    kept = kept_providers().get(n) if "/" not in n else ""
    doc = _CACHE["doc"]
    if kept and (not isinstance(doc, dict) or resolve("%s/%s" % (kept, n), doc)):
        # DGO-3908: the provider he set for this model — only one that has it (a typo, «claude-platfrom», is the
        # name's own door, exactly as resolve ignores it); before the catalog's first read, the setting as kept
        return CLAUDE if kept in (CLAUDE,) + DESKTOP_WORDS else "ds"
    if n in FAMILIES or n.split("/", 1)[0] in (CLAUDE,) + DESKTOP_WORDS or ("/" not in n and n.startswith(CLAUDE + "-")):
        return CLAUDE
    return "ds"


def session_pick(name, doc, engine: str) -> tuple:
    """The new session's own model, for the group's model `name` on the door's `engine` («claude» or «azaria») — every
    session Azaria opens runs on it (§4.4: the lanes, the group's own): ({"model": id}, "") on the Claude app;
    ({"provider", "model"}, "") on the harness, selected once the session exists (relay_group.start_session). ({}, why)
    when the catalog has no such model, it is another engine's, or it is OFF_KEPT: the session opens on the door's
    default, and the caller says why — never silently."""
    n = word(name) or DEFAULT_MODEL
    if n in OFF:
        return {}, ""
    pick = resolve(n, doc)
    if not pick:
        gone = sorted(m for m in unset_models() if m == n or (n in FAMILIES and n in m.split("-")))
        if gone:                                           # DGO-3967: said as that, never «not a model» / «empty»
            return {}, "not offered by the Claude app's picker (%s; asked again within %d h)" % (
                ", ".join(gone), UNSET_S // 3600)
        if door_of(n) == CLAUDE and not claude_models(doc):
            # the door lists the Claude app's models only when the app answers within 5 s (azaria engine.mjs): a
            # slow app is not a model gone — the caller waits for it, never opens on another (msg 4613)
            return {}, "not checked: the Claude app's model list came back empty"
        return {}, "not a model of this door" if providers(doc) or claude_models(doc) else \
            "not checked: the door's model list came back empty"
    if (pick["provider"] == CLAUDE) != (engine == CLAUDE):
        return {}, "a model of %s, not of this door's engine (%s)" % (pick["provider"], engine or "default")
    if pick["provider"] == CLAUDE:
        return {"model": pick["model"]}, ""
    return {"provider": pick["provider"], "model": pick["model"]}, ""


def model_line(name: str, doc) -> str:
    """The group's model as the group reads it: «אופוס · אנטרופיק · claude-opus-5-5» in a Hebrew DGO, by the names he says
    (msg 6690); «/dsp · DeepSeek · deepseek-v4-pro» for a name with none; «עזריה» for none; a name no longer connected
    says so (its messages are the answerer's until it is back)."""
    w = dgo_words()
    if not name:
        return w["azaria"]
    pick = resolve(name, doc)
    # never a provider's refusal or its balance here: «/model» names the choice, nothing about the provider's balance
    # (the owner, msg 4714: «תפסיק לציין שהייתרה … נגמרה או בכל ספק אחר … ולא צריך לציין את זה שוב ושוב»). The refusal
    # is in the office's log and on DGO-2750 only.
    said, prov = said_name(name.rpartition("/")[2]), provider_name(pick["provider"], doc) if pick else ""
    if w["hebrew"] and pick and (hebrew(said) or hebrew(prov)):      # «אופוס · אנטרופיק · claude-opus-5-5», «גלם · glm-5.4»
        return " · ".join(dict.fromkeys([said] * hebrew(said) + [prov, ltr(pick["model"])]))
    return ("%s · %s" % (ltr("/" + name), runs_on(pick, doc)) if pick
            else w["off_line"] % ltr("/" + name))


def hebrew_provider(pid: str, doc) -> str:
    """A provider's Hebrew name as Azaria's catalog gives it (`he`, bina's adapter/model-facts.mjs: the one home, msg 6699) —
    «אנטרופיק», «אופן ראוטר»; the Claude app's own short name; "" when it has none (an Azaria from before the names)."""
    if pid == CLAUDE:
        return DESKTOP
    return next((str(g.get("he") or "") for g in (doc if isinstance(doc, dict) else {}).get("groups") or []
                 if isinstance(g, dict) and g.get("id") == pid), "")


def short_provider(said: str, doc) -> str:
    """The provider one of these short names means — «דסקטופ», «אופן ראוטר», «אופן-ראוטר», «קודינג» — or "". They are words of
    talk as well («היי אופוס דסקטופ קרס»), so beside a model in a message they stay in his text (with_provider)."""
    n = " ".join(str(said or "").strip(".:,;!? ").lower().replace("-", " ").split())
    if n in [w.replace("-", " ") for w in DESKTOP_WORDS]:
        return CLAUDE
    return next((p[0] for p in providers(doc) if n and n == hebrew_provider(p[0], doc)), "")


def provider_name(pid: str, doc) -> str:
    """What a provider is called in a list, as he can say it back after a model («היי אופוס אנטרופיק»): its Hebrew name in a
    Hebrew DGO, when it is this provider the word reaches (of two routes of one name, the second is its id); else its id."""
    w, he = dgo_words(), hebrew_provider(pid, doc)
    if w["hebrew"] and he and short_provider(he, doc) == pid:
        return he
    return ltr("claude-desktop" if pid == CLAUDE else pid) if w["hebrew"] else "claude-desktop" if pid == CLAUDE else pid


def said_name(name: str) -> str:
    """A short name as he says it in a Hebrew DGO: «opus» → «אופוס», «ds» → «דיפסיק»; the name itself elsewhere."""
    he = next((k for k, v in HEBREW_MODELS.items() if v == name and hebrew(k)), "") if dgo_words()["hebrew"] else ""
    return he or name


def effort_name(level: str) -> str:
    """The level as he says it («אקסטרה») in a Hebrew DGO; the Claude app's own name («Extra») elsewhere."""
    he = next((k for k, v in efforts.WORDS.items() if v == (level or efforts.DEFAULT) and hebrew(k)), "")
    return he if he and dgo_words()["hebrew"] else efforts.name(level)


def facts_of(doc, pid: str) -> list:
    """One provider's models (or the Claude app's) as Azaria's catalog gives them, with their facts."""
    doc = doc if isinstance(doc, dict) else {}
    ms = doc.get("models") if pid == CLAUDE else next((g.get("models") for g in doc.get("groups") or []
                                                       if isinstance(g, dict) and g.get("id") == pid), None)
    return [m for m in ms or [] if isinstance(m, dict)]


def scores(doc, pid: str) -> dict:
    """{model id: its score} of one provider (or of the Claude app), as Azaria's catalog gives them (`score`: the Artificial
    Analysis index, adapter/model-facts.mjs, DGO-3889); a model the index does not rate is not here."""
    return {str(m.get("id")): m["score"] for m in facts_of(doc, pid) if isinstance(m.get("score"), (int, float))}


def hebrew_names(doc, pid: str) -> dict:
    """{model id: its Hebrew name} of one provider, as the same catalog gives them (`he`: «קלוד אופוס 5.5», msg 6690: «לא טוב
    באנגלית»); {} in a DGO that reads no Hebrew, and from an Azaria older than the names: its lists stay as they were."""
    return {str(m.get("id")): m["he"] for m in facts_of(doc, pid) if isinstance(m.get("he"), str) and m["he"]} \
        if dgo_words()["hebrew"] else {}


def in_order(ids, rated=None) -> list:
    """A provider's models as a person chooses among them (msg 6530): the best rated first, then the newest first, a stronger
    Claude family before a weaker one of the same version (FAMILIES), and never the dated twin of a model that is listed
    without its date («claude-opus-4-5» and «claude-opus-4-5-20251101»). By letters, Anthropic's list hid Opus 5.5 and
    Sonnet 5.5 behind «+8» (msg 6676)."""
    have, rated = {i.lower() for i in ids}, rated or {}
    kept = [i for i in ids if re.sub(r"-\d{8}$", "", i.lower()) not in have or not re.search(r"-\d{8}$", i)]

    def key(i):                  # «…-preview-04-2026» is a month and a year, and «8x22b» a size: neither is a version
        v = _version(re.sub(r"-\d{2}-20\d{2}$|\d+x\d+b", "", i.lower()))
        fam = next((n for n, f in enumerate(FAMILIES) if f in i.lower().split("-")), len(FAMILIES))
        return -rated.get(i, 0), tuple(-x for x in (v[0] + (0, 0, 0, 0))[:4]), fam          # «5.5» before «5»
    return sorted(kept, key=key)


#: the models of one provider a list shows: all of a company's own; a gateway has hundreds, so its first ones. A list that
#: would not fit one message (LIST_CHARS; a bot's reply is cut at 4,000) shows fewer of each, and says how many more
LIST_MOST, GATEWAY_MOST, LIST_CHARS = (40, 16, 8, 4), 12, 3800
#: …and of a provider whose models have Hebrew names, a line each: its first ones, the best rated; «מודלים <ספק>» has the rest
NAMED_MOST = 5


def provider_called(said: str, doc) -> str:
    """The provider a list's own name for it means («אנטרופיק», «דסקטופ», «glm-coding»), or "": «מודלים אנטרופיק»."""
    n = MARKS.sub("", str(said or "")).strip(" .:,;!?«»\"").lower()
    for g in _GERESH[1:]:
        n = n.replace(g, "'")                    # «ג׳מיני», «ג’מיני»: a phone's geresh (named's rule)
    ids = [CLAUDE] * bool(claude_models(doc)) + [p[0] for p in providers(doc)]
    pid = short_provider(n, doc) or next((p for p in ids if n in (p.lower(), provider_name(p, doc).strip(LRI + PDI).lower())), "")
    if not pid:                                  # «גמיני», «google»: one word of a route's id, when one provider alone has it
        w = named(n) or n
        has = [p for p in ids if w in p.lower().split("-")]
        pid = has[0] if len(has) == 1 else ""
    return pid if pid in ids else ""


def models_list(name: str, doc, only: str = "") -> str:
    """«מודלים» / «/model» alone: the group's model and level now, every provider with its models in order (in_order), each
    with its score, the names that go to it when he names no provider, and how to choose — in names connected here. A
    provider whose models have Hebrew names: a line each, its first NAMED_MOST. `only`, one provider («מודלים אנטרופיק»):
    every model of it, a line each with the id «/model» takes."""
    w = dgo_words()
    groups = ([(CLAUDE, "Claude Desktop", claude_models(doc))] if claude_models(doc) else []) + providers(doc)
    groups = [p for p in groups if p[0] == only] if only else groups
    default_for = {}
    for n in list(FAMILIES) + [a for a in ALIASES if a not in HEBREW_MODELS or HEBREW_MODELS[a] == a] \
            + sorted(kept_providers()):
        pid, said = resolve(n, doc).get("provider"), said_name(n)
        if pid and said not in default_for.setdefault(pid, []) and (said != n or not w["hebrew"]):
            default_for[pid].append(said)
    head = [w["group_model"] + model_line(name, doc), w["effort_now"] % effort_name(kept_effort()), ""]
    tail = ["", *how(name, doc)] if groups else [w["no_models"]]
    for most in (100, 60) + LIST_MOST if only else LIST_MOST:
        out, rated_any = [], False
        for p in groups:
            pid, label, rated, names = p[0], p[1], scores(doc, p[0]), hebrew_names(doc, p[0])
            ms, said = in_order(p[2], rated), provider_name(pid, doc)
            top = most if only else min(most, NAMED_MOST) if names else min(most, GATEWAY_MOST) if gateway(p) else most
            rated_any = rated_any or any(m in rated for m in ms[:top])
            out.append("• %s · %s" % ((said, ltr(label)) if hebrew(said) else (label, said)))
            top += names != {} and len(ms) == top + 1                # one more is that one, not «ועוד 1»
            if names or only:
                out += ["   %s%s%s" % (names.get(m) or ltr(m), " (%g)" % rated[m] if m in rated else "",
                                       " · " + ltr(m) if only and names.get(m) else "") for m in ms[:top]]
                out += ["   " + ((w["more"] % (len(ms) - top)).lstrip(" ·") if only else w["more_of"] % (len(ms) - top, said))] * (len(ms) > top)
            else:
                out.append("   " + ltr(" · ".join("%s (%g)" % (m, rated[m]) if m in rated else m for m in ms[:top]))
                           + (w["more"] % (len(ms) - top) if len(ms) > top else ""))
            if default_for.get(pid):
                out.append(w["default_of"] % ", ".join(default_for[pid]))
        text = "\n".join(head + out + tail[:1] + [w["scored"]] * rated_any + tail[1:])
        if len(text) <= LIST_CHARS:
            break
    return text


def how(name: str, doc) -> list:
    """How to choose, in words that work here: a model said with a provider it does not go to by itself; with none such, a
    model alone."""
    w = dgo_words()
    names = [n for n in dict.fromkeys([str(name or "").rpartition("/")[2], *FAMILIES[1:], FAMILIES[0], "ds", "gemini"])
             if said_model(n, doc) and (hebrew(said_name(n)) or not w["hebrew"]) and providers_of(n, doc)]
    for n in names:
        line = how_of(n, doc)
        if line:
            return [line, w["how"] % said_name(n)]
    return [w["how_one"] % ((said_name(names[0]),) * 2), w["how"] % said_name(names[0])] if names else []


def said_model(name: str, doc) -> bool:
    """Is it a model's name as a greeting or a list's command hears one: his fixed words, a Claude family, or a Latin word
    of a model's own name («glm», «glimmer») — never a whole id («glm-5.4») and never a company («google», «Amazon»: in
    an office those are suppliers). No network."""
    n = str(name or "").strip().lower()
    if named(n) or n in FAMILIES or n in ALIASES and n != "google":
        return True
    return bool(n) and not hebrew(n) and (n in spoken(doc) or n in families(doc)) \
        and any(n in _id_words(i) for p in providers(doc) for i in p[2])


def how_of(name: str, doc) -> str:
    """The line that says how to choose this model at another provider than its own, or "" when there is none."""
    other = next((p for p in providers_of(name, doc) if p != resolve(word(name), doc)), None) \
        if said_model(name, doc) or said_model(word(name), doc) else None
    return dgo_words()["how_of"] % ((said_name(word(name)), provider_name(other["provider"], doc)) * 2) if other else ""


def providers_of(name: str, doc) -> list:
    """[{provider, model}] — every connected provider that has the model a name means, the one it goes to by itself first
    (none, when that is a door that lists nothing now: the Claude app, for «opus» on a DGO with only Anthropic's API)."""
    n = word(name)
    first = resolve(n, doc)
    out = [first] if first else []
    for pid in ([CLAUDE] if claude_models(doc) else []) + [p[0] for p in providers(doc)]:
        if pid != first.get("provider"):
            pick = resolve("%s/%s" % (pid, n), doc)
            if pick.get("provider") == pid:
                out.append(pick)
    return out


def providers_list(name: str, doc) -> str:
    """«ספקים אופוס» (msg 6690: «מחזיר רשימה של הספקים למודל אופוס»): each provider that has it, by the name to say, with the
    model it runs there; the one it goes to when none is said is first and marked; then how to choose another of them."""
    w, picks = dgo_words(), providers_of(name, doc)
    if not picks:
        return names_line(name, doc)
    labels = {CLAUDE: "Claude Desktop", **{p[0]: p[1] for p in providers(doc)}}
    own, line = resolve(word(name), doc), how_of(name, doc)
    return "\n".join([w["providers_of"] % said_name(word(name))] + [
        "• %s · %s · %s%s" % (provider_name(p["provider"], doc), ltr(labels[p["provider"]]), ltr(p["model"]),
                              w["the_default"] if p == own and len(picks) > 1 else "") for p in picks] + ["", line] * bool(line))


def providers_line(doc) -> str:
    """The providers a model can be set on (DGO-3908), by the names to say: «דסקטופ · אנטרופיק · גלם …»."""
    return " · ".join(provider_name(pid, doc) for pid in
                      [CLAUDE] * bool(claude_models(doc)) + [p[0] for p in providers(doc)])


def names_line(name: str, doc) -> str:
    """The one line for a name nothing connected answers to: the names that do, each with the catalog's own label — a
    short name only when it routes back to its own provider, else the full id."""
    provs, w = providers(doc), dgo_words()
    if not provs:
        return w["no_provider"] % ltr("@" + name)
    ids = [p[0] for p in provs]

    def shown(pid):
        s = short(pid, [o for o in ids if o != pid])
        return s if resolve(s, doc).get("provider") == pid else pid
    return w["no_such"] % (ltr("@" + name), " · ".join(
        "%s (%s)" % (ltr("@" + shown(pid)), label) for pid, label, _ in provs))


def catalog(door, fresh: bool = False):
    """The door's model catalog with its presets (GET /v1/models, /v1/presets), kept CATALOG_S. Raises when the door
    does not answer and nothing was read before (or `fresh` is asked); a stale copy is kept over a refresh that failed —
    else «@ds …» in the «addressed» mode was neither routed nor a request, and vanished (the second reader,
    2026-12-03). The presets are best effort (without them a session starts on the office's own preset)."""
    if fresh or _CACHE["doc"] is None or time.time() - _CACHE["at"] > CATALOG_S:
        try:
            doc = door("GET", "/v1/models", None)
        except Exception:  # noqa: BLE001
            if fresh or _CACHE["doc"] is None:
                raise
            _CACHE["at"] = time.time() - CATALOG_S + 60      # asked again in a minute, not at every message (the
            return _CACHE["doc"]                             # main loop would wait out the door's timeout each time)
        doc = doc if isinstance(doc, dict) else {}
        if not doc.get("models"):
            # the door lists the Claude app's models beside its own only while that app is the office's default; on
            # another default they are asked for (`?engine=claude`, azaria engine.mjs `models`) — «/fable» opens its
            # session with `engine: claude` on any default (DGO-3134: the HP's default became DeepSeek on 2026-12-06,
            # and the families left the menu). Best effort: a door that does not know the word answers as before.
            try:
                got = door("GET", "/v1/models?engine=claude", None)
                if isinstance(got, dict) and got.get("models"):
                    doc["models"] = got["models"]
            except Exception:  # noqa: BLE001
                pass
        if not doc.get("models") and isinstance(_CACHE["doc"], dict) and _CACHE["doc"].get("models"):
            # the door lists the Claude app's models only when the app answers it within 5 s (azaria engine.mjs
            # `models`): one slow answer is not the app gone — «/fable», a reply to its session and the menu keep the
            # last it listed (the second reader)
            doc["models"] = _CACHE["doc"]["models"]
        try:
            got = door("GET", "/v1/presets", None) or {}
            doc["_presets"] = [str(p.get("id")) for p in got.get("presets") or [] if isinstance(p, dict)]
        except Exception:  # noqa: BLE001
            doc["_presets"] = []
        _CACHE.update(doc=doc, at=time.time())
        try:                                                 # a provider no Hebrew word reaches is said once, when
            quiet = unspoken(doc)                            # the catalog first shows it (DGO-3551, G137)
            if quiet and quiet != _CACHE.get("unspoken"):
                log("no Hebrew word reaches %s — every name of it is too short to be heard; give it one in "
                    "HEBREW_MODELS (G137, DGO-3551)" % ", ".join(quiet))
            _CACHE["unspoken"] = quiet
        except Exception:  # noqa: BLE001 — saying it never stops the catalog
            pass
    return _CACHE["doc"]


def known(name: str, door) -> bool:
    """Does a connected provider answer to the name? For the relay's «addressed» mode, from the catalog as last read; a
    door that does not answer says no (the message is then what it would have been without this file)."""
    try:
        return bool(resolve(name, catalog(door)))
    except Exception:  # noqa: BLE001
        return False


def usable(name: str, door) -> bool:
    """`known`: the group's model takes its messages whether or not its provider answers now. Until DGO-3158 a provider
    that refused the office (402, 401 — dropped.py, DGO-3119) lost them to the answerer until it answered again; the
    owner, msg 3979: «הכיוון הזה זה באג תפסיק לעשות ספקים דינמיים, מודל הוא קבוע ומשתנה על ידי מתוך השיחה או מהיישום
    עזריה בקבוצה». A refusal is said in his reply (route.error_line), and he changes the model (/model)."""
    return known(name, door)


def preset_for(pick: dict, doc) -> str:
    """The office's local preset for a local route (azaria presetPairing), when the door offers it; "" = the office's
    own default preset."""
    local = pick["provider"].startswith(LOCAL_ROUTES)
    return LOCAL_PRESET if local and LOCAL_PRESET in ((doc or {}).get("_presets") or []) else ""


# ── what the session is told, and what it answered ────────────────────────────────────────────────────────────
def brief(name: str, pick: dict, line: str, chat: str, sender: str, n, said: str = None) -> str:
    """The session's first message: who chose it and how, the message as the answerer would have read it (its quote,
    its file), the office's tools, and how its answer reaches the group — nothing more. The owner, msg 2562: «נוכל פשוט
    להגיד לדיפסיק לסגור את הפינה»: the session does the work end to end with the desk's own tools and carries the message
    on the desk itself. Msg 2575: what an agent will or won't do is its own, and the route writes none of it down — the
    one rule here is the relay's: it posts the last words, so the session does not post them a second time. Msgs
    2670/2671 (DGO-2758): his reply shows the model's words as they are written, so the session answers him FIRST —
    the desk records the message by itself, and any desk work comes after the answer, never before it."""
    head = [x for x in (line or "").splitlines() if not x.startswith("desk:")]
    # the language of the reply (DGO-3486, msg 4834): the office's own language, unless the person wrote in another —
    # then the language they wrote in. `said` is his own words; a caller that has none passes the message line, whose
    # first line is «TG: … msg N <his words>».
    if said is None:
        said = " ".join(head)
        if " msg " in said:
            said = said.split(" msg ", 1)[1].split(" ", 1)[-1]
    reply = language.reply_code(said) if language is not None else "he"
    in_lang = language.name(reply) if language is not None else "Hebrew"
    return "\n".join(
        # @i18n-ok: the brief is the model's, in English; «…» quotes Hebrew as the group writes it (her name, his words)
        ["You are Azaria («עזריה», always masculine in Hebrew), the office's agent, on %s/%s: %s chose this model for "
         "this one message in the group «%s» — by «@%s» at its start, by the group's «/model», or by writing a new "
         "message, which is always a session of its own (DGO-2753, msg 4031). This session is that message's own."
         % (pick["provider"], pick["model"], sender or "the sender", chat or "?", name)
         # The owner, msg 8439: told the model's name alone, he read it as an API provider he has no credit with (DGO-4355)
         + (" Asked which model answers, say its real name and that it runs in the DGO's own Claude app, on the "
            "subscription signed in there, not on API credit." if pick["provider"] == CLAUDE else ""), ""] + head + [
            "",
            "1. Answer him in %s (the office's language — or the language he wrote in, when that is another). He sees "
            "your answer in the group as you write it, from its first word: what you "
            "write in a message that calls a tool is never shown to him, so start the answer itself — never a line "
            "about what you are about to do or check." % in_lang,
            "2. When the answer needs the office, use its tools first: `./dgo …` (its CLI: `./dgo computers exec "
            "<computer> …`, the office browser `./dgo b42 …`, items `./dgo project-pln …`), bash, the files — and do "
            "what is asked, end to end.",
            # @i18n-ok: quotes the Hebrew words that promise work («נשאר…», «עוד לא…»)
            "3. The desk has recorded msg %s by itself and the relay closes it with your answer: no desk step stands "
            "before answering him. Closed means forgotten — nobody carries it further. So when your answer leaves "
            "ANYTHING open (work not finished, a fix that is not live yet, a check you still owe), it goes on the desk "
            "before you end: `./dgo telegram desk take %s DGO-…` — or BS-…, EXU-…, the item of its subject (one that "
            "exists, or one you open for it: `./dgo project-pln tasks new <PROJECT> \"…\"` — the subject's project, "
            "msg 5672: BS for Bina Solutions' own business, DGO for the product and its code, the client's code for a "
            "client's work, e.g. EXU, EXX, EXR), "
            "`desk promise` for what you said will happen, and `desk done %s --proof "
            "…` only once he can see it. «נשאר…» or «עוד לא…» in an answer with no item is work nobody will do."
            % (n, n, n),
            "4. Your LAST message is the reply: the relay posts it in the group under that message, so end with it, in "
            "%s, and do not post it in the group yourself (it would be there twice)." % in_lang,
            "5. A link you give him must open from his phone: the office's public console, as `./dgo` prints it — "
            "never `localhost`, a `.localhost` name, a container's name or an IP (the relay blanks those out, and he is "
            "left with no link). When he must fill something in himself, give the ready link to that exact place."
            + (" The group is heard through the office's bot: nothing here needs a Telegram account, so never send "
               "him to connect one." if os.environ.get("RELAY_SOURCE") == "bot" else ""),
            # The owner, msg 3360 (2026-12-06): «זה באג שאתה מסתבך כל פעם עם קבצי המדיה זה חייב להיות ממש ברור» —
            # twice in one hour a session told him its files were not there while this one command fetched them.
            # @i18n-ok: «[תמונה]» is relay_group.media_line's marker, as the brief carries it
            "6. His message came with a file when its line says so («[תמונה] … its file, one command»). Run that "
            "exact command before you write him anything: `./dgo telegram media <chat_id> <message_id>`. It saves "
            "the file and PRINTS ITS PATH (the default is /tmp/tg-<chat>-<message_id>) — open THAT path with the read "
            "tool, and a photo is part of the request, never a detail beside it. The line names a command, never a "
            "place: do not look for the file in the checkout, do not deduce a path, and never tell him a file is "
            "missing or that «the media files are not here» before that command has answered. If it fails, quote "
            "its own error, word for word.",
            # The owner, msg 3375: «במקום ללכת לבדוק את ההודעה הקודמת היית אמור פשוט לתת את התשובה … מה שכבר ידוע
            # אמור לצאת ישר … וגם הפירמוט של ההודעה הסופית לא יצא טוב». Two rules, one cause: he had the text in hand
            # and got a lookup plus a scrambled block instead of the answer.
            # @i18n-ok: quotes the owner's words, as he said them
            "7. What is already in front of you IS the answer (the owner, msg 3375): his own words from earlier in this "
            "lane — the text he sent, a quote of it, a figure he gave — are answered straight from them. Going back to "
            "fetch or re-check what you already have is the bug he named («לא כל פעם בירורים»); a lookup is for what "
            "is genuinely unknown, never for what you already read.",
            "8. Write the reply so the phone shows it right (the owner, msg 3375): a line stays a plain line that "
            "starts in %s, and a block of figures goes between ``` lines — it is sent as ONE monospace block "
            "(the fences themselves are not shown). Never leave a fence open, never nest a block inside a sentence, "
            "and never wrap the whole message in one." % in_lang,
            # Measured 2026-12-11 (DGO-3244, the Shabbat's model A/B, msg 990001): DeepSeek had the answer in ~70 s
            # and kept checking for 4 more minutes; on 990000 it took 12 minutes to name one item it found early.
            # The same rule for every model: he waits for the answer, not for its proof of every corner.
            "9. The moment you can answer what he asked, write it. A check after that is only for something that "
            "could CHANGE the answer — at most two more commands — and anything else you would like to verify is "
            "said in one line at the end, as what you will check next, not done before he hears from you.",
            # The owner, msg 6765 (2026-12-21): a request to do something is worked to the end in this turn — the
            # model starts with what it needs, runs until it is complete, and never tires him with mid-work stops.
            "10. When he asks you to DO something (not a question), work it to the end in this turn: start from "
            "everything you need to know, do the work and verify it against real output, and only then write the "
            "answer. Do not stop mid-work for a question, a status report or an «I will continue next» — this turn "
            "is the task. Between commands, write him a short line (never more than 6 commands in a row without "
            "one); that short line is not the end of the turn.",
            # @i18n-ok: quotes the owner's word, as he said it (msg 9337; say_group.yes_given holds the other way out)
            "11. Never ask his «כן» for what he asked for or approved (msg 9337): do it, say what is live. Ask only "
            "about money, deleting somebody's data, a client's server."])


#: The reasons a turn ends WITHOUT having finished — the bina-claude adapter's own: «idle» (its Stop hooks never closed
#: it: the app or its process died, an API error, a usage limit), «interrupted» (another message opened a turn over
#: it), «cancelled» (Esc on the screen). Whatever such a turn wrote last is not its answer: mostly a line about its next
#: tool. The owner, msg 5662 («תדווח באג שהשתמש באנגלית»): the Claude app restarted at 2026-12-17 21:56:29Z, both
#: open routes' turns ended «idle», and «Analysis is ready. I'm recording it on DGO-2027…» and «Opened DGO-3621.
#: Attaching his two photos…» were posted as the answers to his Hebrew messages 5643 and 5649. azaria ends a finished
#: turn «done».
UNFINISHED = frozenset(("idle", "interrupted", "cancelled"))
#: The Claude app's own refusals, which end a turn «idle» with no Stop summary (the second reader, 14 days of the HP's
#: transcripts: «Your organization has disabled Claude subscription access…» ×58, «API Error: … EAI_AGAIN» ×34,
#: «Prompt is too long» ×21, «API Error: … certificate has expired» ×9): a refusal, said as one — never «cut»
APP_REFUSED = re.compile(r"^(?:API Error:|Prompt is too long|Your organization has disabled Claude subscription access)")


def cap_line(text) -> bool:
    """The Claude app's usage-cap sentence («You've hit your weekly limit · resets …»): its limit, not an answer — one
    short line only, so an answer that merely says «limit» is his answer (one rule for outcome, Words and conclude)."""
    text = str(text or "").strip()
    return bool(CAP.search(text)) and len(text) <= 160 and "\n" not in text


def outcome(events: list) -> tuple:
    """The session's last finished turn (agent.v1 events, oldest first) → ("answer", its last words that called no tool) · ("error", the
    provider's refusal: {message, code, status}) · ("stopped", who) when a person stopped it · ("empty", why it stopped —
    `max-tokens`, measured on the Dell) when it ended with nothing said · ("cut", why) when it ended before it finished (UNFINISHED) · ("", "") while no turn has
    ended. A refusal ends the turn as `turn.end` with reason {kind: error} (measured: DeepSeek's 402)."""
    evs = [e for e in events or [] if isinstance(e, dict)]
    ends = [i for i, e in enumerate(evs) if e.get("type") == "turn.end"]
    if not ends:
        return "", ""
    end = ends[-1]
    start = max([i for i, e in enumerate(evs[:end]) if e.get("type") == "turn.start"] or [-1])
    reason = evs[end].get("reason")
    if isinstance(reason, dict) and reason.get("kind") == "error":
        err = reason.get("error")
        return "error", err if isinstance(err, dict) else {"message": str(err or "")}
    # (`update`: the provider itself says the line is the model's word between commands, DGO-4537 — never an answer)
    said = [e for e in evs[start + 1:end] if e.get("type") == "assistant" and str(e.get("text") or "").strip()
            and not e.get("update")]
    # a line written with a tool call is its narration («בודק…»), never the answer (msg 2671): its tool calls carry the
    # same number; when every line was one, the last is still better than nothing
    tooled = {e.get("seq") for e in evs[start + 1:end] if e.get("type") == "tool.call" and e.get("seq") is not None}
    said = [e for e in said if e.get("seq") not in tooled] or said
    # «.» is the session's way to add nothing (unsaid): the DGO's Stop hook sent it back after its answer, and what it
    # wrote before is the answer still. Taken as the answer itself, a whole answer of 936 characters was told to the
    # group as «ended with nothing said» (msg 9422, DGO-3683). A line its tools followed was work, and is no answer.
    while len(said) > 1 and said[-1]["text"].strip() == ".":
        after = [e.get("type") for e in evs[evs.index(said[-2]) + 1:end]]
        if "tool.call" in after and "hook" not in after[:after.index("tool.call")]:
            break
        said.pop()
    said = [e["text"] for e in said]
    why = str(reason.get("kind") or "") if isinstance(reason, dict) else str(reason or "")
    if why == "aborted":
        # Azaria's own engine ends every turn that was stopped so (DGO-3360): by a person ({kind: user}: the screen's
        # button, `dgo azaria stop`, the door's cancel) or by its engine going down ({kind: disposed}). Its last line
        # was posted as his answer («Let me check the files.»), and a turn with none was «ended with nothing said».
        who = reason.get("reason") if isinstance(reason, dict) and isinstance(reason.get("reason"), dict) else {}
        return ("stopped", "user") if who.get("kind") == "user" else ("cut", "aborted")
    if why in UNFINISHED:
        last = said[-1].strip() if said else ""
        if cap_line(last):
            return "answer", last     # the Claude app's cap line ends its turn «idle»: conclude says it as its limit
        if APP_REFUSED.search(last) and "\n" not in last:
            return "error", {"message": last}   # the app's own refusal ends «idle» too: said as one, with its words
        return "cut", why             # a turn cut before it finished: its last words are no answer (msg 5662)
    return ("answer", said[-1].strip()) if said else ("empty", why)


#: a provider's words that name a place inside the office (a URL, a host:port) never reach the group
INSIDE = re.compile(r"://|\b[\w.-]+:\d{2,5}\b")


_CODE = re.compile(r'"code"\s*:\s*(\d{3})\b')
_MSG = re.compile(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"')


def inner(err: dict) -> dict:
    """The provider's own status and sentence when the harness wrapped them: Gemini's 402 came as
    {"code": "PI_AI_ERROR", "message": "{\"error\":{\"message\":\"{\\n \\\"error\\\": {\\n \\\"code\\\": 402, …"} —
    the group read «PI_AI_ERROR» and the provider never left the route (12-11 17:1x: «Your prepayment credits are
    depleted», DGO-3244, DGO-3237). An error that has a numeric status is returned as it is."""
    err = dict(err) if isinstance(err, dict) else {}
    if re.match(r"\s*\d{3}\b", str(err.get("status") or "")):
        return spent(err)
    text = str(err.get("message") or "")
    flat = text
    for _ in range(4):                           # the nesting is JSON in a string in JSON: unescape, look again
        flat = flat.replace('\\"', '"').replace("\\n", " ").replace("\\\\", "\\")
    codes = _CODE.findall(flat)
    if codes:
        err["status"] = int(codes[-1])           # the innermost: the provider's own
        msgs = [m for m in _MSG.findall(flat) if m.strip() and not m.lstrip().startswith("{")]
        if msgs:
            err["message"] = msgs[-1]
    return spent(err)


def spent(err: dict) -> dict:
    """A refusal whose words say the balance is spent is a 402, whatever status the provider put it under: Z.ai answers
    an empty account «429: {"code":"1113", … Please recharge.}», which _CODE cannot read (four digits, quoted) — the
    group would have read «Insufficient balance … Please recharge» word for word (msg 4714: never in the group).
    dropped.turn_status is the lanes' own reading (DGO-3337)."""
    if dropped is not None:
        st = dropped.turn_status(err)
        if dropped.refusal(st) and not dropped.refusal(err.get("status")):
            err["status"] = dropped.refusal(st)     # the number alone: a message read as status is no line (the reader)
    return err


#: the provider blocked the request itself, under its own terms — not a fault, and asking again as it is gets the same
TERMS = re.compile(r"terms of (?:service|use)|usage polic(?:y|ies)|acceptable use", re.I)


def error_line(pick: dict, err: dict) -> str:
    """A provider's refusal as one plain line: who refused, its status and its own words, without the request id and
    without a sentence that names an address. Its reason stays: a block under the provider's terms came with a link to
    them, all its words were dropped for that link, and he read «PI_AI_ERROR» four times (msgs 6930-6934, DGO-3945)."""
    err = err if isinstance(err, dict) else {}
    words = re.sub(r"\s*\(request_id:[^)]*\)", "", str(err.get("message") or "")).strip()
    words = re.sub(r"\*{2,}\S*", "***", words)  # a key's masked end («Your api key: ****abcd») — quick.py's own rule
    words = " ".join(s for s in re.split(r"(?<=[.!?])\s+", " ".join(words.split())) if not INSIDE.search(s))[:200]
    status = str(err.get("status") or "").strip()
    is402 = status.endswith("402")
    if is402 or err.get("code") == "MISSING_CREDENTIAL":
        words = ""               # «Insufficient Balance» is the provider's balance: never in the group (msg 4714) — nor
        #                          the engine's own advice on where a key is stored, with its variable's name (DGO-3524)
    w = dgo_words()
    if TERMS.search(words):
        return w["no_answer"] % (ltr("%s/%s" % (pick["provider"], pick["model"])), w["terms"], "")
    code = str(err.get("code") or "")        # the harness's name for «something else» says nothing to him
    said = " ".join(x for x in (status, words) if x) or (code if code != "PI_AI_ERROR" else "") or w["error"]
    # never «נגמרה היתרה» (the owner, msg 4714): a 402 is said as an ordinary «the provider is not answering»
    return w["no_answer"] % (ltr("%s/%s" % (pick["provider"], pick["model"])), ltr(said),
                             w["is402"] if is402 else w["is401"] if status == "401" else "")


# ── the office's default model, kept ─────────────────────────────────────────────────────────────────────────
def limit_line(text: str) -> str:
    """The provider's own words naming a spent balance or a time cap → the sentence the group gets, or "" (DGO-2937).

    WHY IT IS HERE TOO. The owner's ask (msg 3343): «אם נגמר הטוקנים בספק מסוים (גם api וגם יישום) … אם אני שולח היי
    למודל שנגמר זמנית … זה צריך להופיע לי פה בקבוצה». The answerer's own path names it (`relay_group.limit_of`, the
    canonical one, with `Answerer.LIMITS`); a ROUTED «@model» turn that raised never did — it fell to «תקלה בדלת
    הסוכנים», which sends the reader to the wrong layer. This is the same reading of the same words, kept here because
    `route` may not import `relay_group` (relay_group imports route); the two are held equal by test_route and
    test_deaf, and the day one of them moves, the other follows.

    Never the provider's own sentence: it may carry an address or a key's tail — only WHAT ran out, and that it is the
    provider's. The balance is never named (msg 4714): a spent balance is said as an ordinary outage."""
    low = str(text or "").lower()
    if not any(k in low for k in LIMIT_WORDS):
        return ""
    w = dgo_words()
    if "rate_limit_exceeded" in low or "quota exceeded" in low:
        return w["rate"]
    if ("weekly limit" in low or "daily limit" in low or "5-hour limit" in low or "session limit" in low
            or "hit your limit" in low or "you've reached your limit" in low):
        when = ""
        at = low.find("resets ")
        if at != -1:
            when = " " + str(text)[at:at + 70].split(")")[0].replace("resets ", "").strip() + ")"
        return w["cap"] % ((w["resets"] + when) if when else "")
    if "usage limit reached" in low or "exceeded your current quota" in low:
        return w["plan_cap"]
    return w["down"]


#: the same words `Answerer.LIMITS` carries (relay_group) — a limit said by a provider, in its own English or Hebrew
LIMIT_WORDS = ("credit balance is too low", "insufficient balance", "insufficient credits", "out of credits",
               "exceeded your current quota", "usage limit reached", "quota exceeded", "rate_limit_exceeded",
               "hit your weekly limit", "hit your limit", "hit your 5-hour limit", "hit your daily limit",
               "hit your session limit",
               "you've reached your limit")  # no bare «resets »: an answer that says it is no limit (DGO-3244)


#: a provider's own cap, said as its whole reply (the Claude app, msg 4085) — conclude takes it for a refusal. Any one
#: word before «limit», not a list of periods: «You've hit your session limit · resets 5pm» was not on the list, went
#: out as his answer and closed 4687, 4689 and 4691 under 💯 (msg 4693, DGO-3329)
CAP = re.compile(r"hit your (?:[\w-]+ )?limit|you've reached your limit|usage limit reached", re.I)


def _same(a: dict, b: dict) -> bool:
    return all(str(a.get(k) or "") == str(b.get(k) or "") for k in ("provider", "model", "reasoningEffort"))


def keep_default(door, before: dict, pick: dict, pause=time.sleep, tries: int = 10, every: float = 0.5) -> str:
    """After a select on a session: the office's default as it was before it. "kept" when it never moved (the harness
    saves in the background, so it is read for `tries` × `every` s); "restored" when it named this route's model and was
    put back; "theirs" when it names another model (a person chose since: it stands); "lost" when it could not be read
    or put back; "unread" when no default was known before. Never raises: the caller says "lost" and "unread" on the
    office's board."""
    if not before.get("provider") or not before.get("model"):
        return "unread"
    try:
        def now():
            return default_of(door("GET", "/v1/models", None))
        d = now()
        for _ in range(tries):
            if not _same(d, before):
                break
            pause(every)
            d = now()
        if _same(d, before):
            return "kept"
        if (d.get("provider"), d.get("model")) != (pick["provider"], pick["model"]):
            return "theirs"
        k = str((door("POST", "/v1/sessions", {"engine": "azaria", "title": "DGO-2753: the office's default model, "
                                               "put back after a «@» route"}) or {}).get("id") or "")
        if not k:
            return "lost"
        try:
            # `default: True`: a door that keeps a session's select off the default (azaria DGO-3645) puts it back only
            # when asked; an older one saves every select, this one too
            door("POST", "/v1/sessions/%s/model" % k, dict(
                {"provider": before["provider"], "model": before["model"], "default": True},
                **({"effort": before["reasoningEffort"]} if before.get("reasoningEffort") else {})))
        finally:
            try:
                door("POST", "/v1/sessions/%s/archive" % k, {})
            except Exception as e:  # noqa: BLE001 — a blank session left in the list, nothing more
                log("the put-back's own session %s was not archived (%s)" % (k, str(e)[:120]))
        for _ in range(tries):
            if _same(now(), before):
                return "restored"
            pause(every)
        return "lost"
    except Exception as e:  # noqa: BLE001 — said by the caller, on the board
        log("the office's default model was not kept (%s)" % str(e)[:160])
        return "lost"


# ── the desk ─────────────────────────────────────────────────────────────────────────────────────────────────
def _desk(ctx, what: str, fn):
    """One step on the desk, on a redis connection of its own: a route may run for hours, and a connection opened at its
    start may be gone at its end (the Redis class never reconnects). Best effort: a refused write costs the record,
    never the reply."""
    if desk is None:
        return None
    r = None
    try:
        r = ctx.redis_fn()
        return fn(r)
    except Exception as e:  # noqa: BLE001
        log("the desk did not take %s (%s)" % (what, str(e)[:160]))
        return None
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass


def lease(r, data) -> bool:
    """One route per message: the relay delivers at least once, so a replay meets a route that ran or is running — held
    for as long as a route may run, and after that a message the desk shows answered or finished is never routed again.
    A redis that refuses the write lets it run (once is worth more than never); a lost connection is raised, so the loop
    reconnects and reads the message again."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    try:
        if desk is not None:
            rec = desk.load(r, chat, msg)
            if rec and rec.get("state") not in desk.OPEN:
                return False
            # the reader's opening (OPENED) is already his reply, and its echo may count as an answer: not this one's
            if desk.answers_of(r, chat, msg) and not r.cmd("GET", OPENED_KEY % (chat, msg)):
                return False
        return r.cmd("SET", LEASE % (chat, msg), str(int(time.time())), "NX", "EX", int(WAIT_S) + SLACK_S) == "OK"
    except Exception as e:  # noqa: BLE001
        if isinstance(e, OSError) and not str(e).startswith("redis refused"):
            raise
        log("msg %s: the lease was not written (%s) — the route runs" % (msg, str(e)[:120]))
        return True


def held(r, data) -> bool:
    """Does a route hold this message (its lease)? The relay's loop skips one that does (DGO-2758). A lost connection
    is raised, as with the lease; a redis that refuses says no, and the loop takes the message as before."""
    try:
        return bool(r.cmd("GET", LEASE % (data.get("chat_id"), data.get("message_id"))))
    except Exception as e:  # noqa: BLE001
        if isinstance(e, OSError) and not str(e).startswith("redis refused"):
            raise
        return False


ROUTED = "routed by the owner's choice to "


def hold(ctx, data, label: str, until: float, clock=time.time, again: bool = False) -> None:
    """While the session works the request is its own: a promise holds it out of the sweep, lanes.hold out of the lanes
    (a lane would put a Claude worker on the message he sent elsewhere), and `routed` keeps an edit of it from the
    answerer (relay_group). The promise and the hold end by themselves at `until`; release() ends them sooner.

    `again` (goes_on, DGO-3990): the route is followed on. The route's own promise moves to the new end; a promise made
    since by anyone else — the session's own «desk promise» — is the newest word on the request and stays as it was
    said, never superseded by a second line of the route's."""
    chat, msg = data.get("chat_id"), data.get("message_id")

    def step(r):
        try:
            # the lanes' hold first, and whatever the promise below does: a record with odd promises once left the
            # request with no hold at all (the reader of 96d603664)
            if hasattr(lanes, "hold"):       # a lanes.py from before DGO-2753 has none: then only its own guard (a
                lanes.hold(r, "%s:%s" % (chat, msg), until, clock)   # request touched in the last 30 min) keeps a lane off
        finally:
            rec = desk.load(r, chat, msg)
            if rec and rec.get("state") in desk.OPEN:
                rec["routed"] = label
                # the newest promise still open: one kept, superseded or ended (release) is nobody's word any more
                last = next((p for p in reversed(rec.get("promises") or []) if isinstance(p, dict) and not (
                    p.get("kept") or p.get("superseded") or p.get("ended"))), None) if again else None
                if last is None:
                    rec = desk.promise(rec, ROUTED + "%s: a session of its own answers, and the relay posts its answer "
                                            "as the reply" % label, hours=max(0.1, (until - clock()) / 3600))
                elif str(last.get("what") or "").startswith(ROUTED):
                    last["due"] = time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                time.gmtime(time.time() + max(360.0, until - clock())))
                desk.store(r, rec)
    _desk(ctx, "the route's hold", step)


def release(ctx, data, clock=time.time) -> None:
    """The route gave up: the request is the desk's again, now — its promise ENDED (never «kept»: nothing was posted;
    4511's record said kept: true with no reply to it in the group, DGO-2613), the lanes' hold ended, an edit reaches
    the answerer again."""
    chat, msg = data.get("chat_id"), data.get("message_id")

    def step(r):
        rec = desk.load(r, chat, msg)
        if rec and rec.get("state") in desk.OPEN:
            rec.pop("routed", None)
            for p in rec.get("promises") or []:
                if str(p.get("what") or "").startswith(ROUTED) and not p.get("kept"):
                    p["ended"] = p.get("ended") or desk.now()
            desk.store(r, rec)
        if hasattr(lanes, "hold"):
            lanes.hold(r, "%s:%s" % (chat, msg), clock(), clock)
    _desk(ctx, "the route's release", step)


def acked(ctx, data):
    """The reply carrying the model's first words under this message (ACK), or None — on a connection of its own."""
    try:
        got = ctx.redis_fn().cmd("GET", ACK % (data.get("chat_id"), data.get("message_id")))
    except Exception as e:  # noqa: BLE001 — without it the route replies as it always did
        log("msg %s: its first reply was not looked up (%s)" % (data.get("message_id"), str(e)[:120]))
        return None
    got = got.decode() if isinstance(got, bytes) else got
    return int(got) if got and str(got).isdigit() else None


def said_of(ctx, data) -> list:
    """Every reply below this message that the route sent, in order — [(id, its words)] (ANS) — or []. One kept before
    DGO-3143 is a single number, the reply the answer was being written into: its words are the group's memory of it."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    try:
        got = ctx.redis_fn().cmd("GET", ANS % (chat, msg))
    except Exception as e:  # noqa: BLE001 — without it the end of the turn sends what it has, as a message of its own
        log("msg %s: what its route said was not looked up (%s)" % (msg, str(e)[:120]))
        return []
    got = got.decode() if isinstance(got, bytes) else got
    if got and str(got).isdigit():
        return [(int(got), recalled(ctx, chat, int(got)))]
    try:
        rows = json.loads(got) if got else []
    except ValueError:
        return []
    return [(int(i), str(t or "")) for i, t in (rows if isinstance(rows, list) else [])
            if isinstance(i, int) or str(i).isdigit()]


def recalled(ctx, chat, mid) -> str:
    """The words of one of the bot's messages, as the group's memory holds them (desk.recall), or "" — without the
    direction marks its echo carries (RLM): they would make its first word another word (under)."""
    got = str((_desk(ctx, "the words of msg %s" % mid, lambda r: desk.recall(r, chat, mid)) or {}).get("text") or "")
    return _MARKS.sub("", got).strip()


def keep_said(ctx, data, said) -> None:
    """The ledger of the replies below this message, kept (ANS) — or forgotten (`said` empty: a route anew)."""
    key = ANS % (data.get("chat_id"), data.get("message_id"))
    try:
        r = ctx.redis_fn()
        try:
            if said:
                r.cmd("SET", key, json.dumps([[i, t] for i, t in said], ensure_ascii=False), "EX", str(ACK_TTL_S))
            else:
                r.cmd("DEL", key)
        finally:
            if hasattr(r, "close"):
                r.close()
    except Exception as e:  # noqa: BLE001 — this run still knows it; a restart's end then sends what it has
        log("msg %s: what its route said was not kept (%s)" % (data.get("message_id"), str(e)[:120]))


def unsaid(lead: str, said, text: str) -> str:
    """What of `text` the group was not told yet below his message. `lead`: all the model's opening wrote; `said`: the
    words of every reply below his message, in order (the opening's own among them). Never the opening again (opened:
    a model that writes it again, or a second hello after a greeting), never words already sent, and when `text`
    starts with what was sent, only its rest — "" when nothing is new. «.» is the session's way to add nothing."""
    t = (under(lead, opened(lead, text)) if lead else str(text or "")).strip()
    if not t or t == ".":
        return ""
    sent = [s for s in said if s and s.strip()]
    # a message sent already, word for word — never words found INSIDE one: «כן» is in «סוכן», «למעלה.» ends
    # «בודק אם השרת למעלה.», and either is an answer of its own (the second reader)
    if " ".join(t.split()) in {" ".join(s.split()) for s in sent}:
        return ""
    for k in range(len(sent)):
        rest = under("\n\n".join(sent[k:]), t)
        if rest != t:                    # it starts with the last of what was sent: only what comes after it
            return rest
    # the same answer written again: a session sent back after it wrote all of it anew, 7 and 9 of its 11 paragraphs
    # letter for letter, and the group read it three times in four minutes (DGO-4765). Where half of three paragraphs
    # or more were sent already, those stay out — and one that differs by a single number goes, it may be the correction
    parts = [x.strip() for x in t.split("\n\n") if x.strip()]
    plain = lambda x: " ".join(x.replace(RLM, "").split())  # noqa: E731
    told = {plain(x) for s in sent for x in s.split("\n\n")}
    new = [x for x in parts if plain(x) not in told]
    if len(parts) >= 3 and 2 * len(new) <= len(parts):
        return "\n\n".join(new)
    return t


def pieces(text: str) -> list:
    """`text` as messages of PART characters at most, cut where a paragraph, a line or a word ends."""
    left, out = text.strip(), []
    while len(left) > PART:
        cut = max(left.rfind("\n\n", 0, PART), left.rfind("\n", 0, PART))
        cut = cut if cut > PART // 2 else left.rfind(" ", 0, PART)
        cut = cut if cut > PART // 2 else PART
        out.append(left[:cut].strip())
        left = left[cut:].strip()
    return out + ([left] if left else [])


#: the line naming a reply's model and provider (via, DGO-3871) went out below this message: once, whichever of the
#: opening, a step or the end goes first
VIA = "dgo:desk:route-via:%s:%s"


def via_top(ctx, data) -> str:
    """The line the next message below his opens with — `data["via"]` (set by _route and ask_early) and its line break
    — while no message below his has carried it (VIA); "" otherwise. When nothing can say, this run's own memory does:
    a second copy of that one line is a smaller fault than none."""
    line = str(data.get("via") or "")
    if not line or data.get("via_said"):
        return ""
    r = None
    try:
        r = ctx.redis_fn()
        if r.cmd("GET", VIA % (data.get("chat_id"), data.get("message_id"))):
            data["via_said"] = True
            return ""
    except Exception:  # noqa: BLE001
        pass
    finally:
        if r is not None and hasattr(r, "close"):
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass
    return line + "\n"


def via_said(ctx, data) -> None:
    """The line went out below his message: never again (VIA, kept as long as the replies' ledger)."""
    data["via_said"] = True
    r = None
    try:
        r = ctx.redis_fn()
        r.cmd("SET", VIA % (data.get("chat_id"), data.get("message_id")), "1", "EX", str(ACK_TTL_S))
    except Exception as e:  # noqa: BLE001 — this run remembers it; a restart may say it once more
        log("msg %s: that its provider's line went out was not kept (%s)" % (data.get("message_id"), str(e)[:120]))
    finally:
        if r is not None and hasattr(r, "close"):
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass


#: AN ANSWER THE NETWORK DID NOT TAKE (DGO-4017). At the Examplef office Telegram was out of reach from 16:37Z to 17:21Z
#: on 2026-12-22: the answer to msg 283 met «Connection reset by peer», and waited for the relay's next restart, which
#: could be days. A send that surely never left (commands.never_left) now waits here, on the route's own thread, and goes
#: out when Telegram is reached again; a restart meanwhile takes the route up from FLIGHT, as before.
OUT_WAIT_S = float(os.environ.get("ROUTE_OUT_WAIT_SECONDS") or 6 * 3600)
OUT_PAUSES = (15, 30, 60)            # seconds between tries, the last one for as long as it takes


def aside(ctx, data, label: str, sid: str, clock=time.time) -> None:
    """A route whose answer waits for Telegram (once_back) has nothing more to do in its session: it leaves the session's
    line, so the reply waiting behind it goes in now, and what holds the request — the lease, the desk's promise, the
    lanes' hold — lasts as long as the wait may: nobody else answers it meanwhile."""
    leave_all(sid, data.get("message_id"))
    renew(ctx, data, label, clock() + OUT_WAIT_S, OUT_WAIT_S, clock)


def once_back(ctx, data, way, body: str, wait, clock=time.monotonic, pause=time.sleep):
    """`body`, which `way` did not send, sent once Telegram is reached → its id, or None: it may have gone after all, it
    was refused, the request was closed meanwhile, or OUT_WAIT_S passed. `wait()` is called when the wait begins
    (aside)."""
    never = getattr(ctx.bot, "unreached", None)
    if never is None or not never():
        return None
    chat, msg, began, n = data.get("chat_id"), data.get("message_id"), clock(), 0
    log("msg %s: the answer never left — it waits for Telegram to be reached again" % msg)
    wait()
    while clock() - began < OUT_WAIT_S:
        pause(OUT_PAUSES[min(n, len(OUT_PAUSES) - 1)])
        n += 1
        rec = _desk(ctx, "the request (msg %s)" % msg, lambda r: desk.load(r, chat, msg))
        if rec and rec.get("state") not in desk.OPEN:
            log("msg %s: the request is %s — its answer, still waiting, is not posted" % (msg, rec.get("state")))
            flight_end(ctx, data)
            return None
        sent = way(chat, msg, body)
        if sent:
            log("msg %s: the answer went out %d s after it was first tried" % (msg, clock() - began))
            return sent
        if not never():
            return None              # this time it may have gone, or Telegram refused it: never again
    return None


def post(ctx, data, text: str, send=None, wait=None, said=()) -> list:
    """`text` below his message as new messages (pieces) → [(id, words)] of those that went out. `send`: the way out
    (the bot's reply, or First's open line). The first that does not go out ends it: it may have gone (a timeout), and
    is never sent again — but, with `wait` (aside), one that surely never left goes out when it can (once_back), and each
    piece goes in the ledger after `said` the moment it is out: a restart during the wait sends only the rest. The first message below his carries its provider's line when its model has more than one
    (via_top: `data["via"]`, set once the pick is known) — never kept in the ledger, which holds the model's words."""
    chat, msg, out = data.get("chat_id"), data.get("message_id"), []
    top = via_top(ctx, data)
    for part in pieces(text):
        way, body = send or ctx.bot.reply, top + opening(part) + part            # each line its own mark (via)
        if send is None and data.get("keys"):                         # a refusal's buttons (taps.offer), under its line
            way = functools.partial(way, keys=data.pop("keys"))
        sent = way(chat, msg, body) or (once_back(ctx, data, way, body, wait) if wait else None)
        if not sent:
            break
        if top:
            via_said(ctx, data)
            top = ""
        out.append((sent, part))
        if wait:
            keep_said(ctx, data, list(said) + out)
    return out


class Acker:
    """A «@<model>» message — or a plain reply to a model's answer (msg 2994) — started the moment the bot's reader hears
    it (DGO-2758), on a thread of its own fed by the reader's hand-on: `offer` only queues, so the poll never waits. Only
    a message the relay will route — a name a connected provider answers to (`known`, the catalog as last read), or a
    reply `start` finds a session for — from a person who may command (`may`); `start`
    takes it as the relay's loop would — its desk record, its mark, its route — so it never waits behind that loop
    (relay_group.ROUTE_NOW, the desk's decision); without it, or when it declines, the loop takes it, as before. The bot
    says nothing of its own here: the first reply is the model's first words (the route's `words`)."""

    def __init__(self, bot, door, redis_fn, may, event_of, clock=time.time, start=None):
        self.bot, self.door, self.redis_fn, self.may, self.event_of, self.clock = bot, door, redis_fn, may, event_of, clock
        self.start = start
        self.q = queue.Queue(maxsize=200)
        self.warming = None

    def offer(self, msg) -> None:
        try:
            self.q.put_nowait((self.clock(), msg))
        except queue.Full:
            log("msg %s: not answered at once (the queue is full)" % (msg or {}).get("message_id"))

    def warm(self) -> None:
        """The catalog and the bot's token, read while nothing waits on them: the first answer must wait on neither the
        door nor the vault (a catalog older than half its life is read again; the token keeps its own hour)."""
        try:
            if _CACHE["doc"] is None or time.time() - _CACHE["at"] > CATALOG_S / 2:
                catalog(self.door, fresh=True)
                _catalog_ok()
        except Exception as e:  # noqa: BLE001 — read again at the next quiet moment
            log("the catalog was not read ahead (%s)" % str(e)[:120])
            # …AND THE OFFICE IS TOLD, ONCE (the owner, msg 3581: «למה לא התקדמת כל הלילה?» — 2026-12-07 the vault
            # refused azaria's token 1,740 times between 23:45Z and 06:00Z, every lane that tried to open a session
            # was refused, and the group sat still for six hours with that fact in a log nobody reads). One line on
            # the office's board when it starts failing, one when it recovers: a door that stays shut is news.
            _catalog_failure(e)
        try:
            if hasattr(self.bot, "token"):
                self.bot.token()
        except Exception as e:  # noqa: BLE001
            log("the bot's token was not read ahead (%s)" % str(e)[:80])
        q = quick.shared() if quick is not None else None
        if q is not None:                # the model's key and the open lines to it and to Telegram, on their own thread
            q.warm_soon()

    def warm_soon(self) -> None:
        """warm() on a thread of its own, one at a time: a catalog read the door answers slowly (load 35–44 on the HP,
        2026-12-02) never holds a message in this reader's queue."""
        if self.warming is not None and self.warming.is_alive():
            return
        self.warming = threading.Thread(target=self.warm, daemon=True, name="route-ack-warm")
        self.warming.start()

    def run(self, stop) -> None:
        self.warm_soon()
        while not stop.is_set():
            try:
                heard, msg = self.q.get(timeout=WARM_S)
            except queue.Empty:
                self.warm_soon()
                continue
            try:
                self.ack(msg, heard)
            except Exception as e:  # noqa: BLE001 — the loop still takes it, as it did before the reader could
                log("msg %s: not started from the reader (%s)" % ((msg or {}).get("message_id"), str(e)[:160]))

    def ack(self, msg, heard=None) -> bool:
        """→ whether its route started from here (the lease keeps it to one route, whichever side is first). A plain
        reply is offered to `start` too: the relay's start (commands.routed → replied) continues the session that answered
        the message it replies to (msg 2994, DGO-2778), so it never waits behind the loop's hand-over to the answerer —
        on 2026-12-04 his photo reply msg 3134 to a «@ds» answer stood unanswered behind a hand-over the answerer could not
        take (it was at a prompt), while his text reply 3144 went on in its session (msg 3138)."""
        ev = self.event_of(msg) or ()
        data = ev[2] if len(ev) > 2 and isinstance(ev[2], dict) else {}
        hit = None if data.get("forwarded_from") else parse(data.get("text") or "", os.environ.get("RELAY_BOT_USERNAME") or "")
        heard = heard or self.clock()
        # a plain message is offered too where the group chose its model («/model», DGO-2861): `start` decides
        if not hit and not data.get("reply_to") and not group_model():
            return False
        if self.start is None or not self.may(data):
            return False
        if not hit:
            started = self._start(ev, data, heard)
            if started:
                log("msg %s: %s started from the reader, %.2f s after the bot heard it" % (
                    data.get("message_id"), "a reply to msg %s" % data.get("reply_to") if data.get("reply_to")
                    else "a message on the group's model", self.clock() - heard))
            return started
        if not known(hit[0], self.door):
            return False
        checked = self.clock()
        early = ask_early(data, hit[0], hit[1], self.door, self.clock)
        # its words are his reply as they come, while the relay records the message — unless its route was first
        opened = (early is not None and early.first is None and mark_opened(self.redis_fn, data)
                  and open_early(early, _Voice(self.bot, self.redis_fn), data))
        started = self._start(ev, data, heard)
        log("msg %s: «@%s» %s, %.2f s after the bot heard it (its checks %.2f s%s; the desk's record and lease %.2f s)" % (
            data.get("message_id"), hit[0], "started from the reader" if started else "left to the loop (held already)",
            self.clock() - heard, checked - heard, ", its opening shown from the reader" if opened else
            ", its opening asked of the model at once" if early else "", self.clock() - checked))
        return started

    def _start(self, ev, data, heard) -> bool:
        """The relay's own start (relay_group.ROUTE_NOW), as its loop would take the message: True when it routed it."""
        return bool(self.start({"id": "", "type": ev[0] if ev else "message.new", "app": "telegram", "data": data,
                                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(heard))}))


#: THE MODEL ASKED WHILE THE RELAY RECORDS THE MESSAGE (DGO-2758). His «@deepseek» messages of 2026-12-02 (2728–2744)
#: waited 0.55–1.36 s between the bot hearing them and their route beginning — the desk's record, the lease, the route's
#: thread — and only then was the model asked (its first word 0.42–1.00 s later). So the reader asks the model for the
#: opening the moment its checks pass, and the route's ask() shows what came meanwhile: nothing is said in the group
#: before the route holds its lease. Only a plain message: a reply's quote and a file are read by the route itself.
_EARLY, _EARLY_LOCK = {}, threading.Lock()
#: a message whose route has taken (or looked for) its opening: the reader neither asks the model for it again nor opens
#: one, so the group never sees two openings (the second reader) — decided here, under _EARLY_LOCK, not in redis
_TAKEN = {}
EARLY_S = 120                    # an opening no route took within this is let go
#: SHOWN BEFORE THE RELAY'S RECORD (DGO-2758, msg 2651: «אות ראשונה בתוך פחות מ 1s»). With the opening asked early, his
#: first letter still waited for the relay's record and lease (0.55–1.36 s on msgs 2728–2744): measured in the deployed
#: relay 2026-12-02 15:5xZ, first letter 0.64–1.45 s after the bot heard him, exactly that wait plus Telegram. So the
#: reader shows the opening as the model writes it, marked once per message (OPENED_KEY), while the relay records it.
#: The route's own lease stays what it was — taken by whichever of the reader and the loop comes first — and that route,
#: in this same process, finds the opening shown (take_early) and continues it. Not the lease itself: a reader holding
#: it before its route existed let a loop that skipped the message lose it when that route then failed (second reader).
OPENED_KEY = "dgo:desk:route-opened:%s:%s"


class _Voice:
    """What First needs of a route's context, from the reader's own: the bot, and a redis connection of its own."""

    def __init__(self, bot, redis_fn):
        self.bot, self.redis_fn = bot, redis_fn


def mark_opened(redis_fn, data) -> bool:
    """True once per message: the reader shows its opening (OPENED_KEY) — never for one the desk shows finished or
    answered, never twice (a batch the bot's reader is handed again)."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    r = None
    try:
        r = redis_fn()
        if desk is not None:
            rec = desk.load(r, chat, msg)
            if (rec and rec.get("state") not in desk.OPEN) or desk.answers_of(r, chat, msg):
                return False
        return r.cmd("SET", OPENED_KEY % (chat, msg), str(int(time.time())), "NX", "EX", int(WAIT_S) + 900) == "OK"
    except Exception as e:  # noqa: BLE001 — then the opening waits for the route, as before
        log("msg %s: the reader did not show its opening (%s)" % (msg, str(e)[:120]))
        return False
    finally:
        try:
            if r is not None and hasattr(r, "close"):
                r.close()
        except Exception:  # noqa: BLE001
            pass


class Early:
    """One opening, asked of the model on a thread of its own; its words wait here, in order, for the route — or are
    shown from the reader at once (`open`), and the route then finds them shown."""

    def __init__(self, q, pick: dict, system: str, text: str, clock=time.time):
        self.q, self.pick, self.at, self.clock = q, pick, clock(), clock
        self.pieces, self.done, self.error = [], False, None
        self.first, self.word, self.why, self.shown, self.taken = None, None, "", threading.Event(), False
        self.cond = threading.Condition()
        threading.Thread(target=self._read, args=(q, system, text), daemon=True, name="route-early").start()

    def open(self, ctx, data) -> None:
        """Show the opening in his reply as the model writes it, on a thread of its own (First)."""
        self.first = First(ctx, data, self.q, self.clock)
        threading.Thread(target=self._show, daemon=True, name="route-opening").start()

    def _show(self) -> None:
        got = ""
        try:
            for piece in self.stream(self.pick, "", ""):
                if self.word is None:
                    self.word = self.clock() - self.at
                got += piece
                self.first.show(got)
            self.first.show(got, final=True)
        except Exception as e:  # noqa: BLE001 — what he sees so far stays; the route says why
            self.why = str(e)[:200]
            held_back(self.first, got)
        finally:
            self.shown.set()

    def _read(self, q, system, text) -> None:
        try:
            for piece in q.stream(self.pick, system, text):
                with self.cond:
                    self.pieces.append(piece)
                    self.cond.notify_all()
        except Exception as e:  # noqa: BLE001 — the route's ask() says it, as it would have said its own
            with self.cond:
                self.error = e
        finally:
            with self.cond:
                self.done = True
                self.cond.notify_all()

    def stream(self, pick: dict, system: str, text: str):
        """The words as they come — those already here at once — with quick.Quick.stream's shape and patience: the first
        word within FIRST_S of the asking (and a margin), then READ_S between words."""
        i = 0
        while True:
            with self.cond:
                while i >= len(self.pieces) and not self.done:
                    wait = quick.READ_S if i else max(0.1, quick.FIRST_S + 2 - (self.clock() - self.at))
                    if not self.cond.wait(wait):
                        raise TimeoutError("the opening asked ahead stopped coming")
                if i < len(self.pieces):
                    piece = self.pieces[i]
                    i += 1
                elif self.error is not None:
                    raise self.error
                else:
                    return
            yield piece


def ask_early(data: dict, name: str, words: str, door, clock=time.time):
    """The model's opening asked from the bot's reader (_EARLY), for a message to a model quick.py can ask itself; None
    for a reply (its quote is read by the route, which asks itself), for a file, and for anything else."""
    q = quick.shared() if quick is not None else None
    # The owner, msg 3479 (2026-12-06): «לראות איך שיהיה על הוואן פלט על התמונה והטקסט בלי שלב הקריאה. כמו בקלוד וגמיני»
    # — with a file came a stage that only said it would open it («מיישם את הפקודה ומקבל את נתיב התמונה»). A file is
    # answered once, by a model that sees it: its opening waits for the picture, so the route asks it (ask), not the reader.
    if q is None or data.get("reply_to") or data.get("media"):
        return None
    try:
        doc = catalog(door)
        pick = resolve(name, doc)
    except Exception:  # noqa: BLE001 — the route reads the catalog again
        return None
    if not pick or not q.can(pick["provider"]) or quick.saturated():
        return None
    data["via"] = via(pick, doc)         # the opening shown from here opens with its provider's line (DGO-3871)
    key = (str(data.get("chat_id")), str(data.get("message_id")))
    with _EARLY_LOCK:
        # one not taken is let go after EARLY_S — one already shown waits longer for the loop that takes its message
        for k in [k for k, e in _EARLY.items() if clock() - e.at > (EARLY_S if e.first is None else WAIT_S / 18)]:
            del _EARLY[k]
        for k in [k for k, at in _TAKEN.items() if clock() - at > EARLY_S]:
            del _TAKEN[k]
        if key in _TAKEN:                # its route asks the model itself, or has its opening already
            return None
        if key in _EARLY:                # heard again (a batch handed over twice): the one asked first stands
            return _EARLY[key]
        sender = str(data.get("sender") or "")
        text = "TG: %s %s UTC msg %s %s" % (sender, time.strftime("%H:%M", time.gmtime(clock())),
                                            data.get("message_id"), data.get("text") or "")
        _EARLY[key] = early = Early(q, pick, quick.brief(name, pick, sender, said=str(data.get("text") or "")), text, clock)
    return early


def take_early(data: dict, pick: dict):
    """The opening the reader asked for this message, on this model — once; None when there is none."""
    key = (str(data.get("chat_id")), str(data.get("message_id")))
    with _EARLY_LOCK:
        early = _EARLY.pop(key, None)
        _TAKEN[key] = time.time()
        if early is not None:
            early.taken = True           # the reader opens it no more: this route shows it, or is waiting for it
    return early if early is not None and early.pick == pick else None


def open_early(early, ctx, data) -> bool:
    """The reader shows the opening — only while no route has taken it (the decision is _EARLY_LOCK's)."""
    with _EARLY_LOCK:
        if early.taken or early.first is not None:
            return False
        early.open(ctx, data)
        return True


#: AN ANSWER THAT ANNOUNCES A PICTURE MUST CARRY ONE (DGO-3215, the owner's msg 4092 «משהו פה משובש»): 4090 opened with
#: «הנה התמונה» and the group got text alone, so he spent a round looking for something that was never sent. The words
#: are what he reacts to, so the claim is corrected where it is made instead of being sent as it is.
# @i18n-ok: the words an answer is matched by
PICTURE_CLAIM = ("הנה התמונה", "הנה הצילום", "הנה התמונות", "התמונה לפניך", "מצרף תמונה", "מצרפת תמונה")
NO_PICTURE = WORDS["he"]["no_picture"]          # the Hebrew one by its old name


def no_picture(text: str, posted: bool) -> str:
    """`text` with a picture-announcement made honest when no attachment went with it (DGO-3215). `posted` — did this reply
    carry a file. Nothing else in the answer changes."""
    if posted or not text:
        return text
    out, w = str(text), dgo_words()
    # an English DGO's own claims too, beside the Hebrew ones — whole words («where is the picture» claims nothing),
    # a curly apostrophe as a straight one
    low = out.lower().replace("’", "'")
    claimed = any(c in out for c in PICTURE_CLAIM) or any(
        re.search(r"(?<![\w'])%s(?![\w'])" % re.escape(c), low) for c in w["claims"])
    if claimed and "⚠️" not in out:
        if w is not WORDS["he"] and language is not None:
            w = dgo_words(language.reply_code(out, "en"))     # the warning in the answer's own language
        return out + "\n\n" + w["no_picture"]
    return out


def say(ctx, data, text: str, drop_why: str = "", lead: str = "", said=None, fail_why: str = "", wait=None):
    """The reply, recorded as the request's answer; with `drop_why`, the request leaves the desk (💯) — with `fail_why`
    it leaves as a failure (💔: it never reached its model, msg 4665, DGO-3316) — only once the reply went out (he
    never saw one that did not), and never one carried under an item since. → the reply's id. Only
    what the group was not told yet below his message goes out (unsaid, against `said` — else ANS — and the opening
    `lead`), as NEW messages: nothing is ever rewritten (msg 3844). When all of it was said already (the session's «.»,
    a step Words sent), the last reply sent is the answer, and nothing is sent. `wait` (aside): the route's
    end, on its own thread — an answer the network did not take waits for it (once_back)."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    said = list(said_of(ctx, data) if said is None else said)
    new = unsaid(lead, [t for _, t in said], text)
    # a claim of a picture with no file under it is corrected before it goes (DGO-3215): he counts what he is told
    if new:
        looks_like_a_file = bool(re.search(r"https?://\S+(\.png|\.jpg|\.jpeg|\.webp)", new))
        new = no_picture(new, looks_like_a_file)
    out = post(ctx, data, new, wait=wait, said=said) if new else []
    if out:
        keep_said(ctx, data, said + out)  # a restart that takes this route up sends only what comes after these
    # all of it, or None: a long answer whose second piece did not go out is no answer yet — the next run sends the
    # rest (the ledger keeps what went), never an answer closed on its first piece (the second reader)
    sent = (out[-1][0] if len(out) == len(pieces(new)) else None) if new else (said[-1][0] if said else None)

    def step(r):
        desk.add_answer(r, chat, msg, sent)
        rec = desk.load(r, chat, msg) if drop_why or fail_why else None
        if rec and rec.get("state") in desk.OPEN and not rec.get("items"):
            end = desk.fail if fail_why else desk.drop
            desk.store(r, end(rec, "%s (msg %s)" % (fail_why or drop_why, sent), by="route"))
            ctx.bot.mark(chat, msg, desk.MARKS[rec["state"]])
    if sent:
        _desk(ctx, "the answer", step)
    return sent


#: How many minutes a catalog that cannot be read may stay broken before the board is told, and the last state said
#: (True = broken). Deliberately states, not counts: 1,740 identical log lines are one fact.
CATALOG_ALARM_S = 300
_CATALOG_ALARM = {"broken_since": None, "told": False}


def _catalog_failure(err) -> None:
    """The office hears that the group's door cannot be read — once when it starts, once when it recovers."""
    now = time.time()
    if _CATALOG_ALARM["broken_since"] is None:
        _CATALOG_ALARM["broken_since"] = now
    if _CATALOG_ALARM["told"] or now - _CATALOG_ALARM["broken_since"] < CATALOG_ALARM_S:
        return
    _CATALOG_ALARM["told"] = True
    title, body = dgo_words()["door_down"]
    _tell_board_static(title, body % (int((now - _CATALOG_ALARM["broken_since"]) // 60), str(err)[:200]))


def _catalog_ok() -> None:
    if _CATALOG_ALARM["broken_since"] is None:
        return
    mins = int((time.time() - _CATALOG_ALARM["broken_since"]) // 60)
    was_told = _CATALOG_ALARM["told"]
    _CATALOG_ALARM.update({"broken_since": None, "told": False})
    if was_told:
        title, body = dgo_words()["door_back"]
        _tell_board_static(title, body % mins)


def _tell_board_static(title: str, body: str) -> None:
    """The board, from a place with no route context: the office's notifications app, by address."""
    try:
        import json as _json
        import urllib.request as _rq
        # the board's own contract, as relay_group.notify uses it: POST /api/notifications, upserted by (source,
        # source_id), an «error» level is what the dashboard posts into the group
        url = (os.environ.get("NOTIFICATIONS_URL") or "http://notifications:8977") + "/api/notifications"
        body_b = _json.dumps({"source": "azaria-group-relay", "source_id": "catalog-unreadable",
                              "title": title, "body": body[:600], "level": "error",
                              "link": "/#/m/telegram"}, ensure_ascii=False).encode()
        _rq.urlopen(_rq.Request(url, data=body_b, method="POST",
                                headers={"content-type": "application/json"}), timeout=10).read()
        log("the board was told: %s" % title)
    except Exception as e:  # noqa: BLE001 — a board that cannot be told is not a reason to stop answering
        log("the board was not told (%s)" % str(e)[:120])


def tell_board(ctx, title: str, body: str) -> None:
    if getattr(ctx, "notify", None) is not None:
        try:
            ctx.notify("route-default", title, body, "error")
        except Exception as e:  # noqa: BLE001
            log("the board was not told (%s)" % str(e)[:120])


# ── a reply continues the session of the message it replies to ───────────────────────────────────────────────
#: THE OWNER'S RULE (msg 2994, 2026-12-03): «קודם כל אם מגיבים על הודעה אז זה תמיד ממשיך מהסשן של אותה הודעה (גם הודעה
#: שלך וגם שלי ככה שאם אני מגיב על הודעה שלי או שלך זה לא יוצר סשן חדש)». A routed message and the bot's own answer are
#: both kept against the session that spoke, so «@<model>» as a reply posts INTO that session on the same model, and only a
#: reply that names another model starts a session of its own — the model he names is never silently overridden.
SESSION = "dgo:desk:route-session"
#: How long one entry stays: the same window as a route in flight (FLIGHT_TTL, below) and for the same reason — a reply
#: comes within hours, never in a week. Without it the hash never expired, so redis held durable-looking state that no
#: store owned: `platform-base/redis/hooks/backup` stops every export on exactly that («a key with no TTL that is not a
#: bull/n8n internal is new durable state»), and the hash grew one field per answered message forever. Each EXPIRE
#: re-arms the whole hash, so it still grows while answers come at least weekly: it goes a week after the last one.
SESSION_TTL = 7 * 86400
_LABELS = {}                          # session id → «provider/model» as the door answered (session_label)
_LABELS_LOCK = threading.Lock()


def session_label(ctx, sid: str, chat=None) -> str:
    """«provider/model» of session `sid` as the door lists it now, or "" — asked once per session and kept for
    _labels. A message the agent posted to the group itself (say-group, DGO-3498) records its session's id alone; the
    model is the door's own answer, never a guess from the id's shape (a Claude app id `local_…`, a harness
    `session-…`). Best effort: no door, no answer → "" and the reply is no route's."""
    if not sid:
        return ""
    with _LABELS_LOCK:
        cached = _LABELS.get(sid)
    if cached:
        return cached
    try:
        row = (getattr(ctx, "door", None) or (lambda *a, **k: None))("GET", "/v1/sessions/%s" % sid, None) or {}
        m = row.get("model")
        label = ""
        if isinstance(m, dict) and m.get("provider") and m.get("model"):
            pid = str(m["provider"])
            if pid == "anthropic":            # the Claude app's own provider in bina-claude's rows: route's name is claude
                pid = CLAUDE
            label = "%s/%s" % (pid, m["model"])
    except Exception as e:  # noqa: BLE001
        log("session %s: its model was not read (%s)" % (sid, str(e)[:120]))
        return ""
    if label:
        with _LABELS_LOCK:
            _LABELS[sid] = label
    return label


def session_of(ctx, chat, msg):
    """(sid, label) of the session that answered `msg`, or None — a desk read of its own, never raised. An entry kept
    without a label (say-group: remember_session) has its session's model asked of the door now (session_label)."""
    got = {}

    def step(r):
        got["raw"] = r.cmd("HGET", SESSION, "%s:%s" % (chat, msg))

    _desk(ctx, "the session msg %s belongs to" % msg, step)
    raw = got.get("raw")
    if isinstance(raw, bytes):
        raw = raw.decode()
    try:
        pair = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    sid = str((pair or {}).get("sid") or "")
    if not sid:
        return None
    label = str(pair.get("label") or "") or session_label(ctx, sid, chat)
    return (sid, label)


def remember(ctx, chat, msg, sid: str, label: str) -> None:
    """Keep which session answered `msg`, so a reply to it continues that session (SESSION). Best effort: a lost write
    costs the rule once, never the answer."""

    def step(r):
        r.cmd("HSET", SESSION, "%s:%s" % (chat, msg), json.dumps({"sid": sid, "label": label}))
        r.cmd("EXPIRE", SESSION, SESSION_TTL)

    _desk(ctx, "the session of msg %s" % msg, step)


def forget(ctx, chat, msgs) -> None:
    """remember() undone for these messages: a reply to any of them is no session's any more (a promise that never
    became one, unstarted). Best effort, as remember."""

    def step(r):
        for m in msgs:
            if m is not None:
                r.cmd("HDEL", SESSION, "%s:%s" % (chat, m))

    _desk(ctx, "the sessions of msgs %s" % ", ".join(str(m) for m in msgs), step)


TAKEN = "taken"                         # in run()'s `held`: a session has the message (its start, or the post into it)
UNSTARTED_LINE = WORDS["he"]["unstarted"]      # the Hebrew ones by their old names (UNSTARTED_LINE, NO_SWITCH, KEPT)
#: THE OWNER'S RULE, msg 4613 (DGO-2753): «בטוח לא החלפת ספק אוטומטי … אם אני כותב לספק שנגמר או לא זמין זה פשוט מחזיר
#: לי הודעה שמסבירה מה קרה בקצרה». A route that cannot reach its model — the provider refused (402, 401, a cap), the
#: Claude app did not open the session or keeps no sign-in, the door broke — says so in one line and ENDS: the request
#: is never given back to the desk or handed to the answerer, which runs on another provider (DGO-3244 did both). He
#: chooses the next model himself: «היי <מודל>» for one message, «הגדר מודל <שם>» for the group.
NO_SWITCH = WORDS["he"]["no_switch"]
#: …said instead of NO_SWITCH when the request stays the desk's (desk_keeps, DGO-3538)
KEPT = WORDS["he"]["kept"]
UNSTARTED_WHY = "the Claude app did not open the new session for this message"


def desk_keeps(ctx, name: str, words: str, data, e=None, provider: str = "") -> bool:
    """Does a request whose route broke stay the desk's (DGO-3538)? When it has work in it (his words, or a file) and
    the desk's own sessions run on the provider it was routed to — the group on the Claude app (RELAY_ENGINE «claude»)
    and a Claude model routed — the sweep and the lanes take it with no switch of provider (msg 4613; DGO-3244 handed
    such requests to an answerer on DeepSeek). Msg 5235 «תן לשובי הרשאות מלאות» ended failed on the door's 409 and left
    every sweep and lane, found by hand twenty minutes later (msg 4920: «שוב לא מופיע בשום סשן ולא מתקדם לשום מקום»).
    Never one whose message may have reached the app after all (`e`, may_be_live): a session it starts late works on it,
    and a lane would be a second worker on his message (the second reader). `provider`, when the caller knows the one
    it was routed to (a route in flight keeps it), is asked instead of the catalog."""
    if not (str(words or "").strip() or data.get("media")):
        return False
    if e is not None and may_be_live(e):
        return False
    if os.environ.get("RELAY_ENGINE", "").strip() != CLAUDE:
        return False
    if provider:
        return provider == CLAUDE
    try:
        return (resolve(name, catalog(ctx.door)) or {}).get("provider") == CLAUDE
    except Exception:  # noqa: BLE001 — the door that just broke does not answer this either: the name says it (DGO-4721)
        return door_of(name) == CLAUDE


def work_of(text: str) -> str:
    """His words without the model's name that routed them (parse), as run() gives desk_keeps: a bare «@opus» is no
    work (the second reader of DGO-3826). A message that names no model (a reply that continues a session) is all
    words."""
    hit = parse(str(text or ""), os.environ.get("RELAY_BOT_USERNAME") or "")
    return hit[1] if hit else str(text or "")


def unstarted(ctx, data, line: str, name: str, e, clock=time.time, said: str = "",
              why: str = UNSTARTED_WHY, taken: bool = False, keep: bool = False) -> None:
    """A route whose new session never opened (Unstarted, msg 4052) — or whose door broke before it (4437/4440/4441
    went nowhere for the sweep's half hour, DGO-3244): he is told in one line what happened, and the request ENDS
    there — never handed to the answerer, which runs on another provider (NO_SWITCH, msg 4613). Nothing is left in
    flight or carried by the desk's sweep, so nothing goes nowhere silently either. `line` is kept for its callers.
    `taken`: a session has the message and only the door broke after it — a reply to it still continues that session
    (msg 4613: a reply goes to the model it answers), so it is not forgotten (the second reader).
    `keep` (desk_keeps, DGO-3538): a request with work in it, routed to the provider the desk itself runs on — said the
    same way, and it stays OPEN: the route lets go of it (release), the reason is noted on it, and the sweep and the
    lanes take it. `said` is the line in the DGO's language (dgo_words), the unstarted one when none is given."""
    msg = data.get("message_id")
    w = dgo_words()
    if not said and (getattr(e, "row", None) or {}).get("failed") == "signin-stale":
        # its start waited in the Claude app's line and was refused there for a sign-in too old (DGO-3526): said as a
        # start refused at once is (run), never as a start that went nowhere (the second reader)
        said = w["signin_stale"] % (ltr("@" + name), "/, ".join("/" + f for f in FAMILIES)) + w["no_switch"]
    said = said or w["unstarted"]
    log("msg %s: «@%s» — %s; said so, %s" % (msg, name, str(e)[:200], "and it stays open on the desk (DGO-3538)"
                                            if keep else "handed to nobody (msg 4613)"))
    flight_end(ctx, data)
    if not taken:
        forget(ctx, data.get("chat_id"), [msg] + [i for i, _ in said_of(ctx, data)])
    if keep:
        sent = say(ctx, data, said.replace(w["no_switch"], w["kept"]))
        release(ctx, data, clock)

        def step(r):
            rec = desk.load(r, data.get("chat_id"), msg)
            if rec and rec.get("state") in desk.OPEN:
                desk.store(r, desk.note(rec, "«@%s» did not reach its model — %s (%s). He was told%s; the request stays "
                                             "open for the sweep and the lanes (DGO-3538)" % (
                                                 name, why, str(e)[:200], " (msg %s)" % sent if sent else " nothing"),
                                        kind="incident", by="route"))
        _desk(ctx, "the route's note", step)
        return
    if taps is not None and not taken and not may_be_live(e):      # …unless he sends it to one himself, by a button
        said = taps.offer(ctx, data, said, name)
    if not say(ctx, data, said, fail_why="%s (%s); he was told, no other model took it" % (why, str(e)[:120])):
        release(ctx, data, clock)        # he saw nothing: the desk keeps it in sight rather than lose it silently


def continues(ctx, data, label: str):
    """The session a reply to `data`'s message must continue — (sid, label) when the message he replies to was answered by
    a session on this same model, else None (a new session, as any other message)."""
    reply_to = data.get("reply_to")
    if not reply_to:
        return None
    pair = session_of(ctx, data.get("chat_id"), reply_to)
    if not pair or pair[1] != label or is_closed(ctx, pair[0]):
        return None
    return pair


def close_talk(ctx, sid: str) -> None:
    """The provider blocked conversation `sid` under its terms: it is not sent to it again. Every message put into it
    carries all that came before, so each one was blocked for the same words — five of his in two hours (the owner, msg
    7424, on 6930-6934: «לא לתקן רק את המשפט זה לתקן את הבעיה»). A reply to any of its messages opens a conversation of
    its own, with his words alone; the provider judges those as any others. Best effort, as remember."""

    def step(r):
        r.cmd("HSET", SESSION, "closed:%s" % sid, "1")
        r.cmd("EXPIRE", SESSION, SESSION_TTL)

    _desk(ctx, "the closed conversation %s" % sid, step)


def is_closed(ctx, sid: str) -> bool:
    got = {}

    def step(r):
        got["raw"] = r.cmd("HGET", SESSION, "closed:%s" % sid)

    _desk(ctx, "is the conversation %s closed" % sid, step)
    return bool(got.get("raw"))


# ── a restart loses no answer ────────────────────────────────────────────────────────────────────────────────
#: THE ROUTES IN FLIGHT, kept beyond the process (DGO-2805). A route follows its session on a thread of this relay. Until
#: 2026-12-03 a restart ended that thread, the lease stayed for WAIT_S + 15 min («a route holds it already — not taken
#: again»), and nothing ever posted the answer: of his 33 «@ds» messages of 2026-12-02/03, six kept only the model's
#: first word in the group («אני», «אבד») — msg 2917's session wrote its whole answer at 12:42, nineteen minutes after
#: the relay it had itself restarted; msg 2801's at 23:06, fifteen minutes after a change of the settings stopped the
#: relay. A route is written here once its session exists and taken off when its reply is in the group; a relay that
#: starts follows every one still here (adopt) and writes the answer into the reply that opened it.
FLIGHT = "dgo:desk:route-flight"
FLIGHT_TTL = 7 * 86400
#: how long a route taken up again is followed at least, whatever its own time was. Named ADOPT_S until 2026-12-09,
#: which made it the ONLY ADOPT_S (Python keeps the last): a Claude-app start that was not confirmed was looked at for
#: 30 minutes instead of the bridge's two (claude_start; DGO-3095 step 9)
RESUME_S = 1800
#: MSG 6071, 2026-12-19 (DGO-3826, the owner's msg 6181: «תדווח באג מאוד חמור»). His message waited its turn behind
#: 6059 in session local_1e6d32a2; taken up again after a restart (19:21Z), its post met the door's 409 (19:52Z, the
#: app showed another page) and the route ended «not taken up again», in flight with nobody following it, until the
#: next restart took it up at 20:43Z by chance; the door then answered «no such session» for 30 minutes (1637 looks,
#: the Claude account had been replaced), and at 21:13Z the relay told him «it has no answer, after the DGO restarted»
#: and handed it to nobody — the desk showed it done since 20:53Z (msg 6172, by the answerer). So: a route that breaks
#: on a door's error is taken up again in this run, RETRY_S apart, for the rest of its patience; a message that waits
#: its turn in a session the door says nothing but «404» of for GONE_S is lost at once, not after RESUME_S; and before
#: the route says anything of a lost one, the desk is read: a request it shows ended is left as it is, said nothing.
RETRY_S = 60
GONE_S = 600


def flight_keep(ctx, data, name: str, pick: dict, sid: str, until: float, lead: str = "", first_id=None,
                after=None, told=None, head: str = "", came=None) -> None:
    """This route is in flight: what a later run needs to finish it — `after` too (follow), so a continued session's
    earlier answer is never taken for this message's by the run that takes it up; `told`, while a reply still waits
    its turn in the session (its_turn) — its message not yet in it, the run that takes it up posts it; `head`, the words
    of his opening's first message, which its answer never says again (under); `came`, when his message arrived — `at`
    is when THIS record was written, and it is written again as the route moves on, so the minutes he is told are
    never counted from it (began_of, DGO-3990). Best effort — a refused write costs only the restart's answer, as before."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    item = {"chat_id": chat, "msg": msg, "sender": str(data.get("sender") or ""), "name": name,
            "provider": pick["provider"], "model": pick["model"], "sid": sid, "until": until,
            "lead": lead or "", "first_id": first_id, "head": head or "", "after": after, "at": int(time.time())}
    if told is not None:
        item["told"] = told
    if isinstance(came, (int, float)) and not isinstance(came, bool):
        item["came"] = came

    def step(r):
        r.cmd("HSET", FLIGHT, "%s:%s" % (chat, msg), json.dumps(item, ensure_ascii=False))
        r.cmd("EXPIRE", FLIGHT, FLIGHT_TTL)

    _desk(ctx, "the route in flight (msg %s)" % msg, step)


def began_of(item: dict):
    """When the route of a flight record began: when his message arrived (`came`). A record written before DGO-3990 has
    only `at`, when it was last written — the nearest it knows. None: neither is a time."""
    for key in ("came", "at"):
        got = item.get(key)
        if isinstance(got, (int, float)) and not isinstance(got, bool):
            return got
    return None


def flight_end(ctx, data, sent=None) -> None:
    """Its reply is in the group (`sent`), or the route gave the request back: no later run takes it up — off FLIGHT,
    and kept on disk (landed_keep) for a redis that comes back without that."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    landed_keep(data, sent)

    def step(r):
        r.cmd("HDEL", FLIGHT, "%s:%s" % (chat, msg))

    _desk(ctx, "the route's landing (msg %s)" % msg, step)


#: WHAT LEFT THE LIST, WHERE A RESTART FINDS IT (DGO-3095). Redis on the HP keeps snapshots only (an RDB every few
#: minutes, no append-only file): the hard stop of 2026-12-07 ~12:02Z brought back the snapshot of 11:59:34Z at the
#: restarts of 23:48Z and 03:00Z, with msgs 3772 and 3773 still in flight though both were answered — and each restart
#: took them up again (msg 3773's message went into its session twice; an error was written over 3772's answer). The
#: relay's own store (ROUTE_LANDED_FILE, /data/relay: run.py) keeps each route that left the list, written through to
#: the disk, for as long as FLIGHT keeps an entry. Unset (a test, a relay raised by hand): nothing is kept, as before.
_LANDED_LOCK = threading.Lock()
LANDED_SLACK_S = 300


def _landings(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def landed_keep(data, sent=None, clock=time.time) -> None:
    """`data`'s route left the list (its reply `sent`, or given back): kept on disk. Best effort — said, never raised."""
    path = os.environ.get("ROUTE_LANDED_FILE") or ""
    if not path:
        return
    now = clock()
    try:
        with _LANDED_LOCK:
            kept = {k: v for k, v in _landings(path).items()
                    if isinstance(v, list) and len(v) == 2 and now - float(v[1] or 0) < FLIGHT_TTL}
            kept["%s:%s" % (data.get("chat_id"), data.get("message_id"))] = [sent, int(now)]
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(kept, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001
        log("msg %s: its landing was not kept on disk (%s)" % (data.get("message_id"), str(e)[:120]))


def landed_before(data, since=None):
    """[the reply, when] for a route that left the list in an earlier run — at `since` or later, when its entry in
    FLIGHT says when it was kept (a request given back to the desk and routed again is a new flight) — None when none
    did (or nothing is kept)."""
    path = os.environ.get("ROUTE_LANDED_FILE") or ""
    got = _landings(path).get("%s:%s" % (data.get("chat_id"), data.get("message_id"))) if path else None
    if not isinstance(got, list) or len(got) != 2:
        return None
    # a few minutes' slack: WSL sets its clock again after the host slept, and a landing «before» its own flight would
    # bring the double post back (the second reader) — the lease keeps one message from a second route far longer
    return got if not isinstance(since, (int, float)) or float(got[1] or 0) >= since - LANDED_SLACK_S else None


def conclude(ctx, data, name: str, pick: dict, sid: str, lead: str, first_id, kind: str, what, clock=time.time,
             head: str = "", said=None, opened: str = ""):
    """What became of the session's turn, as his reply — the end of a route, whichever run it ends in. → the reply's id.
    `lead`: the whole opening the group saw; `said`: every reply below his message (else ANS). Only what the group was
    not told yet goes out, as new messages (say: msg 3844); `head` and `first_id` are kept for their callers. `opened`:
    the opening the session wrote itself (OPEN_FIRST, Words) — like `lead`, never an answer on its own."""
    msg, label = data.get("message_id"), "%s/%s" % (pick["provider"], pick["model"])
    wait = functools.partial(aside, ctx, data, label, sid, clock)
    said = list(said_of(ctx, data) if said is None else said) or ([(first_id, head)] if first_id else [])
    if kind == "answer" and not said and not unsaid(lead, [], what):
        kind, what = "empty", ""         # nothing said at all, and nothing to say: never a route left in flight
    if kind == "answer" and CAP.search(str(what or "")) and len(str(what).strip()) <= 160 \
            and "\n" not in str(what).strip():
        # the Claude app's «You've hit your weekly limit · resets …» is its cap, not an answer (msgs 4063 … 4081) —
        # only that one-line sentence: a short answer that merely says «resets» or «quota» is his answer (the second
        # reader)
        kind, what = "error", {"status": "429", "message": limit_line(what)}
    if kind == "answer":
        if dropped is not None:  # it answered: back on the group's route if it was off (DGO-3119)
            dropped.back(pick["provider"], log=log, how="answered «@%s»" % name)
        why = "answered by the model he chose: «@%s» → %s, session %s" % (name, label, sid)
        sent = say(ctx, data, what, why, lead=lead, said=said, wait=wait)    # no label line (msg 2671)
    # a refusal is said in one line and the request ENDS there (NO_SWITCH, msg 4613): never back to the desk, whose
    # answerer would take it on another provider (DGO-3244's way, which he never asked for)
    elif kind == "error":
        what = inner(what)
        if dropped is not None:  # 402 / 401: recorded, so «/model» shows it (DGO-3119) — never a move of the route
            dropped.drop(pick["provider"], what.get("status") or what.get("code"), what.get("message") or "",
                         pick.get("model") or "", log=log)
        log("msg %s: «@%s» → %s refused: %s %s — said so, handed to nobody (msg 4613)" % (
            msg, name, label, what.get("status") or "", " ".join(str(what.get("message") or "").split())[:120]))
        line = error_line(pick, what)
        line += "" if line.rstrip(PDI).endswith((".", "!", "?")) else "."
        if TERMS.search(str(what.get("message") or "")):
            close_talk(ctx, sid)
            line += dgo_words()["terms_next"]
        line += dgo_words()["no_switch"]
        if taps is not None:                # …unless he sends it to one himself, by a button
            line = taps.offer(ctx, data, line, pick["provider"])
        sent = say(ctx, data, line,
                   fail_why="«@%s» → %s refused (%s); he was told, no other model took it" % (
                       name, label, what.get("status") or what.get("code") or "error"), lead=lead, said=said,
                   wait=wait)
    elif kind == "noend":
        log("msg %s: «@%s» → %s: its turn never ended before the next route message went in — said, handed to nobody "
            "(msg 4613)" % (msg, name, label))
        w = dgo_words()
        sent = say(ctx, data, w["noend"] % (ltr(label), w["no_switch"]), lead=lead, said=said, wait=wait,
            fail_why="«@%s»: its turn never ended before his next message went in; he was told, no other model took it"
                     % name)
        if not sent:
            release(ctx, data, clock)
    elif kind == "cut":
        # the work is not done: the request stays on the desk (no drop_why, no fail_why) and goes back to it now
        log("msg %s: «@%s» → %s: its turn was cut before it finished (%s), session %s — its last words are no answer "
            "(msg 5662); said, and the desk has it again" % (msg, name, label, what or "?", sid))
        w = dgo_words()
        # an answer already went out below his message (Words posts each answer step; the work-left hook can send the
        # session on after it): then only the rest was cut — never «there is no answer here» under his answer
        answered = any(t and t not in (lead, head, opened) for _, t in said)
        sent = say(ctx, data, w["cut_rest" if answered else "cut"] % (ltr(label), w["kept"]), lead=lead, said=said)
        release(ctx, data, clock)
    elif kind == "stopped":
        # a person stopped it: said as that, and the request ENDS here — never back to the desk, which would open the
        # work he just stopped again (DGO-3360)
        log("msg %s: «@%s» → %s was stopped by a person, session %s — said, handed to nobody" % (msg, name, label, sid))
        sent = say(ctx, data, dgo_words()["stopped"] % ltr(label), lead=lead, said=said, wait=wait,
                   fail_why="«@%s» → %s was stopped by a person" % (name, label))
    elif kind == "empty":
        log("msg %s: «@%s» → %s ended its turn with nothing said (%s), session %s — said, handed to nobody (msg 4613)" % (
            msg, name, label, what or "?", sid))
        w = dgo_words()
        sent = say(ctx, data, w["empty"] % (
            ltr(label), " (%s)" % ltr(what) if what else "", w["no_switch"]), lead=lead, said=said, wait=wait,
            fail_why="«@%s» → %s ended its turn with nothing said; he was told, no other model took it" % (name, label))
        if not sent:                     # he saw nothing: the desk keeps it in sight rather than lose it for hours
            release(ctx, data, clock)
    else:
        stopped = False
        flight_set(ctx, data, timed=True)    # its turn will end «stopped» like a person's: a later run knows it was the time
        for last in (False, True):
            try:             # its time is up: the session stops, so nothing goes on working beside the line he is told
                ctx.door("POST", "/v1/sessions/%s/cancel" % sid, {})
                stopped = True
                break
            except Exception as e:  # noqa: BLE001
                # …and when the stop itself did not go through — asked twice (STOP_AGAIN_S) — he is told that, never
                # «I stopped it»: said of a session its driver had not answered for, it was untrue, and the work went
                # on unsaid (the reader of 96d603664)
                log("session %s: not cancelled (%s)%s" % (
                    sid, str(e)[:120], "" if last else " — asked once more in %d s" % STOP_AGAIN_S))
                if not last:
                    time.sleep(STOP_AGAIN_S)
        w = dgo_words()
        # the minutes it really ran: a turn followed past its first time (follow's `more`, DGO-3990) brings its own count
        ran = what if isinstance(what, int) and not isinstance(what, bool) and what > 0 else WAIT_S // 60
        sent = say(ctx, data, w["timeout" if stopped else "timeout_on"] % (ltr(label), ran, w["no_switch"]),
                   lead=lead, said=said, wait=wait,
                   fail_why="«@%s» → %s ran past %d minutes and %s; he was told, no other model took it" % (
                       name, label, ran, "was stopped" if stopped else "could NOT be stopped (its driver refused)"))
        if not sent:                     # he saw nothing: the desk keeps it in sight
            release(ctx, data, clock)
    if sent:                     # his reply to the bot's answer continues this session too (the owner, msg 2994) — to
        for i in {i for i, _ in said_of(ctx, data)} | {sent}:      # any piece of it, a long answer's first too
            remember(ctx, data.get("chat_id"), i, sid, label)
        flight_end(ctx, data, sent)   # only once the reply is out: one that did not go out is tried again next run
    log("msg %s: «@%s» → %s: %s (%s)" % (msg, name, label, kind, "msg %s" % sent if sent else "the reply did NOT go out"))
    return sent


def _norm(text) -> str:
    return " ".join(str(text or "").split())


#: brief()'s words that carry the message's own number: how a route finds its own message in its session's log again
#: (asked_at, own_turn — test_flight ties the two)
ASKED = re.compile(r"The desk has recorded msg (-?\d+) by itself")
LOG_LIMIT = 500                  # the most of a session's log the door gives at once (azaria: its cap)


def said_by_him(e) -> bool:
    """A message the session was SENT (a person's, or a route's for him) — not one the harness put in its log: the door
    tags those by their source (measured on session-51f247b5: «user» ×4 for the routes' messages, and talk-between ×44,
    tool-jobs ×7, time-context ×4, runtime-context ×2 …) — nor the door's own empty «go on» after a failed turn."""
    return (e.get("type") == "user" and e.get("source") in (None, "user") and bool(str(e.get("text") or "").strip()))


def going_on(e) -> bool:
    """The door's own «go on» after a turn that failed on a passing error (azaria goOnAfterFailure: no content)."""
    return e.get("type") == "user" and e.get("source") in (None, "user") and not str(e.get("text") or "").strip()


def asked_at(evs, msg, told=None) -> int:
    """Where `msg`'s own route message is in its session's log (dict events, oldest first) → its place, or -1. A redis
    that came back from an older snapshot still held a route as waiting its turn after the run before posted it (msg
    3773: the snapshot of 2026-12-07 11:59Z, loaded again at the restarts of 23:48Z and 03:00Z — posted twice)."""
    want = _norm(told) if told else ""

    def its(e) -> bool:
        text = str(e.get("text") or "")
        return bool(text.strip()) and ((want and want in _norm(text)) or str(msg) in ASKED.findall(text))
    # as the session was given it — else as the door took it in (azaria: «inbox», before the turn that reads it, or
    # spliced into a turn that runs — the third reader): a message only in the inbox is IN the session, never posted again
    return next((i for i, e in enumerate(evs) if said_by_him(e) and its(e)),
                next((i for i, e in enumerate(evs) if e.get("type") == "inbox" and its(e)), -1))


def own_turn(evs, at, last=False) -> tuple:
    """What the message at `at` was answered with → (kind, what) as outcome() says it of ITS turn: one that it opened, or
    that the door's empty «go on» opened after it failed — never a turn a harness notice (a background job, another
    agent's words: their own `source`) or a person's other message opened — the first such that ended in an answer,
    else the last that ended («», «» when none did). Only once the next ROUTE message came after it (brief()'s own
    words): None while it is the session's last, unless `last` — follow() reads it then. The session's LAST turn is not
    this message's once another came after it: taken for this one's, msg 3773's failed second turn (EAI_AGAIN) was
    written over msg 3772's answer (reply 3775) at the restart of 2026-12-09 11:18Z; and a Claude session's compaction
    summary is written as a user's message in the middle of a turn (the second reader), so it is no boundary."""
    nxt = next((i for i in range(at + 1, len(evs))
                if said_by_him(evs[i]) and ASKED.search(str(evs[i].get("text") or ""))), None)
    if nxt is None and not last:
        return None
    ends = own_ends(evs, at, len(evs) if nxt is None else nxt)
    # a turn that failed or was cut is not its answer while a later turn of its own gave one (a session the app took
    # up again after a restart)
    return next((got for _, got in ends if got[0] not in ("error", "cut", "stopped")), ends[-1][1] if ends else ("", ""))


#: what a turn writes once it has begun (never the message that opened it)
OUTPUT = ("assistant", "reasoning", "tool.call", "tool.result", "turn.end", "turn.start", "inbox", "delta")


def own_ends(evs, at, stop) -> list:
    """[(place, outcome)] of each turn that ended between `at` and `stop` and was the message's own (own_turn)."""
    opener, mine, out = evs[at], True, []
    for i in range(at + 1, stop):
        e = evs[i]
        if e.get("type") == "user":      # whoever wrote it: a door that writes a turn's message before its start
            opener = e
        elif e.get("type") == "turn.start":
            # the message that opened it: the first written after its start, before any of its output — azaria writes
            # turn.start, step.start, the prompt, then the prompt's notices (runtime-context, time-context), and a
            # notice that comes while a turn runs (talk-between) is inside that turn (session-51f247b5, read
            # 2026-12-09) — else, for a door that writes it before the start, the last before it
            o = next((x for x in evs[i + 1:] if x.get("type") == "user" or x.get("type") in OUTPUT), None)
            o = o if o is not None and o.get("type") == "user" else opener
            mine = o is evs[at] or going_on(o) or (evs[at].get("type") == "inbox"
                                                    and _norm(o.get("text")) == _norm(evs[at].get("text")))
        elif e.get("type") == "turn.end" and mine:
            out.append((i, outcome(evs[:i + 1])))
    return out


def covers(evs, since) -> bool:
    """Does the log as read reach back to `since` (seconds)? Its oldest event at or before it — the door gives only the
    tail of a long log, and says nothing of what it left out (azaria: no `has_more`, the second reader). A log that
    begins with the session's first event is whole, dated or not."""
    seq = evs[0].get("seq") if evs else None
    if isinstance(seq, int) and not isinstance(seq, bool) and seq <= 1:
        return True
    when = next((e.get("at") for e in evs if e.get("at")), None)
    if not when or not isinstance(since, (int, float)):
        return False
    try:
        return _when(str(when)) <= since
    except ValueError:
        return False


def _when(iso: str) -> float:
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def landed(ctx, data) -> bool:
    """Did the route itself close the request — say(), only once its reply went out? A request the session marked done
    on its own («desk done … --proof», brief()'s rule 3) may still have its answer unposted (the second reader)."""
    def step(r):
        rec = desk.load(r, data.get("chat_id"), data.get("message_id"))
        if not rec or rec.get("state") in desk.OPEN:
            return False
        return ((rec.get("history") or [{}])[-1] or {}).get("by") == "route"
    return bool(_desk(ctx, "the request's state (msg %s)" % data.get("message_id"), step))


def _resume(ctx, item: dict, clock=time.time, pause=time.sleep, me=None) -> None:
    """A route the last run left in flight (_resume_once), taken up again RETRY_S later in this same run when its door
    broke it, for as long as its patience lasts (DGO-3826): before, it stayed in flight with nobody following it until
    the relay happened to restart — 51 minutes for msg 6071."""
    now = clock()
    deadline = max(float(item.get("until") or 0), now + RESUME_S)
    carried = {}                          # what an attempt learned that the next must not forget (its post, «posted»)
    # as many attempts as its patience holds — the record's own end too, when the run before had followed it on (the
    # fourth reader: a record kept to +6 h and taken up at +3.5 h had 31 attempts, the last at +4 h)
    left = int((deadline - now) // RETRY_S) + 1
    while left > 0:
        left -= 1
        again = _resume_once(ctx, item, clock, pause, me, deadline, carried)
        # a turn followed on has a later end than the one this began with (goes_on, DGO-3990): the patience is that
        # end's — measured against the first one, an attempt its door broke after a follow-on was the last, and the
        # route stayed in flight with nobody following it (DGO-3826's fault again; the second reader). And the attempts
        # are that patience's too: the first one's 31 were used up at +211 min of a route followed to +360 (the third)
        later = float(carried.get("until") or 0)
        if later > deadline:
            deadline, left = later, max(left, int((later - clock()) // RETRY_S) + 1)
        if not again:
            return
        if clock() + RETRY_S >= deadline or not left:
            break                         # its patience ended while its door still broke it: said below, never in silence
        me = None                         # its place in the session's line was left: it takes the last one
        pause(RETRY_S)
        # what the next run would adopt: a message the attempt before posted is in its session now (flight_keep wrote
        # it without `told`) — never kept for the lanes as one that never went in (the second reader)
        got = {}

        def step(r):
            got["raw"] = r.cmd("HGET", FLIGHT, "%s:%s" % (item.get("chat_id"), item.get("msg")))

        _desk(ctx, "the route in flight (msg %s)" % item.get("msg"), step)
        if "raw" in got and not got["raw"]:
            log("msg %s: «@%s» left the list meanwhile — not taken up again (DGO-3826)" % (
                item.get("msg"), item.get("name") or item.get("provider")))
            return
        try:
            raw = got.get("raw")
            item = json.loads(raw.decode() if isinstance(raw, bytes) else raw) if raw else item
        except (TypeError, ValueError, AttributeError):
            pass
        log("msg %s: «@%s» taken up again after its door's error (DGO-3826)" % (
            item.get("msg"), item.get("name") or item.get("provider")))
    # never in silence: a route nobody follows any more is said, with what takes it up next
    log("msg %s: «@%s» — its door broke every attempt of this run; it stays in flight, and the next run takes it up" % (
        item.get("msg"), item.get("name") or item.get("provider")))


def _resume_once(ctx, item: dict, clock=time.time, pause=time.sleep, me=None, deadline=None, carried=None) -> bool:
    """One route the last run left in flight, on its own thread: its session followed to the end of its turn — or found
    ended already — and the answer written into the reply that opened it. A reply that still waited its turn in the
    session (`told`) goes in first, after the routes before it there; `me` is its place in that line (adopt).

    Never twice, and never over an answer (DGO-3095):
    - a route that left the list in an earlier run (landed_before, on disk), or a request the desk shows finished, is
      off the list as it is;
    - a `told` the session already holds is never posted again — and one the log's window cannot show is not posted
      blind either;
    - its answer is ITS turn's — from its own message in the session's log to the next message he sent — never the
      session's last turn when another message came after it;
    - a session the door answers «404» for, through the whole of this run's patience and never read, or for the last
      GONE_S, is lost — and a turn that never ended before his next message went in has no answer: either is said in
      one line, never the desk's again in silence (DGO-3382); nothing is written into the reply he has. It ENDS
      (NO_SWITCH, msg 4613) — unless the desk carries it on the provider it was routed to (desk_keeps, DGO-3538): then
      it stays open for the sweep and the lanes, said so (DGO-3826: never handed to nobody). A request the desk shows
      ended (answered on another way) is said nothing at all (msg 6180 told him «no answer» of one done 21 min before).
    → True when the door broke it and it stays in flight: _resume takes it up again. `carried`, _resume's across its
    attempts: «posted» once a post of an earlier one may have reached the app (may_be_live) — its flight entry still
    holds `told` then, and the message is never kept for a lane (the second reader)."""
    carried = {} if carried is None else carried
    data = {"chat_id": item.get("chat_id"), "message_id": item.get("msg"), "sender": item.get("sender") or ""}
    pick = {"provider": str(item.get("provider") or ""), "model": str(item.get("model") or "")}
    name, sid = str(item.get("name") or pick["provider"]), str(item.get("sid") or "")
    read, me = {"n": 0, "gone": 0, "other": 0, "seen": 0}, me or line_up(sid, item.get("msg"))
    reached = [True]                      # may its session have the message? Until known: yes (never kept for a lane)
    # `head`: his opening's first message's words, kept since DGO-3115. One kept before it was in flight across the
    # deploy: its answer was being written INTO its opening's reply, so it is finished there — never said twice
    lead, first_id, head = str(item.get("lead") or ""), item.get("first_id"), str(item.get("head") or "")
    if "head" not in item:
        # …and one with no opening: its answer was being written into the reply Words kept in ACK (the second reader).
        # That reply is what the group was told; the answer is a message of its own now, with only what it did not say
        began = first_id or acked(ctx, data)
        if began and not said_of(ctx, data):
            keep_said(ctx, data, [(began, recalled(ctx, data.get("chat_id"), began))])

    def door(method, path, body=None):
        try:
            got = ctx.door(method, path, body)
        except Exception as e:  # noqa: BLE001 — counted, and raised as before
            gone = "HTTP 404" in str(e)
            read["gone" if gone else "other"] += 1
            if gone:                      # since when the door says nothing but «no such session» (DGO-3826)
                read.setdefault("gone_since", clock())
            else:
                read.pop("gone_since", None)
            raise
        read["n"] += 1                    # the door answered: what follows is said of a session that was looked at
        read.pop("gone_since", None)
        return got

    def lost(at_end: bool) -> bool:
        """Is its session gone? The door said «no such session» every time, through the whole patience (`at_end`), or
        nothing else for the last GONE_S (DGO-3826: 1637 looks, 30 minutes, for a session the account change ended)."""
        if read.get("gone_since") is None:
            return False
        return clock() - read["gone_since"] >= GONE_S or (at_end and not read["other"] and not read["seen"])

    def record() -> dict:
        return _desk(ctx, "the request (msg %s)" % data.get("message_id"),
                     lambda r: desk.load(r, data.get("chat_id"), data.get("message_id"))) or {}

    def ended(rec: dict, why: str) -> bool:
        """Answered or ended another way meanwhile (done or failed, by whoever carried it): whatever this route would
        say of it, or post for it, is untrue or a second answer (DGO-3826) — logged, by whom and since when."""
        if not rec or rec.get("state") in desk.OPEN:
            return False
        last = (rec.get("history") or [{}])[-1] or {}
        log("msg %s: «@%s» — session %s: %s; the desk shows it %s since %s (by %s) — nothing said (DGO-3826)" % (
            item.get("msg"), name, sid, why, rec.get("state"), last.get("at"), last.get("by")))
        return True

    def drop(why: str, line: str, gone: bool = False) -> None:
        flight_end(ctx, data)
        rec = record()
        if ended(rec, why):
            return
        # the lanes carry only a message that never went into the session: one it has may still be worked there, and a
        # lane would be a second worker on it (desk_keeps' own rule; the second reader)
        keep = not reached[0] and desk_keeps(ctx, name, work_of(rec.get("text")), dict(data, media=rec.get("media")),
                                             provider=pick["provider"])
        log("msg %s: «@%s» — session %s: %s; said, %s" % (item.get("msg"), name, sid, why, (
            "and it stays open on the desk (DGO-3538, DGO-3826)" if keep else "handed to nobody (msg 4613)")))
        if gone:                         # a reply to it is no dead session's: it opens a new one (unstarted, the reader)
            forget(ctx, data.get("chat_id"), [data["message_id"], first_id] + [i for i, _ in said_of(ctx, data)])
        w = dgo_words()
        sent = say(ctx, data, line % ltr("@" + name) + (w["kept"] if keep else w["no_switch"]), lead=lead,
                   fail_why="" if keep else "«@%s»: after a restart, %s; he was told, no other model took it" % (
                       name, why))
        if keep or not sent:
            # the sweep and the lanes carry it — or he saw nothing: the desk keeps it in sight
            release(ctx, data, clock)
        if keep:
            def step(r):
                got = desk.load(r, data.get("chat_id"), data.get("message_id"))
                if got and got.get("state") in desk.OPEN:
                    told_him = " (msg %s)" % sent if sent else " nothing"
                    desk.store(r, desk.note(got, "«@%s»: %s. He was told%s; the request stays open for the sweep and "
                                                 "the lanes (DGO-3826)" % (name, why, told_him),
                                            kind="incident", by="route"))
            _desk(ctx, "the route's note", step)

    def unread() -> None:
        if lost(True):
            # the door answered, and its answer is «no such session»: nothing will ever end its turn here. The time it
            # began saying so is what he is told — never a reason nobody measured (DGO-3826)
            since = time.strftime("%H:%M", time.gmtime(read["gone_since"]))
            drop("its session is gone (404 for %d looks since %s UTC)" % (read["gone"], since),
                 dgo_words()["gone"].replace("{since}", since), gone=True)
            return
        # never looked at: «it did not finish — I stopped it» would be untrue twice, and would take the entry off
        # with its real answer unposted (the second reader). It stays in flight for the next run.
        log("msg %s: «@%s» — session %s could not be read at all; it stays in flight" % (item.get("msg"), name, sid))

    def by_time(kind, what) -> tuple:
        # the run before stopped it because its time was up, and its line never went out: that is said, not «somebody»
        return ("late", "") if kind == "stopped" and item.get("timed") else (kind, what)

    try:
        before = landed_before(data, item.get("at"))
        if before is not None or landed(ctx, data):
            flight_end(ctx, data, before[0] if before else None)
            log("msg %s: «@%s» was in flight, and %s — off the list" % (item.get("msg"), name, (
                "it left the list at %s (msg %s)" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(before[1] or 0)),
                                                     before[0]) if before else "the desk shows it finished")))
            return
        # a route whose time ran out while no relay was up is still asked: its turn may have ended long ago — and the
        # door's first minutes after a restart may refuse every call (the vault's 403), so it is given RESUME_S for it —
        # once: a run that takes it up again after its door's error (_resume) keeps the deadline it had
        until = deadline if deadline is not None else max(float(item.get("until") or 0), clock() + RESUME_S)
        # the question at the end of its time is asked of the driver itself, never through the counting `door` above:
        # an answer to it is no look of follow()'s, and «late» is said only of a session follow() looked at
        came = began_of(item)
        # the patience it is taken up with may reach past the end its last run wrote (RESUME_S, after a restart near its
        # time): what holds the request is written to that end too. Before, the route went on past a hold that had ended
        # — since DGO-3990 for hours: a lane's second worker, a replay's second session (the reader of 96d603664)
        if until > float(item.get("until") or 0):
            renew(ctx, data, "%s/%s" % (pick["provider"], pick["model"]), until, max(0.0, until - clock()), clock)

        def on(words: str = "goes_on"):
            nxt = goes_on(ctx, ctx.door, data, name, pick, sid, came, clock, words=words)
            if nxt:
                carried["until"] = nxt    # _resume's patience from here on
            return nxt

        if item.get("told") is not None:
            # its message is not in the session yet: its turn is waited for while the turn before it still works, past
            # the route's time too (wait_on, DGO-3990)
            waited = wait_on(ctx, ctx.door, data, name, pick, sid, me, until, came, clock)
            mine, until = waited is not None, (until if waited is None else waited)
            if waited is not None:
                carried["until"] = max(float(carried.get("until") or 0), until)
        else:
            mine = its_turn(sid, me, until, clock)   # after the routes before it in the session (DGO-2778)
        after, told = item.get("after"), item.get("told")
        # a followed route's message is in its session already — and so may be one an earlier attempt posted
        reached[0] = told is None or bool(carried.get("posted"))
        if told is not None and not mine:
            crowded(ctx, data, name, sid, clock, lead, first_id, head, provider=pick["provider"],
                    may_keep=not reached[0])
            return
        # the session's log first: is its message in it already, and did another come after it? A message that waits
        # its turn reads it with this run's patience (it is never posted blind); a followed one once — follow() has its
        # own patience
        evs = None
        waits_on = Asking(lambda: on("waits_on"), clock, "msg %s (session %s, after a restart)" % (item.get("msg"), sid))
        while evs is None:
            try:
                evs = [e for e in (door("GET", "/v1/sessions/%s/messages?limit=%d" % (sid, LOG_LIMIT), None) or {}
                                   ).get("events") or [] if isinstance(e, dict)]
                if not evs and told is not None:      # a session it waits its turn in has a log: nothing is no answer
                    evs = None
                    raise ConnectionError("its log came back empty")
                read["seen"] += bool(evs)
                if told is not None and asked_at(evs, item.get("msg"), told) < 0:
                    # not in its log: never decided while the session still works or holds messages in its line — one
                    # of them may be this one (azaria «queue», bina-claude's «line»: the third reader)
                    row = door("GET", "/v1/sessions/%s" % sid, None) or {}
                    if row.get("running") or row.get("queue") or row.get("line"):
                        evs = None
                        if clock() >= until:
                            # the session still works on what is before it: asked, as in the line (wait_on, DGO-3990)
                            # — its time goes on while that turn works, and he is told his message still waits
                            until = waits_on() or 0
                            if not until:
                                # one of the messages it holds may be this one: never kept for a lane (the second reader)
                                crowded(ctx, data, name, sid, clock, lead, first_id, head, provider=pick["provider"],
                                        may_keep=False)
                                return
                        pause(POLL_S)
                        continue
            except Exception as e:  # noqa: BLE001
                if told is None:
                    break
                if clock() >= until or lost(False):
                    unread()
                    return
                log("session %s: not read now (%s)" % (sid, str(e)[:120]))
                pause(POLL_S)
        evs = evs or []
        at = asked_at(evs, item.get("msg"), told)
        reached[0] = reached[0] or at >= 0
        if told is not None and at < 0:
            # kept by a run older than `at`: the route began WAIT_S before its time ran out (_route)
            since = item.get("at") if isinstance(item.get("at"), (int, float)) else float(item.get("until") or 0) - WAIT_S
            if not covers(evs, since):
                # the door gives the log's tail only: one that begins after it was kept cannot say it is absent — a
                # message posted twice is the bug itself (msg 3773). He is told, as crowded() tells him (the third reader)
                flight_end(ctx, data)
                log("msg %s: «@%s» — session %s: its message is not in the log as far back as the door gives it — never "
                    "posted blind; said, handed to nobody (msg 4613)" % (item.get("msg"), name, sid))
                if not say(ctx, data, dgo_words()["restart_wait"] % (ltr("@" + name), dgo_words()["no_switch"]),
                           lead=lead, fail_why="«@%s»: a restart while it waited its turn; not posted blind, he was told, "
                                               "no other model took it" % name):
                    release(ctx, data, clock)
                return
            # it waited its turn when the relay stopped: its message goes in only now — unless the desk shows it carried
            # to its end meanwhile by another (a lane, the answerer): then it would be a second answer (msg 6071 was
            # done at 20:53Z while its route still waited; the second reader)
            if ended(record(), "it waited its turn, and is not posted"):
                flight_end(ctx, data)
                return
            after = last_end(evs)
            reached[0] = True                 # from here on the session may have it, whatever the door answers
            try:
                door("POST", "/v1/sessions/%s/messages" % sid, dict({"text": str(told)}, **LANE))
            except Exception as e:  # noqa: BLE001 — raised as before (_resume takes it up again), and remembered
                carried["posted"] = bool(carried.get("posted")) or may_be_live(e)
                raise
            until = max(until, clock() + POSTED_S())   # just in: never asked about before its turn can show (POSTED_S)
            remember(ctx, data["chat_id"], data["message_id"], sid, "%s/%s" % (pick["provider"], pick["model"]))
            flight_keep(ctx, data, name, pick, sid, until, lead, first_id, after, head=head, came=came)
            if first_id:                                # his reply to its opening continues this session too
                remember(ctx, data["chat_id"], first_id, sid, "%s/%s" % (pick["provider"], pick["model"]))
            log("msg %s: «@%s» waited its turn in session %s when the relay stopped — it went into it now" % (
                item.get("msg"), name, sid))
        elif at >= 0:
            if told is not None:
                log("msg %s: «@%s» — its message is in session %s already (the run before posted it): not again" % (
                    item.get("msg"), name, sid))
            own = own_turn(evs, at)
            if own is not None and not own[0]:
                drop("its turn never ended before his next message went in", dgo_words()["restart_noend"])
                return
            if own is None:
                # the session's last route message: ended already? Its own turn's words, never those of a turn a
                # harness notice opened after it (follow() reads the session's last turn) — and a turn that failed
                # with another ended after it was not taken up again by the door: its error is the answer
                ends = own_ends(evs, at, len(evs))
                own = next((got for _, got in ends if got[0] not in ("error", "cut", "stopped")), None)
                if own is None and ends and any(e.get("type") == "turn.end" for e in evs[ends[-1][0] + 1:]):
                    own = ends[-1][1]
            if own is not None:
                # ITS turn's words, never a later message's — and its reply never went out (landed_before says so):
                # into the answer's reply the run before began, when it began one (ANS), as it would have written them
                conclude(ctx, data, name, pick, sid, lead, first_id, *by_time(*own), clock, head=head)
                return
            ends = [e.get("seq") for e in evs[:at] if e.get("type") == "turn.end"]
            after = ends[-1] if ends else None
        read["n"] = 0                     # «late» is said only of a session follow() itself looked at
        # a turn that still works at the end of the route's time is followed on, as in _route (DGO-3990)
        kind, what = follow(door, sid, until, clock, pause, more=on, began=came,
                            after=after if isinstance(after, (int, float)) and not isinstance(after, bool) else None,
                            msg=item.get("msg"), told=told,
                            waits=lambda row: tell_prompt(ctx, data, "%s/%s" % (pick["provider"], pick["model"]), row),
                            effort_off=lambda row: tell_effort(ctx, data, "%s/%s" % (pick["provider"], pick["model"]), row))
        if kind == "late" and not read["n"]:
            unread()
            return
        conclude(ctx, data, name, pick, sid, lead, first_id, *by_time(kind, what), clock, head=head)
    except Unstarted as e:                  # after a restart as in run(): never left in flight for the next one
        unstarted(ctx, data, item.get("line") or "", name, e, clock)
    except Exception as e:  # noqa: BLE001 — it stays in flight: _resume takes it up again, and so does the next run
        log("msg %s: «@%s» was not taken up again (%s)" % (item.get("msg"), name, str(e)[:200]))
        return True
    finally:
        leave(sid, me)
    return False


def adopt(ctx, clock=time.time, pause=time.sleep, spawn=None) -> list:
    """At the relay's start: every route still in flight is followed again. → the messages taken up; None when redis
    did not say what is in flight (the caller asks again: «none» is said only by a redis that answered). `spawn(target,
    args, name)` starts each (a daemon thread by default; a test runs them in line)."""
    got = {}

    def step(r):
        got["flat"] = r.cmd("HGETALL", FLIGHT) or []

    _desk(ctx, "the routes in flight", step)
    if "flat" not in got:
        return None
    flat, items, taken = got["flat"], [], []
    for raw in flat[1::2]:
        try:
            item = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
        except (TypeError, ValueError, AttributeError):
            continue
        if not isinstance(item, dict) or not item.get("sid") or item.get("msg") is None or not item.get("provider"):
            continue
        items.append(item)
    # in the order he sent them, each in its session's line before any starts (line_up): one that waited behind another
    # route there goes in after it — never before, and never before a reply the reader hears right after the start
    for item in sorted(items, key=lambda it: int(it["msg"]) if str(it["msg"]).lstrip("-").isdigit() else 0):
        me = line_up(str(item["sid"]), item["msg"])
        log("msg %s: «@%s» was in flight when the relay stopped — session %s is %s" % (
            item.get("msg"), item.get("name") or item.get("provider"), item.get("sid"),
            "followed again" if item.get("told") is None else "where it goes in, after the routes before it"))
        if spawn is not None:
            spawn(_resume, (ctx, item, clock, pause, me), "route-adopt-%s" % item.get("msg"))
        else:
            threading.Thread(target=_resume, args=(ctx, item, clock, pause, me), daemon=True,
                             name="route-adopt-%s" % item.get("msg")).start()
        taken.append(item.get("msg"))
    return taken


# ── one route at a time in a session ─────────────────────────────────────────────────────────────────────────
#: THE ROUTES IN EACH SESSION, oldest first (DGO-2778): the first follows it, the others wait their turn. His reply to
#: an answer still being written continues that session (msg 2994) — and a second route posting into a session whose
#: turn still ran shared it with the first: its message waited in the door's queue, the first route's follow waited on
#: that queue past its own turn's end, and its conclude wrote the second answer INTO the first answer's reply, both
#: showing the same text (the second reader of DGO-2778). So a route holds its session from the moment it is found or
#: started until its answer is out, and a reply that continues it posts only then — after the answer before it.
#: A route that restarts in the middle keeps its place: one still waiting is in FLIGHT with what it will say (`told`),
#: and adopt lines them up in the order he sent them before any starts.
_ALONE, _TURN = {}, threading.Condition()


def line_up(sid: str, msg):
    """`msg`'s route takes its place in session `sid`'s line, last → its token (its_turn, leave)."""
    me = (msg, object())
    with _TURN:
        _ALONE.setdefault(sid, []).append(me)
    return me


def its_turn(sid: str, me, until=None, clock=time.time, stay: bool = False) -> bool:
    """Is `me` first in `sid`'s line — at once, or (with `until`) once the routes before it have ended? False when it is
    not by `until` (or at once, without one: a session just started waits for nothing, nobody can know it yet) — it has
    then left the line, unless `stay`: its caller asks again with a later `until` (wait_on, DGO-3990) and keeps its place."""
    with _TURN:
        line = _ALONE.get(sid) or []
        if line and line[0] is me:
            return True
        ahead = line[0][0] if line and until is not None else None
    got = False
    try:
        if ahead is not None:
            log("msg %s: session %s still answers msg %s — this goes into it once that answer is out" % (
                me[0], sid, ahead))
            with _TURN:
                got = _TURN.wait_for(lambda: (_ALONE.get(sid) or [None])[0] is me, max(0.0, until - clock()))
        return got
    finally:
        if not got and not stay:         # never left in a line it does not wait in: the routes after it would wait on
            leave(sid, me)


def leave(sid: str, me) -> None:
    """`me` leaves `sid`'s line — its route ended, or its time did: the next one in it goes on."""
    with _TURN:
        line = _ALONE.get(sid) or []
        if me in line:
            line.remove(me)
        if not line:
            _ALONE.pop(sid, None)
        _TURN.notify_all()


def leave_all(sid: str, msg) -> None:
    """Message `msg` leaves `sid`'s line, whoever holds its place in it (aside)."""
    with _TURN:
        mine = [x for x in _ALONE.get(sid) or [] if x[0] == msg]
    for me in mine:
        leave(sid, me)


def crowded(ctx, data, name: str, sid: str, clock=time.time, lead: str = "", first_id=None, head: str = "",
            provider: str = "", may_keep: bool = True) -> None:
    """Its time ran out while the route before it in the session still worked: its message never went in. He is told
    so — not «a fault in the door» (the second reader of DGO-2778) — below its opening, as a message of its own (say:
    msg 3844), and the request ends there: no other model takes it (NO_SWITCH, msg 4613) — unless the desk carries it on
    the provider it was routed to (desk_keeps, DGO-3538): then it stays open for the sweep and the lanes, said so; and a
    request the desk shows ended meanwhile is said nothing (DGO-3826). `first_id` and `head` are kept for their
    callers; `provider`, the one it was routed to when the caller knows it. `may_keep` False: the session holds messages
    one of which may be this one — never kept for a lane, a second worker on it (the second reader)."""
    flight_end(ctx, data)
    rec = _desk(ctx, "the request (msg %s)" % data.get("message_id"),
                lambda r: desk.load(r, data.get("chat_id"), data.get("message_id"))) or {}
    if rec and rec.get("state") not in desk.OPEN:
        log("msg %s: «@%s» — its time ran out behind session %s; the desk shows it %s — nothing said (DGO-3826)"
            % (data.get("message_id"), name, sid, rec.get("state")))
        return
    keep = may_keep and desk_keeps(ctx, name, work_of(rec.get("text")), dict(data, media=rec.get("media")),
                                   provider=provider)
    log("msg %s: «@%s» — its time ran out while session %s still answered the message before it; not posted, said, "
        "%s" % (data.get("message_id"), name, sid, "and it stays open on the desk (DGO-3538, DGO-3826)" if keep
                else "handed to nobody (msg 4613)"))
    w = dgo_words()
    sent = say(ctx, data, w["behind"] % (ltr("@" + name), w["kept"] if keep else w["no_switch"]), lead=lead,
               fail_why="" if keep else "«@%s»: its time ran out behind the session's previous turn; he was told, no "
                                        "other model took it" % name)
    if keep or not sent:
        release(ctx, data, clock)        # the sweep and the lanes carry it — or he saw nothing: the desk keeps it


# ── the route ────────────────────────────────────────────────────────────────────────────────────────────────
class ClaudeSignedOut(RuntimeError):
    """The Claude app keeps no sign-in, so no Claude route can answer — said at once instead of waited out.

    MEASURED 2026-12-06 (msg 3328): his «/sonnet hi» was routed to claude/claude-sonnet-5-5, the session was opened,
    and it produced nothing for 180 minutes — because the app had started signed out and a session with no sign-in
    never takes a turn. He got «לא סיים תוך 180 דקות» for a fact that was knowable in the first second. The app's own
    health answers it (`login.logged_in`, and `login.how`: the sentence the tile shows), so the route asks first.
    """

    def __init__(self, how: str = "", stale: bool = False):
        super().__init__(how or "the Claude app is not signed in")
        self.how = how
        #: claude.ai refuses its sign-in as too old (DGO-3526): signed in, and the app already refused a session on it
        self.stale = stale


def stale_refused(e) -> bool:
    """Did the Claude app's door refuse a start because claude.ai refuses its sign-in as too old (DGO-3526; bina-claude
    `signin-stale`)? By its code in the whole answer, or by the app's own word, which opens the door's words — the 200
    characters a message keeps of an answer may stop before its code."""
    ans, said = answer_of(e)
    return ans.get("code") == "signin-stale" or "session_stale_relogin" in said or '"signin-stale"' in said


#: AZARIA'S APP STARTS AGAIN at every update of it, and is away for up to 74 s (measured 2026-12-24..27, 7 restarts). A
#: message that met one ended there with «לא הגיע לספק»: msg 8554, 14 s into a restart, tried once (DGO-4396). The words
#: of a door, or of the harness behind it, that is not up yet — never those of one that is up and refused.
#: (Errno -2, -3: the app's name is gone while its container is made anew, in glibc's words or musl's.)
#: …and the one refusal that is waited for: the door's own words for a token of OURS it does not know. It took nothing in,
#: and every try asks the vault again (door_json's forget_token), so the message goes on once the token is right. Msgs
#: 9227, 9229, 9240 and 9244 ended at the first 401 and were taken up as much as 2.5 hours later (DGO-4650). A vault
#: that has no token to give this minute is waited for too — never one that says this app may not have it (403).
#: …and THE HARNESS IS UP BEFORE ITS PARTS ARE: it says of a part still loading «gateway/service-unavailable». Msg 9583
#: (2026-12-30) waited for the harness, met its catalog in that second, and ended 3 s after it came (DGO-2907).
STARTING = re.compile(r"harness/unreachable|gateway/service-unavailable|stream/connect|Connection refused|Connection reset|Remote end closed|"
                      r"No route to host|Errno -[23]\b|missing or wrong Bearer token|"
                      r"the vault has no token|the vault did not give \S+ token \((?!HTTP 403)")
#: …and THE CLAUDE APP is away the same way while its container is made anew. Azaria's door is up then, and says of a post
#: it could not pass on that the app's name or port was not there and «nothing was sent»: its connection never came up, so
#: the very same post is safe to make again. Msg 9099 (2026-12-28) ended at the first (DGO-3982). Never its other words: a
#: connection that was cut, or an answer that did not come, may have carried the message in.
APP_AWAY = re.compile(r"did not answer \((?:ENOTFOUND|EAI_AGAIN|ECONNREFUSED|EHOSTUNREACH)\); nothing was sent|"
                      r"token could not be read from [^;]*; nothing was sent")
UP_S = float(os.environ.get("ROUTE_UP_SECONDS") or 180)
UP_STEP_S = 3.0


def up(read, pause=time.sleep, away=STARTING, whose="Azaria's app"):
    """What `read` answers, asked again for UP_S while Azaria's app is starting or does not know our token yet
    (STARTING); any other failure, and the last one, raise as they are. Only for a READ: a message whose harness went away under it may have gone in, so what
    waits is the read before it, never the message. A post is asked again only on `away`=APP_AWAY, words that say it
    was never sent."""
    waited, began = 0.0, time.monotonic()
    while True:
        try:
            got = read()
        except Exception as e:  # noqa: BLE001 — the caller's to say, unless the app is only starting
            if max(waited, time.monotonic() - began) >= UP_S or not away.search(answer_of(e)[1]):
                raise
            if not waited:
                log("%s does not take a message yet (%s): waited for, up to %d s" % (whose, str(e)[:120], UP_S))
            pause(UP_STEP_S)
            waited += UP_STEP_S
            continue
        if waited:
            log("%s is up again after about %d s: the message goes on" % (whose, waited))
        return got


def awake(door, pick: dict, pause=time.sleep) -> None:
    """Azaria's app is up, before a message goes to a session on `pick`: her harness for its own models, the door alone
    for the Claude app's. Never raises: the call that follows says what is wrong. Outside _SELECT: one message that
    waits here holds no other."""
    try:
        up(lambda: door("GET", "/v1/engine" if pick["provider"] == CLAUDE else "/v1/presets", None), pause)
    except Exception:  # noqa: BLE001
        pass


def start(door, name: str, pick: dict, data: dict, text: str, preset: str = "", pause=time.sleep,
          again: bool = True) -> tuple:
    """A harness session on the picked model, told `text` → (its id, what became of the office's default). On the
    default's own model nothing is selected; otherwise the select, then keep_default — always, a select that failed
    included. All of it under _SELECT, the first message too. A Claude model is a session of the Claude app's own
    (claude_start): nothing is selected, nothing to keep. `again`: claude_start's own second try (once_more) — off for
    a start that already is the second (DGO-3711)."""
    awake(door, pick, pause)
    if pick["provider"] == CLAUDE:
        return claude_start(door, pick, text, pause, again=again, effort=effort_said(str(data.get("text") or "")) or
                            kept_effort()), "a Claude session: nothing selected"
    title = "«@%s» msg %s · %s" % (name, data.get("message_id"), " ".join(str(data.get("text") or "").split())[:60])
    with _SELECT:
        before = default_of(door("GET", "/v1/models", None))
        sid = str((door("POST", "/v1/sessions", dict({"engine": "azaria", "title": title[:120]},
                                                     **({"preset": preset} if preset else {}))) or {}).get("id") or "")
        if not sid:
            raise ConnectionError("the agent door started no session (no id in its answer)")
        kept = "the default's own model: nothing selected"
        try:                                               # DGO-3924: «מקס» said → max; none → the office's (effort_for)
            effort = effort_for(effort_said(str(data.get("text") or "")),
                                efforts_of(_CACHE.get("doc"), pick["provider"], pick["model"]))
        except Exception:  # noqa: BLE001 — no level is no reason to lose the message
            effort = ""
        if (before.get("provider"), before.get("model")) != (pick["provider"], pick["model"]) \
                or (effort and effort != before.get("reasoningEffort")):
            try:
                door("POST", "/v1/sessions/%s/model" % sid, dict({"provider": pick["provider"], "model": pick["model"]},
                                                                  **({"effort": effort} if effort else {})))
            finally:
                kept = keep_default(door, before, pick, pause=pause)
        door("POST", "/v1/sessions/%s/messages" % sid, {"text": text})
        return sid, kept


#: the door's words for a text that may still wait in a composer, or may have gone in: a second session could then have
#: it sent twice — once by the route, once by a person from the app (msg 4613's guard, DGO-2126)
MAY = ("may wait in the app's composer", "may have been typed", "may have been delivered", "may or may not")
#: …and for a message that may have REACHED the app: a session it starts late takes it up (ADOPTABLE)
GONE = ("may have been delivered", "may or may not", "not-confirmed")
#: the wait before a start that sent nothing is tried once more (once_more): its refusal is most often the app's screen
#: bus timing out under load (msg 5520, 2026-12-17 13:42:33Z: «atspi_error: timeout from dbind»), and a try at once
#: would meet the same bus; msg 5523 went in on the same app 2 min later
AGAIN_S = float(os.environ.get("ROUTE_AGAIN_SECONDS") or 8)


def answer_of(e) -> tuple:
    """(the door's answer, its words in one line) for a refusal — the whole answer door_json keeps beside the 200
    characters of its message (`.answer`), and the message itself."""
    ans = getattr(e, "answer", None)
    ans = ans if isinstance(ans, dict) else {}
    return ans, " ".join(("%s %s" % (e, ans.get("error") or "")).split())


def once_more(e) -> bool:
    """Is a start the door refused tried once more, on a new session (DGO-3538)? Only when it says «nothing was sent»
    and nothing of it may have gone in: no session of the warm pool took it (`touched`), and its words say nothing of it
    being typed or delivered. A start's text left in the NEW page's composer («left-in-composer», «may wait in the
    app's composer») is tried once more too: the second try carries the very same text, so the box holds one copy
    whichever way it is filled — the app's link writes only into an empty box, and a paste replaces what an earlier call
    noted it left there (drive fill: resting_text, ours_here) — and its Send takes that one copy. A text left in a
    warm-pool session's box is never tried again (`touched`: the app's sidebar shows it, a person may send it). Msg 5235
    was refused once, and the owner's request ended with it (msg 4920: «שוב לא מופיע בשום סשן ולא מתקדם לשום מקום»);
    msg 5520 was refused «may wait in the app's composer» for a screen bus that timed out under load, and ended there
    too (msg 5523: «אני תמיד אמור לקבל תשובה במהירות גם כשזה עסוק»)."""
    ans, said = answer_of(e)
    return ("nothing was sent" in said and not ans.get("touched")
            and not any(m in said for m in MAY if m != "may wait in the app's composer"))


def may_be_live(e) -> bool:
    """May the message of a route that broke have reached the app after all — a start the app could not confirm
    (ADOPTABLE: «not-confirmed», «unknown»; a 504), or a post the route gave up on or whose connection was cut (the
    door waits 250 s, the route 240 s: it may still be typing it)? Then nobody but that session takes it — unless the
    door itself said nothing was sent, or the call that failed was the session's opening, which his words are not in
    (`unsaid`: msg 9315 timed out there, was read as live and rested with nobody, DGO-4721)."""
    if getattr(e, "unsaid", False):
        return False
    ans, said = answer_of(e)
    if ans.get("code") in ADOPTABLE or any(w in said for w in GONE) or re.search(r'[("]unknown\b', said):
        return True
    return "nothing was sent" not in said and (isinstance(e, TimeoutError) or bool(re.search(CUT, said, re.I)))


#: a call the route gave up on, or whose connection the door cut, in Python's words (urllib, http.client, socket)
CUT = r"timed out|remote end closed|connection (reset|aborted|refused by peer)|broken pipe"


def claude_start(door, pick: dict, text: str, pause=time.sleep, again: bool = True, effort: str = "") -> str:
    """A session of the Claude app on the picked model, told `text` → its id. Opened first (a promise, `pending-…`,
    which the app gives at once), then told: a start the app could not confirm («not-confirmed», «unknown», a 504) is
    still this route's session once the promise reads as one — never a second worker on his message (the second
    reader). A start that sent nothing is tried ONCE more on a new session when nothing of it rests anywhere
    (once_more, DGO-3538); one that still sent nothing, or a promise that never became a session, raises as any broken
    route. `effort`: the level he said or the office chose (DGO-3976); none of them, or a word that is no level of the
    app's, and the app's door names its own default, Extra — a level the model has not is the nearest it has, there."""
    try:                                                     # …the app's own answer, before anything is opened
        login = ((door("GET", "/v1/health", None) or {}).get("login") or {})
    except Exception:  # noqa: BLE001 — an unreadable health is not a verdict: the route goes on, as it did
        login = {}
    if login.get("logged_in") is False:
        raise ClaudeSignedOut(str(login.get("how") or ""))
    # …and a sign-in claude.ai refuses as too old, once the app refused a session on it (DGO-3526): on Exampleu the app
    # signed itself out after the office's second such start. A door that does not pass its `login` on (Azaria's) says
    # it in its refusal below
    stale = login.get("stale") if isinstance(login.get("stale"), dict) else {}
    if stale.get("blocked"):
        raise ClaudeSignedOut(str(stale.get("how") or ""), stale=True)
    try:
        opening = dict({"engine": CLAUDE, "model": pick["model"]}, **({"effort": effort} if effort in efforts.NAMES else {}),
                       **({"mode": CLAUDE_MODE} if CLAUDE_MODE else {}))
        sid = str((up(lambda: door("POST", "/v1/sessions", opening), pause, APP_AWAY, "the Claude app") or {}).get("id")
                  or "")
    except OSError as e:
        if stale_refused(e):
            raise ClaudeSignedOut(str(answer_of(e)[0].get("error") or ""), stale=True) from e
        not_offered(pick["model"], answer_of(e)[1])         # DGO-3967: the next pick is one the picker sets
        e.unsaid = True                                     # the opening carries none of his words (may_be_live)
        raise
    if not sid:
        raise ConnectionError("the agent door started no session (no id in its answer)")
    try:
        return str((door("POST", "/v1/sessions/%s/messages" % sid, dict({"text": text}, **LANE)) or {}).get("id") or sid)
    except OSError as e:
        if stale_refused(e):                                # said at once: never once more, never filed as a fault
            raise ClaudeSignedOut(str(answer_of(e)[0].get("error") or ""), stale=True) from e
        not_offered(pick["model"], answer_of(e)[1])
        why = " ".join(str(e).split())[:200]
        if "nothing was sent" in answer_of(e)[1]:           # the door's own words for a message that never left it
            if again and once_more(e):
                log("%s: nothing was sent (%s) — once more in %g s, on a new session (DGO-3538)" % (sid, why, AGAIN_S))
                pause(AGAIN_S)
                return claude_start(door, pick, text, pause, again=False, effort=effort)
            raise
    for _ in range(int(ADOPT_S / ADOPT_EVERY_S)):
        pause(ADOPT_EVERY_S)
        try:
            row = door("GET", "/v1/sessions/%s" % sid, None) or {}
        except OSError:
            continue                                        # not read now: looked at again
        if row.get("failed") == "signin-stale":             # refused in the app's line for a sign-in too old (DGO-3526)
            raise ClaudeSignedOut(str(row.get("error") or ""), stale=True)
        if not row.get("failed") and (row.get("starting") or row.get("queued") or row.get("id") not in (None, sid)):
            log("%s: its start was not confirmed (%s) — it is a session now, followed" % (sid, why))
            return str(row.get("id") or sid)
        if not row.get("failed") or not row.get("maybe"):
            break                                           # nothing was sent, or nothing is under way
    raise ConnectionError("the Claude app did not start %s (%s)" % (sid, why))


#: the Claude app's definite answers to a session's change: asked again they are the same, so they are not (apply_running)
SETTLED = re.compile(r"waits on the owner|the app asked «|no (?:model|effort) named|\"code\": ?\"(?:waiting|no-session|no-tree|bad-setting)\"")


def apply_running(door, want: dict) -> dict:
    """`want` ({"model": id, "effort": level}, either or both) set on every session of the Claude app that runs now, in one
    act (DGO-3976: «החלפת מודל ומאמץ לכל הסשנים שרצים בפעולה אחת מעזריה») → {"changed": [titles], "same": how many were
    on it already, "failed": [titles]}. One after another: the app has one hand. A turn under way goes on, and the change
    holds from the session's next one. One the app refuses — it waits on its person, or it asks «Switch model?», which
    nobody here answers — keeps its model and is named, its effort set alone; one not read back in time (1 of 8 at a load of 33, 2026-12-22
    17:53Z) is asked once more after the others."""
    out, todo = {"changed": [], "same": 0, "failed": []}, []
    got = door("GET", "/v1/sessions?engine=claude", None) or {}
    rows = [s for s in got.get("sessions") or [] if str(s.get("id") or "").startswith("local_")]
    if got.get("partial") and not rows:                      # the app's list did not come: never «none runs»
        raise ConnectionError("the Claude app's list did not come")
    for s in rows:
        sid = str(s["id"])
        # in a turn, or its process up and resting between his messages (`live`): both are «running» to him
        if not (s.get("running") or s.get("live")) or s.get("process_gone"):
            continue
        m = s.get("model")
        now = {"model": str((m.get("model") if isinstance(m, dict) else m) or "").split("[")[0], "effort": s.get("effort")}
        need = {k: v for k, v in want.items() if v and v != now.get(k)}
        if "model" in need and want.get("effort"):       # each model shows a level of its own: named with every switch
            need["effort"] = want["effort"]
        name = " ".join(str(s.get("title") or sid).split())[:60]
        if not need:
            out["same"] += 1
            continue
        todo.append((sid, now, need, name))
    for last in (False, True):
        again = []
        for sid, now, need, name in todo:
            try:
                got = door("POST", "/v1/sessions/%s/model" % sid, need) or {}
                if "model" not in need and got.get("effort") == now["effort"]:
                    out["same"] += 1                         # its model has no such level: on its nearest already
                else:
                    out["changed"].append(name)
                log("session %s: %s → %s (DGO-3976)" % (sid, now, need))
            except Exception as e:  # noqa: BLE001 — the next one is still asked
                why = "%s %s" % (e, json.dumps(getattr(e, "answer", None) or {}, ensure_ascii=False))
                once_more = not last and not SETTLED.search(why)
                if "model" in need and "the app asked «" in why:
                    # «Switch model?» holds its model, never its level: examplex's one going conversation stayed on Medium
                    # behind that question (2026-12-30). Its level is asked for alone, at the end of this round
                    if want.get("effort") not in (None, "", now["effort"]):
                        todo.append((sid, now, {"effort": want["effort"]}, name))
                    out["failed"].append("%s (%s)" % (name, now["model"]))
                    log("session %s keeps its model %s: the app asks before it changes" % (sid, now["model"]))
                    continue
                (again.append((sid, now, need, name)) if once_more else out["failed"].append(name))
                log("session %s stays on %s, not %s%s (%s)" % (sid, now, need, " — once more after the others" if once_more else "",
                                                               " ".join(str(e).split())[:200]))
        todo = again
    return out


#: events that say nothing of whether the text before them was an answer: a step's frame and the model's thinking. The
#: Claude app tells each block of a step as an event of its own, each with its own number — its text, the step's end, the
#: next step's start, and only then the tool call that makes that text narration (bina-claude adapter server.mjs parse)
NEUTRAL = frozenset(("step.start", "step.end", "reasoning", "attempt.end", "attempt.finish"))


class Words:
    """The model's ANSWER below his message, step by step as it is known (DGO-2758 — the owner, msgs 2670/2671:
    «התכוונתי לאות ראשונה מהמודל לא כל המעטפת הזאת»: no label line, no narration of its steps). The session's live events
    (the door's SSE — the same events whichever provider writes them) say which step is an answer: a step whose text no
    tool call follows. A step that calls a tool is narration («בודק את…») and is never shown. Each answer is a NEW
    message the moment that is known, sent once and only for what the group was not told yet (unsaid) — never rewritten,
    never taken back (msg 3844: a message that grows needs an edit, a guess that turned out narration needs a delete).
    `stop` ends it before the turn's end is said (say), so nothing goes out twice."""

    def __init__(self, ctx, data, clock=time.time, after=None):
        # `after` (turns_ended): a session that already answered another message is read from there on — its earlier
        # turn's words and its end are not this message's (the second reader of DGO-2811: the snapshot that opens the
        # live events replayed the previous answer into the reply, and its turn.end stopped the reading)
        self.ctx, self.data, self.clock, self.after = ctx, data, clock, after
        self.done, self.tooled, self.saved, self.posted = [], False, None, 0
        self.worded = False                      # this step streamed words before any tool (DGO-3635)
        self.lead, self.said, self.sent, self.failed = "", [], None, False   # the opening; every reply below his message
        self.opening = ""                        # the reply's language when the session writes its opening (OPEN_FIRST)
        self.opened = ""                         # …and the opening it wrote, once shown (conclude: no answer by itself)
        self.quiet = False                       # a snapshot being read: shown once it is read whole
        self.started, self.resp = clock(), None
        self.session = None                      # (sid, label): a reply to any answer continues that session at once
        self.stopped, self.lock = threading.Event(), threading.Lock()

    def event(self, kind: str, d: dict) -> bool:
        """One live event → its answers sent as they are known. True when the turn has ended."""
        if kind == "snapshot":                   # what the session wrote before the stream opened, oldest first
            self.quiet = True                    # read whole, then shown once
            try:
                ended = any(self.event(e.get("type") or "", e) for e in d.get("events") or []
                            if isinstance(e, dict) and not self.earlier(e))
            finally:
                self.quiet = False
            self.show()
            return ended
        tool = kind == "tool.call" or (kind == "delta" and d.get("kind") == "tool")
        if self.saved is not None and kind not in NEUTRAL and not (kind == "delta" and d.get("kind") == "reasoning"):
            # a turn cut before it finished (UNFINISHED) does not make its last step an answer — that step is mostly the
            # line about the tool it was writing when the cut came (msg 5662); the Claude app's cap line ends «idle» too
            # …and so does a turn somebody stopped, or whose engine went down ({kind: aborted}, DGO-3360)
            why = d.get("reason")
            why = str((why.get("kind") if isinstance(why, dict) else why) or "")
            cut = kind == "turn.end" and (why in UNFINISHED or why == "aborted") and not cap_line(self.saved[1])
            if not tool and not cut:
                self.done.append(self.saved[1])  # a saved step with no tool call after it: an answer
            self.saved = None
        if kind == "turn.start":
            self.done, self.tooled, self.saved, self.posted = [], False, None, 0
            self.worded = False
        elif kind in ("attempt.start", "tool.result"):
            self.tooled = self.worded = False    # a step (or its retry, or the step after a tool's result) writes anew
        elif tool and kind == "delta" and self.worded:
            # the azaria door streams a step's tool delta BEFORE the step's whole text (msg 5730, DGO-3635): its words
            # came first, so its `assistant` text is judged as the step's own blocks say, and its tool.call after it
            pass
        elif tool:
            self.tooled = True                   # this step is narration: never shown
            self.opening = ""                    # a tool before any words: no line after it is an opening
        elif kind == "delta" and d.get("kind") == "text" and str(d.get("text") or "").strip():
            self.worded = True
        elif kind == "assistant" and str(d.get("text") or "").strip():
            text = str(d["text"]).strip()
            if not self.tooled and self.opens(text):    # its opening (OPEN_FIRST): shown now, a tool call after or not
                self.done.append(text)
                self.opened = text
            elif not self.tooled and not d.get("update"):   # (the model's word between commands: outcome(), DGO-4540)
                self.saved = (d.get("seq"), text)    # an answer, unless a tool call comes next
            self.opening = ""                    # the first line opens, or nothing does — one already tooled too
        if not self.quiet:
            self.show()
        return kind == "turn.end"

    def opens(self, text: str) -> bool:
        """`text` is the session's opening: it was asked for one, nothing is below his message yet, and this first line
        is short and in his reply's language (an English «I'll check…» before a tool is narration, msg 5662)."""
        if not self.opening or self.lead or self.said or self.done or len(text) > OPEN_MAX or language is None:
            return False
        return language.reply_code(text, self.opening) == self.opening

    def earlier(self, e: dict) -> bool:
        """An event of the session's log from before this route's message went in (its `seq` is at or before `after`)."""
        seq = e.get("seq")
        return (self.after is not None and isinstance(seq, (int, float)) and not isinstance(seq, bool)
                and seq <= self.after)

    def show(self) -> None:
        """Every answer step known since the last look, as new messages below his message (post) — what the group was
        not told yet only. One that did not go out ends it (one try, as First's: a reply Telegram took before the read
        timed out would else be sent again at every event, the second reader of 2026-12-03); the turn's end says the
        rest (say)."""
        new_ids = []
        with self.lock:
            while not self.stopped.is_set() and not self.failed and self.posted < len(self.done):
                part = unsaid(self.lead, [t for _, t in self.said], self.done[self.posted])
                self.posted += 1
                if not part:
                    continue
                out = post(self.ctx, self.data, part)
                self.said += out
                if out:
                    keep_said(self.ctx, self.data, self.said)    # say() and a restart send only what comes after these
                    if self.sent is None:
                        log("msg %s: its answer's first words are a message of their own (msg %s), %.2f s after the "
                            "session started" % (self.data.get("message_id"), out[0][0], self.clock() - self.started))
                    self.sent = out[-1][0]
                    new_ids += [i for i, _ in out]
                if len(out) < len(pieces(part)):
                    self.failed = True
        if self.session:                         # his reply to any of them continues the session now, not once the
            for i in new_ids:                    # answer ends (msg 3138) — off the lock: stop()
                remember(self.ctx, self.data.get("chat_id"), i, *self.session)

    def follow(self, open_events, sid: str, until) -> None:
        """Read the session's live events until its turn ends, `until`, or stop (its own thread). `until` may be a
        callable: the route's end as it stands — a turn followed on (goes_on) has a later one, and its steps were shown
        to the first end only, then nothing until the answer (the reader of 96d603664)."""
        end = until if callable(until) else (lambda: until)
        try:
            while True:
                try:
                    # `since`: the door itself leaves out what the log held before (azaria adapter, follow) — and
                    # `earlier` holds where a door does not know the word
                    self.resp = open_events("/v1/sessions/%s/events?history=60%s" % (
                        sid, "&since=%d" % self.after if self.after is not None else ""))
                    break
                except Exception as e:  # noqa: BLE001
                    # a promise the door's line still holds — its start waits for the app's one hand (bina-claude,
                    # DGO-3169) — has no events yet: looked at again until it is a session. Given up at once, its words
                    # came live for nobody: msg 4046 (2026-12-10) waited ~80 s for the hand (msg 4031, DGO-3143)
                    if (not str(sid).startswith("pending-") or not NOT_STARTED.search(str(e))
                            or self.stopped.wait(2) or self.clock() >= end()):
                        raise
            if self.stopped.is_set():            # stopped while it opened: closed now (finally), never read
                return
            kind, lines = "", []
            for raw in self.resp:
                if self.stopped.is_set() or self.clock() >= end():
                    break
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("event:"):
                    kind = line[6:].strip()
                elif line.startswith("data:"):
                    lines.append(line[5:].lstrip())
                elif not line:
                    try:
                        d = json.loads("\n".join(lines)) if kind and lines else {}
                    except ValueError:
                        d = {}
                    if kind and self.event(kind, d if isinstance(d, dict) else {}):
                        break
                    kind, lines = "", []
        except Exception as e:  # noqa: BLE001 — the answer still comes when the turn ends
            if not self.stopped.is_set():
                log("msg %s: its words are not shown live (%s)" % (self.data.get("message_id"), str(e)[:120]))
        finally:
            self.close()

    def close(self) -> None:
        try:
            if self.resp is not None:
                self.resp.close()
        except Exception:  # noqa: BLE001
            pass

    def stop(self) -> None:
        with self.lock:                          # a rewrite under way ends before the answer is written
            self.stopped.set()
        self.close()


#: what a sentence may hold and still say nothing at all: hello, a name, and «what do you need?». Msg 3356 (2026-12-06)
#: was «היי» alone: the opening asked «שלום ED, מה צריך?» and the session, told not to repeat it and having no work to
#: add, asked again «היי, מה קורה?» — and the owner, msg 3358: «השאלה השנייה מיותרת פה זה באג».
# @i18n-ok: the words a sentence is matched by
EMPTY_WORDS = frozenset("""
היי הי שלום אהלן בוקר ערב צהריים צהרים לילה טוב טובים נעים מאוד מאד
אני כאן פה עזריה azaria ed adon אדון
מה צריך צריכה קורה נשמע נשמעים העניינים חדש חדשות איתך איתכם
אפשר במה לעזור לעזרה ספר תגיד תרצה רצית רוצה איך בקשה בבקשה
""".split())


def says_nothing(sentence: str) -> bool:
    """True when the sentence is only a greeting and/or a question back: no answer, no work and no news in it. A word
    that is not in EMPTY_WORDS makes it a sentence with something in it, so nothing real is ever dropped."""
    words = re.findall(r"[A-Za-z\u0590-\u05FF]+", (sentence or "").lower())
    return bool(words) and all(w in EMPTY_WORDS for w in words)


def no_greeting(text: str) -> str:
    """`text` without the sentences at its start that only greet him or ask him what he needs."""
    left = (text or "").strip()
    while left:
        parts = re.split(r"(?<=[.!?…])\s+|\n+", left, maxsplit=1)
        head, rest = parts[0].strip(), (parts[1] if len(parts) > 1 else "")
        if not says_nothing(head):
            break
        left = rest.strip()
    return left


def opened(lead: str, text: str) -> str:
    """The reply as one message: the model's opening, then what follows it. A session that writes its opening again
    (OPENED tells it not to; a model does not always listen) does not double it: an answer that already starts with
    the opening is the whole reply (msg 2730, 2026-12-02: «היי ED. מה צריך?» twice in one reply, msg 2729). While its
    words still come (Words.show), an answer that so far is only the start of the opening again adds nothing: msg 2743
    repeated a 100-character opening, and from its 80th character to its last the reply read it twice. An opening that
    is itself only a greeting is never followed by another one (msg 3357, 3358)."""
    a, b = " ".join(lead.split()), " ".join(text.split())
    if lead and text and b.startswith(a):
        return text
    if lead and text and a.startswith(b):
        return lead
    if lead and text and says_nothing(lead):
        rest = no_greeting(text)        # his answer said hello its own way: its hello goes, what it says stays
        if not rest:
            return lead
        text = rest
    return "%s\n\n%s" % (lead, text) if lead and text else (lead or text)


def under(head: str, text: str) -> str:
    """What the answer's own message says (DGO-3115): `text` — the opening and what follows it, as `opened` wrote it,
    so a repeated opening or a second hello is already gone — without the words of his first message (`head`), which
    the group has as a message of its own that nothing rewrites. "" when `text` says nothing past them."""
    words = head.split()
    if not words:
        return text.strip()
    i = 0
    for m in re.finditer(r"\S+", text):
        if i == len(words):
            return text[m.start():].strip()
        if m.group() != words[i]:
            return text.strip()          # it does not start with them: all of it is new
        i += 1
    return ""                            # only his first message's words (or their start): nothing more to say


def keep_ack(ctx, data, sent) -> None:
    """The reply that carries the model's first words, kept (ACK): his reply to it continues the session (remember),
    and a restart knows it was sent. The answer is never written into it (ANS, DGO-3115)."""
    r = None
    try:
        r = ctx.redis_fn()
        r.cmd("SET", ACK % (data.get("chat_id"), data.get("message_id")), str(sent), "EX", str(ACK_TTL_S))
    except Exception as e:  # noqa: BLE001 — `into` still finds it in this route; a restart's answer replies anew
        log("msg %s: its first reply was not kept (%s)" % (data.get("message_id"), str(e)[:120]))
    finally:
        try:
            if r is not None and hasattr(r, "close"):
                r.close()
        except Exception:  # noqa: BLE001
            pass


#: THE OPENING IS A SENTENCE, NEVER A WORD (the owner, msg 3746: «always start with a short sentence within half a second,
#: then keep updating below it»; DGO-3060, DGO-2916). Its first token went out alone and stayed a second and a half or
#: more — «אני», «אבד». Measured 2026-12-09 12:3xZ through the relay's own warm line, ten openings: first token 0.47–1.01 s, the
#: first sentence whole 0.60–1.23 s — 0.1–0.3 s more for a whole sentence. So the reply opens once a sentence has ended
#: (after two words at least), or the opening has, or OPEN_WORDS words have come and OPEN_HOLD_S passed since the first.
#: A colon ends no sentence: what follows the first message is not sent (DGO-3514), so «נראה
#: שכן:» went out alone, its point thrown away, and stood there for two and a half hours (the owner, msg 9426: «זה גם
#: באג»; 7 of the last 209 openings). Its sentence is waited for, past OPEN_HOLD_S too; and when
#: the colon ends a line, what it announces is a list or a paragraph: all of the opening, once it has ended.
SENTENCE_END = re.compile(r"[^\d\s][.!?…](?=\s|$)|\n")
COLON = re.compile(r":[*_»\"”)]*(?=\s|$)")
ANNOUNCES = re.compile(r":[*_»\"”)]*[ \t]*\n")
COLON_LAST = re.compile(r"\s*:([*_»\"”)]*)$")
OPEN_WORDS, OPEN_HOLD_S = 3, 1.0


def held_back(first, got: str) -> None:
    """The words a stream gave before it broke, whole, when none went out yet: opening_ready holds a fragment back for
    its sentence, and a stream that stops there must not take them with it (the second reader). Not when they stop at a
    colon: its point never came, and the session opens the answer itself."""
    if got.strip() and first.sent is None and not COLON_LAST.search(got.strip()):
        try:
            first.show(got, final=True)
        except Exception as e:  # noqa: BLE001 — the session's answer still comes, in a reply of its own
            log("the opening's words were not shown (%s)" % str(e)[:120])


def opening_ready(text: str, waited: float) -> str:
    """What of `text`, the opening so far, may be his reply's first words `waited` seconds after its first word came —
    its whole sentences, two words at least («היי! מה» is not one: «היי! מה צריך?» is) — or all of it once OPEN_WORDS
    words waited OPEN_HOLD_S; "" while nothing may."""
    if ANNOUNCES.search(text):
        return ""
    ends = [m.end() for m in SENTENCE_END.finditer(text)]
    head = text[:ends[-1]].strip() if ends else ""
    if len(head.split()) >= 2:
        return head
    # its whole words only: the last one may still be being written («עכש» of «עכשיו»), and his first message is never
    # rewritten to finish it (DGO-3115; the second reader)
    cut = re.search(r"\s\S*$", text)
    body = text if text[-1:].isspace() else text[:cut.start()] if cut else ""
    if COLON.search(body):
        return ""
    return body.strip() if len(body.split()) >= OPEN_WORDS and waited >= OPEN_HOLD_S else ""


class First:
    """The model's opening as his first reply, straight from it (quick.py): its first sentence is the reply the moment it
    is whole (opening_ready), on the relay's open line to Telegram — the bot's own way only when nothing reached
    Telegram, so it is never sent twice — and it is NEVER rewritten (DGO-3115: «that first message stays»; it was
    rewritten every 1.5 s, then overwritten by the answer). What the opening writes after it starts the answer's own
    message (`said`; Words, conclude)."""

    def __init__(self, ctx, data, q, clock=time.time):
        self.ctx, self.data, self.q, self.clock = ctx, data, q, clock
        self.sent, self.shown, self.at, self.failed, self.first_at = None, "", 0.0, False, 0.0
        self.began = None                # when its first word came
        self.got = ""                    # all the opening wrote, its first message's words and what came after them

    def show(self, text: str, final: bool = False) -> None:
        text = (text or "").strip()
        now = self.clock()
        if text:
            self.got = text
        if self.sent is not None or not text or self.failed:
            return                       # sent once, never touched again
        if self.began is None:
            self.began = now
        if not final:
            text = opening_ready(text, now - self.began)
            if not text:
                return                   # a word alone is never his reply (msg 3746)
        else:                            # all of it came: one that still ends by announcing something stands by itself
            text = COLON_LAST.sub(r".\1", text)
        chat, msg = self.data.get("chat_id"), self.data.get("message_id")
        top = via_top(self.ctx, self.data)               # its provider's line, when its model has more than one (via)
        self.sent = self.reply(chat, msg, top + opening(text) + text[-3500:])
        if self.sent and top:
            via_said(self.ctx, self.data)
        if self.sent:
            self.shown, self.at, self.first_at = text, now, self.clock()
            keep_ack(self.ctx, self.data, self.sent)
        else:
            self.failed = True           # one try: his reply then comes whole with the answer (say)

    def said(self) -> str:
        """All the opening wrote — its first message's words and the rest, which the answer's own message starts with."""
        return self.got if self.sent and self.got.startswith(self.shown) else self.shown

    def _token(self):
        return getattr(self.ctx.bot, "tok", "") or "\0"

    def reply(self, chat, msg, body: str):
        """commands.Bot.reply's own message (its masking, its echo on the stream), on the open line."""
        import commands
        try:
            res = self.q.telegram(self.ctx.bot.token(), "sendMessage", {
                "chat_id": chat, "text": commands.clean(body)[:4000], "disable_web_page_preview": True,
                "reply_parameters": {"message_id": int(msg), "allow_sending_without_reply": True}})
        except (quick.NotSent, quick.TelegramRefused) as e:     # nothing went out: the bot's own way, once
            log("msg %s: the opening went the bot's own way (%s)" % (msg, str(e).replace(self._token(), "***")[:160]))
            return self.ctx.bot.reply(chat, msg, body)
        except Exception as e:  # noqa: BLE001 — it may have gone out: never a second copy
            log("msg %s: the opening was not confirmed (%s)" % (msg, str(e).replace(self._token(), "***")[:160]))
            return None
        if os.environ.get("RELAY_SOURCE") == "bot":
            try:                         # heard through the bot, which never hears itself (commands.Bot.reply)
                import botsource
                why = botsource.echo(res, chat)
            except Exception as e:  # noqa: BLE001
                why = str(e)[:160]
            if why:
                log("msg %s: the reply was sent, not put on the group's stream (%s)" % (msg, why))
        return res.get("message_id")


#: THE OFFICE'S LINE (DGO-3115 (3), DGO-3119 — gone with DGO-3158). While a provider that refused the office lost the
#: group's messages to the answerer, the office said so at once as his message's first reply («DeepSeek לא עונה כרגע …
#: עזריה עונה במקומו», msg 3978) — and the owner, msg 3979: «הכיוון הזה זה באג תפסיק לעשות ספקים דינמיים». The group's
#: model now keeps its messages and its refusal is said in his reply (error_line); nothing writes the line any more.
#: office_line still knows one sent in the last OFFICE_TTL_S, so a line already in the group stays NO ANSWER for the desk
#: and the answerer's silence clock: a bot reply to his message is the line when it carries that id or those words.
OFFICE = "dgo:desk:route-office:%s:%s"         # (chat, his message) → JSON {id, text}
OFFICE_TTL_S = 86400
_MARKS = re.compile("[‎‏‪-‮⁦-⁩]")


def _words(text) -> str:
    return " ".join(_MARKS.sub("", str(text or "")).split())


def office_line(r, data) -> bool:
    """Is this bot reply the office's own line (say_office) — no answer, for the desk and for the silence clock? It is
    when it carries the line's id, or the line's words (an id not known yet, or never confirmed)."""
    if not data.get("reply_to"):
        return False
    got = r.cmd("GET", OFFICE % (data.get("chat_id"), data.get("reply_to")))
    try:
        kept = json.loads(got.decode() if isinstance(got, bytes) else got) if got else None
    except (TypeError, ValueError):
        return False
    if not isinstance(kept, dict):
        return False
    if kept.get("id") is not None and str(kept["id"]) == str(data.get("message_id")):
        return True
    return bool(kept.get("text")) and _words(data.get("text")) == _words(kept["text"])


def attached(data: dict) -> str:
    """The kind of the file that came with his message («photo», «document», …), "" when none came."""
    media = data.get("media") if isinstance(data.get("media"), dict) else None
    return (media.get("kind") or "file") if media else ""


PICTURE_LINE = re.compile(r"\[תמונה\] photo .*?\./dgo telegram media -?\d+ \d+")   # @i18n-ok: media_line's marker, matched


def ask(ctx, data, q, name: str, pick: dict, line: str, clock=time.time) -> tuple:
    """The quick stage (quick.py): the model he named, asked itself for the opening of its reply, its first sentence his
    first reply → (all the opening said, that reply, the words in it). ("", None, "") when none was shown: the route
    goes on as it was. The rest of the opening starts the answer's own message (Words, conclude: DGO-3115).
    A file never gets a first message that only announces the reading (the owner, msg 3479: «פלט על התמונה והטקסט בלי שלב
    הקריאה»): one photo goes to a model whose opening sees it (quick.SEES), and the opening answers what it shows
    (DGO-2907). Any other file, an album, another provider: no opening, the session's answer alone."""
    msg, image = data.get("message_id"), None
    if attached(data):
        if attached(data) != "photo" or data.get("album") or pick["provider"] not in quick.SEES or quick.saturated():
            return "", None, ""
        t0 = clock()
        image = quick.picture(data.get("chat_id"), msg, ctx.bot.token)
        if image is None:
            return "", None, ""
        log("msg %s: its picture came for its opening in %.2f s" % (msg, clock() - t0))
        # the picture itself is given: the command that saves it (relay_group.media_line) read as work to announce
        line = PICTURE_LINE.sub("[his picture, in this message]", line or "")
    head = "\n".join(x for x in (line or "").splitlines() if not x.startswith("desk:")).strip()
    system = quick.brief(name, pick, str(data.get("sender") or ""), "photo" if image else "", said=str(data.get("text") or ""))
    early = take_early(data, pick)       # asked by the bot's reader while the relay recorded the message
    if early is None and quick.saturated():      # one the reader asked already is still taken: he may be seeing it
        log("msg %s: «@%s»: no opening asked, the machine is too loaded for it" % (msg, name))
        return "", None, ""
    began, word, got = early.at if early is not None else clock(), None, ""
    if early is not None and early.first is not None:
        # the reader shows it already (Early.open): its words are the opening once they have all come
        if not early.shown.wait(quick.FIRST_S + quick.READ_S + 5):
            early.first.failed = True    # no later rewrite of it may overtake the session's words
        shown, word = early.first, early.word
        if early.why:
            log("msg %s: «@%s»'s opening stopped (%s)" % (msg, name, early.why))
    else:
        shown = First(ctx, data, q, clock)
        try:
            for piece in (early or q).stream(pick, system, head or str(data.get("text") or ""),
                                              **({"image": image} if image else {})):
                if word is None:
                    word = clock() - began
                got += piece
                shown.show(got)
                if shown.sent is not None:
                    break                    # the opening is out: the rest of the stream is not this message (DGO-3514)
            shown.show(got, final=True)
        except Exception as e:  # noqa: BLE001 — what he sees so far stays, and the session carries on below it
            log("msg %s: «@%s»'s opening stopped (%s)" % (msg, name, str(e)[:200]))
            held_back(shown, got)
    log("msg %s: «@%s» opened by %s/%s through Azaria's app: its first word %s, the reply %s at %.2f s%s" % (
        msg, name, pick["provider"], pick["model"], "%.2f s after %s" % (
            word, "the reader asked" if early is not None else "the route began") if word is not None else "never",
        "msg %s" % shown.sent if shown.sent else "not sent", shown.first_at - began if shown.sent else 0.0,
        ", shown from the reader" if early is not None and early.first is not None else ""))
    if not shown.sent:
        return "", None, ""
    # ONE message: the opening is its first sentence and nothing else goes out. What the model wrote after it is not
    # answer's lead: the session's answer follows as its own message. Before this, the remainder was posted as a
    # second message (and cut mid-sentence at QUICK_MAX_TOKENS) — the owner's «כפל הודעות» (msg 5034, DGO-3514).
    keep_said(ctx, data, [(shown.sent, shown.shown)])
    return shown.shown, shown.sent, shown.shown


def last_end(events):
    """Where the session's last ended turn sits in its log — the `seq` the door gives every event (azaria adapter,
    normalize) — or None: no turn has ended yet, or this door numbers nothing."""
    for e in reversed([e for e in events or [] if isinstance(e, dict)]):
        if e.get("type") == "turn.end":
            seq = e.get("seq")
            return seq if isinstance(seq, (int, float)) and not isinstance(seq, bool) else None
    return None


def ended(events) -> bool:
    """Is the session's last event the end of a turn (nothing started after it)?"""
    evs = [e for e in events or [] if isinstance(e, dict)]
    return bool(evs) and evs[-1].get("type") == "turn.end"


def turns_ended(door, sid: str, pause=time.sleep):
    """last_end of the session as it is now — asked before a message is posted INTO a session that already answered
    one (a reply that continues it): only a turn that ends after this is that message's own. None when the door does
    not say; the route then takes the last ended turn, as it did before. The Claude app being away is waited for here,
    as the post after it does: read past it, the answer before this message was taken for its own (the second reader)."""
    try:
        return last_end((up(lambda: door("GET", "/v1/sessions/%s/messages?limit=300" % sid, None), pause, APP_AWAY,
                            "the Claude app") or {}).get("events"))
    except Exception as e:  # noqa: BLE001
        log("session %s: its ended turns were not read (%s)" % (sid, str(e)[:120]))
        return None


class Unstarted(ConnectionError):
    """A promise of the Claude app whose start its line gave up: no session will ever answer — follow() says so, and
    the route breaks as a start that broke at once does (run: the desk's again, one line in the group). `row`: the
    promise's read that said so (follow), when there was one."""
    row = None


#: the adapter's words for a start whose text rests in a WARM-POOL session's box (bina-claude server.mjs startSession,
#: since e8107eee9): the app's sidebar shows it there, and a person may send it — never tried again (msg 4613)
WARM_LEFT = "the warm pool's "


def composer_again(e) -> bool:
    """Is a promise whose start the app's line gave up (Unstarted) opened once more, on a new session (DGO-3711)? Only
    when its start's text was left in the NEW page's composer — the case once_more already tries again when the door
    refuses at once (DGO-3538): the second try carries the very same text into the same box, which then holds one copy
    (drive fill: resting_text, ours_here, 5025854dd). So: «left-in-composer», and the promise's read says why
    (`error`, the drive's words) without naming a warm-pool session it touched (WARM_LEFT, or `touched` should the door
    say it as a field). A read with no words is not known, and is never tried again. Measured 2026-12-21 on the HP's
    door: 27 such promises in 7 h, each the end of his message (msg 5523: «אני תמיד אמור לקבל תשובה במהירות גם כשזה
    עסוק»); msg 6014 on 12-18 was one."""
    row = getattr(e, "row", None)
    if not isinstance(row, dict) or row.get("failed") != "left-in-composer" or row.get("touched"):
        return False
    why = str(row.get("error") or "")
    return bool(why) and WARM_LEFT not in why


#: what a route's brief carries in its FIRST message (brief(), above): its own words, and its message's line «TG: <sender>
#: HH:MM UTC msg <N> …». The app may wrap a long first message (`<pasted_content …>`, seen on msg 7811's session), so both
#: are looked for in it, never at its start.
BRIEF_SAYS = "chose this model for this one message"


def _utc(at) -> float:
    """An ISO time the door gives («2026-12-24T01:41:24.123Z») → seconds; None when it is not one."""
    try:
        return datetime.datetime.strptime(str(at or "")[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def brief_session(door, since: float, msg, until: float = None):
    """THE SESSION A LOST START MAY HAVE BECOME, BEFORE A SECOND ONE (DGO-3982). The Claude app's session made since
    `since` (and before `until`) whose FIRST message is a route's brief for message `msg` → its id; "" when the door lists
    none: the start is proven lost — no transcript carries its brief; None when that cannot be told: the list, or a
    session's first message, not read — a session too new to have one, one whose first message is beyond the door's
    500 events — or more than one carries it. Only a session's first message: a later one may quote another message's
    line (a sweep, a desk's work), and so does any session that read this route's log. On the HP 2026-12-24 msgs 7806,
    7807 and 7810 were started twice each and neither start has a transcript; msg 7811's second start opened."""
    try:
        got = door("GET", "/v1/sessions?engine=claude", None) or {}
    except OSError:
        return None
    if got.get("partial"):                       # the app's list did not come: never «none carries it»
        return None
    mark, hits = "UTC msg %s " % msg, []
    for s in got.get("sessions") or []:
        sid, made = str(s.get("id") or ""), _utc(s.get("created_at"))
        if not sid.startswith("local_") or made is None or made < since - 5 or (until is not None and made > until):
            continue
        try:
            read = door("GET", "/v1/sessions/%s/messages?limit=500" % sid, None) or {}
        except OSError:
            return None
        first = next((e for e in read.get("events") or [] if isinstance(e, dict) and e.get("type") == "user"), None)
        if first is None or read.get("has_more"):
            return None                          # its first message is not in what came: not known
        said = str(first.get("text") or "")
        if BRIEF_SAYS in said and mark in said:
            hits.append(sid)
    return hits[0] if len(hits) == 1 else (None if hits else "")


#: the door's `waiting_for` while the Claude app holds a turn at its approval dialog (bina-claude watchWaits)
PROMPT = "permission prompt"
#: a turn held at that dialog this long is said in the group, once per dialog (DGO-3863)
PROMPT_TELL_S = float(os.environ.get("ROUTE_PROMPT_TELL_SECONDS") or 60)


#: one approval dialog of one session said once — across the follows of every message that continues it and a relay
#: restart's adoption, not only within one follow (the second reader of DGO-3863); kept a day
PROMPT_SAID = "dgo:route:prompt:%s:%s"
PROMPT_SAID_TTL_S = 86400


def _prompt_once(ctx, sid: str, since: str):
    """True: this dialog is this call's to say (the mark set now); False: said before; None: not known (no redis)."""
    r = None
    try:
        r = ctx.redis_fn()
        return bool(r.cmd("SET", PROMPT_SAID % (sid, since), "1", "NX", "EX", str(PROMPT_SAID_TTL_S)))
    except Exception:  # noqa: BLE001 — not known: said (twice is better than never)
        return None
    finally:
        if r is not None and hasattr(r, "close"):
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass


def _prompt_unmark(ctx, sid: str, since: str) -> None:
    """The mark taken back: the line did not go out, so the next look may say it."""
    r = None
    try:
        r = ctx.redis_fn()
        r.cmd("DEL", PROMPT_SAID % (sid, since))
    except Exception:  # noqa: BLE001
        pass
    finally:
        if r is not None and hasattr(r, "close"):
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass


def tell_prompt(ctx, data, label: str, row: dict) -> bool:
    """His message's session is held at the Claude app's approval dialog: said below his message, once per dialog
    (follow's `waits`) → True when it is said now or was said before, False when it did not go out (tried again).
    Nobody here presses «Allow» — an approval is the app's check of a person (msg 2352) — and before this the wait was
    said only in the door's log and on the office's board as a warning that rings nobody: on Examplex, 2026-12-20 17:35Z,
    five sessions of the group held at one, the group told nothing (DGO-3863). The mode the session opened in is said
    beside it when the door says it is not the one asked (bina-claude `mode_mismatch`)."""
    sid, at = str(row.get("id") or "?"), str(row.get("waiting_since") or "")
    mine = _prompt_once(ctx, sid, at)
    if mine is False:
        return True                              # said under an earlier message, or before a restart
    w = dgo_words()
    since = at[11:16] or "?"
    mm = row.get("mode_mismatch") if isinstance(row.get("mode_mismatch"), dict) else None
    mode = w["prompt_mode"] % (mm.get("got") or "?", mm.get("asked") or "?") if mm else ""
    try:
        out = post(ctx, data, w["prompt_wait"] % (ltr(label), since, mode))
        why = "said in the group" if out else "NOT said: the bot did not send it — tried again"
    except Exception as e:  # noqa: BLE001 — the route's following goes on; the line says why it was not said
        out, why = [], "NOT said (%s) — tried again" % str(e)[:160]
    if not out and mine:
        _prompt_unmark(ctx, sid, at)
    log("msg %s: %s, session %s, waits on a permission prompt since %s UTC%s — %s (DGO-3863)" % (
        data.get("message_id"), label, sid, since,
        ", opened in «%s», not «%s»" % (mm.get("got"), mm.get("asked")) if mm else "", why))
    return bool(out)


def tell_effort(ctx, data, label: str, row: dict) -> None:
    """His message's session runs on another effort than the one asked, and the app's door could not set it on its own
    page either (bina-claude `effort_mismatch` with `tried`): said below his message once, never silently Medium
    (DGO-3976)."""
    off, sid = row.get("effort_mismatch") or {}, str(row.get("id") or "?")
    if _prompt_once(ctx, sid, "effort") is False:
        return
    got, asked, w = efforts.NAMES.get(off.get("got"), "?"), efforts.NAMES.get(off.get("asked"), "?"), dgo_words()
    # how to try again, only for the office's own level: with one he said for this message, those words would make it
    # everybody's (the second reader)
    again = " " + w["effort_again"] % asked if off.get("asked") == (kept_effort() or efforts.DEFAULT) else ""
    out = post(ctx, data, w["effort_off"] % (ltr(label), ltr(got), ltr(asked)) + again)
    log("msg %s: %s, session %s runs on effort %s, not %s — %s (DGO-3976)" % (
        data.get("message_id"), label, sid, off.get("got"), off.get("asked"), "said" if out else "NOT said"))


def follow(door, sid: str, until: float, clock=time.time, pause=time.sleep, every: float = None, after=None, more=None, began=None,
           msg=None, told=None, waits=None, effort_off=None) -> tuple:
    """Poll the session until its turn has ended and nothing more runs in it → outcome(); ("late", "") at `until`. A door
    that does not answer one poll is asked again at the next.

    `more()` (goes_on, DGO-3990): asked when `until` comes — it answers a new end while the turn still works, and None
    once it stands still; when it raises (the driver did not answer) it is asked again, Asking's way. A turn followed
    past its first time and then stopped is ("late", <the minutes since `began`>): when his message arrived, as its
    route knows it (without it, WAIT_S before `until`). There is no ceiling: a turn that keeps acting is followed for
    as long as it does, and the group is told at each period — stopping it is a person's word, not the clock's.

    With `msg` and `told`, the answer is THIS message's own turn (asked_at + own_turn/own_ends, as the adoption path
    reads it after a restart): never the last ended turn of another message in the same session. A message whose turn
    never ended before the next route message went in is ("noend", "") — said in one line, never given the next
    message's answer (DGO-3514, msg 5034).

    `after` (turns_ended, before this route's message went into a session that had already answered another): a turn
    that ended at or before it is NOT this message's. Without it a reply that continued a session was answered with the
    PREVIOUS turn's words whenever the session read as «not running» before its new turn began — it is looked at 3 s
    after the message is posted — or after a door's restart that left the new turn with no end (DGO-2811, the second
    reader of DGO-2805).

    `waits(row)`: called once per approval dialog the session is held at (its `waiting_since`), PROMPT_TELL_S after
    it was first seen here — tell_prompt (DGO-3863). The route's following goes on as before. `effort_off(row)`: called
    once when the session's effort is not the one asked and stayed so — tell_effort (DGO-3976)."""
    every = POLL_S if every is None else every
    failed_at = None
    prompts = {}                                 # a dialog's `waiting_since` → when this follow first saw it (None: said)
    began_at = began if isinstance(began, (int, float)) and not isinstance(began, bool) else until - WAIT_S
    ask = Asking(more, clock, "session %s" % sid) if more is not None else None
    now, followed, last = 0.0, False, False
    while True:
        now = clock()
        if last:                                 # the last look is taken: never a second one, whatever the clock reads
            break                                # (set back during it, the loop went on with no pause — the reader)
        if now >= until:
            if ask is None:
                break
            # its time is up — but a turn that still works is not stopped by the clock (DGO-3990): `more` renews the
            # route's hold and gives the new end; a question the driver did not answer is asked again (Asking). A turn
            # that stands still is «late» as before — after one last look, taken at once: a turn that ended since the
            # look before this is its answer, never «it did not finish»
            nxt = ask()
            if nxt:
                until, followed = nxt, True
            else:
                last = True
        if not last:
            pause(every)
        try:
            row = door("GET", "/v1/sessions/%s" % sid, None) or {}
            # A PROMISE WHOSE START ENDED never becomes a session: its route stops and the request is the desk's again
            # (run). Msg 4052 (2026-12-10 11:08Z): its start waited in the Claude app's line, the app left the typed
            # text in its composer («left-in-composer»), and the route read «not-started» once a second for its 3 h.
            # A start the app may still show is given its adoption window first (ADOPTABLE: the door's own codes for
            # that, and a minute past it — a session made late in it is adopted once its transcript reads); any other
            # code («left-in-composer», nothing sent) is never adopted, so the route stops at once (the second reader)
            if str(sid).startswith("pending-") and row.get("failed"):
                failed_at = clock() if failed_at is None else failed_at
                if row.get("failed") not in ADOPTABLE or clock() - failed_at >= ADOPT_S + 60:
                    gone = Unstarted("the Claude app did not start %s (%s%s)" % (
                        sid, row.get("failed"), ", it may have been typed" if row.get("maybe") else ""))
                    gone.row = row                       # the promise's own read: composer_again decides by it
                    raise gone
                continue
            # before the queue's skip: a message queued behind a turn held at the dialog never goes, and neither does
            # the turn's end, so a check after it never ran there (the second reader of DGO-3863)
            if waits is not None and row.get("waiting_for") == PROMPT:
                at = str(row.get("waiting_since") or "")
                first = prompts.setdefault(at, clock())
                if first is not None and clock() - first >= PROMPT_TELL_S:
                    try:
                        told_it = waits(row)
                    except Exception as e:  # noqa: BLE001 — never the follow's end: tried again after another grace
                        log("session %s: its approval wait was not said (%s)" % (sid, str(e)[:120]))
                        told_it = False
                    # said (or said before): never again for this dialog; not said: once more after another grace
                    prompts[at] = None if told_it else clock()
            if effort_off is not None and isinstance(row.get("effort_mismatch"), dict) and row["effort_mismatch"].get("tried"):
                say_off, effort_off = effort_off, None
                try:
                    say_off(row)
                except Exception as e:  # noqa: BLE001 — never the follow's end
                    log("session %s: its effort was not said (%s)" % (sid, str(e)[:120]))
            if row.get("queue"):
                continue
            # the door's `running` stays true ~20 s after the turn has ended (measured 2026-12-03 21:3xZ on azaria:
            # DeepSeek answered 1.1 s after the message, `running` turned false at 21.6 s — every «@ds» waited it out,
            # Examplen's msg 22 «בשברירי שנייה», GEN-7; its office's own 01bdb9e, into the product): a turn whose
            # `turn.end` is the session's LAST event is finished — an earlier message's end is `after`'s to refuse.
            # While it runs a look reads only the log's tail: the whole log on every second of a long turn was a
            # snapshot of 300 records on the door's one thread each time (the second reader)
            if row.get("running") and not ended(
                    (door("GET", "/v1/sessions/%s/messages?limit=%d" % (sid, TAIL), None) or {}).get("events")):
                continue
            events = (door("GET", "/v1/sessions/%s/messages?limit=300" % sid, None) or {}).get("events")
            at = asked_at(events or [], msg, told) if (msg is not None and told is not None) else -1
            if at >= 0:
                own = own_turn(events, at)
                if own is None:
                    own = own_turn(events, at, last=True)
                    if not own[0]:
                        continue         # its own turn has not ended yet
                elif not own[0]:
                    return "noend", ""   # the next route message went in before this one's turn ended
                kind, what = own
            else:
                kind, what = outcome(events)
            # … and a turn cut while the session still runs, likewise — never «interrupted»: what runs then is the
            # turn of the message that cut it (the second reader)
            if row.get("running") and (kind == "error" or (kind == "cut" and what != "interrupted")):
                # a turn that failed on a passing error (a timeout, a 500, a rate limit) is taken up again by the door
                # itself 4 s later (azaria goOnAfterFailure) — while the session still runs, its end is not the
                # answer: «לא ענה» then would have hidden the answer that followed (the second reader, DGO-2758)
                continue
        except Unstarted:
            raise
        except Exception as e:  # noqa: BLE001
            log("session %s: not read now (%s)" % (sid, str(e)[:120]))
            continue
        if kind and after is not None:
            end = last_end(events)
            if end is None or end <= after:
                continue                 # the turn that ended is an earlier message's: this one's has not ended yet
        if kind:
            return kind, what
    # the minutes since his message arrived, whenever its route knows that — a route whose end was moved before this
    # follow began (wait_on in the line, a restart) said «180 minutes» of a message that had waited 360 (the reader)
    known = isinstance(began, (int, float)) and not isinstance(began, bool)
    return "late", (int((now - began_at) // 60) if followed or known else "")


def working(door, sid: str, clock=time.time, within: float = None, held: list = None) -> bool:
    """Does the session's turn still move? It runs, and the newest evidence of a step is younger than `within`
    (STALL_S). A driver that does not answer is RAISED, never read as «it stands still»: one call that timed out stopped
    a working turn (the second reader); its caller asks again (Asking).

    The evidence, in the order it is trusted (the reader of 96d603664):
    - held at a dialog of the app (`waiting_for`): it waits for a person, and tell_prompt said so. A dialog younger than
      `within` is no standstill — one that opened seconds before the route's time stopped hours of work. `held` (a
      list) gets the moment it becomes one: its route is followed to then, not for a whole WAIT_S more (goes_on);
    - the driver's own word on the session's row, `hung`: no step of the turn — its sub-agents' writes counted — since
      `since` (bina-claude's watchHung, DGO-3169);
    - the log's newest event. It says nothing of a sub-agent's work (the driver gives no event for it), so a tail that
      is old is put to the driver's own watch — read off the ROW: a row of a driver that watches its turns (WATCHED)
      which runs and carries no `hung` had a step inside that driver's own bound. Not off /v1/health: the door this
      relay asks is Azaria's app, which passes a session's row on as its driver wrote it and of the driver's health only
      its counts — the list of hung turns there never reaches a route (the reader of the round after 96d603664, who
      read both answers on the HP). A row of any other driver, and events with no time a clock can read, decide
      nothing: the clock decides, as it did before DGO-3990.
    A «busy» file a killed process left (`process_gone`, DGO-3646) is no turn: its driver's watch skips it, so it would
    read as working for ever."""
    within = STALL_S if within is None else within

    def at(when):
        try:
            return _when(str(when))
        except (TypeError, ValueError):
            return None

    def young(when) -> bool:
        # a time ahead of this clock by more than two clocks may differ is not one it can compare: no evidence
        t = at(when)
        return t is not None and -SKEW_S < clock() - t < within

    row = door("GET", "/v1/sessions/%s" % sid, None) or {}
    if not row.get("running") or row.get("process_gone"):
        return False
    if row.get("waiting_for"):
        if not young(row.get("waiting_since")):
            return False
        if isinstance(held, list):
            held.append(at(row.get("waiting_since")) + within)
        return True
    hung = row.get("hung")
    if isinstance(hung, dict) and hung.get("since"):
        return young(hung.get("since"))
    evs = (door("GET", "/v1/sessions/%s/messages?limit=%d" % (sid, TAIL), None) or {}).get("events") or []
    last = at(next((e.get("at") for e in reversed(evs) if isinstance(e, dict) and e.get("at")), None))
    if last is None or clock() - last <= -SKEW_S:
        return False                              # no time this clock can compare: no evidence either way
    if clock() - last < within:
        return True
    return row.get("preset") in WATCHED           # an old tail: its driver's own watch, which named no standstill


class Asking:
    """The question at the end of a route's time — `more()` → a new end, or nothing — asked for its caller, which gets
    an answer every time: the new end; None when the answer is «no»; and, when the driver did not answer, a short end
    of its own (ASK_AGAIN_S from now) so that it is asked again, for ASK_FOR_S since the first question that had no
    answer — only then None, and the clock decides as it always did. What holds the request is written again by each
    question that had no answer (goes_on), so it outlives the asking however long one call takes."""

    def __init__(self, more, clock=time.time, of: str = ""):
        self.more, self.clock, self.of, self.since = more, clock, of, None

    def __call__(self):
        began = self.clock()
        try:
            got = self.more() or None
            self.since = None
            return got
        except Exception as e:  # noqa: BLE001 — not known is not «no»
            self.since = began if self.since is None else self.since
            again = began - self.since < ASK_FOR_S
            log("%s: whether its turn still works was not answered (%s) — %s" % (self.of, str(e)[:120], (
                "asked again in %d s" % ASK_AGAIN_S if again else
                "not for %d min: the clock decides" % (ASK_FOR_S // 60))))
            return self.clock() + ASK_AGAIN_S if again else None


def flight_more(ctx, data, until: float) -> None:
    """The route in flight goes on to a new end: its record's `until` moves, and the rest stays as it was written
    (`at`, when the route began; `after`, `told`). Best effort, as flight_keep is."""
    flight_set(ctx, data, until=until)


def flight_set(ctx, data, **fields) -> None:
    """These fields of the record of a route in flight, and no other; nothing when it is not in flight."""
    chat, msg = data.get("chat_id"), data.get("message_id")

    def step(r):
        raw = r.cmd("HGET", FLIGHT, "%s:%s" % (chat, msg))
        if not raw:
            return
        item = json.loads(raw)
        item.update(fields)
        r.cmd("HSET", FLIGHT, "%s:%s" % (chat, msg), json.dumps(item, ensure_ascii=False))
        r.cmd("EXPIRE", FLIGHT, FLIGHT_TTL)

    _desk(ctx, "the route in flight, followed on (msg %s)" % msg, step)


def goes_on(ctx, door, data, name: str, pick: dict, sid: str, began=None, clock=time.time, words: str = "goes_on"):
    """follow()'s `more`, at the end of a route's time: a turn that still works (working) is followed for WAIT_S more →
    the new end; None when it stands still (follow then says «late», and conclude stops it).

    What held the request for the first WAIT_S is written again to the new end — the lease (one route per message: a
    replay of the stream must not route it a second time while this one lives), the desk's promise and the lanes' hold
    (hold), and the flight record a later run takes up (flight_more) — and the group is told below his message, once
    for each time it is followed on, that the work goes on and was not stopped.

    `words="waits_on"`: the same for a message that still waits its turn in the session's line (its_turn) — the turn
    that works is the one BEFORE it, and the line says that: it waits on, and goes in when that answer is out.

    A driver that does not answer the question is raised (working): the caller asks again, and nothing is renewed or
    said for a turn nobody read. The line is said once for each SAY_ON_EVERY_S the route has lived (a day; never more often,
    however short WAIT_S is), and a line that did not go out is the next question's to say."""
    label, msg = "%s/%s" % (pick["provider"], pick["model"]), data.get("message_id")
    held = []
    try:
        if not working(door, sid, clock, held=held):
            return None
    except Exception:
        # not answered: its caller asks again (Asking) — and what holds the request is kept meanwhile, SLACK_S from this
        # question, so no second worker and no replay takes a request whose turn nobody could read (the reader of
        # 96d603664: with every call taking its 240 s, the holds ended before the asking did)
        renew(ctx, data, label, clock(), 0.0, clock)
        raise
    # held at a dialog: followed to the moment that dialog is a standstill (working), not for a whole WAIT_S
    lasts = max(ASK_AGAIN_S, min(WAIT_S, held[0] - clock())) if held else WAIT_S
    until = clock() + lasts
    renew(ctx, data, label, until, lasts, clock)
    flight_more(ctx, data, until)
    known = isinstance(began, (int, float)) and not isinstance(began, bool)
    mins = int((clock() - began) // 60) if known else int(WAIT_S // 60)
    once = "%s:%s:%d" % (words, msg, ((clock() - began) if known else clock()) // max(WAIT_S, SAY_ON_EVERY_S))
    out, fresh = [], False
    # «still works» is not the line of a turn held at a dialog: it waits for a person, and a permission prompt is
    # tell_prompt's to say. A message that waits its turn BEHIND such a turn is told all the same — its wait is true
    # whatever holds the turn before it, and unsaid it was an hour of silence (the fourth reader)
    if not held or words == "waits_on":
        fresh = _prompt_once(ctx, sid, once) is not False
    if fresh:
        try:
            out = post(ctx, data, dgo_words()[words] % (ltr(label), dgo_words()["span"][mins >= 600] % (mins // 60 if mins >= 600 else mins)))
        except Exception as e:  # noqa: BLE001 — the following goes on; the log says the line did not go out
            log("msg %s: «still works» was not said (%s)" % (msg, str(e)[:160]))
        if not out:
            _prompt_unmark(ctx, sid, once)
    log("msg %s: «@%s» → %s after %d min, session %s — NOT stopped: %s, for %d min more (%s; DGO-3990)" % (
        msg, name, label, mins, sid,
        "it is held at a dialog younger than the standstill rule, and is followed until that dialog is one" if held else
        "its turn still works and is followed" if words == "goes_on" else
        "the turn before it still works and its place in the line is kept",
        lasts // 60, "said in the group" if out else "NOT said: the line did not go out" if fresh else
        "nothing said here: a dialog is tell_prompt's to say" if held and words == "goes_on" else
        "said before in this period"))
    return until


def renew(ctx, data, label: str, until: float, lasts: float, clock=time.time) -> None:
    """What holds a routed request, written again to `until` and SLACK_S past it: the lease (one route per message: a
    replay of the stream must not route it a second time while this one lives — `lasts` is the time to `until`), the
    desk's promise and the lanes' hold (hold). Each on its own, best effort: a lease that was not written is said."""
    msg, r = data.get("message_id"), None
    try:
        r = ctx.redis_fn()
        r.cmd("SET", LEASE % (data.get("chat_id"), msg), str(int(time.time())), "EX", int(lasts) + SLACK_S)
    except Exception as e:  # noqa: BLE001
        log("msg %s: its lease was not renewed (%s) — a replay of the stream may route it again" % (msg, str(e)[:120]))
    finally:
        if r is not None and hasattr(r, "close"):
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass
    hold(ctx, data, label, until + SLACK_S, clock, again=True)


def wait_on(ctx, door, data, name: str, pick: dict, sid: str, me, until: float, began=None, clock=time.time):
    """A message's turn in its session's line, waited for past the route's time while the turn before it still works
    (DGO-3990): its_turn to `until`, then goes_on's question about the session — a new end while it works, and he is
    told his message still waits; a question the driver did not answer is asked again (Asking). → the end it has now
    when its turn came, or None: the turn before it stands still, and `me` has left the line (its caller says
    «crowded», as before). Whatever ends it otherwise, `me` is never left in a line it no longer waits in."""
    ask = Asking(lambda: goes_on(ctx, door, data, name, pick, sid, began, clock, words="waits_on"), clock,
                 "msg %s (in the line of session %s)" % (data.get("message_id"), sid))
    graced = False
    try:
        while not its_turn(sid, me, until, clock, stay=True):
            # asked only once its time is really up: never a loop without a wait
            nxt = ask() if clock() >= until else None
            if nxt:
                graced = False
            elif not graced and clock() >= until:
                # «no» is also the answer when the turn before it ENDED a moment ago and its route is not out of the
                # line yet (it posts its answer first): one short wait more, once for each «no» — follow()'s last look,
                # for the line. Left at this moment, the message was never posted (the reader of 96d603664). Never
                # longer than the route's own time: «crowded» is said as soon after it as it was before
                graced, nxt = True, clock() + min(ASK_AGAIN_S, WAIT_S)
            if not nxt:
                leave(sid, me)
                return None
            until = nxt
        return until
    except BaseException:
        leave(sid, me)
        raise


FAULT_SOURCE = "door-fault"


def fault_reason(text: str) -> str:
    """The door's words with what changes on every repeat taken out (ids, numbers), so the same fault on another
    message is the same reason, and one item counts it. Of its own sentence only the fault: what a parenthesis or a
    dash adds is that one time's cause («the model Opus 5.6 could not be set (atspi_error …) — nothing was sent …»),
    and each wording of it was an item of its own, 15 in one day (DGO-4151)."""
    said = re.search(r'"error"\s*:\s*"((?:[^"\\]|\\.)*)', str(text or ""))
    if said:
        t, was = said.group(1), None
        while t != was:                                    # the innermost first; one the door's cut left open, to its end
            was, t = t, re.sub(r"\s*\([^()]*(?:\)|$)", "", t)
        text = t.split(" — ")[0].strip() or text
    t = re.sub(r"\b(?:local|pending)[-_][0-9a-f-]{8,}", "<id>", str(text or ""))
    t = re.sub(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{4,}\b", "<id>", t)
    return " ".join(re.sub(r"\d+", "#", t).split())[:300]


FAULT_WAIT_S = 8.0                       # the longest the line he waits for waits on Plane (its call retries a 429)
#: a fault's identity → the item it was filed under, once Plane said it: a repeat names it at once, however slow Plane is.
#: Msg 9245 named no item, so he asked for the bug DGO-4634 already was (msg 9253, DGO-4650). In memory: a few a day
_FAULTS = {}


def fault_id(e, clock=time.time) -> str:
    import hashlib
    return "%s:%s:%s" % (FAULT_SOURCE, time.strftime("%Y-%m-%d", time.gmtime(clock())),
                         hashlib.sha1(fault_reason(str(e)).encode()).hexdigest()[:12])


def fault_item(name: str, e, msg, clock=time.time, plane=None, wait: float = FAULT_WAIT_S) -> str:
    """«לא הגיע לספק» is the office knowing a request was lost, and the owner saw it before any item existed (msg 5679:
    «תדווח באג כשזה קורה זה מאוד חמור», DGO-3627): the route files the bug itself — ONE Plane item per reason per day
    (its identity: FAULT_SOURCE, the UTC day, the reason's hash), opened with the door's own words, the message and
    the time; a repeat is a comment on it, never a second item. → the item's ref (DGO-n), or "" — the filing runs
    beside the line and is waited for `wait` seconds at most (one, when the item is known: _FAULTS): a slow or absent
    Plane never holds back his line (the filing still ends on its own)."""
    known, got = _FAULTS.get(fault_id(e, clock), ""), []
    t = threading.Thread(target=lambda: got.append(_file_fault(name, e, msg, clock, plane)), daemon=True,
                         name="door-fault")
    t.start()
    t.join(min(wait, 1.0) if known else wait)
    return (got[0] if got else "") or known


def _file_fault(name, e, msg, clock, plane) -> str:
    ext = fault_id(e, clock)
    ref = _filed(name, str(e), msg, clock, plane, ext)
    if ref:
        _FAULTS[ext] = ref               # …one that came after the line went out too: the next line names it
    return ref


def _filed(name, text, msg, clock, plane, ext) -> str:
    import html
    said = re.search(r'"error"\s*:\s*"([^"]+)"', text)          # the door's own sentence, when it answered JSON
    w = dgo_words()
    seq = None
    try:
        if plane is None:
            import commands              # here, not at the top: commands imports route
            plane = commands.Plane()
            text = commands.clean(text, rtl=False)                # an internal address is masked here too
        seen = "<p>%s</p>" % html.escape(w["fault_seen"] % (name, msg, time.strftime("%H:%M:%SZ", time.gmtime(clock())),
                                                            text[:600]))
        item = plane.find(ext, source=FAULT_SOURCE)
        seq = (item or {}).get("sequence_id")
        if item:
            plane.call("/projects/%s/issues/%s/comments/" % (plane.project(), item["id"]), {"comment_html": seen},
                       timeout=10)
        else:
            item = plane.call("/projects/%s/issues/" % plane.project(),
                              {"name": (w["fault_title"] % (name, (said.group(1) if said else text)[:150]))[:250],
                               "description_html": seen + "<p>%s</p>" % html.escape(w["fault_why"]),
                               "priority": "urgent", "external_source": FAULT_SOURCE, "external_id": ext}, timeout=10)
            seq = (item or {}).get("sequence_id")
        return fault_ref(plane, seq)
    except Exception as x:  # noqa: BLE001 — the line goes out without the item (or with it, once found); the log says why
        log("msg %s: the door fault was not filed in full (%s)" % (msg, str(x)[:200]))
        return fault_ref(plane, seq)


def fault_ref(plane, seq) -> str:
    """The item's ref in the project it was filed in (commands.Plane.project's `ident`: GEN on a client's office, DGO-3822)."""
    return "%s-%s" % (getattr(plane, "ident", "") or os.environ.get("GROUP_PLANE_PROJECT", "DGO"), seq) if seq else ""


def run(ev, name: str, words: str, line: str, ctx, clock=time.time, pause=time.sleep) -> None:
    """The whole route, in its own thread (the loop's redis socket is the loop's alone: each desk step opens its own)."""
    data = ev.get("data") or {}
    msg = data.get("message_id")
    held, on = [], []
    try:
        _route(ev, name, words, line, ctx, clock, pause, held, on)
    except ClaudeSignedOut as e:
        log("msg %s: «@%s» — the Claude app %s (%s)" % (msg, name, "has a sign-in too old (session_stale_relogin)"
                                                          if e.stale else "keeps no sign-in", str(e.how)[:200]))
        w = dgo_words()
        signin = w["signin_stale" if e.stale else "signin"] % (ltr("@" + name), "/, ".join("/" + f for f in FAMILIES))
        # the group is never dead for a logout (DGO-1339): he is told, and no other model takes it (NO_SWITCH) — nor for a
        # sign-in too old (DGO-3526), which pauses the Claude routes until he signs in again
        unstarted(ctx, data, line, name, e, clock, said=signin + w["no_switch"],
                  why="the Claude app's sign-in is too old" if e.stale else "the Claude app keeps no sign-in")
    except Unstarted as e:              # no session will answer it (follow, msg 4052): said — and it ends there, or,
        unstarted(ctx, data, line, name, e, clock, keep=desk_keeps(ctx, name, words, data, e))   # with work, the desk's
    except Exception as e:  # noqa: BLE001 — one fixed line in the group (never the door's words: they may name an
        # address), and the request ends there: no other model takes it (NO_SWITCH, msg 4613) — unless it has work in
        # it and the desk runs on its provider (desk_keeps): then it stays open. A provider's own refusal (its limit,
        # its plan, its key) ends it all the same: he chooses the next model himself (msg 4613)
        log("msg %s: «@%s» broke (%s)" % (msg, name, str(e)[:300]))
        w = dgo_words()
        # a provider's own limit is said as such, and is not a fault of ours to file (the reader)
        ref = "" if TAKEN in held or limit_line(str(e)) else fault_item(name, e, msg, clock)
        unstarted(ctx, data, line, name, e, clock,
                  said=w["broke"] % (
                      ltr("@" + name), w["broke_taken"] if TAKEN in held else w["broke_unreached"],
                      limit_line(str(e)) or w["door_fault"], w["no_switch"]) + (w["fault_item"] % ref if ref else ""),
                  why="«@%s» did not reach its provider" % name, taken=TAKEN in held,
                  keep=TAKEN not in held and not limit_line(str(e)) and desk_keeps(ctx, name, words, data, e))
    finally:
        for sid, me in on:               # its answer is out: a reply waiting for this session goes in now (its_turn)
            leave(sid, me)


def _route(ev, name, words, line, ctx, clock, pause, held, on) -> None:
    data = ev.get("data") or {}
    msg = data.get("message_id")
    try:
        # the catalog as the reader keeps it (Acker.warm, at most CATALOG_S / 2 old): a fresh read here was two calls of
        # the door before the session was even asked for, on the way to the model's first words (DGO-2758)
        doc = up(lambda: catalog(ctx.door), pause)
    except Exception as e:  # noqa: BLE001 — the door is down: said, and no other model takes it (NO_SWITCH)
        unstarted(ctx, data, line, name, e, clock,
                  said=dgo_words()["door_unavailable"] % (ltr("@" + name), dgo_words()["no_switch"]),
                  why="the agent door's model catalog did not answer", keep=desk_keeps(ctx, name, words, data))
        return
    if not providers(doc):
        # a door with no providers to route to (the office's Claude door has none): an ordinary message — there the
        # answerer IS the Claude route, so this is no switch of model (the second reader of DGO-2753)
        ctx.hand_over(line, msg)
        return
    pick = resolve(name, doc)
    if not pick and data.get("reply_to") and not a_model(name):   # a model he named wins in a reply (msg 4613)
        # A REPLY STILL CONTINUES ITS SESSION when the name it opens with answers to nothing (msg 3138, DGO-2778: «@bs
        # תראה הגבתי פה … לא הגיע לסשן הצפציפי שהגבתי עליו» — «@bs» was «@ds» mistyped, and the reply went to the names
        # line and the answerer instead of the session of the message it answered). His rule (msg 2994): a reply always
        # continues the session of that message — so the session's own model takes it, his whole words with it.
        pair = session_of(ctx, data.get("chat_id"), data.get("reply_to"))
        again = resolve(pair[1], doc) if pair and pair[1] else {}
        if again:
            log("msg %s: «@%s» names no provider — a reply to msg %s, so it continues that session on %s" % (
                msg, name, data.get("reply_to"), pair[1]))
            name, pick, words = pair[1], again, ("@%s %s" % (name, words)).strip()
    if not pick and a_model(name):
        # a model he named that nothing routes now («היי ג'מיני» while Gemini is down): the names that route, said, and
        # no other model takes it (msg 4613) — only a name that may be a person's goes on to the answerer, below
        said = names_line(name, doc)
        said += "" if said.rstrip(PDI).endswith((".", "!", "?")) else "."
        unstarted(ctx, data, line, name, LookupError("no connected provider answers to it"), clock,
                  said=said + dgo_words()["no_switch"], why="«@%s» names a model nothing routes now" % name)
        return
    if not pick and not meant_a_provider(name, doc):
        # a person's @mention («@person05», msg 6996, DGO-3970): no names line — the group read «No provider is
        # connected by the name @person05» under a tag of a member. It is a message like any other, the answerer's.
        log("msg %s: «@%s» is no provider's name nor near one — a person's @mention, handed to the answerer" % (msg, name))
        ctx.hand_over(line + "\nroute: «@%s» names no provider and is near none: a person's @mention, a message like any "
                             "other. If it was said to a model after all, say which are connected." % name, msg)
        return
    if not pick:
        # one line with the names that route — and the message is still the answerer's: «@bs …» was «@ds» mistyped, but
        # it may still be a person's @mention (the second reader)
        sent = say(ctx, data, names_line(name, doc))
        log("msg %s: «@%s» — no such provider (%s); handed to the answerer" % (
            msg, name, "answered msg %s" % sent if sent else "NOT answered"))
        ctx.hand_over(line + "\nroute: «@%s» names no provider connected now; the relay %s with the names that are. If it "
                             "was said to a model, nothing more is yours to do (`desk drop`); if it is a person's "
                             "@mention, it is a message like any other." % (
                                 name, "answered him (msg %s)" % sent if sent else "could NOT answer him"), msg)
        return
    label = "%s/%s" % (pick["provider"], pick["model"])
    if not words and not data.get("media") and not data.get("reply_to"):
        say(ctx, data, dgo_words()["connected"] % ltr("@%s → %s" % (name, label)),
            "«@%s» with no words — answered that %s is connected" % (name, label))
        return
    data["via"] = via(pick, doc)         # a model with more than one way in: its reply names the provider (DGO-3871)
    came = clock()                       # when his message arrived: the minutes he is told count from here (DGO-3990)
    until = came + WAIT_S
    # his reply opens with the model's own words, straight from it (quick.py, DGO-2758: «אות ראשונה בתוך פחות מ 1s»,
    # msg 2697: «תמיד להתחיל בכמה מילים הסבר»); the session then does the work and continues that same reply. The desk's
    # hold is written beside it, never in its way, and is done before the session starts (an edit of his message must
    # find `routed` within moments, not after the opening — the second reader)
    holding = threading.Thread(target=hold, args=(ctx, data, label, until + SLACK_S, clock), daemon=True,
                               name="hold-%s" % msg)
    holding.start()
    kept_on = continues(ctx, data, label)      # a reply continues that session; anything else is a message of its own
    lead, first_id, first = "", None, ""
    keep_said(ctx, data, [])           # a route of this message before (given back, routed again) left its own (ANS)
    try:
        # a reply that continues its session opens the same way (msg 3746: «always start with a short sentence within
        # half a second, then keep updating below it»): 8 of his 16 routed messages of 2026-12-06/07 continued one, and
        # none opened — their first words came 7 s to 24 min after he sent them (median 207 s), behind the session's
        # turn. The opening reads what he replied to (the line's «↩»), and the session is told it was said (OPENED)
        q = quick.shared() if quick is not None else None
        if q is not None and q.can(pick["provider"]):
            lead, first_id, first = ask(ctx, data, q, name, pick, line, clock)
    finally:
        holding.join()
        held.append(True)
    # his replies to the opening's first sentence, and to its rest below it, continue this session (msg 3138) — from the
    # moment they exist
    said = (said_of(ctx, data) or [(first_id, first)]) if first_id else []
    mine = [i for i, _ in said]
    told = brief(name, pick, line, str(data.get("chat") or os.environ.get("TELEGRAM_GROUP") or ""),
                 str(data.get("sender") or ""), msg, said=str(data.get("text") or ""))
    told += OPENED % lead if lead else ""
    # no opening was asked (or none came): the session opens itself, and its live words show that line at once
    opens = "" if lead or getattr(ctx, "door_events", None) is None or language is None else (
        language.reply_code(str(data.get("text") or "")))
    told += OPEN_FIRST % language.name(opens) if opens else ""
    after = None                         # a session of its own: its first ended turn is this message's
    if kept_on is not None:
        sid, kept = kept_on[0], "the session's own model: nothing selected"
        # a reply to an answer still being written goes in once that answer is out — never a second route in a turn
        # that still runs (DGO-2778); in flight from before it waits: a relay that stops meanwhile posts it (adopt)
        flight_keep(ctx, data, name, pick, sid, until, lead, first_id, told=told, head=first, came=came)   # its opening's too
        for i in mine:                   # his reply to its opening continues this session while it waits its turn
            remember(ctx, data.get("chat_id"), i, sid, label)   # (the second reader: not a session of its own)
        me = line_up(sid, msg)
        # its turn is waited for while the turn before it still works, past the route's time too (DGO-3990)
        until = wait_on(ctx, ctx.door, data, name, pick, sid, me, until, came, clock)
        if until is None:
            crowded(ctx, data, name, sid, clock, lead, first_id, first)
            return
        on.append((sid, me))
        if str(sid).startswith("pending-") and session_of(ctx, data.get("chat_id"), data.get("reply_to")) is None:
            # it waited its turn behind a promise that never became a session (unstarted forgot it): the answerer's,
            # never posted into the dead promise (the second reader of msg 4052)
            raise Unstarted("the session it continues never opened (%s)" % sid)
        awake(ctx.door, pick, pause)
        after = turns_ended(ctx.door, sid, pause)       # …a continued one: only a turn that ends after this (DGO-2811)
        try:
            up(lambda: ctx.door("POST", "/v1/sessions/%s/messages" % sid, dict({"text": told}, **LANE)), pause, APP_AWAY,
               "the Claude app")
        except OSError as e:
            # the Claude session it continues is gone, and the app's sign-in is too old to start it again (DGO-3526):
            # said as that, as a start is — never filed as a fault of the door (the second reader)
            if stale_refused(e):
                raise ClaudeSignedOut(str(answer_of(e)[0].get("error") or ""), stale=True) from e
            raise
        until = max(until, clock() + POSTED_S())  # just in: never asked about before its turn can show (POSTED_S)
        held.append(TAKEN)
        remember(ctx, data.get("chat_id"), msg, sid, label)
        log("msg %s: «@%s» → %s continues the session of msg %s (%s)" % (
            msg, name, label, data.get("reply_to"), sid))
    else:
        preset = preset_for(pick, doc)
        sid, kept = start(ctx.door, name, pick, data, told, preset, pause)
        held.append(TAKEN)
        me = line_up(sid, msg)                   # its own: held at once, before any message is known to be in it
        if its_turn(sid, me):
            on.append((sid, me))
        remember(ctx, data.get("chat_id"), msg, sid, label)
        log("msg %s: «@%s» → %s%s, session %s (the office's default: %s)" % (
            msg, name, label, " on the preset %s" % preset if preset else "", sid, kept))
    for i in mine:                       # the replies that open with its words are his to answer from now — not only once
        remember(ctx, data.get("chat_id"), i, sid, label)   # the answer ends (msg 3134: 11 min early, msg 3138)
    # in flight from here: a relay that stops before the reply is out leaves it to the next run (adopt)
    flight_keep(ctx, data, name, pick, sid, until, lead, first_id, after, head=first, came=came)
    if kept in ("lost", "unread"):
        w = dgo_words()
        tell_board(ctx, w["default_moved"][0], w["default_moved"][1] % (
            name, label, sid, w["not_returned"] if kept == "lost" else w["not_read"]))
    # the session has his message from here: a turn that still works when the route's time ends is followed on, never
    # stopped by the clock (DGO-3990) — `sid` is read when it is asked, so a session opened once more is the one asked
    ends = [until]                       # the route's end as it stands: each follow-on moves it, the live words read it

    def more():
        try:
            nxt = goes_on(ctx, ctx.door, data, name, pick, sid, came, clock)
        except Exception:
            ends[0] = max(ends[0], clock())      # asked and not answered: its words are read on while it is asked again
            raise
        if nxt:
            ends[0] = nxt
        return nxt

    again = kept_on is None              # a session of its own started here may be opened once more (composer_again)
    while True:
        live = None
        if getattr(ctx, "door_events", None) is not None:
            # the answer's steps as they are known, from the door's live events (without them it comes when the turn
            # ends): below the opening's messages, each a message of its own (msg 3844)
            live = Words(ctx, data, clock, after)
            live.session = (sid, label)
            live.lead, live.said, live.opening = lead, list(said), opens
            # its end is the route's as it stands, and SLACK_S past it: the question at that end takes its moment, and
            # a line read inside it must not end the words of a turn that is then followed on
            reader = threading.Thread(target=live.follow, daemon=True, name="words-%s" % msg,
                                      args=(ctx.door_events, sid, lambda: max(until, ends[0]) + SLACK_S))
            reader.start()
        try:
            kind, what = follow(ctx.door, sid, until, clock, pause, after=after, msg=msg, told=told, more=more, began=came,
                                waits=lambda row: tell_prompt(ctx, data, label, row),
                                effort_off=lambda row: tell_effort(ctx, data, label, row))
            if live is not None and kind in ("answer", "empty", "error", "cut", "stopped"):
                # the turn has ended: the live words finish what they read first (their stream ends at the same
                # turn.end), so the session's own opening is shown before the end is said — a short turn's whole log
                # came in one read, and the stop that came first left only the answer (test_one_path 4006, 3 in 16).
                # Never for a turn whose end the stream does not carry («noend», «late»): it would read on into the
                # next message's steps
                reader.join(LAST_READ_S)
        except Unstarted as e:
            # DGO-3711: the promise's start was left in the New page's composer — once more, on a new session, as a
            # refusal at once is (once_more); a second one ends it as before (run: the desk's again)
            if not (again and str(sid).startswith("pending-") and composer_again(e)):
                raise
            again = False
            log("msg %s: «@%s» — %s; in %g s its session is looked for, else once more on a new session (DGO-3711)" % (
                msg, name, " ".join(str(e).split())[:200], AGAIN_S))
            if (sid, me) in on:
                on.remove((sid, me))
            leave(sid, me)                       # the dead promise's line: a reply waiting behind it goes on
            # …and nothing of his is the dead promise's while the second start is made: a reply meanwhile is a message
            # of its own, never posted into it; and no session has his message until it is started — a second start
            # that breaks is said as one that never reached the provider (run: never «taken») (the second reader)
            forget(ctx, data.get("chat_id"), [msg] + mine)
            while TAKEN in held:
                held.remove(TAKEN)
            pause(AGAIN_S)
            # …once its first start is proven lost (DGO-3982): a session made since whose first message is this brief IS
            # its session — followed, never a second one beside it; one that cannot be told apart is no proof either way,
            # and a second start then could be a second worker on his message: it ends as a second refusal does. Looked
            # for after the wait: a typing that ended late may still open its session in it (the second reader)
            row = getattr(e, "row", None) or {}
            ended = _utc(row.get("failed_at"))
            found = brief_session(ctx.door, came, msg, until=ended + 180 if ended is not None else None)
            if found is None:
                log("msg %s: «@%s» — whether its text became a session cannot be told — no second session (DGO-3982)" % (
                    msg, name))
                raise
            if found:
                log("msg %s: «@%s» — %s carries its brief: that is its session, followed — no second start "
                    "(DGO-3982)" % (msg, name, found))
                sid = found
                held.append(TAKEN)
                me = line_up(sid, msg)
                if its_turn(sid, me):
                    on.append((sid, me))
                for i in [msg] + mine:           # his message and his replies to its opening: that session's
                    remember(ctx, data.get("chat_id"), i, sid, label)
                flight_keep(ctx, data, name, pick, sid, until, lead, first_id, after, head=first, came=came)
                continue
            log("msg %s: «@%s» — no session carries its brief: once more, on a new session (DGO-3711)" % (msg, name))
            sid, kept = start(ctx.door, name, pick, data, told, preset, pause, again=False)   # once: no third start
            held.append(TAKEN)
            me = line_up(sid, msg)
            if its_turn(sid, me):
                on.append((sid, me))
            for i in [msg] + mine:               # his message and his replies to its opening: this session's now
                remember(ctx, data.get("chat_id"), i, sid, label)
            flight_keep(ctx, data, name, pick, sid, until, lead, first_id, after, head=first, came=came)
            log("msg %s: «@%s» → %s, session %s (its second start)" % (msg, name, label, sid))
            continue
        finally:
            if live is not None:
                live.stop()
        break
    conclude(ctx, data, name, pick, sid, lead, first_id, kind, what, clock, head=first,
             said=list(live.said) if live is not None else None, opened=live.opened if live is not None else "")
