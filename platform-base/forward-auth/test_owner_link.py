"""The owner's link goes to the people it is for, and the terminal hears only where it went (rep-hp-261130-133005).

Held here: a link that reaches its person is SAID as «sent to n...@example.com» — only on the mail log's status=sent for
that message and person, followed through a content filter and an alias; one that cannot is said plainly, with the
reason, taken off the mail queue, and the hook keeps the old behaviour (prints it) — never failing a bring-up; the
code is in no printed line and no argument when it was sent; a code goes to one set of people (a change of them makes
a new one). owner_link.py is driven with a fake `scripts/dc` and a fake Telegram, and hooks/owner-link is run whole,
in a copy of the tree whose `scripts/dc` is a stub that plays forward-auth and the mail server.
"""
import email
import email.policy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import owner_link  # noqa: E402

CODE = "c0de" * 12
LINK = "https://signin.examplen.example.co.il/setup?code=%s&rd=https://console.examplen.example.co.il/" % CODE
TOKEN = "123456789:" + "A" * 35
EXAMPLEN, OWNER, FROM = "examplen.client@example.com", "pm@example.com", "person148@example.com"
TIMED_OUT = "connect to gmail-smtp-in.l.google.com[93.184.216.4]:25: Connection timed out"


def lines_for(qid, msgid, to, verdict):
    return ["x postfix/cleanup[7]: %s: message-id=%s" % (qid, msgid),
            "x postfix/smtp[9]: %s: to=<%s>, relay=gmail-smtp-in.l.google.com[93.184.216.4]:25, status=%s (%s)"
            % (qid, to, verdict, TIMED_OUT if verdict == "deferred" else "250 2.0.0 OK")]


class FakeDC:
    """`scripts/dc` as the mail server answers it: sendmail queues, and its log says what became of each message."""

    def __init__(self, verdict="sent", sendmail_rc=0, sendmail_err=b"", lines=lines_for, seen=True):
        self.verdict, self.sendmail_rc, self.sendmail_err = verdict, sendmail_rc, sendmail_err
        self.lines, self.seen = lines, seen
        self.calls, self.messages, self.log = [], [], []

    def __call__(self, args, stdin):
        self.calls.append(list(args))
        if "sendmail" in args:
            self.messages.append(stdin or b"")
            if self.sendmail_rc:
                return subprocess.CompletedProcess(args, self.sendmail_rc, b"", self.sendmail_err)
            m = email.message_from_bytes(stdin, policy=email.policy.default)
            verdict = self.verdict.get(m["To"], "sent") if isinstance(self.verdict, dict) else self.verdict
            if self.seen:
                self.log += self.lines("4AbC%06d" % len(self.messages), m["Message-ID"], m["To"], verdict)
            return subprocess.CompletedProcess(args, 0, b"", b"")
        if "grep" in args:
            pat = args[args.index("-F") + 1]
            return subprocess.CompletedProcess(args, 0, "\n".join(l for l in self.log if pat in l).encode(), b"")
        if "postsuper" in args:
            return subprocess.CompletedProcess(args, 0, b"", b"postsuper: Deleted: 1 message\n")
        return subprocess.CompletedProcess(args, 0, b"", b"")


def send(argv, dc=None, urlopen=None):
    out, clock = io.StringIO(), iter(range(0, 10000, 5))
    rc = owner_link.main(argv, stdin=io.StringIO(LINK + "\n"), out=out, run=dc, urlopen=urlopen,
                         sleep=lambda s: None, clock=lambda: next(clock))
    return rc, out.getvalue()


def body(raw) -> str:
    """The message's text: its plain part (since DGO-3813 the card sits beside it, multipart/alternative)."""
    return email.message_from_bytes(raw if isinstance(raw, bytes) else raw.encode(), policy=email.policy.default) \
        .get_body(preferencelist=("plain",)).get_content()


