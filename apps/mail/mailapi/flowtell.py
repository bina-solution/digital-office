"""flowtell.py — a message sent or filed through mailapi, told on the office's event stream (flow.v1, DGO-1885).

The owner asked to see every app on «כל מקביל» (DGO-1885), and mail told nothing on `dgo:flow:mail`. service.py's
`/send` and `/append` call `tell` once the backend answered: `message.sent` / `message.filed`, or `…_failed` when it
refused — how many, never who or what: no address, subject, body or file name, because every agent of the office
reads the stream (the contract's rule). New mail arriving is the mail server's (mailboxd), not this door's, and is
not told here.

Through the office's ONE publisher, flowpub.py, mounted read-only at /opt/dgo by the compose file. Not mounted (a
test, an image run on its own) is no stream. It never raises.
"""
from __future__ import annotations

import sys

import english

sys.path.insert(0, "/opt/dgo")
try:
    import flowpub
except ImportError:                                                  # noqa: BLE001 — the stream is optional
    flowpub = None

APP = "mail"


def count(v) -> int:
    """Recipients in a `to`/`cc`/`bcc` value: a list, or one string of addresses split by `,` or `;`."""
    if isinstance(v, (list, tuple)):
        return sum(1 for x in v if x)
    return len([x for x in str(v or "").replace(";", ",").split(",") if x.strip()])


def event(verb: str, b: dict, r, kind: str) -> tuple[str, str, dict]:
    """(type, title, data) for a send (`sent`) or a file into a folder (`filed`), from the request body and the
    backend's answer (a payload, or (payload, status))."""
    code = r[1] if isinstance(r, tuple) and len(r) > 1 and isinstance(r[1], int) else 200
    ok = code < 400
    data = {"backend": kind, "status": code}
    if verb == "sent":
        n = count(b.get("to")) + count(b.get("cc")) + count(b.get("bcc"))
        files = b.get("attachments") if isinstance(b.get("attachments"), list) else []
        data.update(recipients=n, attachments=len(files))
        title = f"נשלח מייל · {n} נמענים" if ok else "שליחת מייל נכשלה"
    else:
        title = "הודעה נשמרה בתיבה" if ok else "שמירת הודעה בתיבה נכשלה"
    return (f"message.{verb}" if ok else f"message.{verb}_failed"), title, data


def tell(verb: str, b: dict, r, kind: str, pub=None) -> bool:
    """Queue the event; False when there is no publisher or it was not queued. Never raises."""
    pub = pub or flowpub
    if pub is None:
        return False
    try:
        typ, title, data = event(verb, b if isinstance(b, dict) else {}, r, kind)
        return bool(pub.emit(APP, typ, english.words(title), data=data))
    except Exception:                                                # noqa: BLE001 — never in the mail's way
        return False
