"""test_spans_search.py — what «חיפוש» reads of the work items (DGO-4127), no network.

    python3 apps/project-pln/test_spans_search.py

spans.py keeps every item of every project for the timeline; /search/items answers the search from THAT, never Plane
again. Asked here: it goes through the timeline's own pacing (`cached`) — before the first build it is NotReady, and a
failed build is not tried again inside the pause, however many times the search asks; after it, every kept item comes
with its key, title, the start of its description (the stripped text, else the HTML's words), its state's name, its
time and the console route of its key, in key order and a page at a time (offset, limit); `project=` keeps one project
and `skip=` leaves one out (tasks and meetings are two sources of one app); an archived item is not given; the route
answers 200 with the list to the search's container and 403 to any other address, this one's loopback too; a search
name that resolves to two containers is no reader at all.
"""
import importlib.util
import io
import json
import os
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


def load():
    spec = importlib.util.spec_from_file_location("spans_search_under_test", os.path.join(HERE, "spans.py"))
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, {"PLANE_WORKSPACE": "bina"}):
        spec.loader.exec_module(mod)
    return mod


def kept(mod):
    mod._identifiers.update({"p1": "DGO", "p2": "MEET"})
    mod._kept["p1"] = {"states": [{"id": "s1", "name": "בתהליך"}], "items": {
        "i1": {"id": "i1", "sequence_id": 7, "name": "יישום חיפוש", "description_stripped": "  אינדקס   אחד ",
               "state": "s1", "updated_at": "2026-12-24T10:00:00Z"},
        "i2": {"id": "i2", "sequence_id": 8, "name": "ישן", "archived_at": "2026-01-01", "state": "s1"},
        "i3": {"id": "i3", "sequence_id": 9, "name": "html", "description_html": "<p>שלום&nbsp;<b>עולם</b></p>",
               "state": "s9"},
        "i4": {"id": "i4", "sequence_id": 10, "name": "עשר", "state": "s1"}}}
    mod._kept["p2"] = {"states": [], "items": {"m1": {"id": "m1", "sequence_id": 1, "name": "פגישה עם לקוח"}}}
    mod._cache.update(at=1.0, tried=time.time(), took=1.0)      # a snapshot, and the pause after it holds


def ask(mod, path, peer):
    h = mod.Handler.__new__(mod.Handler)
    h.path, h.wfile, h.client_address, sent = path, io.BytesIO(), (peer, 5555), []
    h.send_response = lambda code: sent.append(code)
    h.send_header = lambda *a: None
    h.end_headers = lambda: None
    h.do_GET()
    return sent[0], json.loads(h.wfile.getvalue())


class Calendar(unittest.TestCase):
    """What «יומן» reads (DGO-4175): the items with a due date, to the calendar's container alone."""

    def test_the_items_with_a_due_date_and_only_those(self):
        mod = load()
        kept(mod)
        p = mod._kept["p1"]
        p["states"] = [{"id": "s1", "name": "בתהליך", "group": "started"}, {"id": "s2", "name": "בוצע", "group": "completed"},
                       {"id": "s3", "name": "בוטל", "group": "cancelled"}]
        p["items"]["i1"]["target_date"] = "2027-01-15"
        p["items"]["i2"]["target_date"] = "2027-01-15"                         # archived
        p["items"]["i3"].update(target_date="2027-01-10", state="s2")
        p["items"]["i4"].update(target_date="2027-01-11", state="s3")          # cancelled
        with mock.patch.object(mod, "search_peer", return_value=frozenset({"172.18.0.41"})) as peer:
            code, doc = ask(mod, "/.well-known/calendar.json", "172.18.0.41")
            peer.assert_called_with("calendar", mod._calendar_peer)
            self.assertEqual(ask(mod, "/.well-known/calendar.json", "127.0.0.1")[0], 403)
        self.assertEqual((code, doc["schema"], [e["title"] for e in doc["events"]]),
                         (200, "calendar.v1", ["✓ html", "יישום חיפוש"]))
        self.assertEqual(doc["events"][1], {"key": "DGO-7", "title": "יישום חיפוש", "start": "2027-01-15", "all_day": True,
                                            "path": "bina/browse/DGO-7/", "notes": "DGO-7 · בתהליך"})

    def test_not_read_yet_is_503_never_an_empty_calendar(self):
        mod = load()
        with mock.patch.object(mod, "build", return_value=None), \
                mock.patch.object(mod, "search_peer", return_value=frozenset({"172.18.0.41"})):
            self.assertEqual(ask(mod, "/.well-known/calendar.json", "172.18.0.41")[0], 503)

    def test_each_reader_has_an_address_of_its_own(self):
        mod = load()
        found = {"search": "172.18.0.40", "calendar": "172.18.0.41"}
        with mock.patch.object(mod.socket, "getaddrinfo", side_effect=lambda n, *a, **k: [(0, 0, 0, "", (found[n], 0))]):
            self.assertEqual(mod.search_peer(), frozenset({"172.18.0.40"}))
            self.assertEqual(mod.search_peer("calendar", mod._calendar_peer), frozenset({"172.18.0.41"}))


