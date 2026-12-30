"""techglob's own tests: the two checks an article must pass, the stories, the source reader, and the site's files
(structured data, the two sitemaps, the feed). Run: cd apps/techglob && python3 -m unittest test_techglob -v"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

os.environ.setdefault("TECHGLOB_DATA", tempfile.mkdtemp(prefix="techglob-test-"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pipeline  # noqa: E402
import render  # noqa: E402

SRC = ("Nvidia reported record quarterly revenue of 57 billion dollars on Wednesday, driven by demand for its "
       "Blackwell data center chips, and said it expects 65 billion dollars next quarter.")


def article(slug="2026-12-03-nvidia-record", hours_ago=1.0, section="hardware"):
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago)
    return {"slug": slug, "headline": "אנבידיה דיווחה על הכנסות שיא של 57 מיליארד דולר", "dek": "החברה צופה 65 מיליארד.",
            "body": ["לפי Reuters, ההכנסות הגיעו ל-57 מיליארד דולר.", "פסקה שנייה.", "פסקה שלישית."],
            "section": section, "tags": ["אנבידיה", "שבבים"], "published_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sources": [{"url": "https://example.com/a?x=1&y=2", "title": "Nvidia <record>", "source": "Reuters"},
                        {"url": "https://example.org/b", "title": "Blackwell", "source": "The Verge"}]}


class Checks(unittest.TestCase):
    def test_copied_finds_a_shared_run_of_eight_words(self):
        self.assertTrue(pipeline.copied("As reported, " + " ".join(SRC.split()[:9]), [SRC]))

    def test_copied_passes_own_words(self):
        self.assertEqual(pipeline.copied("החברה דיווחה על הכנסות שיא ברבעון, בזכות הביקוש לשבבים", [SRC]), "")

    def test_copied_ignores_case_and_punctuation(self):
        run = "NVIDIA REPORTED record quarterly revenue, of 57 billion dollars"
        self.assertTrue(pipeline.copied(run, [SRC]))

    def test_invented_number_is_caught(self):
        # the number, and its scale (58 billion is in no source either)
        self.assertEqual(pipeline.invented("ההכנסות הגיעו ל-58 מיליארד דולר", [SRC]), ["58", "58 b"])

    def test_numbers_from_the_source_pass(self):
        self.assertEqual(pipeline.invented("57 מיליארד עכשיו ו-65 מיליארד ברבעון הבא, שלושה מוצרים", [SRC]), [])

    def test_thousands_separator_is_the_same_number(self):
        self.assertEqual(pipeline.invented("1,200 עובדים", ["The company has 1200 employees."]), [])


class SecondReader(unittest.TestCase):
    """The second reader's findings (DGO-2820), each one pinned."""
    STORY = [{"url": "https://example.com/a", "title": "Nvidia posts record revenue of 57 billion dollars",
              "source": "x", "category": "hardware"}]

    def write_with(self, *answers):
        real = pipeline.ask
        it = iter(answers)

        def fake(_messages, timeout=180):
            a = next(it)
            if isinstance(a, Exception):
                raise a
            return a
        pipeline.ask = fake
        try:
            return pipeline.write(self.STORY, [SRC], set())
        finally:
            pipeline.ask = real

    def test_a_string_body_is_not_an_article(self):
        bad = {"headline": "כותרת", "dek": "תקציר", "body": SRC + " 999 dollars"}
        self.assertEqual(self.write_with(bad, bad), (None, "the writer's body is not a list of paragraphs"))

    def test_wrong_types_fail_the_attempt_not_the_run(self):
        bad = {"headline": ["x"], "dek": 5, "body": ["א" * 50] * 4, "slug": 123}
        art, why = self.write_with(bad, bad)
        self.assertIsNone(art)
        self.assertEqual(why, "the writer gave no full article")

    def test_a_writer_that_does_not_answer_stops_the_run(self):
        with self.assertRaises(pipeline.WriterDown):
            self.write_with(RuntimeError("no DEEPSEEK_API_KEY"))

    def test_a_copied_title_is_copied_text(self):
        para = "פסקה עברית ארוכה דיה כדי לעבור את מגבלת האורך של ארבעים תווים."
        a = {"headline": "Nvidia posts record revenue of 57 billion dollars", "dek": "תקציר.", "body": [para] * 4}
        self.assertTrue(self.write_with(a, a)[1].startswith("copied"))

    def test_the_wrong_scale_is_invented(self):
        self.assertEqual(pipeline.invented("ההכנסות: 57 מיליון דולר", [SRC]), ["57 m"])
        self.assertEqual(pipeline.invented("ההכנסות: 57 מיליארד דולר", [SRC]), [])

    def test_a_small_number_with_a_unit_is_a_figure(self):
        self.assertEqual(pipeline.invented("הצמיחה הגיעה ל-9 מיליארד", [SRC]), ["9", "9 b"])
        self.assertEqual(pipeline.invented("שלוש חברות ו-3 מוצרים", [SRC]), [])

    def test_a_hebrew_number_word_needs_a_source(self):
        self.assertEqual(pipeline.invented("עלייה בשלושים אחוז", [SRC]), ["שלושים"])

    def test_internal_addresses_are_never_read(self):
        for u in ("http://computers:8977/api", "http://127.0.0.1/x", "http://10.0.0.5/x", "file://localhost/etc/passwd",
                  "http://169.254.169.254/latest"):
            self.assertTrue(pipeline.public_web(u), u)
            self.assertFalse(pipeline.read(u)["ok"], u)

    def test_a_page_not_about_its_headline_is_not_read(self):
        self.assertFalse(pipeline.about("We use cookies to improve your experience on this site " * 20,
                                        "OpenAI launches GPT-6 model for developers"))
        self.assertTrue(pipeline.about(SRC, "Nvidia record quarterly revenue Blackwell"))

    def test_jsonld_cannot_swallow_the_page(self):
        a = article("2026-12-03-x")
        a["dek"] = "<!--<script x"
        page = render.site([a], "https://t.example", og=b"png")["news/2026-12-03-x.html"].decode()
        ld = re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)
        self.assertTrue(ld and all("<" not in x for x in ld))
        self.assertEqual(json.loads(ld[0])["description"], "<!--<script x")

    def test_control_characters_are_cleaned(self):
        self.assertEqual(pipeline._clean("a\x0bb\x00"), "ab")

    def test_a_new_article_changes_no_older_page(self):
        old = article("2026-12-01-old", hours_ago=30)
        before = render.site([old], "https://t.example", og=b"p")
        after = render.site([old, article("2026-12-03-new", hours_ago=1)], "https://t.example", og=b"p")
        self.assertEqual(before["news/2026-12-01-old.html"], after["news/2026-12-01-old.html"])