def test_the_invitation_is_the_card_with_azaria():
    raw = owner_link.compose(EXAMPLEN, "person149@example.com", "לקוח לדוגמה", "הזמנה ללשכה לקוח לדוגמה",
                             "text " + LINK, "<id@x>", owner_link.card_fields("invite", LINK, "לקוח לדוגמה", "דוגמה"))
    m = email.message_from_bytes(raw, policy=email.policy.default)
    assert m.get_content_type() == "multipart/alternative"
    assert LINK in m.get_body(preferencelist=("plain",)).get_content()
    card = m.get_body(preferencelist=("html",)).get_content()
    images = {p["Content-ID"]: p for p in m.walk() if p.get_content_maintype() == "image"}
    assert sorted(images) == ["<azaria-hello>", "<dgo-mark>"], sorted(images)
    gif, png = images["<azaria-hello>"], images["<dgo-mark>"]
    assert gif.get_content_type() == "image/gif" and gif.get_content()[:6] == b"GIF89a"
    assert int.from_bytes(gif.get_content()[6:8], "little") == 320   # the light wave, drawn for a 160 px square
    assert png.get_content_type() == "image/png" and png.get_content()[:4] == b"\x89PNG"
    assert '<table lang="he" dir="rtl"' in card   # the direction Gmail keeps (it drops the html element's)
    pal = owner_link.palette()
    for want in ('src="cid:azaria-hello"', 'src="cid:dgo-mark"', "שלום דוגמה", "הוזמנת ללשכה הדיגיטלית לקוח לדוגמה",
                 LINK.replace("&", "&amp;"), pal["mark-tile"], pal["ink"]):
        assert want in card, want
    assert "{{" not in card and "<!--" not in card and "font-size:36px" not in card   # no code block in an invitation


def no_code_in(dc):
    assert all(CODE not in a for call in dc.calls for a in call), dc.calls


def test_mask_and_env_value():
    assert owner_link.mask(EXAMPLEN) == "n...@example.com"
    assert owner_link.mask("8600000091") == "Telegram 86...91"
    assert owner_link.mask("@noname1") == "Telegram @n..."
    out = io.StringIO()
    assert owner_link.main(["--mask=-1001234567890", "--mask=" + EXAMPLEN], out=out) == 0   # a leading «-» is a value
    assert out.getvalue().strip() == "Telegram -1...95, n...@example.com"
    with tempfile.TemporaryDirectory() as d:
        env = os.path.join(d, ".env")
        with open(env, "w") as f:
            f.write("A=person150@example.com  # the owner\nB='person151@example.com'\n")
        assert owner_link.env_value(env, "A") == "person150@example.com" and owner_link.env_value(env, "B") == "person151@example.com"


def test_mail_sent_says_where_and_never_the_code():
    dc = FakeDC("sent")
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM, "--office=examplen"], dc)
    assert rc == 0 and out.strip() == "sent to n...@example.com", out
    assert CODE not in out
    no_code_in(dc)
    assert LINK in body(dc.messages[0])                      # the message itself carries it, on stdin only
    assert ["exec", "-T", "mailserver", "sendmail", "-t", "-oi", "-N", "never", "-f", FROM] in dc.calls
    assert not any("postsuper" in c for c in dc.calls)


def test_client_and_manager_each_get_one_and_each_is_said():
    dc = FakeDC({EXAMPLEN: "sent", OWNER: "deferred"})
    rc, out = send(["--email=" + EXAMPLEN, "--email=" + OWNER, "--from=" + FROM], dc)
    assert rc == 0, out                                       # one reached: the link is not printed
    assert out.splitlines()[0] == "sent to n...@example.com"
    assert out.splitlines()[1].startswith("could not send to p...@example.com: not delivered: " + TIMED_OUT)
    assert [email.message_from_bytes(m)["To"] for m in dc.messages] == [EXAMPLEN, OWNER] and CODE not in out


def test_mail_not_delivered_is_said_and_taken_off_the_queue():
    dc = FakeDC("deferred")
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM, "--wait=30"], dc)
    assert rc == 1, out
    assert out.strip() == "could not send to n...@example.com: not delivered: %s; taken off its queue" % TIMED_OUT
    assert ["exec", "-T", "mailserver", "postsuper", "-d", "4AbC000001"] in dc.calls
    no_code_in(dc)


