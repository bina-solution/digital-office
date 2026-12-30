"""domain-internic: the REGISTRY's truth beside the panel's (DGO-4364).

    python3 apps/domain-internic/test_rdap.py        (the app-level cases need fastapi: run it in the app's image)

No network: urlopen is refused for the whole module, and every registry answer is a recorded one —
testdata/rdap/knesset.cloud.json and zoozcoin.com.json are the real RDAP answers of 2026-12-26 23:4xZ (rdap.org →
rdap.registry.cloud / rdap.verisign.com), no-service.il.json is rdap.org's own 404 for a .il name, iana-dns.json is
IANA's bootstrap of 2026-12-02 cut to three services. Held here:
  - knesset.cloud as it is today: held for verification (in its nameservers' NAMES only — its status list says just
    «client transfer prohibited»), its registry nameservers not the panel's, the step naming PublicDomainRegistry's
    verification mail;
  - clientHold and serverHold in the status list are holds too;
  - a registry nameserver set that differs from the panel's, alone;
  - zoozcoin.com as it is today: inside its 15 days, due 2027-01-07, reminder from 2027-01-04; on day 12 the reminder
    names the step; past the deadline with no hold is evidence; a mark stops the reminder and never a hold;
  - a ccTLD (.il) is never reminded, and «no RDAP service» is a state, not a flag;
  - fetch: the registry found in IANA's bootstrap and asked straight; a TLD it does not name (.il) asks nothing; a
    registry's 404, a refused connection, a 429, a good answer; rdap.org only without a bootstrap; the bootstrap read
    once, kept in /data, and a week-old copy serving when IANA does not answer;
  - a round: flagged once, again a day later, `registry.cleared` when the registry answers without it; an unread
    registry clears nothing; the daily round runs on the panel's last list and only when due;
  - the panel's answer carries the registry beside each row, and a registry fault never fails it;
  - the app: /api/domains is the panel + the registry; a verification mark is taken from the office's shell only.
"""
import asyncio
import copy
import datetime as dt
import http.client
import io
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ["DOMAINS_STATE_DIR"] = tempfile.mkdtemp(prefix="domain-internic-rdap-")
os.environ.setdefault("REDIS_HOST_INTERNAL", "127.0.0.1")
os.environ.setdefault("REDIS_PASSWORD", "")
sys.path.insert(0, str(HERE))
import rdap  # noqa: E402

try:
    import app                                                   # noqa: E402 — needs fastapi (the app's image)
    import portal                                                # noqa: E402
except ImportError:
    app = portal = None


def _no_network(*a, **kw):
    raise AssertionError("a test reached for the network")


urllib.request.urlopen = _no_network
rdap.urllib.request.urlopen = _no_network


_real_holds = rdap._holds
rdap._holds = lambda domain, server, timeout=2.0: True           # no test asks a real nameserver


def fixture(name):
    return json.loads((HERE / "testdata" / "rdap" / name).read_text(encoding="utf-8"))


KNESSET = fixture("knesset.cloud.json")
ZOOZ = fixture("zoozcoin.com.json")
NO_SERVICE = (HERE / "testdata" / "rdap" / "no-service.il.json").read_bytes()
IANA = fixture("iana-dns.json")
SITESDEPOT = ["ns1.sitesdepot.com", "ns2.sitesdepot.com"]
ZOOZ_NS = ["ns1.sitesdepot.com", "ns2.sitesdepot.com", "ns1.digital-office.co.il", "ns2.digital-office.co.il"]
# the panel's rows as `./dgo domain-internic domains` read them on 2026-12-26 23:4xZ
PANEL = [{"name": "knesset.cloud", "expiry": "09/12/2027", "nameservers": SITESDEPOT, "contact": "R. Registrant"},
         {"name": "zoozcoin.com", "expiry": "23/12/2027", "nameservers": ZOOZ_NS, "contact": "R. Registrant"},
         {"name": "examplex.co.il", "expiry": "12/11/2027", "nameservers": SITESDEPOT, "contact": "R. Registrant"}]
TODAY = dt.datetime(2026, 12, 27, 0, 0, tzinfo=dt.timezone.utc)


def at(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc)


def with_(doc, **kw):
    d = copy.deepcopy(doc)
    if "nameservers" in kw:
        d["nameservers"] = [{"objectClassName": "nameserver", "ldhName": n} for n in kw.pop("nameservers")]
    d.update(kw)
    return d


