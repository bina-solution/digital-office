"""taps.py — under a refusal, a button for each model that can take the message now (context/dgo/azaria.md §4.8, DGO-3360).

No model takes a message by itself (msg 4613: «בטוח לא החלפת ספק אוטומטי»). A model that refused says so in one line
(route.unstarted, route.conclude), and that line now asks whether to send the message to another one. A tap sends the
same message to the model named on the button, once; the group's own model stays as it is.

    offer(ctx, data, line, off)      the line with its question, and its buttons left in data["keys"] for route.post
    tapped(ctx, body, line_of)       a tap (botsource, a raw callback_query): who, once, then the route runs

The buttons stay under the line after a tap: what the bot sent in the group is never changed (msg 3844, test_no_edit).
"""
import json
import re

import language
import route

PREFIX = "mdl:"                             # callback_data: «mdl:<his message>:<how many refused it>:<which button>»
KEY = "azaria-group:tap:%s:%s"              # chat, his message: what a tap sends, and to whom
TTL_S = 24 * 3600
MOST = 3
WORDS = {
    "he": {"ask": "לשלוח את ההודעה למודל אחר?", "sent": "ההודעה נשלחה ל־%s", "old": "ההודעה כבר נשלחה למודל אחר, או שעבר יום מאז.",
           "gone": "%s לא מחובר כרגע. אפשר לבחור מודל אחר.",
           "not_you": "רק מי שמאושר לדבר עם עזריה יכול לבחור כאן."},
    "en": {"ask": "Send the message to another model?", "sent": "The message was sent to %s",
           "old": "The message was already sent to another model, or a day has passed.",
           "gone": "%s is not connected now. You can choose another model.",
           "not_you": "Only people approved to talk to Azaria can choose here."},
}


def words() -> dict:
    return language.words(WORDS)


def others(doc, off) -> list:
    """[[name, label]] of the models a tap may choose, one a provider, in the catalog's order: none of `off` (the one that
    refused, and any that refused this message before it), none recorded as refusing the DGO (dropped.down, here; the
    door's own `refusingProviders`, which sees the turns of every other conversation), and no Claude app that says it is
    not ok (dropped.app_now)."""
    off = {str(o) for o in [*off, *(doc.get("refusingProviders") or [])] if o}
    if route.dropped is not None:
        off |= set(route.dropped.down()) | ({route.CLAUDE} if route.dropped.app_now() else set())
    out = []
    if route.CLAUDE not in off and route.claude_models(doc):
        name = "%s/%s" % (route.CLAUDE, route.DEFAULT_MODEL)
        if route.resolve(name, doc).get("provider") == route.CLAUDE:
            out.append([name, route.said_name(route.DEFAULT_MODEL)])
    for pid, label, _ in route.providers(doc):
        if pid not in off and pid != route.CLAUDE and route.resolve(pid, doc).get("provider") == pid:
            out.append([pid, label])
    return out[:MOST]


def offer(ctx, data: dict, line: str, off: str) -> str:
    """`line`, a refusal that ends with route's NO_SWITCH: with the question in its place, and data["keys"] for the reply
    (route.post), when another model can take the message. As it was when none can, when the choice cannot be kept, or on a
    bot that shows no buttons.
    `off`: the provider that refused, or the name he called it by."""
    no = route.dgo_words()["no_switch"]
    if no not in line or not getattr(ctx.bot, "buttons", False) or not (data.get("text") or data.get("media")):
        return line                     # …and a route taken up after a restart (route.adopt) no longer holds his words
    chat, msg, r = data.get("chat_id"), data.get("message_id"), None
    try:
        doc = route.catalog(ctx.door)
        tried = [*(data.get("tried") or []), route.resolve(off, doc).get("provider") or off]
        to = others(doc, tried)
        if not to:
            return line
        kept = {"data": dict({k: v for k, v in data.items() if k not in ("via", "keys")}, tried=tried), "to": to}
        r = ctx.redis_fn()
        r.cmd("SET", KEY % (chat, msg), json.dumps(kept, ensure_ascii=False), "EX", str(TTL_S))
    except Exception as e:  # noqa: BLE001 — the line is what he must get; its buttons are a convenience
        route.log("msg %s: no buttons under the refusal (%s)" % (msg, str(e)[:160]))
        return line
    finally:
        close(r)
    data["keys"] = [[{"text": label, "callback_data": "%s%s:%d:%d" % (PREFIX, msg, len(tried), n)}]
                    for n, (_, label) in enumerate(to)]
    return line.replace(no, "\n" + words()["ask"])


