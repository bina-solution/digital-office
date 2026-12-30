"""The calendars of accounts elsewhere (ical.py, accounts.py, DGO-4175): each entry on its hour whatever zone it was
written in, a series with its moved and cancelled times, what cannot be placed said and left out; and the address — a
secret — refused when it leads into this network, kept in the vault alone, gone with its calendar.

    python3 apps/calendar/tests/test_accounts.py
"""
import contextlib
import datetime as dt
import gzip
import io
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent, HERE.parents[2] / "scripts"):
    if p.is_dir():
        sys.path.insert(0, str(p))
import accounts  # noqa: E402
import ical  # noqa: E402
import store as kept  # noqa: E402

TZ, AT = "Asia/Jerusalem", dt.datetime(2026, 12, 28, 18, tzinfo=dt.timezone.utc)
URL = "https://calendar.google.com/calendar/ical/someone/private-0123456789abcdef/basic.ics"


def cal(*events, head="X-WR-CALNAME:שלי\r\nX-WR-TIMEZONE:Asia/Jerusalem\r\n") -> str:
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + head + "".join(
        "BEGIN:VEVENT\r\n" + "\r\n".join(e.strip().splitlines()) + "\r\nEND:VEVENT\r\n" for e in events) + "END:VCALENDAR\r\n"