def answers(**docs):
    """A fetcher answering from recorded documents: a dict is an RDAP record, a str a state."""
    table = {"knesset.cloud": KNESSET, "zoozcoin.com": ZOOZ, "examplex.co.il": "no_rdap"}
    table.update({k.replace("_", "."): v for k, v in docs.items()})

    def fetcher(name):
        v = table[name]
        if isinstance(v, dict):
            return {"ok": True, "rdap": v, "url": f"https://registry.example/rdap/domain/{name}"}
        return {"ok": False, "state": v, "error": v}
    return fetcher


def kinds(flags):
    return sorted(f["kind"] for f in flags)


class Findings(unittest.TestCase):
    def test_knesset_cloud_today_is_held_for_verification(self):
        reg = rdap.summary(KNESSET)
        self.assertEqual(reg["status"], ["client transfer prohibited"])      # no hold in the status list…
        self.assertEqual(reg["nameservers"], ["ns1.verification-hold.suspended-domain.com",
                                              "ns2.verification-hold.suspended-domain.com"])   # …only in the names
        self.assertEqual((reg["registered"], reg["registrar_id"]), ("2026-12-09T13:17:41Z", "303"))
        flags, ver = rdap.findings("knesset.cloud", PANEL[0], reg, TODAY)
        self.assertEqual(kinds(flags), ["ns_mismatch", "suspended"])
        held = next(f for f in flags if f["kind"] == "suspended")
        self.assertEqual((held["level"], held["verification"]), ("bad", True))
        self.assertIn("PublicDomainRegistry", held["step"])
        self.assertIn("מייל האימות", held["step"])
        self.assertIn("R. Registrant", held["step"])
        self.assertIn("verification-hold", held["says"])
        # the owner, msg 8559: the record has NO hold in its status, so the sentence must not call it «held by the
        # registrar» — it names the registry's nameservers, which is what the record actually says
        self.assertNotIn("מושעה אצל הרשם", held["says"])
        self.assertEqual(held["hold_in"], "nameservers")
        mismatch = next(f for f in flags if f["kind"] == "ns_mismatch")
        self.assertEqual((mismatch["panel"], mismatch["level"]), (SITESDEPOT, "bad"))
        self.assertEqual(ver["state"], "held")

    def test_client_hold_in_the_status_list_is_a_hold(self):
        reg = rdap.summary(with_(ZOOZ, status=["client transfer prohibited", "client hold"]))
        flags, ver = rdap.findings("zoozcoin.com", PANEL[1], reg, TODAY)
        self.assertEqual(kinds(flags), ["suspended"])
        self.assertEqual((flags[0]["evidence"], flags[0]["verification"]), (["client hold"], False))
        self.assertIn("PDR Ltd.", flags[0]["step"])                 # not a mail to click: ask the registrar why
        self.assertEqual(ver["state"], "held")

    def test_server_hold_written_as_epp_says_it(self):
        flags, _ = rdap.findings("zoozcoin.com", PANEL[1], rdap.summary(with_(ZOOZ, status=["serverHold"])), TODAY)
        self.assertEqual(kinds(flags), ["suspended"])

    def test_a_nameserver_set_that_is_not_the_panels(self):
        flags, ver = rdap.findings("zoozcoin.com", {**PANEL[1], "nameservers": SITESDEPOT}, rdap.summary(ZOOZ), TODAY)
        self.assertEqual(kinds(flags), ["ns_mismatch"])
        self.assertEqual(flags[0]["level"], "warn")
        self.assertEqual(ver["state"], "window")

    def test_zoozcoin_today_inside_its_fifteen_days(self):
        # the panel's names in another order and case are the same set
        panel = {**PANEL[1], "nameservers": [n.upper() + "." for n in reversed(ZOOZ_NS)]}
        flags, ver = rdap.findings("zoozcoin.com", panel, rdap.summary(ZOOZ), TODAY)
        self.assertEqual(flags, [])
        self.assertEqual(ver, {"due": "2027-01-07T15:44:26Z", "remind_from": "2027-01-04T15:44:26Z", "state": "window"})

    def test_day_twelve_reminds_with_the_step(self):
        flags, ver = rdap.findings("zoozcoin.com", PANEL[1], rdap.summary(ZOOZ), at("2027-01-05T09:00:00"))
        self.assertEqual(kinds(flags), ["verify_due"])
        f = flags[0]
        self.assertEqual((f["level"], f["due"]), ("warn", "2027-01-07T15:44:26Z"))
        self.assertIn("07.01.2027", f["says"])
        self.assertIn("PublicDomainRegistry", f["step"])
        self.assertIn("R. Registrant", f["step"])
        self.assertIn("registrant-verified zoozcoin.com", f["then"])
        self.assertEqual(ver["state"], "remind")

    def test_the_last_day_not_yet_held_still_reminds(self):
        flags, _ = rdap.findings("zoozcoin.com", PANEL[1], rdap.summary(ZOOZ), at("2027-01-08T03:00:00"))
        self.assertEqual(kinds(flags), ["verify_due"])

    def test_past_the_deadline_with_no_hold_is_evidence(self):
        flags, ver = rdap.findings("zoozcoin.com", PANEL[1], rdap.summary(ZOOZ), at("2027-01-09T00:00:00"))
        self.assertEqual((flags, ver["state"]), ([], "passed"))

    def test_a_mark_stops_the_reminder_and_never_a_hold(self):
        mark = {"by": "the owner: clicked the mail", "at": "2027-01-05T10:00:00Z"}
        flags, ver = rdap.findings("zoozcoin.com", PANEL[1], rdap.summary(ZOOZ), at("2027-01-05T12:00:00"), mark)
        self.assertEqual((flags, ver["state"], ver["by"]), ([], "marked", "the owner: clicked the mail"))
        flags, ver = rdap.findings("knesset.cloud", PANEL[0], rdap.summary(KNESSET), TODAY, mark)
        self.assertIn("suspended", kinds(flags))
        self.assertEqual(ver["state"], "held")

    def test_no_nameservers_at_the_registry_is_flagged(self):
        reg = rdap.summary(with_(ZOOZ, nameservers=[], status=["inactive"]))
        flags, _ = rdap.findings("zoozcoin.com", PANEL[1], reg, TODAY, panel_at="2026-12-26T23:50:00Z")
        self.assertEqual(kinds(flags), ["ns_mismatch"])
        self.assertEqual((flags[0]["level"], flags[0]["registry"]), ("bad", []))
        self.assertIn("אין", flags[0]["says"])
        self.assertIn("26.12.2026", flags[0]["says"])               # the day the panel was read, said
        # an answer that leaves its nameservers out WITHOUT `inactive` tells nothing: no alarm
        quiet = rdap.summary(with_(ZOOZ, nameservers=[]))
        self.assertEqual(rdap.findings("zoozcoin.com", PANEL[1], quiet, TODAY)[0], [])

    def test_a_transfer_starts_the_fifteen_days_again(self):
        doc = with_(ZOOZ)
        doc["events"] = [{"eventAction": "registration", "eventDate": "2019-03-01T10:00:00Z"},
                         {"eventAction": "transfer", "eventDate": "2026-12-23T15:44:26Z"}]
        reg = rdap.summary(doc)
        self.assertEqual(reg["transferred"], "2026-12-23T15:44:26Z")
        flags, ver = rdap.findings("zoozcoin.com", PANEL[1], reg, at("2027-01-05T09:00:00"))
        self.assertEqual((kinds(flags), ver["due"]), (["verify_due"], "2027-01-07T15:44:26Z"))

    def test_a_cctld_is_never_reminded(self):
        self.assertFalse(rdap.is_gtld("examplex.co.il"))
        self.assertFalse(rdap.is_gtld("xn--4dbrk0ce"))
        self.assertTrue(rdap.is_gtld("knesset.cloud"))
        reg = rdap.summary(with_(ZOOZ, ldhName="examplex.co.il"))
        flags, ver = rdap.findings("examplex.co.il", {**PANEL[2], "nameservers": ZOOZ_NS}, reg, at("2027-01-05T09:00:00"))
        self.assertEqual((flags, ver), ([], {"state": "n/a"}))


