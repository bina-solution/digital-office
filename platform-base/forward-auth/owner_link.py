#!/usr/bin/env python3
"""owner_link.py — a one-time link goes to the people it is for, and the terminal hears only where it went.

    printf '%s\\n' "$link" | python3 platform-base/forward-auth/owner_link.py --what=first-run|invite \\
        [--email=ADDR]… [--telegram=CHAT] [--name=NAME] [--office=NAME] [--from=ADDR] [--env-file=.env] [--repo=DIR]
    python3 platform-base/forward-auth/owner_link.py --mask=ADDR…      how an address is said: person144...@example.com

WHY (rep-hp-261130-133005, msg 2564). The first run (hooks/prepare) and an invitation (hooks/invite) printed their
link, the code inside it, to whoever ran them. An office an agent installed for a client (Examplen's, 2026-11-30) left
the code with the agent: Claude's own check refused to read it there, and the owner refused a step in the client's
hosting console. «זה התהליך הכי סטאנדארטי בעולם להתקין לשכה ולקבל קישור לניהול שלה». So the link goes where the
install named — the client (DGO_OWNER_EMAIL, DGO_OWNER_TELEGRAM) and the project's manager (DGO_MANAGER_EMAIL: the
owner, the same day: «always send the first create admin account link via mail to the dgo dev … and the client») —
or to the person an invitation is for, and what is printed is «sent to person144...@example.com».

THE CODE'S PATH. The link comes on stdin, never as an argument or an environment variable (a process list and a
shell's trace show both). It leaves in the BODY of a POST to Telegram, never in the URL, or as the message on
sendmail's stdin inside the office's own mail server. Nothing here prints it, and no line printed is built from it.
The service keeps only the code's SHA-256, as before.

THE OFFICE'S OWN SENDERS:
  telegram  a bot the office is given: DGO_OWNER_TELEGRAM_BOT_TOKEN in .env (else TELEGRAM_BOT_TOKEN, when it is a
            real token and not the template's placeholder). A bot writes only to a chat that pressed Start with it.
  mail      the office's own mail server (the mail app's `mailserver`): `sendmail` inside it, so its DKIM key signs
            the message; one message per person. «sent» is said only when its log says status=sent for THIS message
            and person — a queued message is not a delivered one (a server whose provider closes port 25 queues for
            days) — following it through a content filter that queues it again under another id. One not delivered
            within the wait is deleted from the queue, so the link does not sit there; `-N never` keeps a bounce,
            which would carry the message, out of the office's mailbox.
Neither reaches anyone: each reason is said, and the exit is 1. The hook then keeps the old behaviour (prints it).
"""
from __future__ import annotations

import argparse
import html
import http.client
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, formatdate

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+][A-Za-z0-9._%+-]*@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")
CHAT_RE = re.compile(r"^(-?\d{3,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")
TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
MAIL_LOG = "/var/log/mail/mail.log"
WAIT_S = 120.0
STEP_S = 3.0
LOCAL_RELAY = re.compile(r"relay=(127\.0\.0\.1|localhost|\[?::1\]?)[\[\]:,\d.]*")

WORDS = {
    "first-run": {
        "subject": "הקישור לניהול הלשכה {office}",
        "text": "שלום,\n\nהלשכה הדיגיטלית {office} מוכנה. בקישור הזה יוצרים את הבעלים שלה: בוחרים שם משתמש וסיסמה,"
                " ונכנסים.\n\n{link}\n\nהקישור עובד פעם אחת, עד שהבעלים נוצר. אל תעבירו אותו לאיש.\n",
        # the card (ui/mail.html, DGO-3813): a title, one line and one button, as the office's premium mail says them
        "card": {"Title": "הלשכה הדיגיטלית {office} מוכנה",
                 "Lead": "בכפתור שלמטה יוצרים את הבעלים שלה ונכנסים. הקישור עובד פעם אחת: אל תעבירו אותו לאיש.",
                 "Button": "יצירת הבעלים וכניסה"},
    },
    "invite": {
        "subject": "הזמנה ללשכה {office}",
        "text": "שלום {name},\n\nהוזמנת ללשכה הדיגיטלית {office}. בקישור הזה בוחרים סיסמה ונכנסים.\n\n{link}\n\n"
                "הקישור עובד פעם אחת, במשך 7 ימים.\n",
        "card": {"Title": "שלום {name}",
                 "Lead": "הוזמנת ללשכה הדיגיטלית {office}. בכפתור שלמטה בוחרים סיסמה ונכנסים. הקישור תקף שבעה ימים,"
                         " לכניסה אחת.",
                 "Button": "בחירת סיסמה וכניסה"},
    },
}