class SearchItems(unittest.TestCase):
    def test_the_timelines_pacing_one_build_and_none_in_the_pause(self):
        mod = load()
        with mock.patch.object(mod, "build", return_value=None) as build:   # Plane could not be read
            with self.assertRaises(mod.NotReady):
                mod.search_items()
            with self.assertRaises(mod.NotReady):
                mod.search_items()
        self.assertEqual(build.call_count, 1)            # the second ask is inside the pause: no second build

    def test_every_kept_item_with_its_key_text_state_and_route(self):
        mod = load()
        kept(mod)
        with mock.patch.object(mod, "build") as build:
            got = {r["ref"]: r for r in mod.search_items()}
        build.assert_not_called()
        self.assertEqual(sorted(got), ["DGO-10", "DGO-7", "DGO-9", "MEET-1"])   # the archived DGO-8 is not given
        self.assertEqual(got["DGO-7"], {"ref": "DGO-7", "project": "DGO", "title": "יישום חיפוש", "text": "אינדקס אחד",
                                        "state": "בתהליך", "at": "2026-12-24T10:00:00Z",
                                        "route": "bina/browse/DGO-7/"})
        self.assertEqual(got["DGO-9"]["text"], "שלום עולם")             # the HTML's words, its tags and entities gone
        self.assertEqual(got["DGO-9"]["state"], "")

    def test_one_project_or_all_but_one(self):
        mod = load()
        kept(mod)
        self.assertEqual([r["ref"] for r in mod.search_items(only="MEET")], ["MEET-1"])
        self.assertEqual([r["ref"] for r in mod.search_items(skip="MEET")], ["DGO-7", "DGO-9", "DGO-10"])

    def test_a_page_at_a_time_in_key_order(self):
        mod = load()
        kept(mod)
        self.assertEqual([r["ref"] for r in mod.search_items(skip="MEET", offset=0, limit=2)], ["DGO-7", "DGO-9"])
        self.assertEqual([r["ref"] for r in mod.search_items(skip="MEET", offset=2, limit=2)], ["DGO-10"])
        self.assertEqual(mod.search_items(skip="MEET", offset=3, limit=2), [])

    def test_the_route_answers_the_search_only(self):
        mod = load()
        kept(mod)
        with mock.patch.object(mod, "search_peer", return_value=frozenset({"172.18.0.40"})):
            code, body = ask(mod, "/search/items?project=MEET", "172.18.0.40")
            self.assertEqual((code, [r["ref"] for r in body["items"]]), (200, ["MEET-1"]))
            self.assertEqual(ask(mod, "/search/items?project=MEET", "127.0.0.1")[0], 403)
            code, body = ask(mod, "/search/items", "172.18.0.41")
            self.assertEqual(code, 403)
            self.assertNotIn("items", body)
            self.assertEqual(ask(mod, "/search/items?limit=x", "172.18.0.40")[0], 400)

    def test_a_name_of_two_containers_is_no_reader(self):
        mod = load()
        two = [(2, 1, 6, "", ("172.18.0.40", 0)), (2, 1, 6, "", ("172.18.0.99", 0))]
        with mock.patch.object(mod.socket, "getaddrinfo", return_value=two):
            self.assertEqual(mod.search_peer(), frozenset())
        mod._peer["at"] = 0.0
        with mock.patch.object(mod.socket, "getaddrinfo", return_value=two[:1]):
            self.assertEqual(mod.search_peer(), frozenset({"172.18.0.40"}))


if __name__ == "__main__":
    unittest.main()