class _Server(threading.Thread):
    """A nameserver on this machine: answers one kind of answer to every question, or nothing."""
    def __init__(self, flags, found=0, silent=False):
        super().__init__(daemon=True)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("127.0.0.1", 0))
        self.flags, self.found, self.silent, self.asked = flags, found, silent, []

    def run(self):
        while True:
            try:
                q, who = self.s.recvfrom(4096)
            except OSError:
                return
            self.asked.append(q)
            if not self.silent:
                self.s.sendto(q[:2] + struct.pack(">HHHHH", self.flags, 1, self.found, 0, 0) + q[12:], who)


class Zone(unittest.TestCase):
    def ask(self, *a, timeout=0.3, **kw):
        srv = _Server(*a, **kw)
        srv.start()
        real = socket.getaddrinfo
        rdap.socket.getaddrinfo = lambda *x, **k: [(2, 2, 17, "", srv.s.getsockname())]
        try:
            return _real_holds("digitaloffice.org.il", "ns1.sitesdepot.com", timeout), srv.asked
        finally:
            rdap.socket.getaddrinfo = real
            srv.s.close()

    def test_what_a_nameserver_says(self):
        held, asked = self.ask(0x8400, 1)                        # sitesdepot for digital-office.co.il, 2026-12-29
        self.assertTrue(held)
        self.assertIn(b"\x0ddigitaloffice\x03org\x02il\x00\x00\x06\x00\x01", asked[0])
        self.assertIs(self.ask(0x8005)[0], False)                # REFUSED: the same server for digitaloffice.org.il
        self.assertIs(self.ask(0x8403)[0], False)                # NXDOMAIN
        self.assertIs(self.ask(0x8000)[0], False)                # a referral: it is somebody else's
        self.assertIsNone(self.ask(0x8002)[0])                   # SERVFAIL says nothing
        self.assertIsNone(self.ask(0, silent=True, timeout=0.05)[0])

    def test_only_when_every_server_says_so(self):
        keep, said = rdap._holds, {}
        rdap._holds = lambda domain, server, timeout=2.0: said[server]
        try:
            for a, b, held in ((False, False, False), (False, None, None), (True, False, True), (None, None, None)):
                said.update(a=a, b=b)
                self.assertIs(rdap.zone_at("x.il", ["a", "b"])["held"], held)
            self.assertIsNone(rdap.zone_at("x.il", [])["held"])
        finally:
            rdap._holds = keep


