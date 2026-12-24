#!/usr/bin/env python3
"""look — how the office's group looks, the same in every office, by itself (DGO-2823).

The owner, msg 3048, over EXF's group: «בגדול זה חוזר על עצמו בכל לשכה אז שים לב איך אנחנו פותרים דברים כאלה ברמת
המוצר» — the bot named «Azaria», the official mark as the bot's picture (Azaria's own since DGO-2994), the office's own
logo as the group's. Set when the group is set up (a group chosen, a bot's token stored) and again whenever it drifts:
the server runs cycle() every EVERY seconds and at once after either change (server.py look_loop).

Msg 5638 (DGO-3619): «הסמל של הקבוצה זה תמיד הסמל שמוגדר בזהות בלשכה (הסמל של העסק) או הסמל הרשמי של הלשכה הדיגיטלית
והסמל של הבוט עזריה תמיד הסמל העדכני של עזריה» — a group whose office has no logo in «זהות» gets the official mark (it
used to get nothing), and either picture changed by anyone is set back.

WHAT TELEGRAM ALLOWS (Bot API 10.5, read 2026-12-03 at core.telegram.org/bots/api):
- the name: setMyName / getMyName, per language — the one name is set, and a language's own name gives way to it;
- the bot's picture: setMyProfilePhoto (since 2026-02-09) — the bot's OWN act with its token, a JPG uploaded anew each
  time (InputProfilePhotoStatic): no owner, no @BotFather;
- the group's picture: setChatPhoto — only by an admin with «change group info» (can_change_info). Without it the status
  says what a group admin gives the bot, and nothing else is tried.

WHAT IT KNOWS, AND FROM WHERE:
- the choices: settings.json → `look` {on, name, bot_photo, group_photo} (server.py LEAVES);
- the marks: dgo-mark.jpg (the bot's: Azaria's line) and office-mark.jpg (an empty group's while «זהות» has no logo:
  the office's mark), beside this file — logo.py's png/azaria-round-640.jpg and png/official-round-640.jpg
  (digital-office/brand/logo-2026-12), the glyph 50% in a round frame (msg 3818), byte for byte: JPGs, because the
  bot's picture is a JPG and this image draws nothing. test_look.py holds each copy to logo.py's, so a new mark is a new
  run of logo.py and a copy, an office takes it in its update, and the next cycle uploads it (its sha is the source);
- the office's logo: «זהות» (digital-assets) GET /api/brand → logo_square (its primary logo when there is no square
  one), as the PNG «זהות» draws of it at 512 px — framed here on white, square, the whole logo inside the circle
  Telegram crops a picture to;
- what it did last: look.json in the app's store — the picture Telegram made of each upload (file_unique_id) and what
  it was made from, so the next cycle tells drift (the picture was changed, «זהות» has a new logo) from a picture
  already right, and never uploads the same one again.

NEVER A LOOP OF CHANGES: each new group picture is a line in the group («Azaria changed the group photo»), so a target
changed MAX_A_DAY times within a day waits for the day to pass and says so; a 429 is waited out to its retry_after.

Run alone, on an office whose copy of the app has no look yet (piped or copied into its azaria-group container):
  python look.py apply --mark dgo-mark.jpg [--chat -100…] [--data /data] [--name Azaria]
"""
import hashlib
import http.client
import json
import math
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
MARK = os.path.join(HERE, "dgo-mark.jpg")
OFFICE_MARK = os.path.join(HERE, "office-mark.jpg")
STATE = "look.json"
NAME = "Azaria"
#: a language's own name, where one was set, would hide the one name from that language's users (getMyName per language)
LANGS = ("he", "en")
EVERY = int(os.getenv("AZARIA_GROUP_LOOK_EVERY") or 1800)
MAX_A_DAY = 3
DAY = 86400
#: how the logo is framed for the group (frame()): a new framing is a new picture, so it is part of what a picture is made of
FRAME = "f1"
MAX_LOGO = 10 * 1024 * 1024           # Telegram's own limit for a photo
LABEL = "בוט טלגרם ראשי"              # the vault row the relay takes its bot from (relay_group.bot_token, server.BOT_LABEL)
DEFAULT = {"on": True, "name": NAME, "bot_photo": True, "group_photo": True}


