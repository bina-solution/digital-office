"""test_search.py — «חיפוש» (DGO-4127), no network: the Hebrew «מסמכים» promises, the declarations, the reads, the
index and who sees what.

    python3 apps/search/test_search.py            (any Python whose SQLite has FTS5 — the app's alpine image has)

Asked here:
- Hebrew is matched as «מסמכים» matches it (DGO-2029's cases): a prefix letter, a final letter, niqqud and ״ make no
  difference; a query word matches the START of a word («מחיר» never finds «בחירה»); digits anywhere in a number;
  every word of the query must be there; a word of FTS5's syntax («OR», «NEAR», a quote) is a word, not syntax.
- A declaration is read with every problem named, the good sources of a file kept beside a bad one, and a source
  declared twice kept once.
- A read pages by offset or by cursor (with or without a size), a page at a time — one page in hand, never the whole
  source — sends the token from the environment (never from the file), follows no redirect, encodes a link's values,
  and refuses — with the reason — an answer that is not a list, a token that is not there, and an app that answers
  the same page whatever the offset. A token is never in a reason kept, published or logged.
- Digits are found anywhere, as «מסמכים»'s LIKE finds them: inside a word, one digit, a long number.
- The index replaces a source's rows with what it answered: the same row is left alone, a changed one is changed, a
  gone one removed — and an answer of half or less of 50 rows or more is refused and the rows kept; a smaller source
  may empty. A new folding refolds at once and writes every row again from its app at the next read.
- The keeper's read survives the index failing, its note of the failure too; /healthz says when the clock stopped.
- Who sees what: an `admins` record is never among a person's results, however many there are (the permission is
  part of the match, so the best 20 are the best 20 of what they may see), an `owner` record only its owner's; the
  operator and an admin see all. A source no app declares any more is forgotten with its rows.
- A result opened through the link's door names the tile as the other DGO's console does: `<module>.<this DGO>`.
- A query of more matches than RANK_CAP still answers, ranked among the newest.
- The server's door: the token and the loopback are the operator; anything else without a session is refused (401),
  /healthz and the screen's own files answer everyone; a person's reindex is refused unless an admin, an admin's sent
  from another site too; «//host/…» is a path; `limit` is a number and a query at most 200 characters; the index's
  size is the admins'.
- The CLI's header for one app (`--app`) says that app's count and every app's — never the total alone over one app's
  lines (DGO-4231).
"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "server"))
import core      # noqa: E402
import hebrew    # noqa: E402


def src(**kw):
    s = {"id": "files", "title": {"he": "קבצים"}, "url": "http://x/api/files", "items": "files",
         "fields": {"id": "{id}", "title": "{name}", "text": "{body}", "at": "{at}"},
         "link": {"module": "drive", "route": "open/{id}"}, "audience": "office"}
    s.update(kw)
    return core._source(kw.pop("app", "drive"), s)


def index_with(rows_by_source):
    idx = core.Index(":memory:")
    for s, records in rows_by_source:
        idx.replace(s, core.items_of(s, records))
    return idx


OPERATOR = core.Viewer(operator=True)
PERSON = core.Viewer("dana", admin=False)
ADMIN = core.Viewer("owner", admin=True)


class Hebrew(unittest.TestCase):
    def found(self, text, q):
        idx = index_with([(src(), [{"id": "1", "name": text}])])
        return bool(idx.search(q, OPERATOR)["results"])

    def test_the_promises_of_mismachim(self):
        self.assertTrue(self.found("חשבונית מס", "בחשבונית"))           # a prefix letter in the query
        self.assertTrue(self.found("בחשבונית מס", "חשבונית"))           # …and in the text
        self.assertTrue(self.found("חשבונות", "חשבון"))                  # the start of a word
        self.assertTrue(self.found("מע״מ לתשלום", "מעמ"))               # marks
        self.assertTrue(self.found("לחברת כהן", "חברת"))
        self.assertTrue(self.found("שָׁלוֹם", "שלום"))                      # niqqud
        self.assertTrue(self.found("ספרים", "ספרימ"))                    # a final letter
        self.assertFalse(self.found("בחירה", "מחיר"))                    # never the middle of a word
        self.assertTrue(self.found("חשבונית_כהן_2025.pdf", "כהן"))       # words are letters and digits
        self.assertTrue(self.found("מספר 2025000312", "00031"))          # digits anywhere in a number

    def test_every_word_must_be_there(self):
        self.assertTrue(self.found("פגישה עם לקוח", "לקוח פגישה"))
        self.assertFalse(self.found("פגישה עם ספק", "לקוח פגישה"))

    def test_fts_syntax_is_a_word(self):
        for q in ('OR', 'NEAR', '"', 'a OR b', 'x"y', '(ab'):
            core.Index(":memory:").search(q + " zz", OPERATOR)     # never an FTS5 syntax error
        self.assertTrue(self.found("this OR that", "or"))

    def test_digits_anywhere_as_mismachim(self):
        idx = index_with([(src(), [{"id": 1, "name": "חשבונית INV2025000312"}, {"id": 2, "name": "דוח ב2025"},
                                   {"id": 3, "name": "תעודה 1234567890123456789012345678901234"}])])
        found = lambda q: sorted(int(r["id"]) for r in idx.search(q, OPERATOR)["results"])   # noqa: E731
        self.assertEqual(found("000312"), [1])           # a number inside a word
        self.assertEqual(found("025"), [1, 2])
        self.assertEqual(found("דוח 5"), [2])            # one digit, as LIKE '%5%' finds it
        self.assertEqual(found("5678901234"), [3])       # past 24 digits too

    def test_query_forms_keep_four_letters(self):
        self.assertEqual(hebrew.query_forms("לחברת"), [["לחברת", "חברת"]])
        self.assertEqual(hebrew.query_forms("מחיר"), [["מחיר"]])
        self.assertEqual(hebrew.match_expr("—"), "")

    def test_a_query_costs_a_bounded_scan(self):
        # ten one-digit words took 3 s where one number took 2 ms (the second reader): a word said twice is one, at
        # most QUERY_WORDS words, and a one-character form is never «5»* (no prefix index of one): a digit is itself and
        # its ten two-character prefixes, a letter the word itself
        self.assertEqual(hebrew.match_expr("5 5 5"), "(" + " OR ".join(['"5"'] + [f'"5{d}"*' for d in range(10)]) + ")")
        self.assertEqual(len(hebrew.query_forms(" ".join(str(i) * 2 for i in range(1, 10)) + " אחת")),
                         hebrew.QUERY_WORDS)
        self.assertEqual(hebrew.match_expr("ב 12"), '("ב") AND ("12"*)')
        # ten single digits (a phone number typed with spaces): 13 s on the HP's index; two singles at most: 0.4 s
        self.assertEqual(hebrew.query_forms("0 5 2 1 2 3 קבלה"), [["0"], ["5"], ["קבלה"]])
        self.assertTrue(self.found("קבלה 2025", "5"))      # a digit still finds a number it ends: its tails are words
        self.assertTrue(self.found("קבלה 2025", "0"))      # …and one inside it


class Declarations(unittest.TestCase):
    def write(self, folder, name, doc):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)

    def test_problems_are_named_and_good_sources_kept(self):
        with tempfile.TemporaryDirectory() as d:
            good = {"id": "a", "url": "http://x/a", "fields": {"id": "{id}", "title": "{t}"}, "audience": "office"}
            self.write(d, "x.json", {"search": core.CONTRACT, "app": "x", "sources": [
                good, {"id": "b", "url": "http://x/b", "fields": {"id": "{id}", "title": "{t}"}},
                {"id": "c", "url": "ftp://x", "fields": {"id": "{id}", "title": "{t}"}, "audience": "office"}]})
            self.write(d, "y.json", {"search": "something.v9", "app": "y"})
            with open(os.path.join(d, "z.json"), "w") as f:
                f.write("{not json")
            self.write(d, "w.json", {"search": core.CONTRACT, "app": "x", "sources": [good]})
            sources, problems = core.declarations(d)
        self.assertEqual([s["key"] for s in sources], ["x/a"])
        text = " | ".join(problems)
        self.assertIn("`audience`", text)
        self.assertIn("`url`", text)
        self.assertIn("y.json", text)
        self.assertIn("z.json", text)
        self.assertIn("declared twice", text)

    def test_owner_audience_needs_its_field(self):
        with self.assertRaises(core.Bad):
            src(audience="owner")

    def test_every_real_declaration_of_this_tree_holds(self):
        import glob
        files = glob.glob(os.path.join(HERE, "..", "*", "search.json"))
        self.assertGreaterEqual(len(files), 5)
        for path in files:
            got, problems = core.read_declaration(path)
            self.assertEqual(problems, [], path)
            self.assertTrue(got, path)
            app = os.path.basename(os.path.dirname(path))
            self.assertEqual({s["app"] for s in got}, {app}, path)
            with open(os.path.join(os.path.dirname(path), "app.json"), encoding="utf-8") as f:
                manifest = json.load(f)
            vols = ((manifest.get("contributes") or {}).get("volumes") or {}).get("search") or []
            self.assertEqual(vols, [f"./apps/{app}/search.json:/sources/{app}.json:ro"], app)   # handed to the search
            env = ((manifest.get("contributes") or {}).get("env") or {}).get("search") or {}
            for s in got:
                need = (s["auth"] or {}).get("bearer") or (s["auth"] or {}).get("env")
                if need:
                    self.assertIn(need, env, f"{app}: its token is handed by contributes.env.search")


class Reading(unittest.TestCase):
    def test_offset_pages_until_a_short_one(self):
        pages = {0: [{"id": i} for i in range(3)], 3: [{"id": 3}]}
        seen = []

        def get(url, headers, timeout=60):
            seen.append(url)
            off = int(url.split("offset=")[1].split("&")[0])
            return {"files": pages.get(off, [])}
        s = src(page={"size": 3, "size_param": "limit", "offset_param": "offset"})
        self.assertEqual(len(core.fetch(s, {}, get)), 4)
        self.assertEqual(len(seen), 2)
        self.assertIn("limit=3", seen[0])

    def test_cursor_pages_while_named(self):
        def get(url, headers, timeout=60):
            if "cursor=" not in url:
                return {"data": [{"id": 1}], "nextCursor": "abc"}
            return {"data": [{"id": 2}], "nextCursor": None}
        s = src(items="data", page={"size": 1, "size_param": "limit", "cursor_param": "cursor", "next": "nextCursor"})
        self.assertEqual([r["id"] for r in core.fetch(s, {}, get)], [1, 2])

    def test_the_token_is_the_environments(self):
        got = {}

        def get(url, headers, timeout=60):
            got.update(headers)
            return {"files": []}
        core.fetch(src(auth={"bearer": "TOK"}), {"TOK": "s3cret"}, get)
        self.assertEqual(got["Authorization"], "Bearer s3cret")
        core.fetch(src(auth={"header": "X-Key", "env": "K"}), {"K": "k1"}, get)
        self.assertEqual(got["X-Key"], "k1")
        with self.assertRaisesRegex(RuntimeError, "no token: TOK"):
            core.fetch(src(auth={"bearer": "TOK"}), {}, get)

    def test_a_page_at_a_time(self):
        asked = []

        def get(url, headers, timeout=60):
            asked.append(url)
            off = int(url.split("offset=")[1].split("&")[0])
            return {"files": [{"id": off + i} for i in range(2 if off < 4 else 1)]}
        it = core.records(src(page={"size": 2, "size_param": "limit", "offset_param": "offset"}), {}, get)
        self.assertEqual(asked, [])                      # nothing is asked before it is read
        self.assertEqual(next(it)["id"], 0)
        self.assertEqual(len(asked), 1)                  # one page in hand, not the whole source
        self.assertEqual([r["id"] for r in it], [1, 2, 3, 4])

    def test_an_app_that_does_not_page_is_said(self):
        s = src(page={"size": 2, "size_param": "limit", "offset_param": "offset"})
        with self.assertRaisesRegex(RuntimeError, "same page twice"):
            core.fetch(s, {}, lambda u, h, t=60: {"files": [{"id": 1}, {"id": 2}]})

    def test_a_cursor_without_a_size(self):
        def get(url, headers, timeout=60):
            return {"data": [{"id": 2}], "next": None} if "c=" in url else {"data": [{"id": 1}], "next": "z"}
        s = src(items="data", page={"cursor_param": "c", "next": "next"})
        self.assertEqual([r["id"] for r in core.fetch(s, {}, get)], [1, 2])

    def test_a_redirect_is_not_followed(self):
        self.assertTrue(any(isinstance(h, core._NoRedirect) for h in core._OPENER.handlers))
        self.assertIsNone(core._NoRedirect().redirect_request(None, None, 302, "Found", {}, "http://elsewhere/"))

    def test_a_route_is_an_address(self):
        s = src(link={"module": "drive", "route": "open/{id}"})
        self.assertEqual(core.items_of(s, [{"id": "a#b?c d", "name": "x"}])["drive/files/a#b?c d"]["route"],
                         "open/a%23b%3Fc%20d")
        p = src(link={"module": "plane", "route": "{route}"})
        self.assertEqual(core.items_of(p, [{"id": "1", "name": "x", "route": "bina/browse/DGO-7/"}])
                         ["drive/files/1"]["route"], "bina/browse/DGO-7/")

    def test_an_answer_with_no_list_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "no list at `files`"):
            core.fetch(src(), {}, lambda u, h, t=60: {"error": "x"})

    def test_fields_and_times(self):
        s = src(fields={"id": "{id}", "title": "{name}", "text": "{roles} {meta.place}", "at": "{at}"})
        row = core.items_of(s, [{"id": "7", "name": "  כהן  ", "roles": ["supplier", "client"],
                                 "meta": {"place": "ת״א"}, "at": 1795123304}])["drive/files/7"]
        self.assertEqual((row["title"], row["body"]), ("כהן", "supplier client ת״א"))
        self.assertEqual(row["at"], "2026-11-19T21:21:44Z")
        self.assertEqual(core.when("2026-12-24 15:12"), "2026-12-24T15:12:00")
        self.assertEqual(core.when("1795123304000"), "2026-11-19T21:21:44Z")
        self.assertEqual(core.items_of(s, [{"id": "", "name": "x"}, {"id": "1", "name": ""}]), {})
        # one record's date out of range is its own empty date, never the whole source's failure (OverflowError)
        for odd in ("0001-01-01T00:00:00+02:00", "9999-12-31T23:00:00-05:00"):
            self.assertEqual(core.when(odd), "")
            self.assertEqual(len(core.items_of(s, [{"id": "1", "name": "א", "at": odd}])), 1)

    def test_a_window_of_days(self):
        from datetime import date
        self.assertEqual(core._window("http://c/api/events?from={days:-2}&to={days:+3}", date(2026, 12, 24)),
                         "http://c/api/events?from=2026-12-22&to=2026-12-27")


class Index(unittest.TestCase):
    def test_same_changed_gone(self):
        s = src()
        idx = core.Index(":memory:")
        first = idx.replace(s, core.items_of(s, [{"id": i, "name": f"קובץ {i}"} for i in range(5)]))
        self.assertEqual((first["added"], first["changed"], first["removed"]), (5, 0, 0))
        again = idx.replace(s, core.items_of(s, [{"id": i, "name": f"קובץ {i}" if i else "שונה"} for i in range(4)]))
        self.assertEqual((again["added"], again["changed"], again["removed"]), (0, 1, 1))
        self.assertTrue(idx.search("שונה", OPERATOR)["results"])
        self.assertEqual(idx.search("קובץ", OPERATOR)["total"], 3)

    def test_the_shrink_guard(self):
        s = src()
        idx = core.Index(":memory:")
        idx.replace(s, core.items_of(s, [{"id": i, "name": f"קובץ {i}"} for i in range(60)]))
        with self.assertRaisesRegex(RuntimeError, "kept as they were"):
            idx.replace(s, core.items_of(s, [{"id": i, "name": f"קובץ {i}"} for i in range(30)]))
        with self.assertRaisesRegex(RuntimeError, "kept as they were"):
            idx.replace(s, {})
        self.assertEqual(idx.count(), 60)
        self.assertEqual(idx.replace(s, {}, accept_shrink=True)["removed"], 60)

    def test_a_small_source_may_empty_partly(self):
        s = src()
        idx = core.Index(":memory:")
        idx.replace(s, core.items_of(s, [{"id": i, "name": f"קובץ {i}"} for i in range(10)]))
        self.assertEqual(idx.replace(s, core.items_of(s, [{"id": 1, "name": "קובץ 1"}]))["removed"], 9)
        self.assertEqual(idx.replace(s, {})["removed"], 1)    # «מסמכים»'s guard: under 50 rows, its last one goes too

    def test_a_new_folding_writes_every_row_again_from_its_app(self):
        with tempfile.TemporaryDirectory() as d:
            path, s = os.path.join(d, "s.sqlite"), src()
            idx = core.Index(path)
            idx.replace(s, core.items_of(s, [{"id": 1, "name": "חשבונית INV2025000312"}]))
            idx.db.execute("PRAGMA user_version=1")       # as an index folded by the first rule
            idx.db.commit()
            again = core.Index(path)
            self.assertIsNone(again.db.execute("SELECT digest FROM items").fetchone()[0])
            self.assertTrue(again.search("000312", OPERATOR)["results"])   # refolded at once, by the new rule
            got = again.replace(s, core.items_of(s, [{"id": 1, "name": "חשבונית INV2025000312"}]))
            self.assertEqual(got["changed"], 1)           # …and written again whole at the next read

    def test_who_sees_what(self):
        office = src()
        admins = src(id="events", audience="admins")
        owners = src(id="mine", audience="owner", fields={"id": "{id}", "title": "{name}", "owner": "{who}"})
        idx = index_with([(admins, [{"id": i, "name": f"פגישה סודית {i}"} for i in range(50)]),
                          (office, [{"id": 1, "name": "פגישה פתוחה"}]),
                          (owners, [{"id": 1, "name": "פגישה של דנה", "who": "dana"},
                                    {"id": 2, "name": "פגישה של יוסי", "who": "yossi"}])])
        mine = idx.search("פגישה", PERSON)
        self.assertEqual(sorted(r["title"] for r in mine["results"]), ["פגישה פתוחה", "פגישה של דנה"])
        self.assertEqual(mine["total"], 2)
        self.assertEqual(idx.search("פגישה", ADMIN, limit=100)["total"], 53)
        self.assertEqual(idx.search("פגישה", OPERATOR, limit=100)["total"], 53)
        self.assertEqual(idx.search("סודית", PERSON)["results"], [])
        self.assertEqual(idx.search("פגישה", ADMIN, app="drive")["total"], 53)    # all three are drive's sources here

    def test_forgotten_with_its_app(self):
        a, b = src(), src(id="other")
        idx = index_with([(a, [{"id": 1, "name": "אחד"}]), (b, [{"id": 1, "name": "שניים"}])])
        self.assertEqual(idx.forget_undeclared({"drive/files"}), 1)
        self.assertEqual(idx.search("שניים", OPERATOR)["results"], [])

    def test_more_matches_than_the_cap(self):
        s = src()
        idx = index_with([(s, [{"id": i, "name": f"שורה {i}"} for i in range(60)])])
        with mock.patch.object(core, "RANK_CAP", 10):
            got = idx.search("שורה", OPERATOR, limit=5)
        self.assertEqual(len(got["results"]), 5)
        self.assertEqual(got["total"], 60)

    def test_every_app_is_counted_on_its_own(self):
        first, second = src(app="drive"), src(app="calendar", id="events")
        idx = index_with([(first, [{"id": i, "name": f"שורה {i}"} for i in range(30)]),
                          (second, [{"id": i, "name": f"שורה {i}"} for i in range(5)])])
        with mock.patch.object(core, "COUNT_CAP", 10):
            got = idx.search("שורה", OPERATOR)
        self.assertEqual(got["by_app"], {"drive": 10, "calendar": 5})   # the later app is not crowded out
        self.assertEqual((got["capped"], got["total"]), (["drive"], 15))

    def test_snippet_is_around_the_word(self):
        body = "א" * 400 + " החשבונית של החודש " + "ב" * 400
        sn = core.snippet(body, hebrew.query_forms("חשבונית"))
        self.assertIn("החשבונית", sn)
        self.assertTrue(sn.startswith("…") and sn.endswith("…"))


class Links(unittest.TestCase):
    def test_at_home_and_through_the_door(self):
        self.assertEqual(core.link("drive", "open/1", PERSON, office="hp-laptop"), "#/m/drive/open/1")
        door = core.Viewer("owner@vps1", True, via_link=True)
        self.assertEqual(core.link("drive", "open/1", door, office="hp-laptop"), "#/m/drive.hp-laptop/open/1")
        self.assertEqual(core.link("my-docs", "", door, office="hp-laptop"), "#/m/my-docs.hp-laptop")
        self.assertEqual(core.link("", "x", door, office="hp-laptop"), "")


class Keeper(unittest.TestCase):
    def test_a_failure_keeps_the_rows_and_says_so_once(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "drive.json"), "w") as f:
                json.dump({"search": core.CONTRACT, "app": "drive", "sources": [
                    {"id": "files", "url": "http://x", "items": "files", "fields": {"id": "{id}", "title": "{n}"},
                     "audience": "office"}]}, f)
            told, answer = [], {"files": [{"id": 1, "n": "שלום"}]}

            def fetcher(s, env):
                if answer is None:
                    raise RuntimeError("drive is away")
                return answer["files"]
            k = core.Keeper(core.Index(":memory:"), d, env={}, fetcher=fetcher,
                            publish=lambda t, title, data=None: told.append(t))
            self.assertTrue(k.read(k.sources[0])["ok"])
            answer = None
            self.assertFalse(k.read(k.sources[0])["ok"])
            self.assertFalse(k.read(k.sources[0])["ok"])
            self.assertEqual(told, ["index.updated", "source.failed"])
            self.assertEqual(k.index.count(), 1)
            self.assertEqual(k.index.status()["drive/files"]["error"], "drive is away")
            # an event right after a read waits out the gap; one long after it is read `delay` from now
            k.soon("drive", delay=0)
            self.assertAlmostEqual(k.due["drive/files"], k.last["drive/files"] + core.SOON_GAP, places=3)
            k.last["drive/files"] -= 2 * core.SOON_GAP
            k.soon("drive", delay=0)
            self.assertLessEqual(k.due["drive/files"], __import__("time").monotonic())

    def test_a_token_is_never_in_the_reason(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "cal.json"), "w") as f:
                json.dump({"search": core.CONTRACT, "app": "calendar", "title": {"he": "יומן"}, "sources": [
                    {"id": "events", "url": "http://x", "items": "", "fields": {"id": "{id}", "title": "{n}"},
                     "audience": "admins", "auth": {"bearer": "TOK"}}]}, f)
            told = []

            def fetcher(s, env):
                raise ValueError("Invalid header value b'Bearer s3cret-token\\r'")
            k = core.Keeper(core.Index(":memory:"), d, env={"TOK": "s3cret-token\r"}, fetcher=fetcher,
                            publish=lambda t, title, data=None: told.append((title, data)))
            got = k.read(k.sources[0])
            self.assertNotIn("s3cret", got["error"])
            self.assertNotIn("s3cret", k.index.status()["calendar/events"]["error"])
            self.assertNotIn("s3cret", json.dumps(told, ensure_ascii=False))
            self.assertEqual(k.sources[0]["app_title"], {"he": "יומן", "en": "יומן"})

    def test_the_clock_outlives_a_broken_index(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "drive.json"), "w") as f:
                json.dump({"search": core.CONTRACT, "app": "drive", "sources": [
                    {"id": "files", "url": "http://x", "items": "files", "fields": {"id": "{id}", "title": "{n}"},
                     "audience": "office"}]}, f)
            k = core.Keeper(core.Index(":memory:"), d, env={}, fetcher=lambda s, e: [{"id": 1, "n": "א"}])
            broken = mock.Mock(side_effect=core.sqlite3.OperationalError("disk I/O error"))
            with mock.patch.object(k.index, "replace", broken), mock.patch.object(k.index, "note", broken):
                got = k.read(k.sources[0])               # the index fails, and its note of the failure fails too
            self.assertFalse(got["ok"])
            self.assertIn("was not written", got["error"])


class Door(unittest.TestCase):
    def setUp(self):
        import server
        self.server = server
        server.SERVICE = server.Service(db=":memory:", sources="/nonexistent", env={}, fetcher=lambda s, e: [])

    def ask(self, path, ip="10.0.0.9", headers=None, method="GET"):
        s = self.server
        h = s.Handler.__new__(s.Handler)
        h.path, h.command, h.client_address, h.wfile = path, method, (ip, 1), io.BytesIO()
        import email.message
        h.headers = email.message.Message()
        for k, v in (headers or {}).items():
            h.headers[k] = v
        sent = []
        h.send_response = lambda code: sent.append(code)
        h.send_header = lambda *a: None
        h.end_headers = lambda: None
        with mock.patch.object(s.LINK, "from_door", return_value=False):
            h._safe()
        body = h.wfile.getvalue()
        return sent[0], (json.loads(body) if body[:1] == b"{" else body)

    def test_healthz_is_everyones(self):
        self.assertEqual(self.ask("/healthz")[0], 200)

    def test_the_furniture_is_everyones_and_says_nothing_of_what_is_found(self):
        """What the search gives Sky City (world.py, DGO-4674): asked by a server that is nobody, once in some hours."""
        with mock.patch.object(self.server, "viewer_of", side_effect=AssertionError("nobody is asked who he is")):
            code, w = self.ask("/.well-known/world.json")
            self.assertEqual((code, w["schema"]), (200, "world.v1"))
            self.assertEqual(self.ask("/.well-known/world.json", method="POST")[0], 500)
        self.assertEqual({r["path"] for r in [*w["pieces"], *w["floor"]] if "path" in r}, {"/", "/sources"})
        self.assertEqual(len({r["i"] for r in w["floor"]}), len(w["floor"]))
        self.assertTrue(all(abs(r["x"]) <= 17 and abs(r["z"]) <= 11.6 for r in w["floor"]))

    def test_nobody_gets_nothing(self):
        code, body = self.ask("/api/search?q=שלום")
        self.assertEqual(code, 401)
        self.assertFalse(body["ok"])

    def test_loopback_and_token_are_the_operator(self):
        self.assertEqual(self.ask("/api/sources", ip="127.0.0.1")[1]["data"]["viewer"]["operator"], True)
        with mock.patch.object(self.server, "TOKEN", "t0k"):
            self.assertEqual(self.ask("/api/sources", headers={"Authorization": "Bearer t0k"})[0], 200)
            self.assertEqual(self.ask("/api/sources", headers={"Authorization": "Bearer nope"})[0], 401)

    def test_a_person_by_the_sign_in(self):
        with mock.patch.object(self.server.SIGNIN, "person", return_value=("dana", False)):
            code, body = self.ask("/api/search?q=שלום", headers={"Cookie": "dgo_session=x"})
            self.assertEqual(code, 200)
            self.assertEqual(body["op"], "query")
            code, body = self.ask("/api/reindex", headers={"Cookie": "dgo_session=x"}, method="POST")
            self.assertEqual(code, 403)

    def test_a_short_query_is_refused_in_words(self):
        code, body = self.ask("/api/search?q=א", ip="127.0.0.1")
        self.assertEqual(code, 400)
        self.assertIn("שתי אותיות", body["detail"])

    def test_every_screen_is_the_page(self):
        with mock.patch.object(self.server, "STATIC", os.path.join(HERE, "static")):
            for p in ("/", "/q/%D7%A9%D7%9C%D7%95%D7%9D", "/sources"):
                code, body = self.ask(p, ip="127.0.0.1")
                self.assertEqual(code, 200, p)
                self.assertIn(b"<main", body)
            self.assertEqual(self.ask("/static/../server/core.py", ip="127.0.0.1")[0], 404)
            self.assertEqual(self.ask("/static/app.css")[0], 200)      # the screen's own files before a sign-in
            code, body = self.ask("//evil.example/q/x", ip="127.0.0.1")   # a path, never another host
            self.assertEqual(code, 200)
            self.assertIn(b"<main", body)

    def test_numbers_are_numbers_and_a_query_is_words(self):
        self.assertEqual(self.ask("/api/search?q=שלום&limit=x", ip="127.0.0.1")[0], 400)
        self.assertEqual(self.ask("/api/search?q=" + "א" * 201, ip="127.0.0.1")[0], 400)

    def test_the_app_asked_for_is_named_with_nothing_found(self):
        self.server.SERVICE.keeper.sources = [core._source("n8n", {**src(), "id": "workflows",
                                                                   "title": {"he": "אוטומציות"}})]
        code, body = self.ask("/api/search?q=" + "שלום&app=n8n", ip="127.0.0.1")
        self.assertEqual((code, body["data"]["by_app"]), (200, {}))
        self.assertEqual(body["data"]["apps"]["n8n"]["he"], "אוטומציות")
        self.assertEqual(self.ask("/api/search?q=שלום&app=nope", ip="127.0.0.1")[1]["data"]["apps"], {})

    def test_a_reindex_sent_from_another_site_is_refused(self):
        with mock.patch.object(self.server.SIGNIN, "person", return_value=("owner", True)):
            cookie = {"Cookie": "dgo_session=x"}
            mine = {**cookie, "X-Requested-With": "fetch"}
            self.assertEqual(self.ask("/api/reindex", headers={**mine, "Sec-Fetch-Site": "same-site"},
                                      method="POST")[0], 403)
            self.assertEqual(self.ask("/api/reindex", headers={**mine, "Sec-Fetch-Site": "same-origin"},
                                      method="POST")[0], 200)
            # a form can send neither the header nor, from an older browser, any Sec-Fetch-Site (the second reader)
            self.assertEqual(self.ask("/api/reindex", headers=cookie, method="POST")[0], 403)
            self.assertEqual(self.ask("/api/reindex", headers={**cookie, "Sec-Fetch-Site": "same-origin"},
                                      method="POST")[0], 403)
        self.assertEqual(self.ask("/api/reindex", ip="127.0.0.1", method="POST")[0], 200)   # the CLI: no browser

    def test_the_index_size_is_the_admins(self):
        s = src()
        self.server.SERVICE.index.replace(s, core.items_of(s, [{"id": 1, "name": "אחד"}]))
        self.assertEqual(self.ask("/api/sources", ip="127.0.0.1")[1]["data"]["rows"], 1)
        with mock.patch.object(self.server.SIGNIN, "person", return_value=("dana", False)):
            self.assertEqual(self.ask("/api/sources", headers={"Cookie": "dgo_session=x"})[1]["data"]["rows"], 0)

    def test_an_owner_source_is_listed_never_counted_to_a_person(self):
        own = src(id="notes", audience="owner", fields={"id": "{id}", "title": "{name}", "owner": "{who}"})
        self.server.SERVICE.keeper.sources = [own]
        self.server.SERVICE.index.replace(own, core.items_of(own, [{"id": 1, "name": "א", "who": "dana"},
                                                                   {"id": 2, "name": "ב", "who": "yossi"}]))
        self.server.SERVICE.index.note(own, True, 0.1, counts={"rows": 2})
        with mock.patch.object(self.server.SIGNIN, "person", return_value=("dana", False)):
            got = self.ask("/api/sources", headers={"Cookie": "dgo_session=x"})[1]["data"]
        self.assertEqual([(s["source"], s["rows"], s["error"]) for s in got["sources"]], [("drive/notes", None, "")])
        self.assertEqual(got["rows"], 0)
        self.assertEqual(self.ask("/api/sources", ip="127.0.0.1")[1]["data"]["sources"][0]["rows"], 2)

    def test_health_says_the_clock_stopped(self):
        dead = mock.Mock()
        dead.is_alive.return_value = False
        self.server.SERVICE.clock = dead
        code, body = self.ask("/healthz")
        self.assertEqual((code, body["ok"]), (503, False))


class Cli(unittest.TestCase):
    ANSWER = {"q": "דוגמה", "took_ms": 33.0, "total": 308, "capped": [], "by_app": {"project-pln": 285, "drive": 7},
              "apps": {"project-pln": {"he": "ניהול פרויקטים"}, "drive": {"he": "קבצים"}, "n8n": {"he": "אוטומציות"}},
              "results": [{"app": "project-pln", "source_title": {"he": "משימות"}, "title": "EXU-2"}]}

    def said(self, *argv):
        import cli
        out = io.StringIO()
        with mock.patch.object(cli, "call", return_value=json.loads(json.dumps(self.ANSWER))), \
                mock.patch("sys.stdout", out):
            self.assertEqual(cli.main(["find", *argv]), 0)
        return out.getvalue().splitlines()[0]

    def test_one_app_says_its_own_count_and_everyones(self):
        # «308 נמצאו» over one app's lines read as "--app does not narrow" (DGO-4231): the header names the app's count
        self.assertTrue(self.said("דוגמה", "--app", "project-pln").startswith("«דוגמה» בניהול פרויקטים: 285 נמצאו"))
        self.assertIn("מתוך 308 בכל היישומים", self.said("דוגמה", "--app", "project-pln"))
        self.assertTrue(self.said("דוגמה", "--app", "n8n").startswith("«דוגמה» באוטומציות: 0 נמצאו"))
        self.assertTrue(self.said("דוגמה").startswith("«דוגמה»: 308 נמצאו"))

    def test_one_found_is_said_as_one(self):
        # G89's rule: «1 נמצאו» is the sentence that is wrong at exactly one value
        self.ANSWER = dict(Cli.ANSWER, by_app={"project-pln": 285, "drive": 1})
        self.assertTrue(self.said("דוגמה", "--app", "drive").startswith("«דוגמה» בקבצים: נמצאה אחת ("))
        self.ANSWER = dict(Cli.ANSWER, by_app={"drive": 1}, capped=["drive"])
        self.assertTrue(self.said("דוגמה", "--app", "drive").startswith("«דוגמה» בקבצים: 1+ נמצאו"))


if __name__ == "__main__":
    unittest.main()