class _Answer(io.BytesIO):
    def __init__(self, body, url):
        super().__init__(body)
        self._url = url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fetch(unittest.TestCase):
    """The registry is asked straight, found in IANA's bootstrap (testdata/rdap/iana-dns.json: the real file of
    2026-12-02, cut to the .org/.cloud/.com services); rdap.org only when no bootstrap can be read."""

    def setUp(self):
        for f in (rdap.BOOTSTRAP_FILE, rdap.BOOTSTRAP_FILE.with_suffix(".tmp")):
            try:
                f.unlink()
            except FileNotFoundError:
                pass
        rdap._BOOT.update(at=time.time(), table=rdap._table(IANA), tried=0.0)

    def tearDown(self):
        rdap.urllib.request.urlopen = _no_network
        rdap._BOOT.update(at=0.0, table=None, tried=0.0)

    def answer(self, fn):
        rdap.urllib.request.urlopen = fn

    def http_error(self, url, code, body=b""):
        def fn(req, timeout=None):
            raise urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(body))
        return fn

    def no_bootstrap(self):
        rdap._BOOT.update(at=0.0, table=None, tried=time.time())         # tried a moment ago, nothing kept

    def test_the_bootstrap_names_each_registry(self):
        table = rdap._table(IANA)
        self.assertEqual(rdap.base_for("knesset.cloud", table), "https://rdap.registry.cloud/rdap/")
        self.assertEqual(rdap.base_for("ZOOZCOIN.com.", table), "https://rdap.verisign.com/com/v1/")
        self.assertEqual(rdap.base_for("www.example.org", table), "https://rdap.publicinterestregistry.org/rdap/")
        self.assertIsNone(rdap.base_for("examplex.co.il", table))

    def test_a_tld_the_bootstrap_does_not_name_is_no_rdap_and_nothing_is_asked(self):
        self.assertEqual(rdap.fetch("examplex.co.il")["state"], "no_rdap")      # urlopen would have raised

    def test_a_good_answer_straight_from_the_registry(self):
        seen = {}

        def good(req, timeout=None):
            seen.update(url=req.full_url, accept=req.get_header("Accept"), timeout=timeout)
            return _Answer(json.dumps(KNESSET).encode(), req.full_url)
        self.answer(good)
        res = rdap.fetch("knesset.cloud")
        self.assertEqual((res["ok"], res["url"]), (True, "https://rdap.registry.cloud/rdap/domain/knesset.cloud"))
        self.assertEqual(res["rdap"]["ldhName"], "knesset.cloud")
        self.assertEqual(seen["url"], "https://rdap.registry.cloud/rdap/domain/knesset.cloud")
        self.assertIn("application/rdap+json", seen["accept"])
        self.assertEqual(seen["timeout"], rdap.TIMEOUT_S)

    def test_a_registrys_404_is_a_name_it_does_not_hold(self):
        self.answer(self.http_error("https://rdap.verisign.com/com/v1/domain/nope-x.com", 404, NO_SERVICE))
        self.assertEqual(rdap.fetch("nope-x.com")["state"], "not_found")

    def test_a_refused_connection_and_a_429_are_unreachable(self):
        def refused(req, timeout=None):
            raise urllib.error.URLError("connection refused")
        self.answer(refused)
        self.assertEqual(rdap.fetch("knesset.cloud")["state"], "unreachable")
        self.answer(self.http_error("https://rdap.registry.cloud/rdap/domain/knesset.cloud", 429))
        self.assertEqual(rdap.fetch("knesset.cloud"), {"ok": False, "state": "unreachable", "error": "HTTP 429"})

    def test_a_broken_answer_and_one_that_is_not_an_object_are_unreachable(self):
        def cut(req, timeout=None):
            raise http.client.IncompleteRead(b"{")
        self.answer(cut)
        self.assertEqual(rdap.fetch("knesset.cloud")["state"], "unreachable")
        self.answer(lambda req, timeout=None: _Answer(b'["not", "rdap"]', req.full_url))
        self.assertEqual(rdap.fetch("knesset.cloud")["error"], "the answer is not an RDAP object")

    def test_without_a_bootstrap_rdap_org_is_the_fallback(self):
        self.no_bootstrap()
        asked = []

        def org(req, timeout=None):
            asked.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 404, "x", {}, io.BytesIO(NO_SERVICE))
        self.answer(org)
        self.assertEqual(rdap.fetch("examplex.co.il")["state"], "no_rdap")
        self.assertEqual(asked, ["https://rdap.org/domain/examplex.co.il"])

    def test_the_bootstrap_is_read_once_kept_and_outlives_a_failed_read(self):
        rdap._BOOT.update(at=0.0, table=None, tried=0.0)
        asked = []

        def iana(req, timeout=None):
            asked.append(req.full_url)
            return _Answer(json.dumps(IANA).encode(), req.full_url)
        self.answer(iana)
        t0 = time.time()
        self.assertEqual(rdap.bootstrap(t0)["cloud"], "https://rdap.registry.cloud/rdap/")
        self.assertEqual(asked, ["https://data.iana.org/rdap/dns.json"])
        # a new process: the kept copy answers, nothing asked
        rdap._BOOT.update(at=0.0, table=None, tried=0.0)
        self.answer(_no_network)
        self.assertEqual(rdap.bootstrap(t0 + 3600)["com"], "https://rdap.verisign.com/com/v1/")
        # past a week the bootstrap is asked again; when IANA does not answer, the week-old copy still serves
        rdap._BOOT.update(at=0.0, table=None, tried=0.0)

        def away(req, timeout=None):
            raise urllib.error.URLError("no route")
        self.answer(away)
        self.assertEqual(rdap.bootstrap(t0 + 8 * 86400)["org"], "https://rdap.publicinterestregistry.org/rdap/")