def test_mail_the_log_never_showed_is_not_called_removed():
    dc = FakeDC(seen=False)
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM, "--wait=30"], dc)
    assert rc == 1 and "its log never showed it in 30s: it may still be in its queue" in out, out
    assert not any("postsuper" in c for c in dc.calls)


def test_mail_through_a_content_filter_is_followed_to_its_real_delivery():
    def filtered(qid, msgid, to, verdict):
        return ["x postfix/cleanup[7]: %s: message-id=%s" % (qid, msgid),
                "x postfix/smtp[8]: %s: to=<%s>, relay=127.0.0.1[127.0.0.1]:10024, status=sent "
                "(250 2.0.0 from MTA(smtp:[127.0.0.1]:10025): 250 2.0.0 Ok: queued as 5DeF9999)" % (qid, to),
                "x postfix/smtp[9]: 5DeF9999: to=<%s>, relay=gmail-smtp-in.l.google.com[93.184.216.4]:25, "
                "status=deferred (%s)" % (to, TIMED_OUT)]
    dc = FakeDC(lines=filtered)
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM], dc)
    assert rc == 1 and "not delivered: " + TIMED_OUT in out, out      # the hand-off to the filter is not «sent»
    assert ["exec", "-T", "mailserver", "postsuper", "-d", "5DeF9999"] in dc.calls


def test_mail_to_an_alias_is_read_by_orig_to():
    def aliased(qid, msgid, to, verdict):
        return ["x postfix/cleanup[7]: %s: message-id=%s" % (qid, msgid),
                "x postfix/lmtp[9]: %s: to=<person152@example.com>, orig_to=<%s>, relay=dovecot, status=sent "
                "(250 2.0.0 Saved)" % (qid, to)]
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM], FakeDC(lines=aliased))
    assert rc == 0 and out.strip() == "sent to n...@example.com", out


def test_mail_bounced_and_mail_down_are_said():
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM], FakeDC("bounced"))
    assert rc == 1 and out.startswith("could not send to n...@example.com: refused:"), out
    dc = FakeDC(sendmail_rc=1, sendmail_err=b'service "mailserver" is not running')
    rc, out = send(["--email=" + EXAMPLEN, "--from=" + FROM], dc)
    assert rc == 1 and out.strip() == "could not send to n...@example.com: the office's own mail is not running", out


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_telegram_sent_with_the_link_in_the_body_only():
    seen = []

    def urlopen(req, timeout=0):
        seen.append(req)
        return FakeResponse(b'{"ok": true, "result": {}}')

    with tempfile.TemporaryDirectory() as d:
        env = os.path.join(d, ".env")
        with open(env, "w") as f:
            f.write("TELEGRAM_BOT_TOKEN=your-telegram-bot-token-here\nDGO_OWNER_TELEGRAM_BOT_TOKEN=%s\n" % TOKEN)
        rc, out = send(["--telegram=8600000091", "--env-file=" + env], urlopen=urlopen)
    assert rc == 0 and out.strip() == "sent to Telegram 86...91", out
    assert CODE not in seen[0].full_url and TOKEN not in out
    assert json.loads(seen[0].data)["text"].count(LINK) == 1


def test_telegram_refused_and_no_bot_are_said_and_mail_is_still_tried():
    def urlopen(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {},
                                     io.BytesIO(b'{"ok":false,"description":"Forbidden: bot can\'t initiate conversation with a user"}'))

    with tempfile.TemporaryDirectory() as d:
        env = os.path.join(d, ".env")
        with open(env, "w") as f:
            f.write("DGO_OWNER_TELEGRAM_BOT_TOKEN=%s\n" % TOKEN)
        dc = FakeDC("sent")
        rc, out = send(["--telegram=8600000091", "--env-file=" + env, "--email=" + EXAMPLEN, "--from=" + FROM], dc, urlopen)
        assert rc == 0 and "presses Start with the bot first" in out and "sent to n...@example.com" in out, out
        rc, out = send(["--telegram=8600000091", "--env-file=" + os.path.join(d, "none")])
        assert rc == 1 and "the office has no Telegram bot" in out and CODE not in out, out