# THE CARD (DGO-3813, msg 6190): every mail is the card mail.go sends too — ui/mail.html, filled by its three rules (a
# value escaped, the code or link block kept or dropped, every comment gone), the palette's values read from the tokens
# stamped into ui/page.css (no colour is named here, G82), and its two images inline by cid: the office's mark in the
# brand's chip, and Azaria rising from the mark and waving (msg 6191: Claude's own sign-in mail is the shape).
HERE = os.path.dirname(os.path.abspath(__file__))
MAIL_IMAGES = (("dgo-mark", "dgo-mark.png", "png", "dgo.png"), ("azaria-hello", "azaria-hello.gif", "gif", "azaria.gif"))
MAIL_BLOCK = re.compile(r"<!--(code|link)-->(.*?)<!--/(?:code|link)-->", re.S)
MAIL_COMMENT = re.compile(r"<!--.*?-->[ \t]*\n?", re.S)
MAIL_SLOT = re.compile(r"\{\{\.([A-Za-z]+)\}\}")
PALETTE_VAR = re.compile(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})\b")


def palette() -> dict:
    """The light palette by token name: a name's first value in page.css's stamped tokens (the dark block follows)."""
    out = {}
    with open(os.path.join(HERE, "ui", "page.css"), encoding="utf-8") as f:
        for name, value in PALETTE_VAR.findall(f.read()):
            out.setdefault(name, value)
    return out


def card(fields: dict, subject: str) -> str:
    """ui/mail.html filled: the fields (Title, Lead, Link, Button, Code…) and the subject."""
    with open(os.path.join(HERE, "ui", "mail.html"), encoding="utf-8") as f:
        page = f.read()
    page = MAIL_BLOCK.sub(lambda m: m.group(2) if fields.get(m.group(1).capitalize()) else "", page)
    page = MAIL_COMMENT.sub("", page)
    p = palette()
    vals = dict(fields, Subject=subject, Preheader=fields.get("Lead", ""),
                Bg=p.get("bg", ""), Surface=p.get("surface", ""), Line=p.get("line", ""), Ink=p.get("ink", ""),
                Tile=p.get("mark-tile", ""), Glyph=p.get("mark-glyph", ""))
    return MAIL_SLOT.sub(lambda m: html.escape(str(vals.get(m.group(1), "")), quote=True), page)


def mask(dest: str) -> str:
    """How a destination is said: person144...@example.com, Telegram 86...91. Enough to recognise, never to copy."""
    dest = dest.strip()
    if dest.startswith("@"):
        return "Telegram @%s..." % dest[1:2]
    if "@" in dest:
        user, _, domain = dest.rpartition("@")
        return "%s...@%s" % (user[:1], domain)
    return "Telegram %s...%s" % (dest[:2], dest[-2:]) if len(dest) > 4 else "Telegram ..."


def env_value(path: str, name: str) -> str:
    """NAME's last value in an .env file, its quotes and a trailing ` # comment` taken off; "" when not there."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return ""
    value = ""
    for line in lines:
        m = re.match(r"\s*%s=(.*)$" % re.escape(name), line)
        if m:
            v = m.group(1).strip()
            value = v[1:].split(v[0], 1)[0] if v[:1] in "'\"" and v else v.split(" #", 1)[0].strip()
    return value


def bot_token(env_file: str) -> str:
    for name in ("DGO_OWNER_TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_TOKEN"):
        tok = env_value(env_file, name) if env_file else ""
        if TOKEN_RE.match(tok):
            return tok
    return ""


def words(what: str, link: str, office: str, name: str) -> tuple[str, str]:
    w = WORDS[what]
    office = office or "שלכם"
    return w["subject"].format(office=office), w["text"].format(office=office, name=name or "", link=link)


def card_fields(what: str, link: str, office: str, name: str) -> dict:
    """The card's words for this mail, with its link."""
    office = office or "שלכם"
    fields = {k: v.format(office=office, name=name or "") for k, v in WORDS[what]["card"].items()}
    fields["Link"] = link
    return fields