def close(r) -> None:
    try:
        if r is not None:
            r.close()
    except Exception:  # noqa: BLE001
        pass


def toast(ctx, body: dict, text: str) -> None:
    """The word his tap is answered with, on his screen alone. A failure is logged without the token, never raised."""
    import commands                      # here: commands imports route, which imports this file
    try:
        commands.http_json("%s/bot%s/answerCallbackQuery" % (commands.BOT_API, ctx.bot.token()),
                           {"callback_query_id": body.get("id"), "text": text}, timeout=15)
    except Exception as e:  # noqa: BLE001
        route.log("a tap was not answered (%s)" % str(e).replace(getattr(ctx.bot, "tok", "") or "\0", "***")[:120])


def tapped(ctx, body: dict, line_of) -> bool:
    """A tap on one of the buttons → True when its route ran (on this thread: the caller gives it one of its own).
    `line_of(r, ev)`: his message as the answerer reads it (relay_group.line_for). The first tap by someone who may talk
    to Azaria takes it: the choice is deleted before anything runs, so a second tap, a replay, or a button of an earlier
    refusal sends nothing. A model that is no longer connected is said, and the other buttons stand: the route would
    give its message to another."""
    hit = re.fullmatch(re.escape(PREFIX) + r"(\d+):(\d+):(\d)", str(body.get("data") or ""))
    chat = ((body.get("message") or {}).get("chat") or {}).get("id")
    if not hit or chat is None:
        return False
    msg, many, n = (int(g) for g in hit.groups())
    w = words()
    import commands
    ids, only = commands.access()
    if only and not commands.may_command({"sender_id": (body.get("from") or {}).get("id")}, ids):
        toast(ctx, body, w["not_you"])
        return False
    r = None
    try:
        r = ctx.redis_fn()
        raw = r.cmd("GET", KEY % (chat, msg))
        kept = json.loads(raw) if raw else {}
        data = kept.get("data") or {}
        mine = len(data.get("tried") or []) == many and n < len(kept.get("to") or [])
        if mine:
            name, label = kept["to"][n]
            if not connected(ctx, name):
                toast(ctx, body, w["gone"] % label)
                return False
            ev = {"type": "message.new", "data": data}
            line = line_of(r, ev)              # read before it is taken: one that breaks leaves the button working
            mine = int(r.cmd("DEL", KEY % (chat, msg)) or 0) == 1
        if mine:
            again(ctx, r, chat, msg, label)
    finally:
        close(r)
    toast(ctx, body, w["sent"] % label if mine else w["old"])
    if not mine:
        return False
    route.log("msg %s: a tap sends it to «%s», after %s refused" % (msg, name, ", ".join(data.get("tried") or [])))
    route.run(ev, name, route.work_of(data.get("text")), line, ctx)
    return True


def connected(ctx, name: str) -> bool:
    """Does `name` (one of `others`) still reach its own provider?"""
    try:
        return route.resolve(name, route.catalog(ctx.door)).get("provider") == name.partition("/")[0]
    except Exception:  # noqa: BLE001 — the door does not answer: nothing can be sent now
        return False


def again(ctx, r, chat, msg, label: str) -> None:
    """The request the refusal ended is open again, on the choice he made: its answer then ends it as any other."""
    desk = route.desk
    try:
        rec = desk.load(r, chat, msg)
        if rec and rec.get("state") in desk.ENDED:
            desk.store(r, desk.move(rec, "working", "route", "sent to %s by a tap under the refusal" % label))
            ctx.bot.mark(chat, msg, desk.MARKS["working"])
    except Exception as e:  # noqa: BLE001 — the desk's record never holds his message back
        route.log("msg %s: its request was not opened again (%s)" % (msg, str(e)[:160]))