class Ical(unittest.TestCase):
    def read(self, *events, **k):
        self.got = ical.read(ical.text(cal(*events, **k).encode()), TZ, AT)
        return self.got["events"]

    def shown(self, events, lo, hi):
        """What the calendar's own store shows of them → (start, title)."""
        with tempfile.TemporaryDirectory() as d:
            s = kept.Store(Path(d) / "c.db")
            s.feed("acc-x", {"he": "x", "en": "x", "colour": "sky", "events": events}, source="account")
            z = dt.timezone(dt.timedelta(hours=2))
            got = [(e["start"][:16], e["title"]) for e in s.span(dt.datetime.fromisoformat(lo).replace(tzinfo=z),
                                                               dt.datetime.fromisoformat(hi).replace(tzinfo=z), "acc-x")]
            s.db.close()
        return got

    def test_one_on_its_hour(self):
        e, = self.read("UID:a\nDTSTART:20261229T080000Z\nDTEND:20261229T093000Z\nSUMMARY:פגישה\\, חשובה\nLOCATION:רמת\n  גן\n"
                       "DESCRIPTION:<b>שלום</b><br>שורה &amp; עוד\nX-GOOGLE-CONFERENCE:https://meet.google.com/abc")
        self.assertEqual((e["start"], e["end"], e["tz"]), ("2026-12-29T10:00", "2026-12-29T11:30", TZ))
        self.assertEqual((e["title"], e["place"], e["notes"], e["link"]),
                         ("פגישה, חשובה", "רמת גן", "שלום\nשורה & עוד", "https://meet.google.com/abc"))
        self.assertEqual(self.got["name"], "שלי")

    def test_a_day_ends_on_its_last(self):
        one, trip, bare = self.read("UID:a\nDTSTART;VALUE=DATE:20261230\nDTEND;VALUE=DATE:20261231",
                                    "UID:b\nDTSTART;VALUE=DATE:20270101\nDTEND;VALUE=DATE:20270104", "UID:c\nDTSTART;VALUE=DATE:20270105")
        self.assertEqual([(e["start"], e["end"], e["all_day"]) for e in (one, trip, bare)],
                         [("2026-12-30", "2026-12-30", True), ("2027-01-01", "2027-01-03", True), ("2027-01-05", "2027-01-05", True)])
        self.assertEqual(one["title"], "—")

    def test_a_series_moved_and_cancelled(self):
        rows = self.read(
            "UID:s\nDTSTART;TZID=Asia/Jerusalem:20261227T090000\nDTEND;TZID=Asia/Jerusalem:20261227T100000\n"
            "RRULE:FREQ=WEEKLY;WKST=SU;BYDAY=SU,TU;UNTIL=20270110T215959Z\nEXDATE;TZID=Asia/Jerusalem:20261229T090000\nSUMMARY:צוות",
            "UID:s\nRECURRENCE-ID:20270103T070000Z\nDTSTART:20270103T120000Z\nDTEND:20270103T130000Z\nSUMMARY:צוות מאוחר",
            "UID:s\nRECURRENCE-ID:20270105T070000Z\nDTSTART:20270105T070000Z\nSTATUS:CANCELLED")
        self.assertEqual(self.shown(rows, "2026-12-27T00:00", "2027-01-20T00:00"),
                         [("2026-12-27T09:00", "צוות"), ("2027-01-03T14:00", "צוות מאוחר"), ("2027-01-10T09:00", "צוות")])

    def test_a_rule_kept_and_a_rule_written_out(self):
        a, *b = self.read("UID:m\nDTSTART:20261205T080000Z\nRRULE:FREQ=MONTHLY;BYMONTHDAY=5\nDURATION:PT45M",
                          "UID:t\nDTSTART;TZID=America/New_York:20261208T090000\nRRULE:FREQ=MONTHLY;BYDAY=2TU;COUNT=4\nSUMMARY:ny")
        self.assertEqual((a["repeat"], a["tz"], a["end"]), ("FREQ=MONTHLY", "UTC", "2026-12-05T08:45"))
        # nine in the morning in New York, here: 16:00 — and 15:00 in March, when only their clock had moved
        self.assertEqual([e["start"] for e in b], ["2026-12-08T16:00", "2027-01-12T16:00", "2027-02-09T16:00", "2027-03-09T16:00"])
        self.assertEqual(len({e["key"] for e in b}), 4)

    def test_every_other_week_from_monday(self):
        rows = self.read("UID:w\nDTSTART;TZID=Asia/Jerusalem:20261228T090000\nRRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,SU")
        self.assertEqual([d for d, _ in self.shown(rows, "2026-12-27T00:00", "2027-01-20T00:00")],
                         ["2026-12-28T09:00", "2027-01-03T09:00", "2027-01-11T09:00", "2027-01-17T09:00"])

    def test_outlook(self):
        e, = self.read("UID:o\nDTSTART;TZID=\"Israel Standard Time\":20261229T150000\nDTEND;TZID=Israel Standard Time:20261229T160000\nSUMMARY:o\n"
                       "BEGIN:VALARM\nDESCRIPTION:REMINDER\nTRIGGER:-PT15M\nEND:VALARM", head="")
        self.assertEqual((e["start"], e["notes"]), ("2026-12-29T15:00", ""))

    def test_what_cannot_be_placed(self):
        good = "UID:g\nDTSTART:20261229T080000Z"
        rows = self.read(good, "UID:1\nDTSTART;TZID=Mars/Base:20261229T080000", "UID:2\nDTSTART:99990000T000000Z", "UID:3\nSUMMARY:no time",
                         "UID:4\nDTSTART:19700101T000000Z\nRRULE:FREQ=SECONDLY", "UID:5\nDTSTART:19700101T000000Z\nRRULE:FREQ=DAILY;BYSECOND=1",
                         "UID:6\nDTSTART:20261201T000000Z\nRRULE:FREQ=SHABBAT", "UID:7\nDTSTART:19000101T000000Z\nRRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=30",
                         "UID:8\nDTSTART:20101229T080000Z", "UID:9\nDTSTART:20261201T000000Z\nRRULE:FREQ=YEARLY;BYEASTER=9")
        self.assertEqual([e["key"] for e in rows], ["g"])
        self.assertEqual(self.got["left"], {"an unknown time zone": 1, "a time that is none": 2, "a repeat finer than a day": 3, "a repeat that is not kept here": 1})
        for text in ("<!doctype html><title>Google</title>", "", "BEGIN:VCARD", cal(good)[:-20]):
            with self.assertRaises(ical.Not):
                ical.read(text, TZ, AT)

    def test_rules_written_out(self):
        def days(rule, start="20261201", **k):
            rows = self.read(f"UID:r\nDTSTART;VALUE=DATE:{start}\nRRULE:{rule}")
            return [d[2:10] for d, _ in self.shown(rows, "2026-12-01T00:00", "2027-07-01T00:00")][:k.get("n", 4)]
        self.assertEqual(days("FREQ=MONTHLY;BYDAY=-1FR"), ["26-12-25", "27-01-29", "27-02-26", "27-03-26"])
        self.assertEqual(days("FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1"), ["26-12-31", "27-01-29", "27-02-26", "27-03-31"])
        self.assertEqual(days("FREQ=MONTHLY;BYMONTHDAY=-1,15"), ["26-12-15", "26-12-31", "27-01-15", "27-01-31"])
        self.assertEqual(days("FREQ=MONTHLY;INTERVAL=2;BYMONTHDAY=31", "20261031"), ["26-12-31"])       # no 31st in February, April, June
        self.assertEqual(days("FREQ=YEARLY;BYMONTH=3;BYDAY=-1FR", "20200327"), ["27-03-26"])
        self.assertEqual(days("FREQ=YEARLY;BYDAY=1MO", "20260105"), ["27-01-04"])
        self.assertEqual(days("FREQ=DAILY;BYDAY=FR,SU;UNTIL=20261212"), ["26-12-04", "26-12-06", "26-12-11"])
        self.assertEqual(days("FREQ=DAILY;INTERVAL=3;BYMONTH=1", "20200101"), ["27-01-03", "27-01-06", "27-01-09", "27-01-12"])
        self.assertEqual(days("FREQ=WEEKLY;INTERVAL=2;WKST=MO;BYDAY=MO,SU;COUNT=3", "20261130"), ["26-12-06", "26-12-14"])
        self.read("UID:d\nDTSTART:20240101T080000Z\nRRULE:FREQ=DAILY;BYDAY=SU,MO,TU,WE,TH")
        self.assertGreaterEqual(self.got["events"][-1]["start"], "2028-06-28")                             # to the window's end

    def test_a_line_folded_inside_a_letter(self):
        raw = cal("UID:a\nDTSTART:20261229T080000Z\nSUMMARY:שלום").encode()
        at = raw.index("שלום".encode()) + 1
        self.assertEqual(ical.read(ical.text(raw[:at] + b"\r\n " + raw[at:]), TZ, AT)["events"][0]["title"], "שלום")

    def test_a_hostile_file_costs_little(self):
        t = accounts.time.thread_time()
        day = "DTSTART:20261229T080000Z\n"
        self.read(f"UID:a\n{day}DESCRIPTION:{'<a' * 200000}", f"UID:b\nDTSTART;TZID={'A' * 200000}:20261229T080000",
                  f"UID:c\n{day}DESCRIPTION:{'<' * 200000}", f"UID:d\n{day}LOCATION:{';a=' * 100000}", f"{'A' * 300000}\nUID:e\n{day}",
                  *(f"UID:n{i}\nDTSTART:19000101T000000Z\nRRULE:FREQ=DAILY;COUNT=99999;{r}" for i, r in enumerate(
                      ("BYMONTH=2;BYMONTHDAY=30", "BYMONTH=13", "BYYEARDAY=999", "BYDAY=MO;BYSETPOS=9"))),
                  *(f"UID:s{i}\nDTSTART:20240101T080000Z\nRRULE:FREQ=DAILY;BYDAY=SU,MO,TU,WE,TH,FR,SA;BYMONTHDAY=-31,{','.join(map(str, range(1, 32)))}" for i in range(20)))
        self.assertLess(accounts.time.thread_time() - t, 20)
        self.assertEqual(len(self.got["events"]), ical.MOST)

    def test_the_nearest_when_too_many(self):
        rows = self.read(*(f"UID:{n}\nDTSTART:{(AT + dt.timedelta(hours=3 * n)):%Y%m%dT%H%M%SZ}" for n in range(ical.MOST + 5)))
        self.assertEqual((len(rows), sum(self.got["left"].values()), rows[0]["key"], rows[-1]["key"]), (ical.MOST, 5, "0", str(ical.MOST - 1)))