# ── the hook, whole: a copy of the tree whose `scripts/dc` plays forward-auth and the mail server ──────────────────
STUB_DC = r'''#!/usr/bin/env python3
import os, re, sys
state = os.environ["STUB_STATE"]
args = sys.argv[1:]
with open(os.path.join(state, "argv"), "a") as f:
    f.write(" ".join(args) + "\n")
data = "" if sys.stdin.isatty() else sys.stdin.read()
log = os.path.join(state, "mail.log")
if "-first-run" in args:
    open(os.path.join(state, "registered"), "a").write(data)     # the codes the service was handed (their hash, there)
    print("pending")
elif "sendmail" in args:
    n = len(open(os.path.join(state, "messages")).read().split("\0")) if os.path.exists(os.path.join(state, "messages")) else 1
    open(os.path.join(state, "messages"), "a").write(data + "\0")
    mid = re.search(r"^Message-ID: (.*)$", data, re.M).group(1)
    to = re.search(r"^To: (.*)$", data, re.M).group(1)
    verdict = os.environ.get("STUB_VERDICT", "sent")
    qid = "9F00%04d" % n
    open(log, "a").write("x postfix/cleanup[1]: %s: message-id=%s\nx postfix/smtp[2]: %s: to=<%s>, status=%s (%s)\n"
                         % (qid, mid, qid, to, verdict, "Connection timed out" if verdict != "sent" else "250 OK"))
elif "grep" in args:
    pat = args[args.index("-F") + 1]
    print("".join(l for l in open(log) if pat in l) if os.path.exists(log) else "", end="")
elif "postsuper" in args:
    open(os.path.join(state, "postsuper"), "a").write(args[-1] + "\n")
    print("postsuper: Deleted: 1 message", file=sys.stderr)
'''
ENV = ("BUSINESS_NAME=examplen\nCOMPANY_SLUG=examplen\nCOMPANY_BASE_DOMAIN=example.co.il\n"
       "DEPLOYMENT_DOMAIN=${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN}\nAUTH_PROTOCOL=https\n"
       "FORWARD_AUTH_BASE_URL=signin.${DEPLOYMENT_DOMAIN}\nCONSOLE_BASE_URL=console.${DEPLOYMENT_DOMAIN}\n"
       "MAIL_DOMAIN=${DEPLOYMENT_DOMAIN}\nDGO_OWNER_EMAIL=%s  # the client\nDGO_MANAGER_EMAIL=%s\n" % (EXAMPLEN, OWNER))


