"""What the collector reads out of a feed, with no network.
    python3 apps/knesset-cloud/tests/test_collect.py"""
import gzip
import http.server
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'kc'))
import collect as c  # noqa: E402


class When(unittest.TestCase):
    """A post's hour, as each feed of the network writes it (all 78 were read on 2026-12-28, KNST-39)."""

    def says(self, written, utc):
        self.assertEqual(c.when(written).isoformat(), utc + '+00:00', written)

    def test_the_clock_of_israel(self):
        self.says('Mon, 28 Dec 2026 20:37:00 IST', '2026-12-28T18:37:00')
        self.says('Wed, 01 Jul 2026 20:37:00 IST', '2026-07-01T17:37:00')
        self.says('Wed, 01 Jul 2026 20:37:00 IDT', '2026-07-01T17:37:00')

    def test_an_hour_of_its_own_clock(self):
        self.says('2026/12/28 20:52:17', '2026-12-28T18:52:17')

    def test_every_other_zone_as_before(self):
        self.says('Mon, 28 Dec 2026 19:01:00 GMT', '2026-12-28T19:01:00')
        self.says('Mon, 28 Dec 2026 20:12:45 +0200', '2026-12-28T18:12:45')
        self.says('Thu, 24 Dec 2026 01:48:00 -0000', '2026-12-24T01:48:00')
        self.says('2026-12-28T16:30:50Z', '2026-12-28T16:30:50')

    def test_what_is_no_date(self):
        for x in (None, '', 'אתמול', '2026/13/01 10:00:00', '2026/12/28 25:00:00', '0000/00/00 00:00:00'):
            self.assertIsNone(c.when(x))


class Feed(unittest.TestCase):
    """A feed that is not quite right is read all the same (KNST-38); one that is broken still says so."""

    def test_a_prefix_nobody_said(self):
        body = ('<?xml version="1.0"?><rss version="2.0"><channel><item><title>כותרת</title><atom:link href="x"/>'
                '<media:content url="p.jpg" medium="image"/><x:y>1</x:y></item></channel></rss>').encode()
        item = c.tree(body).find('channel/item')
        self.assertEqual(item.findtext('title'), 'כותרת')
        self.assertEqual(item.find('m:content', c.NS).get('url'), 'p.jpg')

    def test_a_broken_feed_is_refused(self):
        for body in (b'<rss><channel>', b'not a feed', b''):
            with self.assertRaises(c.ET.ParseError):
                c.tree(body)

    def test_packed_though_not_asked(self):
        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                packed = self.path == '/packed'
                self.send_response(200)
                if packed:
                    self.send_header('Content-Encoding', 'gzip')
                self.end_headers()
                self.wfile.write(gzip.compress(b'<rss/>' * 100) if packed else b'<rss/>')

            def log_message(self, *a):
                pass
        site = http.server.HTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        at = f'http://127.0.0.1:{site.server_port}'
        self.assertEqual(c.get(at + '/packed'), b'<rss/>' * 100)
        self.assertEqual(c.get(at + '/packed', cap=60), b'<rss/>' * 10)
        self.assertEqual(c.get(at + '/plain'), b'<rss/>')


if __name__ == '__main__':
    unittest.main()