class Stories(unittest.TestCase):
    def test_same_story_from_two_sources_is_one(self):
        its = [{"url": "u1", "title": "OpenAI launches GPT-6 model for developers", "source": "a", "found_at": "2"},
               {"url": "u2", "title": "OpenAI GPT-6 model launches today for developers", "source": "b", "found_at": "1"},
               {"url": "u3", "title": "Samsung shows a foldable phone", "source": "a", "found_at": "3"}]
        groups = pipeline.stories(its, set())
        self.assertEqual(len(groups[0]), 2)
        self.assertEqual(len(groups), 2)

    def test_used_urls_are_left_out(self):
        its = [{"url": "u1", "title": "x y z", "source": "a", "found_at": "1"}]
        self.assertEqual(pipeline.stories(its, {"u1"}), [])


class Reader(unittest.TestCase):
    def test_paragraphs_without_menus(self):
        p = pipeline._Text()
        p.feed("<html><head><meta property='og:title' content='T'></head><body><nav><p>Home menu link that is long "
               "enough to count as text</p></nav><article><p>" + SRC + "</p><p>short</p></article>"
               "<footer><p>Copyright footer text that is long enough to count</p></footer></body></html>")
        self.assertEqual(p.paras, [SRC])
        self.assertEqual(p.meta["og:title"], "T")