class Vault:
    def __init__(self):
        self.rows, self.off = {}, False

    def list(self):
        if self.off:
            raise OSError("the vault did not answer")
        return [{"id": k, "protocol": accounts.PROTOCOL, "label": v[0], "account_hint": v[1]} for k, v in self.rows.items()]

    def url(self, iid):
        return self.rows[iid][2]

    def add(self, label, host, url):
        iid = f"{accounts.PROTOCOL}-{len(self.rows)}"
        self.rows[iid] = (label, host, url)
        return iid

    def drop(self, iid):
        del self.rows[iid]


class Accounts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = kept.Store(Path(tmp.name) / "c.db")
        self.addCleanup(self.store.db.close)
        self.file, self.vault = cal(f"UID:a\nDTSTART:{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}\nSUMMARY:אחת"), Vault()
        self.acc = accounts.Accounts(self.store, self.vault, self.get)

    def get(self, url):
        if isinstance(self.file, Exception):
            raise self.file
        return self.file

    def titles(self, cid):
        return [r["title"] for r in self.store.db.execute("SELECT title FROM events WHERE calendar=?", (cid,))]

    def look(self, at):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.acc.look(at)
        return said.getvalue()

    def test_connected_read_again_and_dropped(self):
        got = self.acc.add(URL.replace("https", "webcal"))
        cid, now = got["id"], accounts.time.time()
        self.assertEqual((got["he"], got["events"], got["source"], self.titles(cid)), ("שלי", 1, "account", ["אחת"]))
        self.assertNotIn("private-0123", str([got, self.acc.told()]))
        self.store.put_calendar(cid, {"he": "העבודה", "colour": "violet"})
        self.file = self.file.replace("אחת", "שתיים")
        self.look(now + 5)
        self.assertEqual(self.titles(cid), ["אחת"])                       # its time has not come
        self.look(now + accounts.EVERY + 5)
        self.assertEqual((self.titles(cid), self.store.calendar(cid)["he"]), (["שתיים"], "העבודה"))
        with self.assertRaisesRegex(ValueError, accounts.TWICE):
            self.acc.add(URL)
        with self.assertRaisesRegex(ValueError, "account"):
            self.store.feed(cid, {"he": "x", "events": []})               # an app never takes it
        with self.assertRaisesRegex(ValueError, "not kept by hand"):
            self.store.add({"title": "x", "start": "2026-12-29T10:00", "calendar": cid}, "me")
        self.acc.drop(cid)
        self.assertEqual((self.vault.rows, self.acc.mine()), ({}, {}))

    def test_what_does_not_answer_keeps_what_it_had(self):
        cid, now = self.acc.add(URL, "שלי")["id"], accounts.time.time()
        self.file = OSError(accounts.NO_ANSWER)
        said = self.look(now + 1000)
        self.assertEqual((self.titles(cid), self.acc.told()[2]["account"]["trouble"]), (["אחת"], accounts.NO_ANSWER))
        self.assertNotIn("private", said)
        self.vault.off = True
        with self.assertRaises(OSError):
            self.acc.look(now + 3000)
        self.assertEqual(self.titles(cid), ["אחת"])
        self.vault.off, self.vault.rows = False, {}                        # taken out of the vault: gone from here
        self.look(now + 5000)
        self.assertEqual(self.acc.mine(), {})

    def test_a_wrong_address_keeps_nothing(self):
        for u in ("", None, "http://a.com/x.ics", "https://localhost/x", "https://u:p@a.com/x.ics", "https://a.com:8990/x", "file:///etc/passwd",
                  "https://a.com/x y"):
            with self.assertRaisesRegex(ValueError, "the address starts"):
                self.acc.add(u)
        self.file = "<html>"
        with self.assertRaises(ical.Not):
            self.acc.add(URL)
        self.assertEqual(self.vault.rows, {})

    def test_a_packed_file_is_opened_to_its_size(self):
        class Answer(io.BytesIO):
            headers = {"Content-Encoding": "gzip"}
            read1 = io.BytesIO.read
        real = accounts._open
        self.addCleanup(setattr, accounts, "_open", real)
        for raw, want in ((self.file.encode(), self.file), (b"\0" * (accounts.MOST * 20), None)):
            accounts._open = lambda: type("O", (), {"open": lambda *_a, **_k: Answer(gzip.compress(raw, 1))})()
            if want:
                self.assertEqual(accounts.fetch(URL), want)
            else:
                with self.assertRaisesRegex(ValueError, accounts.TOO_BIG):
                    accounts.fetch(URL)

    def test_never_into_this_network(self):
        s = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(s.close)
        heard = []

        def door():
            c, _ = s.accept()
            c.settimeout(5)
            heard.append(c.recv(100))
            c.close()
        t = threading.Thread(target=door)
        t.start()
        with self.assertRaisesRegex(OSError, accounts.NO_ANSWER):
            accounts.fetch(f"https://127.0.0.1:{s.getsockname()[1]}/x.ics")
        t.join(6)
        self.assertEqual(heard, [b""])                                     # nothing was said to it, not even TLS's hello


if __name__ == "__main__":
    unittest.main(verbosity=1)
