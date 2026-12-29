#!/usr/bin/env python3
"""The group's look in every office (DGO-2823):  python3 apps/azaria-group/test_look.py
The owner, msg 3048, over EXF's group: the bot named «Azaria», the office's official logo as the bot's picture and EXF's
logo as the group's — «בגדול זה חוזר על עצמו בכל לשכה». Msg 5638 (DGO-3619): with no logo in «זהות», the group's is the
official DGO mark, and both marks are logo.py's own. Here: what one cycle changes and what it leaves (a picture
already right is never uploaded again; one changed by hand is put back), the bot's rights it needs and says, Telegram's
429 and the cap that keeps a loop of changes out of the group, the logo framed for a circle, the settings, the status
line and the CLI. No Telegram, «זהות» or vault: each is a fake."""
import json
import math
import os
import struct
import sys
import tempfile
import threading
import unittest
import unittest.mock
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(HERE, "server"))
sys.path.insert(0, HERE)
import look  # noqa: E402
import server  # noqa: E402
import cli  # noqa: E402

TOKEN = "123456789:" + "A" * 35          # a dummy of BotFather's shape — never a real bot's
CHAT = "-1001234567890"
SHA = "e0d9d5d5c2a6a6b1a93ed40aea662a787b88298a53587711e5960b532a04be5b"
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
FIXTURE = os.path.join(ROOT, "digital-office", "brand", "io", "final", "logo-1.png")
BRAND = os.path.join(ROOT, "digital-office", "brand", "logo-2026-12")     # logo.py: the official marks, drawn


# ── a PNG encoder with every filter, to read back ──────────────────────────────────────────────────────────────
def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def png_of(w, h, kind, px, plte=b"", trns=b""):
    """A PNG whose rows use filters 0,1,2,3,4 in turn (what a real encoder mixes)."""
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind]
    stride, prev, raw = w * bpp, bytes(w * bpp), b""
    for y in range(h):
        row, f = px[y * stride:(y + 1) * stride], y % 5
        out = bytearray()
        for i in range(stride):
            a = row[i - bpp] if i >= bpp else 0
            b, c = prev[i], (prev[i - bpp] if i >= bpp else 0)
            out.append((row[i] - (0, a, b, (a + b) // 2, paeth(a, b, c))[f]) & 255)
        raw += bytes([f]) + bytes(out)
        prev = row

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xffffffff)
    return look.PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, kind, 0, 0, 0)) + \
        (chunk(b"PLTE", plte) if plte else b"") + (chunk(b"tRNS", trns) if trns else b"") + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


LOGO_PX = bytes(v for i in range(12 * 5) for v in ((200, 30, 10, 255) if i % 3 else (0, 0, 0, 0)))
LOGO = png_of(12, 5, 6, LOGO_PX)                    # a wide logo, a third of it transparent


class FakeTG:
    """Telegram as one bot and one group: the state each call reads and changes, and every call kept."""

    def __init__(self, name="Office bot", langs=None, bot_photo="", chat_photo="", member="administrator",
                 can_change=True, refuse=None, lag=0):
        self.name, self.langs, self.bot_photo, self.chat_photo = name, dict(langs or {}), bot_photo, chat_photo
        self.member, self.can_change, self.refuse = member, can_change, dict(refuse or {})
        self.calls, self.n = [], 0
        # `lag` reads right after an upload still show the picture before it (Telegram's view behind its own change)
        self.lag, self.behind = lag, {}

    def shown(self, what, real):
        old = self.behind.get(what)
        if old and old[1] > 0:
            old[1] -= 1
            return old[0]
        return real

    def __call__(self, token, method, params=None, files=None):
        assert token == TOKEN, token
        self.calls.append((method, params, files))
        if method in self.refuse:
            why, retry = self.refuse[method]
            return None, why, retry
        p = params or {}
        if method == "getMe":
            return {"id": 900, "is_bot": True, "username": "office_azaria_bot"}, "", 0
        if method == "getMyName":
            # a language with no name of its own answers "" — not the one name (measured on the HP's bot, 2026-12-03)
            lang = p.get("language_code")
            return {"name": self.langs.get(lang, "") if lang else self.name}, "", 0
        if method == "setMyName":
            if p.get("language_code"):
                if p["name"]:
                    self.langs[p["language_code"]] = p["name"]
                else:
                    self.langs.pop(p["language_code"], None)
            else:
                self.name = p["name"]
            return True, "", 0
        if method == "getUserProfilePhotos":
            pic = self.shown("bot", self.bot_photo)
            photos = [[{"file_unique_id": pic + "-small"}, {"file_unique_id": pic}]] if pic else []
            return {"total_count": len(photos), "photos": photos}, "", 0
        if method == "setMyProfilePhoto":
            self.n += 1
            self.behind["bot"] = [self.bot_photo, self.lag]
            self.bot_photo = "bot-%d" % self.n
            return True, "", 0
        if method == "getChat":
            pic = self.shown("chat", self.chat_photo)
            return dict({"id": int(CHAT), "title": "The group"},
                        **({"photo": {"big_file_unique_id": pic}} if pic else {})), "", 0
        if method == "getChatMember":
            m = {"status": self.member}
            if self.member == "administrator":
                m["can_change_info"] = self.can_change
            return m, "", 0
        if method == "setChatPhoto":
            self.n += 1
            self.behind["chat"] = [self.chat_photo, self.lag]
            self.chat_photo = "chat-%d" % self.n
            return True, "", 0
        raise AssertionError("an unexpected Bot API call: " + method)

    def made(self, method):
        return [c for c in self.calls if c[0] == method]