def _telegram_why(status: int, description: str) -> str:
    d = description.lower()
    if status == 401:
        return "Telegram refused the bot's token"
    if status == 403 or "blocked" in d or "initiate" in d:
        return "the bot cannot write to that chat: the person presses Start with the bot first"
    if "chat not found" in d:
        return "Telegram knows no such chat"
    return "Telegram said no (%s)" % (status or "not ok")


def by_telegram(token: str, chat: str, text: str, urlopen=urllib.request.urlopen) -> str:
    """"" when Telegram took the message, else why not. The link is in the POST's body only."""
    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True,
                       "protect_content": True}).encode()
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % token, data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=20) as r:
            ans = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            ans = json.loads(e.read().decode() or "{}")
        except ValueError:
            ans = {}
        return _telegram_why(e.code, str(ans.get("description", "")))
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return "Telegram did not answer from this machine"
    return "" if ans.get("ok") else _telegram_why(0, str(ans.get("description", "")))


def compose(to: str, sender: str, office: str, subject: str, text: str, msgid: str, fields: dict | None = None) -> bytes:
    """The message: its text, and with fields the card beside it (multipart/alternative, the card related to its two
    images by their Content-IDs), as mail.go builds it."""
    m = EmailMessage()
    m["From"] = formataddr((office or "DGO", sender))
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = formatdate()
    m["Message-ID"] = msgid
    m["Auto-Submitted"] = "auto-generated"
    m.set_content(text)
    if fields:
        try:   # the card's files sit beside this one; should one be unreadable, the text alone still goes out
            page = card(fields, subject)
            images = []
            for cid, file, sub, name in MAIL_IMAGES:
                with open(os.path.join(HERE, "ui", file), "rb") as f:
                    images.append((f.read(), sub, cid, name))
        except OSError as e:
            print("owner_link: the card was not built (%s): the text alone goes out" % type(e).__name__, file=sys.stderr)
        else:
            m.add_alternative(page, subtype="html")
            for data, sub, cid, name in images:
                m.get_payload()[1].add_related(data, "image", sub, cid="<%s>" % cid, disposition="inline", filename=name)
    return m.as_bytes()


def _not_running(p) -> bool:
    err = (p.stderr or b"").decode(errors="replace").lower()
    return any(s in err for s in ("not running", "no such service", "no container"))


def _grep(run, pattern: str) -> list[str]:
    g = run(["exec", "-T", "mailserver", "grep", "-F", pattern, MAIL_LOG], None)
    return (g.stdout or b"").decode(errors="replace").splitlines()


def _status(lines: list[str], qid: str, to: str) -> tuple[str, str, str]:
    """The last verdict the mail log has for queue id qid and person to: (status, reason, the id it was queued
    again under when a LOCAL content filter took it — "" otherwise). An alias rewrite logs the person as orig_to."""
    status, why, nxt = "", "", ""
    for line in lines:
        if " %s: " % qid not in line or ("to=<%s>" % to not in line and "orig_to=<%s>" % to not in line):
            continue
        m = re.search(r"status=(\w+)(?: \((.*)\))?", line)
        if not m:
            continue
        status, why, nxt = m.group(1), (m.group(2) or "")[:200], ""
        q = re.search(r"queued as ([0-9A-Za-z]+)", why)
        if status == "sent" and q and LOCAL_RELAY.search(line):
            nxt = q.group(1)
    return status, why, nxt


def by_mail(run, to: str, sender: str, message: bytes, msgid: str, wait: float = WAIT_S, step: float = STEP_S,
            sleep=time.sleep, clock=time.monotonic) -> str:
    """"" when the office's own mail server DELIVERED the message to `to` (its log: status=sent), else why not.
    `run(args, stdin_bytes)` runs `scripts/dc <args>`; the message, and only it, goes in on stdin."""
    p = run(["exec", "-T", "mailserver", "sendmail", "-t", "-oi", "-N", "never", "-f", sender], message)
    if p.returncode != 0:
        if _not_running(p):
            return "the office's own mail is not running"
        return "the office's mail server refused the message"
    qid, status, why = "", "", ""
    end = clock() + wait
    while True:
        if not qid:
            m = re.search(r" ([0-9A-Za-z]{6,}): message-id=", "\n".join(_grep(run, "message-id=%s" % msgid)))
            qid = m.group(1) if m else ""
        if qid:
            status, why, nxt = _status(_grep(run, " %s: " % qid), qid, to)
            if nxt:
                qid, status = nxt, ""       # a content filter took it and queued it again: follow it
                continue
            if status == "sent":
                return ""
            if status == "bounced":
                return "refused: %s" % why if why else "refused by the receiving server"
            if status == "deferred":
                break                       # Postfix will not try again for minutes: no use waiting here
        if clock() >= end:
            break
        sleep(step)
    if not qid:
        return ("the office's mail took the message, but its log never showed it in %ds: it may still be in its "
                "queue (postqueue -p in the mailserver)" % wait)
    d = run(["exec", "-T", "mailserver", "postsuper", "-d", qid], None)
    late, _, _ = _status(_grep(run, " %s: " % qid), qid, to)
    if late == "sent":
        return ""                           # delivered while this decided
    gone = d.returncode == 0 and b"Deleted: 1" in (d.stdout or b"") + (d.stderr or b"")
    tail = "taken off its queue" if gone else "and it could NOT be taken off its queue (postsuper -d %s)" % qid
    if status == "deferred":
        return "not delivered: %s; %s" % (why or "deferred", tail)
    return "not delivered in %ds; %s" % (wait, tail)


