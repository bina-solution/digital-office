"""signed_act — a change of this office's apps asked by an office the herd lets manage them (DGO-4811).

A request that crossed a link may not write this office's state (§9 of the pairing contract), and the link's header
says only which office handed the request on: the owner's phone reaches every office through the hub, so what arrives
says «vps1». Letting the hub in would give a server that stands on the internet the whole herd's apps. So the phone
signs the act itself, with its own Ed25519 key (apps/dgo-extend/core/join SignAct), and this module believes the
signature alone:

    X-Herd-Act: v1 <from> <to> <unix-seconds> <nonce> <base64 signature>
    signed: "dgo-act/1" from to ts nonce METHOD path sha256(body), one per line

Believed when `from` is an office the herd's file names in `manages_apps:` and the signature is by the key that file
holds for it (`ed25519_public_key`), `to` is THIS office, the time is within WINDOW_S, and the nonce was not seen —
kept in a file too, so an act caught on its way is not done again after a restart.
Everything else answers why not, in words, and the route refuses as it always did.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time

HEADER = "X-Herd-Act"
WINDOW_S = 120
#: What an office that manages apps may ask: an app's life, never the office's own identity, doors or links.
VERBS = ("enable", "disable", "archive", "unarchive", "uninstall", "move", "apply", "wake", "stop", "instances")
_PATH = re.compile(r"/api/apps/[a-z0-9][a-z0-9-]*/(?:%s)\Z" % "|".join(VERBS))
_OFFICE = re.compile(r"[a-z][a-z0-9-]{1,30}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")
#: the DER wrapper of a raw Ed25519 public key
_SPKI = bytes.fromhex("302a300506032b6570032100")

_SEEN: dict = {}
_LOCK = threading.Lock()


def _names(entries, who):
    """The entries of herd.yaml's `offices:` whose key or alias is `who`: [(key, entry)]."""
    out = []
    for key, o in (entries.items() if isinstance(entries, dict) else ()):
        o = o if isinstance(o, dict) else {}
        aliases = o.get("aliases") if isinstance(o.get("aliases"), list) else []
        if who and who in {str(key).lower()} | {str(a).lower() for a in aliases}:
            out.append((str(key).lower(), o))
    return out


def _key_of(doc, office):
    """The Ed25519 public key (32 raw bytes) of `office` when the herd lets it manage apps, else None."""
    allowed = doc.get("manages_apps")
    allowed = {str(x).lower() for x in allowed} if isinstance(allowed, list) else set()
    held = _names(doc.get("offices"), office)
    if len(held) != 1 or held[0][0] not in allowed:
        return None
    try:
        raw = base64.b64decode(str(held[0][1].get("ed25519_public_key") or ""), validate=True)
    except ValueError:
        return None
    return raw if len(raw) == 32 else None


def _verified(key, message, signature):
    """Is `signature` the key's, over `message`? By openssl, as the pairing does (apps/dgo-extend/pairing.py)."""
    with tempfile.TemporaryDirectory(prefix="act-") as d:
        paths = {n: os.path.join(d, n) for n in ("k", "m", "s")}
        for n, b in (("k", _SPKI + key), ("m", message), ("s", signature)):
            with open(paths[n], "wb") as f:
                f.write(b)
        try:
            return subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", paths["k"], "-keyform", "DER",
                                   "-rawin", "-in", paths["m"], "-sigfile", paths["s"]],
                                  capture_output=True, timeout=20).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False


def _once(nonce, now, keep):
    """"" the first time a nonce is seen, else why not; those past the window are forgotten. `keep` is the file they are
    kept in: a nonce that cannot be written there is refused, for after a restart nobody would know it was used."""
    with _LOCK:
        try:
            with open(keep, encoding="utf-8") as f:
                kept = json.load(f)
        except FileNotFoundError:
            kept = {}
        except (OSError, ValueError):
            return "the acts already done could not be read"
        for n, at in (kept.items() if isinstance(kept, dict) else ()):
            if isinstance(at, (int, float)):
                _SEEN.setdefault(n, at)
        for n in [n for n, at in _SEEN.items() if abs(now - at) > 2 * WINDOW_S]:
            del _SEEN[n]
        if nonce in _SEEN:
            return "the act was already done once"
        try:
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            with open(keep + ".tmp", "w", encoding="utf-8") as f:
                json.dump({**_SEEN, nonce: now}, f)
            os.replace(keep + ".tmp", keep)
        except OSError:
            return "the act could not be kept as done"
        _SEEN[nonce] = now
        return ""


def check(claim, method, path, body, doc, me, keep, now=None):
    """(the herd key of the office that asked, "") when the claim holds, else (None, why)."""
    now = time.time() if now is None else now
    parts = str(claim or "").split(" ")
    if len(parts) != 6 or parts[0] != "v1":
        return None, "the act is not signed"
    _, sender, to, ts, nonce, sig = parts
    if not (_OFFICE.match(sender) and _OFFICE.match(to) and _NONCE.match(nonce) and re.fullmatch(r"\d{1,12}", ts)):
        return None, "the act's signature is not in its form"
    if method != "POST" or not _PATH.match(path):
        return None, "not something an office of the herd may ask here"
    if not isinstance(doc, dict):
        return None, "the herd's file was not read"
    key = _key_of(doc, sender)
    if not key:
        return None, f"the herd does not let {sender} manage apps"
    mine = _names(doc.get("offices"), str(me or "").lower())
    if len(mine) != 1 or mine != _names(doc.get("offices"), to):
        return None, f"the act was signed for {to}, not for this office"
    if abs(now - int(ts)) > WINDOW_S:
        return None, "the act was signed too long ago, or the two clocks differ"
    message = "\n".join(("dgo-act/1", sender, to, ts, nonce, method, path, hashlib.sha256(body).hexdigest())).encode()
    try:
        signature = base64.b64decode(sig, validate=True)
    except ValueError:
        return None, "the act's signature is not in its form"
    if len(signature) != 64 or not _verified(key, message, signature):
        return None, "the act's signature does not hold"
    again = _once(nonce, now, keep)
    if again:
        return None, again
    return _names(doc.get("offices"), sender)[0][0], ""