class Round(unittest.TestCase):
    def setUp(self):
        self.said = []
        try:
            rdap.STATE_FILE.unlink()
        except FileNotFoundError:
            pass

    def publish(self, type_, title, data=None):
        self.said.append((type_, (data or {}).get("domain")))

    def types(self):
        out, self.said = [t for t, _ in self.said], []
        return out

    def test_once_then_a_day_later_then_cleared(self):
        out = rdap.check(PANEL, self.publish, TODAY, answers())
        self.assertEqual([(a["domain"], a["kind"]) for a in out["alerts"]],      # the hold first: it is the cause
                         [("knesset.cloud", "suspended"), ("knesset.cloud", "ns_mismatch")])
        self.assertEqual(sorted(self.types()), ["registry.ns_mismatch", "registry.suspended"])
        self.assertEqual(out["domains"]["examplex.co.il"]["registry"]["state"], "no_rdap")
        self.assertEqual(out["domains"]["zoozcoin.com"]["verification"]["state"], "window")
        # an hour later, on the panel's last list (the daily round's way): nothing new to say
        rdap.check(None, self.publish, TODAY + dt.timedelta(hours=1), answers())
        self.assertEqual(self.types(), [])
        # a day later, still held: said again, once
        rdap.check(None, self.publish, TODAY + dt.timedelta(hours=24), answers())
        self.assertEqual(sorted(self.types()), ["registry.ns_mismatch", "registry.suspended"])
        # the owner clicked: the registry answers with the panel's nameservers again
        out = rdap.check(None, self.publish, TODAY + dt.timedelta(hours=25),
                         answers(knesset_cloud=with_(KNESSET, nameservers=SITESDEPOT)))
        self.assertEqual(self.types(), ["registry.cleared", "registry.cleared"])
        self.assertEqual(out["alerts"], [])

    def test_a_domain_its_nameservers_do_not_hold_is_said_once_and_cleared(self):
        docs = answers(knesset_cloud=with_(KNESSET, nameservers=SITESDEPOT))
        keep, world = rdap.zone_at, {"held": False}
        rdap.zone_at = lambda name, servers: {"held": world["held"] if name == "examplex.co.il" else True, "servers": servers}
        try:
            out = rdap.check(PANEL, self.publish, TODAY, docs)   # a .il: its registry has no RDAP, and it is flagged
            self.assertEqual([(a["domain"], a["kind"], a["level"]) for a in out["alerts"]],
                             [("examplex.co.il", "no_zone", "warn")])
            self.assertEqual(self.types(), ["registry.no_zone"])
            rdap.check(None, self.publish, TODAY + dt.timedelta(hours=30), docs)
            self.assertEqual(self.types(), [])                   # a name not used yet: no daily alarm
            world["held"] = None                                 # nobody answered: it stays, stale, and nothing is said
            out = rdap.check(None, self.publish, TODAY + dt.timedelta(hours=54), docs)
            self.assertEqual([(a["kind"], a.get("stale")) for a in out["alerts"]], [("no_zone", True)])
            self.assertEqual(self.types(), [])
            world["held"] = True
            out = rdap.check(None, self.publish, TODAY + dt.timedelta(hours=78), docs)
            self.assertEqual((self.types(), out["alerts"]), (["registry.cleared"], []))
        finally:
            rdap.zone_at = keep

    def test_the_registrys_nameservers_are_the_ones_asked_and_a_hold_is_said_on_its_own(self):
        moved = answers(zoozcoin_com=with_(ZOOZ, nameservers=["a.elsewhere.example", "b.elsewhere.example"]))
        keep, asked = rdap.zone_at, {}

        def zone_at(name, servers):                              # the panel's old servers refuse; the new ones hold it
            asked[name] = servers
            return {"held": "a.elsewhere.example" in servers, "servers": servers}
        rdap.zone_at = zone_at
        try:
            out = rdap.check(PANEL, self.publish, TODAY, moved)
        finally:
            rdap.zone_at = keep
        self.assertEqual(asked["zoozcoin.com"], ["a.elsewhere.example", "b.elsewhere.example"])
        self.assertEqual(asked["examplex.co.il"], SITESDEPOT)       # no registry to ask: the panel's
        kinds_ = {n: [f["kind"] for f in r["findings"]] for n, r in out["domains"].items()}
        self.assertNotIn("no_zone", kinds_["zoozcoin.com"])
        self.assertEqual(kinds_["knesset.cloud"], ["suspended", "ns_mismatch"])
        self.assertEqual(kinds_["examplex.co.il"], ["no_zone"])

    def test_a_registry_that_did_not_answer_clears_nothing(self):
        rdap.check(PANEL, self.publish, TODAY, answers())
        self.types()
        out = rdap.check(None, self.publish, TODAY + dt.timedelta(hours=30), answers(knesset_cloud="unreachable"))
        self.assertEqual(self.types(), [])                       # neither cleared nor said again as if fresh
        self.assertEqual({a["kind"]: a.get("stale") for a in out["alerts"]}, {"suspended": True, "ns_mismatch": True})
        self.assertEqual(rdap.last()["domains"]["knesset.cloud"]["verification"]["state"], "held")

    def test_a_reminder_that_ends_in_a_hold_is_not_said_closed(self):
        day12 = at("2027-01-05T09:00:00")
        rdap.check(PANEL, self.publish, day12, answers())
        self.assertIn("registry.verify_due", self.types())
        held = with_(ZOOZ, nameservers=["ns1.verification-hold.suspended-domain.com",
                                        "ns2.verification-hold.suspended-domain.com"])
        rdap.check(None, self.publish, day12 + dt.timedelta(days=3), answers(zoozcoin_com=held))
        said = [s for s in self.said if s[1] == "zoozcoin.com"]
        self.assertEqual(sorted(t for t, _ in said), ["registry.ns_mismatch", "registry.suspended"])

    def test_one_registrys_fault_is_that_domains_and_the_round_is_kept(self):
        rdap.check(PANEL, self.publish, TODAY, answers())
        self.types()

        def fetcher(name):
            if name == "zoozcoin.com":
                raise http.client.BadStatusLine("garbage")
            if name == "knesset.cloud":
                return {"ok": True, "rdap": {"events": "not a list of events"}, "url": "x"}
            return answers()(name)
        out = rdap.check(None, self.publish, TODAY + dt.timedelta(hours=30), fetcher)
        self.assertEqual((out["ok"], out["domains"]["zoozcoin.com"]["registry"]["state"]), (True, "unreachable"))
        self.assertEqual(out["domains"]["knesset.cloud"]["registry"]["state"], "unreachable")
        self.assertEqual({a["kind"]: a.get("stale") for a in out["alerts"]}, {"suspended": True, "ns_mismatch": True})
        self.assertEqual(self.types(), [])
        self.assertEqual(rdap.load()["checked_at"], "2026-12-28T06:00:00Z")       # the round was kept

    def test_a_registry_changed_after_the_panels_read_is_said_once_until_a_read_confirms(self):
        rdap.check(PANEL, self.publish, TODAY, answers())
        self.types()
        moved = with_(ZOOZ, nameservers=SITESDEPOT)
        moved["events"] = [{"eventAction": "registration", "eventDate": "2026-12-23T15:44:26Z"},
                           {"eventAction": "last changed", "eventDate": "2026-12-27T12:00:00Z"}]
        out = rdap.check(None, self.publish, TODAY + dt.timedelta(hours=20), answers(zoozcoin_com=moved))
        f = next(a for a in out["alerts"] if a["domain"] == "zoozcoin.com")
        self.assertEqual((f["kind"], f["level"], f.get("unconfirmed")), ("ns_mismatch", "warn", True))
        self.assertIn("domain-internic domains", f["step"])
        self.assertIn(("registry.ns_mismatch", "zoozcoin.com"), self.said)
        self.said = []
        rdap.check(None, self.publish, TODAY + dt.timedelta(hours=45), answers(zoozcoin_com=moved))
        self.assertNotIn(("registry.ns_mismatch", "zoozcoin.com"), self.said)  # no daily alarm on an old panel read
        # a fresh read that still shows the old set confirms it: now it is an alarm, said as one
        out = rdap.check(PANEL, self.publish, TODAY + dt.timedelta(hours=46), answers(zoozcoin_com=moved))
        f = next(a for a in out["alerts"] if a["domain"] == "zoozcoin.com")
        self.assertNotIn("unconfirmed", f)
        self.assertIn(("registry.ns_mismatch", "zoozcoin.com"), self.said)

    def test_in_the_reminder_days_the_registry_is_read_every_two_hours(self):
        day12 = at("2027-01-05T09:00:00")
        rdap.check(PANEL, self.publish, day12, answers())
        self.assertFalse(rdap.due(86400, day12 + dt.timedelta(minutes=90)))
        self.assertTrue(rdap.due(86400, day12 + dt.timedelta(hours=2)))

    def test_the_daily_round_needs_the_panels_list_and_its_day(self):
        self.assertFalse(rdap.due(86400, TODAY))
        self.assertEqual(rdap.check(None, self.publish, TODAY, answers())["state"], "no_panel_list")
        rdap.check(PANEL, self.publish, TODAY, answers())
        self.assertFalse(rdap.due(86400, TODAY + dt.timedelta(hours=1)))
        self.assertTrue(rdap.due(86400, TODAY + dt.timedelta(hours=24)))

    def test_a_mark_ends_the_reminder_at_once(self):
        day12 = at("2027-01-05T09:00:00")
        rdap.check(PANEL, self.publish, day12, answers())
        self.assertIn(("registry.verify_due", "zoozcoin.com"), self.said)
        self.said = []
        res = rdap.mark_verified("ZOOZCOIN.com", "the owner: clicked PDR's mail", self.publish, day12)
        self.assertEqual((res["ok"], res["verification"]["state"]), (True, "marked"))
        self.assertEqual(self.said, [("registry.verified", "zoozcoin.com"), ("registry.cleared", "zoozcoin.com")])
        self.assertEqual([a["domain"] for a in rdap.last()["alerts"]], ["knesset.cloud", "knesset.cloud"])
        # and the next round keeps it
        rdap.check(None, self.publish, day12 + dt.timedelta(hours=2), answers())
        self.assertEqual(rdap.last()["domains"]["zoozcoin.com"]["verification"]["state"], "marked")
        self.assertEqual(rdap.mark_verified("zoozcoin.com", " ", self.publish)["state"], "invalid")
        # a name the panel does not list is refused, and nothing is said
        self.said = []
        self.assertEqual(rdap.mark_verified("zozcoin.com", "a typo", self.publish)["state"], "unknown_domain")
        self.assertEqual(self.said, [])

    def test_a_mark_while_the_registry_was_away_ends_the_reminder_it_left(self):
        day12 = at("2027-01-05T09:00:00")
        rdap.check(PANEL, self.publish, day12, answers())
        rdap.check(None, self.publish, day12 + dt.timedelta(hours=2), answers(zoozcoin_com="unreachable"))
        self.assertIn("verify_due", [a["kind"] for a in rdap.last()["alerts"] if a["domain"] == "zoozcoin.com"])
        res = rdap.mark_verified("zoozcoin.com", "the owner: clicked", self.publish, day12 + dt.timedelta(hours=3))
        self.assertEqual(res["verification"]["state"], "marked")
        self.assertEqual([a["domain"] for a in rdap.last()["alerts"]], ["knesset.cloud", "knesset.cloud"])
        self.assertEqual(rdap.brief()["verification"], [])           # no open window left, no two-hour cadence
        self.assertFalse(rdap.due(86400, day12 + dt.timedelta(hours=6)))

    def test_a_mark_before_any_panel_read_says_how(self):
        res = rdap.mark_verified("zoozcoin.com", "the owner: clicked", self.publish, TODAY)
        self.assertEqual(res["state"], "unknown_domain")
        self.assertIn("domain-internic domains", res["error"])

    def test_brief_names_flags_and_open_windows(self):
        rdap.check(PANEL, self.publish, TODAY, answers())
        b = rdap.brief()
        self.assertEqual([a["kind"] for a in b["alerts"]], ["suspended", "ns_mismatch"])
        self.assertEqual([(v["domain"], v["due"]) for v in b["verification"]], [("zoozcoin.com", "2027-01-07T15:44:26Z")])

    def test_the_panels_answer_carries_the_registry(self):
        res = rdap.attach({"ok": True, "domains": copy.deepcopy(PANEL), "count": 3}, self.publish,
                          now=TODAY, fetcher=answers())
        rows = {d["name"]: d for d in res["domains"]}
        self.assertEqual(kinds(rows["knesset.cloud"]["findings"]), ["ns_mismatch", "suspended"])
        self.assertEqual(rows["zoozcoin.com"]["verification"]["due"], "2027-01-07T15:44:26Z")
        self.assertEqual(rows["examplex.co.il"]["registry"]["state"], "no_rdap")
        self.assertEqual(len(res["registry"]["alerts"]), 2)
        self.assertEqual(res["count"], 3)
        # a registry fault never fails the panel's read: each domain says its registry did not answer
        broken = rdap.attach({"ok": True, "domains": copy.deepcopy(PANEL)}, self.publish,
                             now=TODAY + dt.timedelta(days=1), fetcher=lambda name: 1 / 0)
        self.assertTrue(broken["ok"])
        self.assertEqual({d["registry"]["state"] for d in broken["domains"]}, {"unreachable"})
        # and a fault of the round itself is said in `registry`, the panel's rows untouched
        real, rdap.load = rdap.load, lambda: 1 / 0
        try:
            worse = rdap.attach({"ok": True, "domains": copy.deepcopy(PANEL)}, self.publish, now=TODAY)
        finally:
            rdap.load = real
        self.assertEqual((worse["ok"], worse["registry"]["ok"], len(worse["domains"])), (True, False, 3))
        self.assertEqual(rdap.attach({"ok": False, "state": "needs_human_login"}, self.publish),
                         {"ok": False, "state": "needs_human_login"})