def dc_runner(repo: str):
    dc = os.path.join(repo, "scripts", "dc")

    def run(args, stdin):
        try:
            return subprocess.run([dc, *args], input=stdin, capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired) as e:
            return subprocess.CompletedProcess([dc, *args], 1, b"", str(e).encode())
    return run


def main(argv=None, stdin=None, out=None, run=None, urlopen=None, sleep=time.sleep, clock=time.monotonic) -> int:
    ap = argparse.ArgumentParser(description="send a one-time link to the people it is for; print where it went")
    ap.add_argument("--mask", action="append", help="only say how this destination is printed (repeatable)")
    ap.add_argument("--what", choices=sorted(WORDS), default="first-run")
    ap.add_argument("--email", action="append", default=[], help="a person to mail it to (repeatable)")
    ap.add_argument("--telegram", default="")
    ap.add_argument("--name", default="", help="the person's name (an invitation)")
    ap.add_argument("--office", default="", help="the office's name, as the message says it")
    ap.add_argument("--from", dest="sender", default="", help="the From address, on the office's own mail domain")
    ap.add_argument("--env-file", default="")
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    ap.add_argument("--wait", type=float, default=WAIT_S)
    a = ap.parse_args(argv)
    out = out or sys.stdout
    if a.mask is not None:
        print(", ".join(mask(d) for d in a.mask if d.strip()), file=out)
        return 0
    link = (stdin or sys.stdin).readline().strip()
    if not re.match(r"^https?://\S+$", link):
        print("no link on stdin", file=out)
        return 2
    emails = [e.strip() for e in a.email if e.strip()]
    if not emails and not a.telegram:
        print("no destination: --email or --telegram", file=out)
        return 2
    subject, text = words(a.what, link, a.office, a.name)
    fields = card_fields(a.what, link, a.office, a.name)
    sent = 0

    def said(dest: str, why: str) -> None:
        nonlocal sent
        sent += not why
        print("sent to %s" % mask(dest) if not why else "could not send to %s: %s" % (mask(dest), why), file=out)

    if a.telegram:
        try:
            if not CHAT_RE.match(a.telegram):
                why = "not a Telegram chat (a number, or @name)"
            else:
                token = bot_token(a.env_file)
                why = "the office has no Telegram bot (DGO_OWNER_TELEGRAM_BOT_TOKEN)" if not token else \
                    by_telegram(token, a.telegram, text, **({"urlopen": urlopen} if urlopen else {}))
        except Exception as e:  # noqa: BLE001 — one sender's failure never keeps the next from trying
            why = "failed (%s)" % type(e).__name__
        said(a.telegram, why)
    for to in emails:
        try:
            if not EMAIL_RE.match(to):
                why = "not an email address"
            elif not EMAIL_RE.match(a.sender or ""):
                why = "the office has no mail address to send from (--from)"
            else:
                msgid = "<%s@%s>" % (secrets.token_hex(12), a.sender.rpartition("@")[2])
                why = by_mail(run or dc_runner(a.repo), to, a.sender,
                              compose(to, a.sender, a.office, subject, text, msgid, fields), msgid,
                              wait=a.wait, sleep=sleep, clock=clock)
        except Exception as e:  # noqa: BLE001
            why = "failed (%s)" % type(e).__name__
        said(to, why)
    return 0 if sent else 1


if __name__ == "__main__":
    sys.exit(main())