def _json(raw) -> dict:
    try:
        doc = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
    except (TypeError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def iso(t) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# ── Telegram ───────────────────────────────────────────────────────────────────────────────────────────────────
def multipart(fields, files):
    """{name: value} + {name: (filename, bytes, type)} → (body, content-type): an upload is multipart, as Telegram asks."""
    edge = ("dgo-look-" + uuid.uuid4().hex).encode()
    out = b""
    for k, v in fields.items():
        v = v if isinstance(v, str) else json.dumps(v)
        out += b'--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (edge, k.encode(), v.encode("utf-8"))
    for k, (name, blob, kind) in files.items():
        out += b'--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n' % (
            edge, k.encode(), name.encode(), kind.encode()) + blob + b"\r\n"
    return out + b"--%s--\r\n" % edge, "multipart/form-data; boundary=" + edge.decode()


def call(token, method, params=None, files=None, timeout=30):
    """One Bot API call → (result, why, retry_after) — never raised, never a getUpdates (the relay is the bot's one
    reader), and the token only in the URL: nothing said or logged carries it (server.tg_try's rule)."""
    url = (os.getenv("TELEGRAM_API") or "https://api.telegram.org").rstrip("/") + "/bot%s/%s" % (token, method)
    try:
        if files:
            data, ctype = multipart(params or {}, files)
        elif params is not None:
            data, ctype = json.dumps(params).encode("utf-8"), "application/json"
        else:
            data, ctype = None, ""
        # built INSIDE the try: an address Request() refuses raises with the URL — the token — in its words
        req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                     headers={"content-type": ctype} if ctype else {})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = _json(resp.read())
    except urllib.error.HTTPError as e:
        try:                          # its body can break off too: never raised (the second reader)
            doc = _json(e.read())
        except (OSError, http.client.HTTPException):
            doc = {}
    except (OSError, ValueError, http.client.HTTPException) as e:
        return None, "Telegram did not answer (%s)" % type(e).__name__, 0
    if doc.get("ok"):
        return doc.get("result"), "", 0
    retry = (doc.get("parameters") or {}).get("retry_after") if isinstance(doc.get("parameters"), dict) else 0
    return None, str(doc.get("description") or "Telegram refused")[:200], int(retry or 0)