class Site(unittest.TestCase):
    BASE = "https://techglob.example"

    def setUp(self):
        self.files = render.site([article(), article("2026-12-01-old", hours_ago=80, section="ai")], self.BASE,
                                 verify="CODE", og=b"png")

    def ld(self, path):
        html_ = self.files[path].decode()
        return [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html_, re.S)]

    def test_every_page_is_there(self):
        for p in ("index.html", "about.html", "archive.html", "404.html", "sitemap.xml", "news-sitemap.xml", "rss.xml",
                  "robots.txt", "favicon.svg", "favicon.ico", "assets/style.css", "assets/logo.svg", "assets/og.png",
                  "news/2026-12-03-nvidia-record.html", "section/hardware.html", "section/ai.html"):
            self.assertIn(p, self.files)

    def test_article_has_newsarticle_with_every_source(self):
        ld = self.ld("news/2026-12-03-nvidia-record.html")
        na = [x for x in ld if x["@type"] == "NewsArticle"][0]
        self.assertEqual([s["url"] for s in na["isBasedOn"]], ["https://example.com/a?x=1&y=2", "https://example.org/b"])
        self.assertTrue(na["datePublished"].endswith(("+02:00", "+03:00")))
        self.assertEqual(na["inLanguage"], "he")
        self.assertIn("BreadcrumbList", [x["@type"] for x in ld])

    def test_article_links_every_source_in_the_page(self):
        page = self.files["news/2026-12-03-nvidia-record.html"].decode()
        self.assertIn('href="https://example.com/a?x=1&amp;y=2"', page)
        self.assertIn('href="https://example.org/b"', page)
        self.assertIn("Nvidia &lt;record&gt;", page)

    def test_a_script_link_from_a_source_never_becomes_a_link(self):
        a = article("2026-12-03-x")
        a["sources"] = [{"url": "javascript:alert(1)", "title": "t", "source": "s"}]
        page = render.site([a], self.BASE, og=b"png")["news/2026-12-03-x.html"].decode()
        self.assertNotIn("javascript:", page)

    def test_home_is_rtl_hebrew_with_the_verification_code(self):
        page = self.files["index.html"].decode()
        self.assertIn('<html lang="he" dir="rtl">', page)
        self.assertIn('<meta name="google-site-verification" content="CODE">', page)
        self.assertIn('<link rel="canonical" href="https://techglob.example/">', page)

    def test_sitemaps_parse_and_news_holds_only_two_days(self):
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "n": "http://www.google.com/schemas/sitemap-news/0.9"}
        locs = [x.text for x in ET.fromstring(self.files["sitemap.xml"]).findall("s:url/s:loc", ns)]
        self.assertIn(self.BASE + "/news/2026-12-01-old.html", locs)
        news = ET.fromstring(self.files["news-sitemap.xml"])
        self.assertEqual([x.text for x in news.findall("s:url/s:loc", ns)],
                         [self.BASE + "/news/2026-12-03-nvidia-record.html"])
        self.assertEqual(news.find("s:url/n:news/n:publication/n:language", ns).text, "he")
        ET.fromstring(self.files["rss.xml"])

    def test_robots_names_both_sitemaps(self):
        r = self.files["robots.txt"].decode()
        self.assertIn("Sitemap: https://techglob.example/sitemap.xml", r)
        self.assertIn("Sitemap: https://techglob.example/news-sitemap.xml", r)

    def test_colours_are_the_palettes(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "platform-base", "bina-ui", "theme-tokens.css"),
                  encoding="utf-8") as fh:
            palette = fh.read().lower()
        for c in set(re.findall(r"#[0-9a-f]{6}", self.files["assets/style.css"].decode().lower())):
            self.assertIn(c if c != "#ffffff" else "#fff", palette, c)


class Image(unittest.TestCase):
    def test_og_png_is_a_png_of_1200_by_630(self):
        data = render.og_png(120, 63)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(int.from_bytes(data[16:20], "big"), 120)


class Floor(unittest.TestCase):
    def test_the_last_run_tops_up_to_ten(self):
        import server
        server.RUN_TIMES, server.PER_RUN, server.DAILY_MIN = ["06:30", "15:30", "20:30"], 6, 10
        real = server.today_count
        try:
            # the afternoon catches up a morning that wrote nothing; the evening writes only what is missing
            for today, want in ((0, [6, 10, 10]), (3, [6, 7, 7]), (10, [6, 6, 0]), (12, [6, 6, 0])):
                server.today_count = lambda n=today: n
                self.assertEqual([server.wanted(s) for s in range(3)], want, today)
        finally:
            server.today_count = real


class Clock(unittest.TestCase):
    def test_israel_winter_and_summer(self):
        w = render.israel(dt.datetime(2026, 12, 3, 10, tzinfo=dt.timezone.utc))
        s = render.israel(dt.datetime(2026, 7, 3, 10, tzinfo=dt.timezone.utc))
        self.assertEqual((w.hour, s.hour), (12, 13))


if __name__ == "__main__":
    unittest.main()