def run_hook(verdict, *hook_args, runs=1, then_env=""):
    """Runs hooks/owner-link `runs` times (then_env in place of the client's line before the last); the last run and the state."""
    d = tempfile.mkdtemp()
    try:
        fa = os.path.join(d, "platform-base", "forward-auth")
        os.makedirs(os.path.join(fa, "hooks"))
        os.makedirs(os.path.join(d, "scripts"))
        os.makedirs(os.path.join(d, "bin"))
        shutil.copy(os.path.join(HERE, "hooks", "owner-link"), os.path.join(fa, "hooks", "owner-link"))
        for f in ("owner_link.py", "setup-link.sh"):   # setup-link.sh: the one builder of the link, which the hook sources
            shutil.copy(os.path.join(HERE, f), os.path.join(fa, f))
        os.makedirs(os.path.join(fa, "ui"))   # the card owner_link.py fills (DGO-3813), beside it as in the repo
        for f in ("mail.html", "page.css", "azaria-hello.gif", "dgo-mark.png"):
            shutil.copy(os.path.join(HERE, "ui", f), os.path.join(fa, "ui", f))
        shutil.copy(os.path.join(REPO, "scripts", "lib.sh"), os.path.join(d, "scripts", "lib.sh"))
        with open(os.path.join(d, "scripts", "dc"), "w") as f:
            f.write(STUB_DC)
        with open(os.path.join(d, "bin", "sudo"), "w") as f:      # the hook's `sudo`, where the test is not root
            f.write('#!/bin/sh\n[ "$1" = -n ] && shift\nexec "$@"\n')
        for p in (os.path.join(d, "scripts", "dc"), os.path.join(d, "bin", "sudo")):
            os.chmod(p, 0o755)
        with open(os.path.join(d, ".env"), "w") as f:
            f.write(ENV)
        code_file = os.path.join(d, "first-run")
        with open(code_file, "w") as f:
            f.write(CODE + "\n")
        env = dict(os.environ, STUB_STATE=d, STUB_VERDICT=verdict, FORWARD_AUTH_FIRST_RUN_FILE=code_file,
                   FORWARD_AUTH_SEND_WAIT="2", PATH=os.path.join(d, "bin") + os.pathsep + os.environ.get("PATH", ""))
        for k in ("DGO_OWNER_EMAIL", "DGO_MANAGER_EMAIL", "DGO_OWNER_TELEGRAM"):
            env.pop(k, None)
        for i in range(runs):
            if then_env and i == runs - 1 and runs > 1:
                with open(os.path.join(d, ".env"), "w") as f:
                    f.write(ENV.replace("DGO_OWNER_EMAIL=" + EXAMPLEN, then_env))
            p = subprocess.run(["bash", os.path.join(fa, "hooks", "owner-link"), *hook_args], env=env,
                               capture_output=True, text=True, timeout=300)

        def read(name):
            path = os.path.join(d, name)
            return open(path).read() if os.path.exists(path) else ""
        messages = [m for m in read("messages").split("\0") if m.strip()]
        return p, read("argv"), messages, read("postsuper"), read("first-run").strip(), \
            os.path.exists(code_file + ".sent")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_hook_sends_to_client_and_manager_and_no_line_or_argument_holds_the_code():
    p, argv, messages, postsuper, code, marked = run_hook("sent", "--once")
    printed = p.stdout + p.stderr
    assert p.returncode == 0, printed
    assert "[forward-auth] sent to n...@example.com\n[forward-auth] sent to p...@example.com\n" in p.stdout, printed
    assert CODE not in printed and CODE not in argv, (printed, argv)
    assert [email.message_from_string(m)["To"] for m in messages] == [EXAMPLEN, OWNER]
    assert all("/setup?code=%s&rd=https://console.examplen.example.co.il/" % CODE in body(m) for m in messages)
    assert all("From: examplen <person148@example.com>" in m for m in messages)
    assert marked and not postsuper
    # sent once: the next bring-up says so and sends nothing (the marker is per code and people)
    p, argv, messages, postsuper, code, marked = run_hook("sent", "--once", runs=2)
    assert p.returncode == 0 and argv.count("sendmail") == 2, argv
    assert p.stdout.strip() == ("[forward-auth] first run: the owner's link was sent to n...@example.com, p...@example.com;"
                                " again: dgo forward-auth owner-link")


def test_hook_cannot_send_says_so_prints_the_link_as_before_and_never_fails_a_bring_up():
    for args, want_rc in (((), 1), (("--once",), 0)):
        p, argv, messages, postsuper, code, marked = run_hook("deferred", *args)
        lines = p.stdout.splitlines()
        assert p.returncode == want_rc, p.stdout + p.stderr
        said = [l for l in lines if l.startswith("[forward-auth] could not send to ")]
        assert len(said) == 2 and all("Connection timed out" in l and CODE not in l for l in said), lines
        assert [l for l in lines if CODE in l] == [
            "[forward-auth] first run: open https://signin.examplen.example.co.il/setup?code=%s"
            "&rd=https://console.examplen.example.co.il/" % CODE]
        assert postsuper.split() == ["9F000001", "9F000002"] and not marked and CODE not in argv


def test_hook_other_people_named_after_it_was_sent_get_a_new_code():
    p, argv, messages, postsuper, code, marked = run_hook(
        "sent", "--once", runs=2, then_env="DGO_OWNER_EMAIL=examplen.other@example.com")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "a new link was made, and the old one no longer works" in p.stdout
    assert re.fullmatch(r"[0-9a-f]{48}", code) and code != CODE         # the code file holds the new one
    assert CODE in body(messages[0]) and code in body(messages[-1]) and CODE not in body(messages[-1])
    assert email.message_from_string(messages[-2])["To"] == "examplen.other@example.com"
    assert code not in p.stdout + p.stderr and code not in argv