@unittest.skipIf(app is None, "fastapi is not here: run it in the app's image")
class App(unittest.TestCase):
    def setUp(self):
        try:
            rdap.STATE_FILE.unlink()
        except FileNotFoundError:
            pass
        self.said = []
        self._publish, self._read, self._fetch = app.FLOW.publish, portal.read_domains, rdap.fetch
        app.FLOW.publish = lambda t, title, data=None, link="": self.said.append((t, link))
        portal.read_domains = lambda p, endpoint=None: {"ok": True, "domains": copy.deepcopy(PANEL), "source": "portal"}
        rdap.fetch = answers()

    def tearDown(self):
        app.FLOW.publish, portal.read_domains, rdap.fetch = self._publish, self._read, self._fetch

    def test_domains_is_the_panel_and_the_registry(self):
        res = asyncio.run(app.api_domains())
        rows = {d["name"]: d for d in res["domains"]}
        self.assertIn("suspended", kinds(rows["knesset.cloud"]["findings"]))
        self.assertEqual(rows["knesset.cloud"]["nameservers"], SITESDEPOT)         # the panel's own, kept
        self.assertTrue(all(link == app.LINK for _, link in self.said))
        self.assertIn("registry.suspended", [t for t, _ in self.said])
        self.assertEqual(asyncio.run(app.api_registry())["alerts"][0]["kind"], "suspended")

    def _request(self, host, body):
        from starlette.requests import Request
        raw = json.dumps(body).encode()

        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}
        return Request({"type": "http", "method": "POST", "path": "/api/registry/verified", "headers": [],
                        "client": (host, 50000), "query_string": b""}, receive)

    def test_a_mark_is_taken_from_the_offices_shell_only(self):
        asyncio.run(app.api_domains())                           # the panel's list, so the name is known
        body = {"domain": "zoozcoin.com", "by": "someone: says so"}
        res = asyncio.run(app.api_registry_verified(self._request("172.18.0.9", body)))
        self.assertEqual(res["state"], "refused")
        self.assertNotIn("zoozcoin.com", rdap.load().get("verified") or {})
        res = asyncio.run(app.api_registry_verified(self._request("127.0.0.1", body)))
        self.assertEqual((res["ok"], res["mark"]["by"]), (True, "someone: says so"))


if __name__ == "__main__":
    unittest.main()