def vault_token(label=None):
    """The bot's token the relay takes (relay_group.bot_token's rule): the vault's row named `label`, else its only
    `telegram_bot` row, else AZARIA_GROUP_BOT_TOKEN from the office's .env → (token, why it is missing). In memory only."""
    base = (os.getenv("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
    label = label or os.getenv("TELEGRAM_BOT_LABEL") or LABEL
    try:
        with urllib.request.urlopen(base + "/api/instances?protocol=telegram_bot", timeout=15) as r:
            rows = [x for x in _json(r.read()).get("instances") or []
                    if isinstance(x, dict) and x.get("protocol") == "telegram_bot"]
        pick = next((x for x in rows if (x.get("label") or "").strip() == label), None) or \
            (rows[0] if len(rows) == 1 else None)
        if pick:
            with urllib.request.urlopen(base + "/api/instances/%s/secret" % pick["id"], timeout=15) as r:
                secret = _json(r.read()).get("secret")
            tok = str((secret or {}).get("token") or "").strip() if isinstance(secret, dict) else ""
            if tok:
                return tok, ""
    except (OSError, ValueError, http.client.HTTPException) as e:
        sys.stderr.write("[azaria-group] look: the vault did not answer: %s\n" % type(e).__name__)
        env = os.getenv("AZARIA_GROUP_BOT_TOKEN", "").strip()
        return (env, "") if env else ("", "vault")
    env = os.getenv("AZARIA_GROUP_BOT_TOKEN", "").strip()
    return (env, "") if env else ("", "none")


# ── the office's logo, from «זהות» ────────────────────────────────────────────────────────────────────────────────
def get(url, timeout=30, top=MAX_LOGO) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        data = r.read(top + 1)
    if len(data) > top:
        raise OSError("larger than %d bytes" % top)
    return data


def phone_link(row) -> str:
    """Where a field of «זהות» is filled, as a link a phone opens (DGO-3822). «זהות»'s own link (/api/where) is kept
    when it names a host a phone reaches. Its default DIGITAL_ASSETS_PUBLIC_URL is http://digital-assets.localhost,
    which no phone resolves (RFC 6761): Examplen's `channel status` linked it. So that link, or one with no host, becomes
    the console's `/go/digital-assets.<office>/s/<section>?slot=<key>` (links.py: a path the console resolves, which
    «זהות» turns into its own screen, adoptPathRoute), on the console every link the group is given opens on."""
    link = str(row.get("link") or "")
    host = (urllib.parse.urlsplit(link).hostname or "").lower()
    if host and host != "localhost" and not host.endswith(".localhost"):
        return link
    try:
        import commands  # noqa: PLC0415 — the relay's: CONSOLE, the hub's console (DGO-1433), never written twice
        console = commands.CONSOLE
    except Exception:  # noqa: BLE001 — no console known here: «זהות»'s own link, as before
        console = ""
    slot = str(row.get("slot") or "")
    if not console or not slot:
        return link
    office = (os.getenv("DGO_OFFICE_ID") or "").strip().lower()
    return "%s/go/digital-assets%s/s/%s?slot=%s" % (console, "." + office if office else "",
                                                     urllib.parse.quote(str(row.get("section") or "identity"), safe=""),
                                                     urllib.parse.quote(slot, safe=""))


def office_logo(base=None, fetch=None) -> dict:
    """The office's logo as «זהות» gives its products (GET /api/brand) → {png, sha, name}; or {why, he, link} — the link
    is «זהות»'s own place to fill it (GET /api/where), so the status hands it over rather than describe the way — with
    `down` when «זהות» did not answer, which is never «no logo»."""
    fetch = fetch or get
    base = (base or os.getenv("DIGITAL_ASSETS_URL") or "http://digital-assets:8985").rstrip("/")
    down = {"why": "«זהות» (digital-assets) did not answer — the office's logo is read there",
            "he": "«זהות» לא ענה — הלוגו של הלשכה נקרא משם", "link": "", "down": True}
    try:
        doc = _json(fetch(base + "/api/brand", 10, 1 << 20))
    except (OSError, ValueError, http.client.HTTPException):
        # `down`: not «no logo» — an empty group gets the office's mark only where «זהות» says it has none
        return down
    # «זהות» always answers {"brand": {…}, "missing": […]} (propagate.brand), an empty brand too: anything else — a
    # page of a proxy, a starting container — did not come from it, and must not replace a business's logo (the reader)
    if not isinstance(doc.get("brand"), dict):
        return down
    brand = doc["brand"]
    logo = brand.get("logo_square") or brand.get("logo")
    name = str(brand.get("name_en") or brand.get("name") or "")
    if not (isinstance(logo, dict) and isinstance(logo.get("png"), str) and logo["png"]):
        link = ""
        try:
            rows = _json(fetch(base + "/api/where", 10, 1 << 20)).get("fields") or []
            link = next((phone_link(f) for f in rows if isinstance(f, dict) and f.get("field") == "logo_square"), "")
        except (OSError, ValueError, http.client.HTTPException):
            pass
        return {"why": "no logo in «זהות» yet" + (" — " + link if link else ""),
                "he": "אין עדיין לוגו ב«זהות» — מעלים אותו שם" + (": " + link if link else ""), "link": link}
    m = re.search(r"/files/([0-9a-f]{64})\.", logo["png"])
    return {"png": logo["png"], "sha": m.group(1) if m else hashlib.sha256(logo["png"].encode()).hexdigest(),
            "name": name, **({"ground": logo["ground"]} if logo.get("ground") in GROUNDS else {})}


# ── the logo framed for a group's picture: PNG in, PNG out, the standard library only (the image has nothing else) ──
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_rgba(data):
    """A PNG → (w, h, RGBA bytes): 8-bit and not interlaced — what «זהות» draws (cairosvg, Pillow). Any other kind is a
    ValueError, and the PNG goes to Telegram as it is."""
    if data[:8] != PNG_SIG:
        raise ValueError("not a PNG")
    pos, idat, plte, trns, head = 8, [], b"", b"", None
    while pos + 8 <= len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if tag == b"IHDR":
            if len(body) != 13:
                raise ValueError("a PNG header of %d bytes" % len(body))
            head = struct.unpack(">IIBBBBB", body)
        elif tag == b"PLTE":
            plte = body
        elif tag == b"tRNS":
            trns = body
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
    if not head:
        raise ValueError("a PNG without its header")
    w, h, depth, kind, _, _, lace = head
    if depth != 8 or lace != 0 or kind not in (0, 2, 3, 4, 6) or not (0 < w <= 8192 and 0 < h <= 8192):
        raise ValueError("a PNG of a kind not read here (depth %s, colour %s, interlace %s)" % (depth, kind, lace))
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    stride = w * bpp
    raw = zlib.decompress(b"".join(idat))
    if len(raw) < h * (stride + 1):
        raise ValueError("a PNG cut short")
    # pure Python under a fifth of a core: the first pixel's bytes (no left, no upper-left) are done apart, so the loop
    # over the rest asks nothing but the filter's own sum
    prev, rows, edge = bytearray(stride), bytearray(), min(bpp, stride)
    for y in range(h):
        at = y * (stride + 1)
        f, row = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        if f == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif f == 3:
            for i in range(edge):
                row[i] = (row[i] + prev[i] // 2) & 255
            for i in range(bpp, stride):
                row[i] = (row[i] + ((row[i - bpp] + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(edge):                         # no left: Paeth picks the byte above
                row[i] = (row[i] + prev[i]) & 255
            for i in range(bpp, stride):
                a, b, c = row[i - bpp], prev[i], prev[i - bpp]
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - c - c)     # |p-a|, |p-b|, |p-c| with p = a+b-c
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif f != 0:
            raise ValueError("a PNG row with an unknown filter %d" % f)
        rows += row
        prev = row
    if kind == 6:
        return w, h, bytes(rows)
    n = w * h
    if kind == 2:
        r, g, b, a = rows[0::3], rows[1::3], rows[2::3], b"\xff" * n
    elif kind == 0:
        r = g = b = rows
        a = b"\xff" * n
    elif kind == 4:
        r = g = b = rows[0::2]
        a = rows[1::2]
    else:                                         # a palette: each channel is the index read through its own table
        pal = plte[:768] + bytes(768 - len(plte[:768]))
        alpha = trns[:256] + b"\xff" * (256 - len(trns[:256]))
        r, g, b, a = (rows.translate(pal[0::3]), rows.translate(pal[1::3]), rows.translate(pal[2::3]),
                      rows.translate(alpha))
    out = bytearray(4 * n)
    out[0::4], out[1::4], out[2::4], out[3::4] = r, g, b, a
    return w, h, bytes(out)


def png_rgb(w, h, rgb) -> bytes:
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xffffffff)
    stride = 3 * w
    lines = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(h))
    return PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(lines, 9)) + chunk(b"IEND", b"")


#: the grounds a logo is laid on, by the word «זהות» measured for it (/api/brand `ground`, digital-assets files.ground)
GROUNDS = {"dark": (15, 22, 19)}


def frame(data, bg=(255, 255, 255)) -> bytes:
    """The logo as a group's picture: laid on `bg` — white, or the dark ground a white logo needs (DGO-3977: Exampleu's
    group showed one red corner) — since a transparent PNG would come out black, in a square whose side is
    the logo's diagonal, so the circle Telegram shows keeps every corner of a wide logo (a square side would cut its
    ends) → PNG bytes. ValueError for a PNG not read here."""
    w, h, rgba = png_rgba(data)
    side = int(math.ceil(math.hypot(w, h) * 1.02))
    x0, y0 = (side - w) // 2, (side - h) // 2
    fill = bytes(bg)
    flat = bytearray(w * h * 3)
    flat[0::3], flat[1::3], flat[2::3] = rgba[0::4], rgba[1::4], rgba[2::4]     # every pixel as if opaque…
    alpha = rgba[3::4]
    if alpha.count(255) != len(alpha):                                           # …then only the others, one by one
        for i, a in enumerate(alpha):
            if a == 255:
                continue
            if a == 0:
                flat[3 * i:3 * i + 3] = fill
            else:
                flat[3 * i:3 * i + 3] = bytes((c * a + z * (255 - a) + 127) // 255
                                              for c, z in zip(rgba[4 * i:4 * i + 3], fill))
    blank = fill * side
    out = bytearray(blank * y0)
    for y in range(h):
        out += fill * x0 + flat[y * w * 3:(y + 1) * w * 3] + fill * (side - w - x0)
    out += blank * (side - h - y0)
    return png_rgb(side, side, bytes(out))


# ── one cycle ──────────────────────────────────────────────────────────────────────────────────────────────────
def _line(what, level, en, he, changed=False) -> dict:
    out = {"what": what, "level": level, "en": en, "he": he}
    if changed:
        out["changed"] = True
    return out


def _held(mem, what, now):
    """A line while Telegram holds this target (its 429's retry_after) or it was changed MAX_A_DAY times today."""
    until = (mem.get("wait") or {}).get(what) or 0
    if until > now:
        return _line(what, 1, "Telegram holds this change until %s" % iso(until)[11:16] + "Z",
                     "טלגרם מעכב את השינוי הזה עד %s (UTC)" % iso(until)[11:16])
    done = [t for t in (mem.get("sets") or {}).get(what) or [] if t > now - DAY]
    if len(done) >= MAX_A_DAY:
        return _line(what, 1, "changed %d times within a day — waits until %s, never a loop of changes"
                     % (len(done), iso(min(done) + DAY)[11:16] + "Z"),
                     "הוחלף %d פעמים ביממה — מחכה עד %s (UTC), כדי שלא ייווצר מעגל של החלפות"
                     % (len(done), iso(min(done) + DAY)[11:16]))
    return None


def _did(mem, what, now):
    sets = mem.setdefault("sets", {})
    sets[what] = [t for t in sets.get(what) or [] if t > now - DAY] + [now]


def _refused(mem, what, why, retry, now):
    if retry:
        mem.setdefault("wait", {})[what] = now + retry
        return _line(what, 1, "Telegram asks to wait %d s before this change" % retry,
                     "טלגרם מבקש לחכות %d שניות לפני השינוי הזה" % retry)
    return _line(what, 2, "Telegram refused: " + why, "טלגרם סירב: " + why)


def _photo_id(photos) -> str:
    """The biggest size's file_unique_id of a UserProfilePhotos' newest photo ("" when there is none)."""
    first = ((photos or {}).get("photos") or [[]])[0] if isinstance(photos, dict) else []
    return str(first[-1].get("file_unique_id") or "") if first and isinstance(first[-1], dict) else ""


def _ours(was, now_id) -> bool:
    """Is the picture there now the one this look put there? Its id as read after the upload; or — where that read was
    empty or still showed the picture before it (Telegram's view behind) — the first other id seen since, adopted. ""
    is never a match: a picture taken away is put back (the second reader)."""
    if not now_id:
        return False
    if was.get("photo"):
        return was["photo"] == now_id
    if "before" in was and now_id != was["before"]:
        was["photo"] = now_id
        return True
    return False


def _uploaded(before, after) -> dict:
    """What is remembered of an upload: the id read after it, or None (adopt the next) when that read said nothing new."""
    return {"photo": after if after and after != before else None, "before": before}


def _name(tg, token, want, mem, now):
    cur, why, _ = tg(token, "getMyName", {})
    if not isinstance(cur, dict):
        return _line("name", 1, "could not read the bot's name: " + why, "לא נקרא שם הבוט: " + why)
    todo = [{"name": want}] if cur.get("name") != want else []
    for lang in LANGS:
        # "" is a language with no name of its own — its users see the one name (measured on the HP's bot, 2026-12-03)
        got, _, _ = tg(token, "getMyName", {"language_code": lang})
        if isinstance(got, dict) and got.get("name") not in (None, "", want):
            todo.append({"name": "", "language_code": lang})
    if not todo:
        return _line("name", 0, "the bot is named «%s»" % want, "הבוט נקרא «%s»" % want)
    held = _held(mem, "name", now)               # a language's own name too waits out a 429 (the second reader)
    if held:
        return held
    for params in todo:
        _, why, retry = tg(token, "setMyName", params)
        if why:
            return _refused(mem, "name", why, retry, now)
    _did(mem, "name", now)
    return _line("name", 0, "the bot is named «%s» — renamed now" % want, "הבוט נקרא «%s» — השם הוחלף עכשיו" % want,
                 True)


def _bot_photo(tg, token, me, mark, mem, now):
    try:
        with open(mark, "rb") as fh:
            blob = fh.read()
    except OSError:
        return _line("bot_photo", 2, "Azaria's mark is missing from the app (%s)" % os.path.basename(mark),
                     "הסמל של עזריה חסר ביישום (%s)" % os.path.basename(mark))
    src = hashlib.sha256(blob).hexdigest()[:16]
    cur, why, _ = tg(token, "getUserProfilePhotos", {"user_id": me["id"], "limit": 1})
    if not isinstance(cur, dict):
        return _line("bot_photo", 1, "could not read the bot's picture: " + why, "לא נקראה תמונת הבוט: " + why)
    was, now_id = mem.get("bot") or {}, _photo_id(cur)
    if was.get("id") == me["id"] and was.get("source") == src and _ours(was, now_id):
        return _line("bot_photo", 0, "the bot's picture is Azaria's mark", "תמונת הבוט היא הסמל של עזריה")
    held = _held(mem, "bot_photo", now)
    if held:
        return held
    _, why, retry = tg(token, "setMyProfilePhoto", {"photo": {"type": "static", "photo": "attach://mark"}},
                       {"mark": ("dgo-mark.jpg", blob, "image/jpeg")})
    if why:
        return _refused(mem, "bot_photo", why, retry, now)
    _did(mem, "bot_photo", now)
    after, _, _ = tg(token, "getUserProfilePhotos", {"user_id": me["id"], "limit": 1})
    mem["bot"] = dict({"id": me["id"], "source": src}, **_uploaded(now_id, _photo_id(after)))
    return _line("bot_photo", 0, "the bot's picture is Azaria's mark — set now",
                 "תמונת הבוט היא הסמל של עזריה — הוחלפה עכשיו", True)


def _group_photo(tg, token, me, chat, logo, fetch, mem, now, office_mark):
    """The group's picture is always the business's logo in «זהות», or — while «זהות» has none — the official DGO mark
    (the owner, msg 5638, DGO-3619); a picture changed by anyone is set back."""
    if not chat:
        return _line("group_photo", 1, "no group is chosen yet", "עוד לא נבחרה קבוצה")
    got, blob = logo(), None
    if got.get("png"):
        # the ground is part of what the picture is made of, and only where it is not white: no other group's changes
        src = got["sha"][:16] + ":" + FRAME + (":" + got["ground"] if got.get("ground") else "")
        whose = got.get("name") or "the office"
        is_en, is_he, tail_en, tail_he = "%s's logo" % whose, "הלוגו של %s" % whose, "", ""
    elif got.get("down"):
        return _line("group_photo", 1, got.get("why") or "«זהות» did not answer", got.get("he") or "«זהות» לא ענה")
    else:
        try:
            with open(office_mark, "rb") as fh:
                blob = fh.read()
        except OSError:
            return _line("group_photo", 2, "the DGO mark is missing from the app (%s)" % os.path.basename(office_mark),
                         "הסמל של הלשכה הדיגיטלית חסר ביישום (%s)" % os.path.basename(office_mark))
        src = "mark:" + hashlib.sha256(blob).hexdigest()[:16]
        is_en, is_he = "the DGO mark", "הסמל של הלשכה הדיגיטלית"
        tail_en, tail_he = " — " + (got.get("why") or "no logo"), " — " + (got.get("he") or "אין לוגו")
    c, why, _ = tg(token, "getChat", {"chat_id": chat})
    if not isinstance(c, dict):
        return _line("group_photo", 2, "Telegram does not give the group: " + why, "טלגרם לא מוסר את הקבוצה: " + why)
    was, now_id = mem.get("group") or {}, str((c.get("photo") or {}).get("big_file_unique_id") or "")
    if was.get("chat") == chat and was.get("source") == src and _ours(was, now_id):
        return _line("group_photo", 0, "the group's picture is %s%s" % (is_en, tail_en),
                     "תמונת הקבוצה היא %s%s" % (is_he, tail_he))
    m, why, _ = tg(token, "getChatMember", {"chat_id": chat, "user_id": me["id"]})
    m = m if isinstance(m, dict) else {}
    if not (m.get("status") == "creator" or (m.get("status") == "administrator" and m.get("can_change_info"))):
        return _line("group_photo", 2, "the bot may not change the group's picture — a group admin makes it an admin "
                     "with «Change group info»" + (" (%s)" % why if why else ""),
                     "לבוט אין הרשאה להחליף את תמונת הקבוצה — מנהל הקבוצה ממנה אותו למנהל עם «שינוי פרטי הקבוצה»")
    held = _held(mem, "group_photo", now)
    if held:
        return held
    if blob is not None:
        photo = ("office-mark.jpg", blob, "image/jpeg")
    else:
        try:
            raw = fetch(got["png"])
        except (OSError, ValueError, http.client.HTTPException):
            return _line("group_photo", 1, "«זהות» did not give the logo's picture", "«זהות» לא מסר את תמונת הלוגו")
        try:
            pic = frame(raw, GROUNDS.get(got.get("ground") or "", (255, 255, 255)))
        except (ValueError, zlib.error, struct.error) as e:
            sys.stderr.write("[azaria-group] look: the logo goes as it is: %s\n" % e)
            pic = raw
        photo = ("logo.png", pic, "image/png")
    _, why, retry = tg(token, "setChatPhoto", {"chat_id": chat}, {"photo": photo})
    if why:
        return _refused(mem, "group_photo", why, retry, now)
    _did(mem, "group_photo", now)
    after, _, _ = tg(token, "getChat", {"chat_id": chat})
    after = str(((after or {}).get("photo") or {}).get("big_file_unique_id") or "") if isinstance(after, dict) else ""
    mem["group"] = dict({"chat": chat, "source": src}, **_uploaded(now_id, after))
    return _line("group_photo", 0, "the group's picture is %s — set now%s" % (is_en, tail_en),
                 "תמונת הקבוצה היא %s — הוחלפה עכשיו%s" % (is_he, tail_he), True)


def load(data) -> dict:
    try:
        with open(os.path.join(data, STATE), encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def save(data, doc):
    os.makedirs(data, exist_ok=True)
    tmp = os.path.join(data, STATE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(data, STATE))


def forget(data, what):
    """Drop what the look remembers of one target («group», «bot»), so the next cycle sets it again whatever it finds —
    `apply --logo` gives a picture to put up even where «זהות»'s cut one already counts as right (the second reader)."""
    doc = load(data)
    if isinstance(doc.get("memory"), dict) and doc["memory"].pop(what, None) is not None:
        save(data, doc)


def public(doc) -> dict:
    """What the status shows: when, how bad, the lines — never the memory."""
    doc = doc if isinstance(doc, dict) else {}
    return {"at": doc.get("at") or "", "worst": doc.get("worst") or 0, "lines": doc.get("lines") or [],
            "next": doc.get("next") or ""}


def cycle(data, conf, token, chat, missing="", tg=None, logo=None, fetch=None, mark=MARK, now=None,
          office_mark=None) -> dict:
    """One look at the bot and the group, and the changes they need → the state saved in <data>/look.json:
    {at, worst, lines: [{what, level 0 ✓ · 1 waits · 2 ✗, en, he, changed?}], next, memory}. `missing` says why there
    is no token: "vault" (it did not answer) or "none"."""
    tg, logo, fetch = tg or call, logo or office_logo, fetch or get
    now = now or time.time()
    conf = dict(DEFAULT, **(conf or {}))
    doc = load(data)
    mem = doc.get("memory") if isinstance(doc.get("memory"), dict) else {}
    lines = []

    def keep():
        """The state as it stands, written after each step: a change made is remembered even if a later step fails —
        the cap of MAX_A_DAY holds only for what is on disk (the second reader)."""
        out = {"at": iso(now), "worst": max([x["level"] for x in lines] or [0]), "lines": lines,
               "next": iso(now + EVERY), "memory": mem}
        try:
            save(data, out)
        except OSError as e:
            sys.stderr.write("[azaria-group] look: %s not saved: %s\n" % (STATE, type(e).__name__))
        return out
    try:
        save(data, dict(doc, memory=mem))      # the store takes a write BEFORE anything is changed
        stuck = ""
    except OSError as e:
        stuck = type(e).__name__
    if not conf.get("on"):
        lines.append(_line("look", 0, "off (look.on=false): the bot and the group are left as they are",
                           "כבוי — הבוט והקבוצה נשארים כמו שהם"))
    elif stuck:
        lines.append(_line("look", 2, "the app's store cannot be written (%s) — nothing is changed: a change it cannot "
                           "remember would be made again and again" % stuck,
                           "אי אפשר לכתוב באחסון של היישום (%s) — שום דבר לא מוחלף: שינוי שלא נזכר היה חוזר שוב ושוב" % stuck))
    elif not token:
        lines.append(_line("look", 1, "«סודות» did not answer — the bot's token is read there" if missing == "vault"
                           else "no bot token here (the vault's bot row, or AZARIA_GROUP_BOT_TOKEN in .env)",
                           "«סודות» לא ענה — הטוקן של הבוט נקרא משם" if missing == "vault"
                           else "אין כאן טוקן של בוט — מדביקים אותו בשלב 1 של «הגדרה»"))
    else:
        me, why, _ = tg(token, "getMe")
        if not (isinstance(me, dict) and me.get("id")):
            lines.append(_line("look", 2, "Telegram does not know the bot: " + why, "טלגרם לא מכיר את הבוט: " + why))
        else:
            if conf.get("name"):
                lines.append(_name(tg, token, conf["name"], mem, now))
                keep()
            if conf.get("bot_photo"):
                lines.append(_bot_photo(tg, token, me, mark, mem, now))
                keep()
            if conf.get("group_photo"):
                lines.append(_group_photo(tg, token, me, chat, logo, fetch, mem, now, office_mark or OFFICE_MARK))
    return keep()


# ── alone ──────────────────────────────────────────────────────────────────────────────────────────────────────
def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="look.py", description="the group's look, checked and set once (DGO-2823)")
    ap.add_argument("verb", choices=("apply", "show"))
    ap.add_argument("--data", default=os.getenv("AZARIA_GROUP_DATA") or "/data")
    ap.add_argument("--chat", default="", help="the group's id (default: the office's settings)")
    ap.add_argument("--mark", default=MARK)
    ap.add_argument("--name", default=None)
    # «זהות» draws an SVG with cairosvg, which does not load an embedded font (@font-face): EXF's wordmark came out in
    # another font, cut at «THE FIREPLAC» (DGO-2823). Until it does, a browser's render of the same file is given here
    # — still recorded as «זהות»'s logo, so the office's own cycle takes it as the picture it already has.
    ap.add_argument("--logo", default="", help="a PNG of the office's logo, in place of the one «זהות» draws")
    a = ap.parse_args(argv)
    if a.verb == "show":
        print(json.dumps(public(load(a.data)), ensure_ascii=False, indent=1))
        return 0
    try:
        with open(os.path.join(a.data, "settings.json"), encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        st = {}
    st = st if isinstance(st, dict) else {}
    conf = dict(DEFAULT, **(st.get("look") if isinstance(st.get("look"), dict) else {}))
    if a.name is not None:
        conf["name"] = a.name
    chat = a.chat or str((st.get("group") or {}).get("chat_id") or "")
    token, missing = vault_token()
    fetch = None
    if a.logo:
        with open(a.logo, "rb") as fh:
            given = fh.read()
        fetch = lambda url, *_: given                   # noqa: E731 — the picture only; «זהות» is still asked which logo
        forget(a.data, "group")
    out = cycle(a.data, conf, token, chat, missing, fetch=fetch, mark=a.mark)
    for x in out["lines"]:
        print("%s %s" % ("✓⚠✗"[x["level"]], x["en"]))
    return out["worst"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
