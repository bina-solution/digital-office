"""The network's floor in Sky City: what stands on it, and who is not named there.
    python3 apps/knesset-cloud/tests/test_floor.py"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = tempfile.TemporaryDirectory()
os.environ['KC_DATA'] = STORE.name
sys.path.insert(0, ROOT)
import server  # noqa: E402
from kc import floor  # noqa: E402

LIST = [{'id': 'news-12', 'name': 'הארץ', 'sources': ['rss:haaretz']}, {'id': 'torah-19', 'name': 'לקוח לדוגמה', 'sources': ['rss:kol']}, {'id': 'journalists-02', 'name': 'עמית סגל', 'sources': ['tg:segal']}]


class Floor(unittest.TestCase):
    def test_every_hall_has_its_screen_and_every_own_thing_its_shape(self):
        d = floor.world(LIST)
        self.assertEqual(len({r['i'] for r in d['floor']}), len(d['floor']), 'two things of one name')
        paths = {r.get('path') for r in d['floor']}
        for k in floor.HALLS:
            self.assertIn(f'/#/m/{k}', paths)
        own = {s['id'] for s in d['shapes']}
        self.assertTrue(all(i.startswith('knesset-cloud-') for i in own))
        self.assertLessEqual({r['p'] for r in d['floor'] if r['p'].startswith('knesset-cloud')}, own)
        for r in d['floor']:
            self.assertTrue(abs(r['x']) <= 17 and abs(r['z']) <= 11.6, r)

    def test_a_paper_and_a_station_are_there_when_the_network_has_them_and_a_person_never(self):
        at = {r['text']: r['path'] for r in floor.world(LIST)['floor'] if r.get('text') and r.get('path')}
        self.assertEqual(at, {'הארץ': '/#/p/news-12', 'לקוח לדוגמה': '/#/p/torah-19'})
        self.assertNotIn('סגל', json.dumps(floor.world(LIST), ensure_ascii=False))
        self.assertFalse([r for r in floor.world([])['floor'] if '/#/p/' in r.get('path', '')])

    def test_the_server_gives_it_without_whoever_was_removed(self):
        os.makedirs(os.path.join(STORE.name, 'accounts'), exist_ok=True)
        with open(os.path.join(STORE.name, 'accounts', 'index.json'), 'w', encoding='utf-8') as f:
            json.dump(LIST, f, ensure_ascii=False)
        s = server.ThreadingHTTPServer(('127.0.0.1', 0), next(v for v in vars(server).values() if isinstance(v, type) and issubclass(v, server.BaseHTTPRequestHandler) and v is not server.BaseHTTPRequestHandler))
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        ask = lambda: [r['text'] for r in json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f'http://127.0.0.1:{s.server_port}{floor.WELL_KNOWN}', timeout=10).read())['floor'] if r.get('text') and r.get('path')]
        self.assertEqual(sorted(ask()), ['הארץ', 'לקוח לדוגמה'])
        real = server.removals
        self.addCleanup(setattr, server, 'removals', real)
        server.removals = lambda: [({'rss:haaretz'}, 'הארץ')]
        self.assertEqual(ask(), ['לקוח לדוגמה'])


if __name__ == '__main__':
    unittest.main()