def brand(sha=SHA, name="Example shop"):
    return lambda: {"png": "http://digital-assets:8985/files/%s.svg?px=512" % sha, "sha": sha, "name": name}


def fetch(url, *_):
    return LOGO


class Cycle(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.now = 1_765_000_000.0

    def run_once(self, tg, conf=None, chat=CHAT, logo=None, token=TOKEN, missing="", dt=60):
        self.now += dt
        return look.cycle(self.data, conf or {}, token, chat, missing, tg=tg, logo=logo or brand(), fetch=fetch,
                          now=self.now)

    def by(self, out):
        return {x["what"]: x for x in out["lines"]}

    def test_a_new_office_gets_the_whole_look_once(self):
        tg = FakeTG()
        out = self.run_once(tg)
        self.assertEqual(out["worst"], 0, out["lines"])
        self.assertEqual(tg.name, "Azaria")
        self.assertEqual(len(tg.made("setMyProfilePhoto")), 1)
        self.assertEqual(len(tg.made("setChatPhoto")), 1)
        self.assertTrue(all(x.get("changed") for x in out["lines"]))
        _, params, files = tg.made("setMyProfilePhoto")[0]
        self.assertEqual(params, {"photo": {"type": "static", "photo": "attach://mark"}})
        with open(look.MARK, "rb") as fh:
            self.assertEqual(files["mark"], ("dgo-mark.jpg", fh.read(), "image/jpeg"))
        _, params, files = tg.made("setChatPhoto")[0]
        self.assertEqual(params, {"chat_id": CHAT})
        side = int(math.ceil(math.hypot(12, 5) * 1.02))                    # framed: square, the diagonal's side
        self.assertEqual(look.png_rgba(files["photo"][1])[:2], (side, side))
        # the next cycle finds everything right and uploads nothing
        again = self.run_once(tg)
        self.assertEqual(again["worst"], 0)
        self.assertFalse(any(x.get("changed") for x in again["lines"]))
        self.assertEqual(len(tg.made("setMyProfilePhoto")) + len(tg.made("setChatPhoto")) + len(tg.made("setMyName")), 3)

    def test_a_picture_changed_by_hand_is_put_back(self):
        tg = FakeTG()
        self.run_once(tg)
        tg.chat_photo, tg.bot_photo = "someone-elses", "a-selfie"
        out = self.run_once(tg)
        self.assertEqual(len(tg.made("setChatPhoto")), 2)
        self.assertEqual(len(tg.made("setMyProfilePhoto")), 2)
        self.assertTrue(self.by(out)["group_photo"].get("changed"))

    def test_a_new_logo_in_zehut_is_a_new_group_picture(self):
        tg = FakeTG()
        self.run_once(tg)
        self.run_once(tg, logo=brand(sha="f" * 64))
        self.assertEqual(len(tg.made("setChatPhoto")), 2)
        self.assertEqual(len(tg.made("setMyProfilePhoto")), 1)             # the bot's picture did not drift

    def test_a_languages_own_name_gives_way(self):
        tg = FakeTG(name="Azaria", langs={"he": "עזריה הבוט"})
        out = self.run_once(tg)
        self.assertEqual(tg.langs, {})
        self.assertEqual(tg.made("setMyName")[0][1], {"name": "", "language_code": "he"})
        self.assertTrue(self.by(out)["name"].get("changed"))

    def test_the_bot_without_the_right_says_what_to_give_it(self):
        for member, can in (("member", False), ("administrator", False)):
            tg = FakeTG(member=member, can_change=can)
            out = self.run_once(tg)
            g = self.by(out)["group_photo"]
            self.assertEqual(g["level"], 2)
            self.assertIn("שינוי פרטי הקבוצה", g["he"])
            self.assertEqual(tg.made("setChatPhoto"), [])
        self.assertEqual(self.by(self.run_once(FakeTG(member="creator")))["group_photo"]["level"], 0)

    def test_telegrams_429_is_waited_out(self):
        tg = FakeTG(refuse={"setMyName": ("Too Many Requests: retry after 3600", 3600)})
        out = self.run_once(tg)
        self.assertEqual(self.by(out)["name"]["level"], 1)
        del tg.refuse["setMyName"]
        self.run_once(tg, dt=600)                                         # still within the hour: not asked
        self.assertEqual(len(tg.made("setMyName")), 1)
        self.run_once(tg, dt=3600)
        self.assertEqual(tg.name, "Azaria")

    def test_never_a_loop_of_changes_in_the_group(self):
        tg = FakeTG()
        for i in range(look.MAX_A_DAY + 2):
            tg.chat_photo = "changed-by-hand-%d" % i
            out = self.run_once(tg)
        self.assertEqual(len(tg.made("setChatPhoto")), look.MAX_A_DAY)
        self.assertEqual(self.by(out)["group_photo"]["level"], 1)
        self.run_once(tg, dt=look.DAY)                                    # a day later it is put back again
        self.assertEqual(len(tg.made("setChatPhoto")), look.MAX_A_DAY + 1)

    def test_no_logo_hands_over_zehuts_own_link(self):
        # an empty group still gets a picture — the office's mark — and the line says where the company's logo goes
        tg = FakeTG()
        link = "https://digital-assets.example/#/s/identity?slot=identity.logo.square"
        out = self.run_once(tg, logo=lambda: {"why": "no logo in «זהות» yet — " + link, "he": "אין לוגו — " + link})
        g = self.by(out)["group_photo"]
        self.assertEqual(g["level"], 0)
        self.assertIn(link, g["he"])
        self.assertIn(link, g["en"])
        self.assertEqual(len(tg.made("setChatPhoto")), 1)
        with open(look.OFFICE_MARK, "rb") as fh:
            self.assertEqual(tg.made("setChatPhoto")[0][2]["photo"], ("office-mark.jpg", fh.read(), "image/jpeg"))
        self.assertEqual(self.by(out)["name"]["level"], 0)                # the rest is done all the same

    def test_off_and_tokenless_ask_telegram_nothing(self):
        tg = FakeTG()
        self.assertEqual(self.run_once(tg, conf={"on": False})["worst"], 0)
        out = self.run_once(tg, token="", missing="vault")
        self.assertEqual(out["worst"], 1)
        self.assertIn("«סודות»", out["lines"][0]["he"])
        self.assertEqual(tg.calls, [])

    def test_each_part_can_be_left_alone(self):
        tg = FakeTG()
        self.run_once(tg, conf={"group_photo": False, "name": ""})
        self.assertEqual([c[0] for c in tg.calls if c[0].startswith("set")], ["setMyProfilePhoto"])

    def test_no_group_yet(self):
        out = self.run_once(FakeTG(), chat="")
        self.assertEqual(self.by(out)["group_photo"]["level"], 1)

    def memory(self):
        with open(os.path.join(self.data, look.STATE), encoding="utf-8") as fh:
            return json.load(fh)["memory"]

    def test_a_read_behind_the_upload_is_adopted_never_uploaded_again(self):
        tg = FakeTG(chat_photo="before", lag=1)
        self.run_once(tg)                                  # the reads right after both uploads show the old pictures
        self.assertIsNone(self.memory()["group"]["photo"])
        out = self.run_once(tg)
        self.assertEqual((len(tg.made("setChatPhoto")), len(tg.made("setMyProfilePhoto"))), (1, 1))
        self.assertFalse(any(x.get("changed") for x in out["lines"]))
        self.assertEqual(self.memory()["group"]["photo"], tg.chat_photo)
        self.assertEqual(self.memory()["bot"]["photo"], tg.bot_photo)

    def test_a_picture_taken_away_is_put_back(self):
        tg = FakeTG()
        self.run_once(tg)
        doc = look.load(self.data)
        doc["memory"]["group"]["photo"] = ""               # an empty read remembered (before the second reader)
        look.save(self.data, doc)
        tg.chat_photo = ""
        self.run_once(tg)
        self.assertEqual(len(tg.made("setChatPhoto")), 2)

    def test_a_languages_own_name_waits_out_a_429_too(self):
        tg = FakeTG(name="Azaria", langs={"he": "עזריה הבוט"}, refuse={"setMyName": ("Too Many Requests", 600)})
        self.run_once(tg)
        del tg.refuse["setMyName"]
        self.run_once(tg, dt=60)
        self.assertEqual(len(tg.made("setMyName")), 1)
        self.run_once(tg, dt=600)
        self.assertEqual(tg.langs, {})

    def test_a_store_that_cannot_be_written_changes_nothing(self):
        blocked = os.path.join(self.data, "a-file-not-a-folder")
        open(blocked, "w").close()
        tg = FakeTG()
        out = look.cycle(blocked, {}, TOKEN, CHAT, tg=tg, logo=brand(), fetch=fetch, now=self.now)
        self.assertEqual(out["worst"], 2)
        self.assertEqual(tg.calls, [])

    def test_forget_puts_one_target_up_again(self):
        tg = FakeTG()
        self.run_once(tg)
        look.forget(self.data, "group")
        self.run_once(tg)
        self.assertEqual((len(tg.made("setChatPhoto")), len(tg.made("setMyProfilePhoto"))), (2, 1))

    # ── the group's picture is «זהות»'s logo or the official mark; the bot's is Azaria's latest (msg 5638, DGO-3619) ──
    NO_LOGO = staticmethod(lambda: {"why": "no logo in «זהות» yet", "he": "אין לוגו"})

    def test_no_logo_the_official_mark_is_kept_too(self):
        tg = FakeTG()
        self.run_once(tg, logo=self.NO_LOGO)
        tg.chat_photo = "changed-by-hand"
        g = self.by(self.run_once(tg, logo=self.NO_LOGO))["group_photo"]  # a changed picture is set back to the mark
        self.assertTrue(g.get("changed"))
        self.assertEqual([c[2]["photo"][0] for c in tg.made("setChatPhoto")], ["office-mark.jpg"] * 2)
        self.run_once(tg, logo=self.NO_LOGO)                              # …and then left: it is right
        self.assertEqual(len(tg.made("setChatPhoto")), 2)

    def test_the_official_mark_gives_way_to_the_logo(self):
        tg = FakeTG()
        self.run_once(tg, logo=self.NO_LOGO)
        self.run_once(tg)                                                 # the business put its logo in «זהות»
        self.assertEqual([c[2]["photo"][0] for c in tg.made("setChatPhoto")], ["office-mark.jpg", "logo.png"])

    def test_a_logo_taken_out_of_zehut_gives_way_to_the_mark(self):
        tg = FakeTG()
        self.run_once(tg)
        self.run_once(tg, logo=self.NO_LOGO)                             # the business removed its logo
        self.assertEqual([c[2]["photo"][0] for c in tg.made("setChatPhoto")], ["logo.png", "office-mark.jpg"])

    def test_zehut_down_is_not_no_logo(self):
        tg = FakeTG()
        down = lambda: {"why": "«זהות» did not answer", "he": "«זהות» לא ענה", "down": True}     # noqa: E731
        g = self.by(self.run_once(tg, logo=down))["group_photo"]
        self.assertEqual(g["level"], 1)
        self.assertEqual(tg.made("setChatPhoto"), [])

    def test_a_new_mark_is_uploaded_again(self):
        # a symbol change is a new dgo-mark.jpg / office-mark.jpg in the office's update: the next cycle puts it up
        tg = FakeTG()
        self.run_once(tg, logo=self.NO_LOGO)
        new = os.path.join(self.data, "new-mark.jpg")
        with open(look.MARK, "rb") as a, open(new, "wb") as b:
            b.write(a.read() + b"\x00")
        self.now += 60
        out = look.cycle(self.data, {}, TOKEN, CHAT, tg=tg, logo=self.NO_LOGO, fetch=fetch, mark=new, office_mark=new,
                         now=self.now)
        self.assertTrue(self.by(out)["bot_photo"].get("changed"))
        self.assertTrue(self.by(out)["group_photo"].get("changed"))
        self.assertEqual((len(tg.made("setMyProfilePhoto")), len(tg.made("setChatPhoto"))), (2, 2))
        self.assertEqual(tg.made("setMyProfilePhoto")[-1][2]["mark"][1][-1:], b"\x00")
        self.assertEqual(tg.made("setChatPhoto")[-1][2]["photo"][1][-1:], b"\x00")

    def test_the_token_is_never_kept_or_said(self):
        tg = FakeTG(refuse={"setChatPhoto": ("Bad Request: not enough rights", 0)})
        self.run_once(tg)
        with open(os.path.join(self.data, look.STATE), encoding="utf-8") as fh:
            self.assertNotIn(TOKEN, fh.read())
        os.environ["TELEGRAM_API"] = "no scheme here"              # Request() refuses it with the URL in its words
        try:
            _, why, _ = look.call(TOKEN, "getMe")
        finally:
            del os.environ["TELEGRAM_API"]
        self.assertNotIn(TOKEN, why)
        self.assertNotIn(TOKEN.split(":")[1], why)


class Pictures(unittest.TestCase):
    def test_every_filter_and_kind_reads_back(self):
        px = bytes((x * 37 + y * 11 + c * 5) & 255 for y in range(7) for x in range(9) for c in range(4))
        self.assertEqual(look.png_rgba(png_of(9, 7, 6, px)), (9, 7, px))
        rgb = bytes(v for i in range(9 * 7) for v in px[4 * i:4 * i + 3])
        self.assertEqual(look.png_rgba(png_of(9, 7, 2, rgb))[2], bytes(v for i in range(63) for v in rgb[3 * i:3 * i + 3] + b"\xff"))
        gray = bytes(range(0, 252, 4))
        self.assertEqual(look.png_rgba(png_of(9, 7, 0, gray))[2][:8], bytes((0, 0, 0, 255, 4, 4, 4, 255)))
        ga = bytes(v for g in gray for v in (g, 255 - g))
        self.assertEqual(look.png_rgba(png_of(9, 7, 4, ga))[2][4:8], bytes((4, 4, 4, 251)))
        pal = png_of(2, 1, 3, bytes((0, 1)), plte=bytes((10, 20, 30, 40, 50, 60)), trns=bytes((0,)))
        self.assertEqual(look.png_rgba(pal)[2], bytes((10, 20, 30, 0, 40, 50, 60, 255)))

    def test_what_is_not_read_here_says_so(self):
        short_head = look.PNG_SIG + struct.pack(">I4s", 3, b"IHDR") + b"abc" + bytes(4)
        for bad in (b"GIF89a", look.PNG_SIG + b"\x00\x00\x00\x00IEND", short_head):
            with self.assertRaises(ValueError):
                look.png_rgba(bad)

    def test_the_logo_framed_for_a_circle(self):
        w, h, out = look.png_rgba(look.frame(LOGO))
        side = int(math.ceil(math.hypot(12, 5) * 1.02))
        self.assertEqual((w, h), (side, side))
        at = lambda x, y: out[4 * (y * w + x):4 * (y * w + x) + 4]     # noqa: E731
        x0, y0 = (side - 12) // 2, (side - 5) // 2
        self.assertEqual(at(0, 0), bytes((255, 255, 255, 255)))       # the frame is white
        self.assertEqual(at(x0, y0), bytes((255, 255, 255, 255)))     # a transparent pixel of the logo: white, not black
        self.assertEqual(at(x0 + 1, y0), bytes((200, 30, 10, 255)))   # its colour kept
        # every corner of the logo is inside the circle Telegram shows
        r = side / 2
        for x, y in ((x0, y0), (x0 + 12, y0), (x0, y0 + 5), (x0 + 12, y0 + 5)):
            self.assertLessEqual(math.hypot(x - r, y - r), r)

    def test_a_white_logo_is_laid_on_the_dark_ground(self):
        # msg 7122 (DGO-3977): a white logo on white was one red corner
        w, h, out = look.png_rgba(look.frame(LOGO, look.GROUNDS["dark"]))
        self.assertEqual(out[:4], bytes(look.GROUNDS["dark"]) + b"\xff")
        x0, y0 = (w - 12) // 2, (h - 5) // 2
        self.assertEqual(out[4 * (y0 * w + x0):4 * (y0 * w + x0) + 3], bytes(look.GROUNDS["dark"]))   # transparent → it
        self.assertEqual(out[4 * (y0 * w + x0 + 1):4 * (y0 * w + x0 + 1) + 3], bytes((200, 30, 10)))  # its colour kept

    def test_a_real_render_reads(self):
        if not os.path.isdir(os.path.join(BRAND, "png")) and not os.path.exists(FIXTURE):
            self.skipTest("logo.py's renders are not in this copy (the public one holds them back): nothing to read")
        with open(FIXTURE, "rb") as fh:
            w, h, px = look.png_rgba(fh.read())
        self.assertEqual((w, h), (1024, 1024))
        mid = px[4 * (512 * 1024 + 60):4 * (512 * 1024 + 60) + 4]     # the tile, left of the «i»
        self.assertEqual(mid, bytes((0x1b, 0x5e, 0x4a, 255)))

    def test_the_dgo_mark_is_a_square_jpg(self):
        for path in (look.MARK, look.OFFICE_MARK):
            with open(path, "rb") as fh:
                blob = fh.read()
            self.assertEqual(blob[:3], b"\xff\xd8\xff")
            at = blob.index(b"\xff\xc0")                              # baseline SOF0: height, width
            self.assertEqual(struct.unpack(">HH", blob[at + 5:at + 9]), (640, 640))

    def test_the_pictures_are_the_official_marks(self):
        # a new mark is a new run of logo.py; these copies follow it, or this fails naming the copy to make — and the
        # office's update carries it, and look uploads it on its next cycle (the owner, msg 5635, DGO-3619)
        if not os.path.isdir(os.path.join(BRAND, "png")):
            self.skipTest("logo.py's renders are not in this copy (the public one holds them back): nothing to hold to")
        for copy, drawn in ((look.MARK, "azaria-round-640.jpg"), (look.OFFICE_MARK, "official-round-640.jpg")):
            src = os.path.join(BRAND, "png", drawn)
            with open(copy, "rb") as a, open(src, "rb") as b:
                self.assertTrue(a.read() == b.read(), "%s is not logo.py's %s — cp %s %s" % (
                    os.path.relpath(copy, ROOT), drawn, os.path.relpath(src, ROOT), os.path.relpath(copy, ROOT)))


class Zehut(unittest.TestCase):
    """office_logo() reads «זהות» as its products do: GET /api/brand → logo_square, else logo; else /api/where's link."""

    BASE = "http://digital-assets:8985"

    def reader(self, pages):
        def fetch(url, *_):
            path = url[len(self.BASE):]
            if path not in pages:
                raise OSError("no such page " + path)
            return json.dumps(pages[path]).encode()
        return fetch

    def test_the_square_logo_and_the_name(self):
        png = self.BASE + "/files/%s.svg?px=512" % SHA
        got = look.office_logo(self.BASE, self.reader({"/api/brand": {"brand": {
            "name_en": "Example shop", "logo": {"png": "elsewhere"}, "logo_square": {"png": png}}}}))
        self.assertEqual(got, {"png": png, "sha": SHA, "name": "Example shop"})

    def test_the_primary_logo_when_there_is_no_square_one(self):
        png = self.BASE + "/files/%s.png?px=512" % ("a" * 64)
        # the ground «זהות» measured comes along when it is not white; one unknown here is as if unsaid (DGO-3977)
        for said, want in (("dark", {"ground": "dark"}), ("light", {}), ("", {}), ("plaid", {})):
            got = look.office_logo(self.BASE, self.reader({"/api/brand": {"brand": {"name": "x", "logo": {
                "png": png, "ground": said}}}}))
            self.assertEqual(got, {"png": png, "sha": "a" * 64, "name": "x", **want})
        got = look.office_logo(self.BASE, self.reader({"/api/brand": {"brand": {"name": "בינה", "logo": {"png": png}}}}))
        self.assertEqual((got["png"], got["sha"], got["name"]), (png, "a" * 64, "בינה"))

    def test_no_logo_hands_over_where_to_fill_it(self):
        link = "https://digital-assets.example/#/s/identity?slot=identity.logo.square"
        got = look.office_logo(self.BASE, self.reader({"/api/brand": {"brand": {}, "missing": ["logo"]},
                                                       "/api/where": {"fields": [{"field": "logo", "link": "no"},
                                                                                 {"field": "logo_square", "link": link}]}}))
        self.assertNotIn("png", got)
        self.assertIn(link, got["he"])
        self.assertFalse(got.get("down"))                     # no logo: the empty group gets the office's mark

    def test_a_link_no_phone_opens_becomes_the_consoles_route_to_the_same_field(self):
        # DGO-3822: «זהות»'s default public address is http://digital-assets.localhost — Examplen's `channel status` linked it
        where = {"fields": [{"field": "logo_square", "slot": "identity.logo.square", "section": "identity",
                             "link": "http://digital-assets.localhost/#/s/identity?slot=identity.logo.square"}]}
        with unittest.mock.patch.dict(os.environ, {"DGO_OFFICE_ID": "Examplen"}):
            got = look.office_logo(self.BASE, self.reader({"/api/brand": {"brand": {}, "missing": ["logo"]},
                                                           "/api/where": where}))
        import commands
        want = commands.CONSOLE + "/go/digital-assets.examplen/s/identity?slot=identity.logo.square"
        self.assertEqual(got["link"], want)
        self.assertIn(want, got["he"])
        self.assertNotIn("localhost", got["why"] + got["he"])
        where["fields"][0]["link"] = "/#/s/identity?slot=identity.logo.square"      # no public address at all
        with unittest.mock.patch.dict(os.environ, {"DGO_OFFICE_ID": ""}):
            got = look.office_logo(self.BASE, self.reader({"/api/brand": {"brand": {}}, "/api/where": where}))
        self.assertEqual(got["link"], commands.CONSOLE + "/go/digital-assets/s/identity?slot=identity.logo.square")

    def test_zehut_that_does_not_answer(self):
        got = look.office_logo(self.BASE, self.reader({}))
        self.assertNotIn("png", got)
        self.assertIn("«זהות»", got["he"])
        self.assertTrue(got.get("down"))                      # not «no logo»: nothing is put up in its place

    def test_an_answer_that_is_not_zehuts_is_down_too(self):
        # a proxy's page or a starting container answers 200 with no brand: that is not «no logo» (the second reader)
        for page in ({}, {"error": "starting"}, {"brand": None}):
            got = look.office_logo(self.BASE, self.reader({"/api/brand": page}))
            self.assertTrue(got.get("down"), page)

        def html(url, *_):
            return b"<html>502 Bad Gateway</html>"
        self.assertTrue(look.office_logo(self.BASE, html).get("down"))


class Calls(unittest.TestCase):
    """call() against a fake Bot API: a refusal read with its wait, an upload as multipart — the token only in the path."""

    seen = []

    @classmethod
    def setUpClass(cls):
        test = cls

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                test.seen.append((self.path, self.headers.get("content-type"), body))
                if self.path.endswith("/setMyName"):
                    code, doc = 429, {"ok": False, "description": "Too Many Requests: retry after 7",
                                      "parameters": {"retry_after": 7}}
                else:
                    code, doc = 200, {"ok": True, "result": True}
                data = json.dumps(doc).encode()
                self.send_response(code)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ["TELEGRAM_API"] = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        del os.environ["TELEGRAM_API"]

    def test_a_refusal_is_read_with_its_wait(self):
        got = look.call(TOKEN, "setMyName", {"name": "Azaria"})
        self.assertEqual(got, (None, "Too Many Requests: retry after 7", 7))
        self.assertEqual(self.seen[-1][0], "/bot%s/setMyName" % TOKEN)
        self.assertNotIn(TOKEN.split(":")[1], got[1])

    def test_an_upload_is_multipart_with_its_file(self):
        got = look.call(TOKEN, "setMyProfilePhoto", {"photo": {"type": "static", "photo": "attach://mark"}},
                        {"mark": ("dgo-mark.jpg", b"\xff\xd8JPEG", "image/jpeg")})
        self.assertEqual(got, (True, "", 0))
        _, ctype, body = self.seen[-1]
        edge = ctype.split("boundary=")[1].encode()
        parts = body.split(b"--" + edge)
        self.assertEqual(parts[-1], b"--\r\n")
        self.assertIn(b'name="photo"\r\n\r\n{"type": "static", "photo": "attach://mark"}\r\n', parts[1])
        self.assertIn(b'name="mark"; filename="dgo-mark.jpg"\r\nContent-Type: image/jpeg\r\n\r\n\xff\xd8JPEG\r\n', parts[2])


class Vault(unittest.TestCase):
    """look.vault_token takes the bot the relay takes: the named row, else the only row, else .env."""

    rows, secrets = [], {}

    @classmethod
    def setUpClass(cls):
        test = cls

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/api/instances?"):
                    body = {"instances": test.rows}
                elif self.path.endswith("/secret"):
                    body = {"secret": test.secrets.get(self.path.split("/")[3])}
                else:
                    body = {}
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ["CONNECTIONS_URL"] = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        del os.environ["CONNECTIONS_URL"]

    def test_the_rows_the_relay_would_take(self):
        Vault.rows = [{"id": "a", "protocol": "telegram_bot", "label": "another bot"},
                      {"id": "b", "protocol": "telegram_bot", "label": look.LABEL}]
        Vault.secrets = {"a": {"token": "wrong"}, "b": {"token": TOKEN}}
        self.assertEqual(look.vault_token(), (TOKEN, ""))
        Vault.rows = [{"id": "a", "protocol": "telegram_bot", "label": "the only one"}]
        self.assertEqual(look.vault_token(), ("wrong", ""))
        Vault.rows = []
        os.environ["AZARIA_GROUP_BOT_TOKEN"] = TOKEN
        try:
            self.assertEqual(look.vault_token(), (TOKEN, ""))
        finally:
            del os.environ["AZARIA_GROUP_BOT_TOKEN"]
        self.assertEqual(look.vault_token(), ("", "none"))

    def test_a_vault_that_does_not_answer(self):
        saved = os.environ["CONNECTIONS_URL"]
        os.environ["CONNECTIONS_URL"] = "http://127.0.0.1:9"
        try:
            self.assertEqual(look.vault_token(), ("", "vault"))
        finally:
            os.environ["CONNECTIONS_URL"] = saved


class Settings(unittest.TestCase):
    def setUp(self):
        try:
            os.remove(server.SETTINGS)
        except OSError:
            pass

    def test_the_defaults_and_a_change(self):
        self.assertEqual(server.load_settings()["look"], look.DEFAULT)
        server._look_wake.clear()
        st = server.save_settings({"look": {"group_photo": False}})
        self.assertEqual(st["look"], dict(look.DEFAULT, group_photo=False))
        self.assertTrue(server._look_wake.is_set())                   # the look follows at once
        server._look_wake.clear()
        server.save_settings({"rules": {"warnings": True}})
        self.assertFalse(server._look_wake.is_set())

    def test_wrong_values_are_refused_and_nothing_saved(self):
        for bad in ({"look": {"name": "x" * 65}}, {"look": {"on": "yes"}}, {"look": {"colour": "green"}}):
            with self.assertRaises(ValueError):
                server.save_settings(bad)
        self.assertFalse(os.path.exists(server.SETTINGS))

    def test_the_cli_says_it(self):
        self.assertEqual(cli.change_of(["look.on=off", "look.name=Azaria", "look.group_photo=no"]),
                         {"look": {"on": False, "name": "Azaria", "group_photo": False}})


class Status(unittest.TestCase):
    def test_the_status_carries_the_last_look_and_never_its_memory(self):
        tg = FakeTG()
        saved = (look.call, look.office_logo, look.get, look.vault_token)
        look.call, look.office_logo, look.get = tg, brand(), fetch
        look.vault_token = lambda label=None: (TOKEN, "")
        try:
            server.save_settings({"group": {"chat_id": CHAT}})

            class R:
                def cmds(self, *commands):
                    return [None for _ in commands]
            got = server.look_now(R())
        finally:
            look.call, look.office_logo, look.get, look.vault_token = saved
        self.assertEqual(got["worst"], 0, got)
        self.assertNotIn("memory", got)
        st = server.status(r=R(), acc={}, ask_account=False)
        self.assertEqual([x["what"] for x in st["look"]["lines"]], ["name", "bot_photo", "group_photo"])
        self.assertNotIn("memory", st["look"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
