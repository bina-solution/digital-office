"""The search of ענן הכנסת (DGO-4471), with no network: its own index, the web behind it, and what it learns to want.
    python3 apps/knesset-cloud/tests/test_search.py"""
import contextlib
import fcntl
import gzip
import http.client
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'kc'))
import search as s  # noqa: E402

NOW = int(time.time())


def doc(n, title, snippet='', kind='news', at=NOW, owner=''):
    return {'url': f'https://x.test/{n}', 'title': title, 'snippet': snippet, 'source': 'מקור', 'kind': kind, 'owner': owner, 'at': at}


class Search(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        s.HOME, s.music.HOME = os.path.join(self.dir.name, 's'), os.path.join(self.dir.name, 'm')
        self.real, self.asked, self.pages = (s.get, s.time.sleep), [], {}
        self.site = lambda *ids: self.pages.update({'/api/accounts': [{'id': i, 'name': i} for i in ids]})
        s.get, s.time.sleep = self.get, lambda _: None
        self.c = s.db()

    def tearDown(self):
        s.get, s.time.sleep = self.real
        self.c.close()
        self.dir.cleanup()

    def get(self, url, timeout=0):
        self.asked.append(url)
        for part, answer in self.pages.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise OSError('no such page in this test: ' + url)

    def on_web(self, *titles):
        self.pages['/search?'] = {'results': [{'url': f'https://web.test/{i}', 'title': t, 'content': ''} for i, t in enumerate(titles)]}

    def test_own_is_enough(self):
        """כשיש באינדקס מספיק, הרשת לא נשאלת, ומילה נמצאת גם עם אותיות השימוש שלפניה"""
        s.keep(self.c, [doc(i, f'דיון {i} בגיוס') for i in range(5)])
        s.keep(self.c, [doc('again', 'דיון 1 בגיוס')])
        got = s.find('גיוס', 2, c=self.c)
        self.assertEqual((got['own'], got['asked_web'], self.asked, len(got['results'])), (5, False, [], 2))

    def test_missing_goes_to_the_web_and_is_kept(self):
        """מושג שאין באינדקס נענה מהרשת, נשמר, נרשם להרחבה, ובפעם הבאה כבר נמצא בפנים"""
        self.on_web('מחשוב קוונטי למתחילים', 'מחשוב קוונטי')
        self.assertEqual(s.find('מחשוב קוונטי', c=self.c)['results'][0]['kind'], 'web')
        s.find('קוונטי מחשוב', c=self.c)
        self.assertEqual(s.find('מחשוב קוונטי', c=self.c)['own'], 2)
        self.assertEqual([tuple(r) for r in self.c.execute('SELECT said, n FROM wanted')], [('מחשוב קוונטי', 3)])

    def test_yesterdays_page_is_asked_again(self):
        """דף רשת שנשמר אתמול לא עוצר שאלה חדשה לרשת, ועומד אחרי מה שהיא נתנה"""
        s.keep(self.c, [doc(i, f'שער הדולר היום {i}', kind='web', at=NOW - 86400) for i in range(6)])
        self.on_web('שער הדולר היום')
        got = s.find('שער הדולר היום', c=self.c)
        self.assertEqual((got['asked_web'], got['results'][0]['url'], len(got['results'])), (True, 'https://web.test/0', 7))

    def test_web_is_down(self):
        """הרשת לא עונה: מה שיש נמסר, והסיבה נאמרת"""
        s.keep(self.c, [doc(1, 'תקציב המדינה')])
        self.pages['/search?'] = OSError('timed out')
        got = s.find('תקציב', c=self.c)
        self.assertEqual((len(got['results']), got['web_error']), (1, 'OSError: timed out'))
        self.assertEqual(self.c.execute('SELECT read_at FROM wanted').fetchone()[0], 0)

    def test_newer_first(self):
        """בין שתי כתבות דומות החדשה קודמת, וכותרת קודמת לגוף"""
        s.keep(self.c, [doc('old', 'מלחמה בצפון', at=NOW - 90 * 86400), doc('new', 'מלחמה בדרום'), doc('body', 'משהו אחר', 'מלחמה')])
        self.assertEqual([r['url'][-3:] for r in s.own(self.c, 'מלחמה', 9)], ['new', 'old', 'ody'])

    def feed(self, build, *posts, size=2):
        """The site's feed as it is served: pages, each with its build and where the next one starts."""
        self.pages = {k: v for k, v in self.pages.items() if 'feed' not in k}
        rows = [{'u': f'https://t.me/{who}/{n}', 'p': who, 'tx': text, 't': NOW} for who, n, text in posts]
        for at in range(0, max(len(rows), 1), size):
            more = at + size < len(rows)
            self.pages[f'/api/feed?n=500&skip={at}' if at else '/api/feed?n=500'] = {
                'posts': rows[at:at + size], 'build': build, 'more': more, 'next': {'skip': at + size} if more else None}
        self.pages = dict(sorted(self.pages.items(), key=lambda p: -len(p[0])))     # the test's lookup takes the first that fits

    def test_posts_are_read_when_the_site_was_built_again(self):
        """הזרם נקרא עמוד אחר עמוד; כל עוד האתר לא נבנה מחדש הוא רק נשאל; פרסום שירד ממנו יורד גם מכאן"""
        self.site('a', 'b')
        self.feed('one', *[(w, n, f'פרסום {n} של {w}') for w in 'ab' for n in range(3)])
        s.posts(self.c, False)
        self.assertEqual((len(self.asked), self.c.execute('SELECT count(*) FROM docs').fetchone()[0]), (4, 6))
        s.posts(self.c, False)
        self.assertEqual(len(self.asked), 6)                        # who is there, and which build: no page after them
        self.feed('two', ('a', 0, 'פרסום 0 של a'), ('b', 9, 'חדש'))
        s.posts(self.c, False)
        self.assertEqual({r['url'] for r in self.c.execute('SELECT url FROM docs')}, {'https://t.me/a/0', 'https://t.me/b/9'})
        self.assertEqual(self.c.execute('SELECT count(*) FROM words').fetchone()[0], 2)

    def test_back_in_the_same_build(self):
        """חשבון שנעלם מהרשימה לרגע וחזר, בלי שהאתר נבנה מחדש, חוזר עם הפרסומים שלו"""
        self.site('a', 'b')
        self.feed('one', ('a', 1, 'פרסום של א'), ('b', 1, 'פרסום של ב'))
        s.posts(self.c, False)
        self.site('b')
        s.settle(self.c, s.who())
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 1)
        self.site('a', 'b')
        s.posts(self.c, False)
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 2)

    def test_built_again_in_the_middle(self):
        """אתר שנבנה מחדש באמצע הקריאה: שום פרסום לא נחשב שירד, והקריאה הבאה מתחילה מההתחלה"""
        self.site('a')
        self.feed('one', *[('a', n, f'פרסום {n}') for n in range(4)])
        s.posts(self.c, False)
        self.feed('two', *[('a', n, f'פרסום {n}') for n in range(4)])
        self.pages['/api/feed?n=500&skip=2']['build'] = 'three'
        self.assertRaises(OSError, s.posts, self.c, False)
        self.c.rollback()
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 4)
        self.feed('two', *[('a', n, f'פרסום {n}') for n in range(5)])
        s.posts(self.c, False)
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 5)

    def during(self, part, act):
        """`act` happens in another process while the page that holds `part` is being asked for."""
        def get(url, timeout=0):
            if part in url and not done:
                done.append(1)
                other = s.db()
                act(other)
                other.commit()
                other.close()
            return self.get(url, timeout)
        done, s.get = [], get

    def test_removed_while_the_feed_is_read(self):
        """מי שהוסר באמצע הקריאה לא נכתב חזרה, ומי שחזר באמצע נקרא שוב"""
        self.site('a', 'b')
        self.feed('one', ('b', 1, 'של ב'), ('a', 1, 'של א'))
        self.during('/api/feed', lambda c: s.settle(c, {'b': {'id': 'b', 'name': 'b'}}))
        s.posts(self.c, False)
        self.assertEqual([r['owner'] for r in self.c.execute('SELECT owner FROM docs')], ['b'])
        s.posts(self.c, False)                                      # the list still has him: he is back
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 2)

    def test_removed_while_the_index_is_busy(self):
        """האינדקס תפוס בכתיבה כשנודע שמישהו הוסר: הוא מוסתר כבר בתשובה הזאת, והשאר מוצגים"""
        s.keep(self.c, [doc(i, f'נאום {i} בכנסת', kind='knesset', owner=o) for i, o in enumerate('aabbbbb')])
        self.c.execute("INSERT INTO sources(name,at,ok_at) VALUES('accounts',?,?)", (NOW - 3600,) * 2)
        self.c.commit()
        self.site('b')
        other = sqlite3.connect(os.path.join(s.HOME, 'search.db'))
        other.execute("INSERT INTO wanted(q) VALUES('x')")
        got = s.find('נאום', c=self.c)
        other.rollback()
        other.close()
        self.assertEqual(sorted(r['url'][-1] for r in got['results']), list('23456'))

    def test_removed_while_the_web_answers(self):
        """מי שהוסר בזמן שהרשת עונה: הדף שלו לא נשמר"""
        s.keep(self.c, [doc(1, 'דנה', kind='knesset', owner='a') | {'url': 'https://t.me/dana/1'}])
        self.c.commit()
        found = [doc(1, 'דנה בטלגרם', kind='web') | {'url': 'https://t.me/dana/5'}]
        s.settle(self.c, {'b': {'id': 'b', 'name': 'b'}})
        s.keep(self.c, found)
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 0)

    def test_channel_of_a_removed_person_with_no_post_here(self):
        """ערוץ של מי שהוסר חסום גם אם אף פרסום שלו לא היה כאן"""
        self.pages['/api/accounts'] = [{'id': 'a', 'name': 'a', 'sources': ['telegram:dana', 'youtube:ucx1']}, {'id': 'b', 'name': 'b'}]
        s.settle(self.c, s.who())
        self.site('b')
        s.settle(self.c, s.who())
        self.assertEqual([s.is_gone(self.c, u) for u in ('https://t.me/s/Dana/3', 'https://youtube.com/channel/UCx1', 'https://t.me/other/3')], [True, True, False])

    def test_broken_shapes(self):
        """תשובה דחוסה שנקטעה, רשימת מנועים בצורה אחרת וכתובת שאינה כתובת: אף אחת לא מפילה את השאלה או את שאר הפרסומים"""
        class Cut(io.BytesIO):
            headers = {'Content-Encoding': 'gzip'}
        s.get, real = self.real[0], s.urllib.request.urlopen
        s.urllib.request.urlopen = lambda *_, **__: Cut(gzip.compress(b'{"results": []}' * 50)[:-12])
        try:
            self.assertIn('EOFError', s.find('משהו', c=self.c)['web_error'])
        finally:
            s.urllib.request.urlopen, s.get = real, self.get
        self.pages['/search?'] = {'results': [], 'unresponsive_engines': [['brave']]}
        self.assertTrue(s.find('משהו', c=self.c)['web_error'])
        self.site('a')
        self.feed('one', ('a', 1, 'פרסום'), ('a', 2, 'שני'))
        self.pages['/api/feed?n=500']['posts'][0]['u'] = 'https://[bad'
        s.posts(self.c, False)
        self.assertEqual(len(s.own(self.c, 'שני', 5)), 1)

    def test_broken_music_file(self):
        """קובץ המוזיקה שבור: השאלה נענית בלעדיו"""
        os.makedirs(s.music.HOME)
        with open(os.path.join(s.music.HOME, 'music.db'), 'w') as f:
            f.write('not a database ' * 100)
        s.keep(self.c, [doc(1, 'תקציב המדינה')])
        self.on_web()
        self.assertEqual(len(s.find('תקציב', c=self.c)['results']), 1)

    def test_word_that_is_everywhere(self):
        """מילה שמופיעה באלפי דפים: החדשים הם שנשקלים"""
        s.keep(self.c, [doc(i, f'ישראל {i}', at=NOW - (2500 - i) * 60) for i in range(2500)])
        self.assertEqual(s.own(self.c, 'ישראל', 1)[0]['title'], 'ישראל 2499')

    def test_asked_with_the(self):
        """«התקציב» מוצא גם את «תקציב», ואחרי «התקציב» עצמו"""
        s.keep(self.c, [doc('bare', 'תקציב הביטחון אושר'), doc('the', 'אושר התקציב'), doc('law', 'חוק חדש')])
        self.assertEqual([r['url'].split('/')[-1] for r in s.own(self.c, 'התקציב', 5)], ['the', 'bare'])
        self.assertEqual(len(s.own(self.c, 'החוק', 5)), 1)

    def test_one_reader_at_a_time(self):
        """קריאה שנייה באותו זמן לא מתחילה"""
        with open(os.path.join(s.HOME, 'refresh.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertFalse(s.refresh(self.c))
        self.assertEqual(self.asked, [])

    def test_removed_person_does_not_come_back_from_the_web(self):
        """פרסום של מי שהוסר, שהרשת החזירה לפני ההסרה או אחריה, לא נשמר ולא מוצג; ומי שחזר לאתר חוזר"""
        post = 'https://t.me/dana/7'
        hits = {'results': [{'url': u, 'title': 'דנה כותבת על חינוך', 'content': ''} for u in (post, 'https://t.me/s/Dana/9', 'https://x.test/1')]}
        s.keep(self.c, [doc(0, 'דנה כותבת על חינוך', kind='web') | {'url': post}])      # the web was first
        self.pages = {'/search?': hits}
        self.site('dana', 'b')
        self.feed('one', ('dana', 7, 'דנה כותבת על חינוך'))
        s.posts(self.c, False)
        self.assertEqual([tuple(r) for r in self.c.execute('SELECT kind, owner FROM docs')], [('knesset', 'dana')])
        s.find('דנה חינוך', c=self.c)
        self.site('b')
        s.settle(self.c, s.who())
        self.assertEqual([r['url'] for r in self.c.execute('SELECT url FROM docs')], ['https://x.test/1'])
        got = s.find('דנה חינוך', c=self.c)
        s.wanted(self.c, False)
        self.assertEqual([r['url'] for r in got['results']], ['https://x.test/1'])
        self.assertEqual(self.c.execute("SELECT count(*) FROM docs WHERE url LIKE '%t.me%'").fetchone()[0], 0)
        self.feed('one', ('dana', 7, 'דנה כותבת על חינוך'), ('b', 1, 'אחר'))
        s.posts(self.c, True)                                       # the feed still has her, the list does not: not taken back
        self.assertEqual(self.c.execute("SELECT count(*) FROM docs WHERE owner='dana'").fetchone()[0], 0)
        self.site('dana', 'b')
        s.posts(self.c, True)
        self.assertEqual(self.c.execute('SELECT count(*) FROM gone').fetchone()[0], 0)

    def test_removed_person_is_not_in_the_next_answer(self):
        """שלושה ימים בלי שאלה: מי שהוסר בינתיים לא מופיע כבר בתשובה הראשונה, ואתר ששותק יממה לא מציג אף פרסום"""
        s.keep(self.c, [doc(i, f'נאום {i} בכנסת', kind='knesset', owner=o) for i, o in enumerate('aaaaab')])
        self.c.execute("INSERT INTO sources(name,at,ok_at) VALUES('accounts',?,?)", (NOW - 3 * 86400,) * 2)
        self.c.commit()
        self.on_web()
        self.pages['/api/accounts'] = OSError('down')
        self.assertEqual(s.find('נאום', c=self.c)['results'], [])
        self.site('b')
        self.assertEqual([r['url'] for r in s.find('נאום', c=self.c)['results']], ['https://x.test/5'])
        asked = len(self.asked)
        s.confirm(self.c)
        self.assertEqual(len(self.asked), asked)                    # ten minutes have not passed

    def test_higher_source_keeps_its_words(self):
        """דף מהרשת לא דורס פרסום, ושם חדש של חשבון נכתב גם על פרסום שלא השתנה"""
        s.keep(self.c, [doc(1, 'כותרת', 'גוף הפרסום', 'knesset', owner='a')])
        s.keep(self.c, [doc(1, 'כותרת', '', 'web')])
        self.assertEqual(len(s.own(self.c, 'הפרסום', 5)), 1)
        s.keep(self.c, [doc(1, 'כותרת', 'גוף הפרסום', 'knesset', owner='a') | {'source': 'שם חדש'}])
        self.assertEqual(s.own(self.c, 'כותרת', 5)[0]['source'], 'שם חדש')
        self.assertEqual(len(s.own(self.c, 'חדש', 5)), 1)

    def test_cut_answer(self):
        """תשובה שנקטעה באמצע היא מקור שלא ענה: השאלה נענית, ושאר המקורות נקראים"""
        s.get, real = self.real[0], s.urllib.request.urlopen

        def cut(*_, **__):
            raise http.client.IncompleteRead(b'x')
        s.urllib.request.urlopen = cut
        try:
            s.keep(self.c, [doc(1, 'תקציב המדינה')])
            self.assertIn('IncompleteRead', s.find('תקציב', c=self.c)['web_error'])
            s.refresh(self.c)
        finally:
            s.urllib.request.urlopen = real
        self.assertEqual({r['name'] for r in self.c.execute("SELECT name FROM sources WHERE error<>''")}, {'accounts', 'news', 'knesset', 'wanted'})
        self.assertFalse(s.due(self.c))

    def test_web_asked_by_name_is_seen(self):
        """‎--web מציג את הרשת גם כשיש הרבה משלנו"""
        s.keep(self.c, [doc(i, f'דיון {i} בגיוס') for i in range(20)])
        self.on_web('גיוס א', 'גיוס ב')
        got = s.find('גיוס', 10, True, self.c)['results']
        self.assertEqual((len(got), [r['kind'] for r in got].count('web')), (10, 2))
        self.on_web(*[f'גיוס {i}' for i in range(30)])
        self.assertEqual([r['kind'] for r in s.find('גיוס', 1, True, self.c)['results']], ['web'])

    def test_short_word(self):
        """«שר» הוא שר, והשר, ורק אחריהם בשר; משרד אינו שר"""
        s.keep(self.c, [doc('meat', 'מתכון בשר בתנור'), doc('office', 'משרד הבריאות')] + [doc(f'm{i}', f'{w} החינוך {i}') for i, w in enumerate(['שר', 'השר'] * 4)])
        got = [r['url'].split('/')[-1] for r in s.own(self.c, 'שר', 20)]
        self.assertEqual((len(got), got[-1], 'office' in got), (9, 'meat', False))

    def test_one_headline_in_two_papers(self):
        """אותה כותרת ארוכה משני אתרים היא תוצאה אחת; כותרת קצרה זהה אינה בהכרח אותו סיפור"""
        for i, src in enumerate(('עיתון א', 'עיתון ב')):
            s.keep(self.c, [doc(f'l{i}', 'נגיד בנק ישראל הודיע על התפטרותו') | {'source': src}, doc(f's{i}', 'פודקאסט כלכלה') | {'source': src}])
        self.assertEqual((len(s.own(self.c, 'נגיד', 9)), len(s.own(self.c, 'פודקאסט', 9))), (1, 2))

    def test_one_bad_question_does_not_hold_the_rest(self):
        """שאלה מבוקשת שנכשלת לא עוצרת את הבאות, ומנועים שסירבו אינם «אין תוצאות»"""
        self.c.executemany('INSERT INTO wanted(q,said,n) VALUES(?,?,?)', [('bad', 'bad', 9), ('good', 'good', 1)])
        self.pages = {'q=bad': {'results': [], 'unresponsive_engines': [['brave', 'too many requests']]}, 'q=good': {'results': []}}
        self.assertRaises(OSError, s.wanted, self.c, False)
        self.assertEqual([r['q'] for r in self.c.execute('SELECT q FROM wanted WHERE read_at=0')], ['bad'])
        self.assertIn('too many requests', s.find('bad', c=self.c)['web_error'])

    def test_two_writers(self):
        """מי שמוסיף לאינדקס את אותו הדף באותו רגע לא מפיל תשובה"""
        other = sqlite3.connect(os.path.join(s.HOME, 'search.db'), check_same_thread=False)
        other.execute("INSERT INTO docs(url,title,snippet,source,kind,owner,at) VALUES('https://web.test/0','א','','','web','',0)")
        self.on_web('מושג חדש')
        done = threading.Timer(0.1, other.commit)
        done.start()
        self.assertEqual(len(s.find('מושג חדש', c=self.c)['results']), 1)
        done.join()
        other.close()
        self.assertEqual([r['title'] for r in self.c.execute('SELECT title FROM docs')], ['מושג חדש'])

    def test_silent_site_does_not_hold_the_answer(self):
        """אתר שלא עונה לא מעכב תשובה: מחכים לו שנייה וחצי בסך הכול"""
        s.keep(self.c, [doc(i, f'נאום {i}', kind='knesset', owner='a') for i in range(5)])
        self.c.execute("INSERT INTO sources(name,at,ok_at) VALUES('accounts',?,?)", (NOW - 7200,) * 2)
        self.c.commit()
        s.get, free = (lambda *_: free.wait(20)), threading.Event()
        got = s.find('נאום', c=self.c)
        free.set()
        self.assertEqual((len(got['results']), got['ms'] < 3500), (5, True))

    def test_from_the_machine_itself(self):
        """מחוץ לרשת של הלשכה, שם של אפליקציה לא מוכר — היא נשאלת בתוך הקונטיינר שלה; שם של אתר לא"""
        real, ran = (s.urllib.request.urlopen, s.subprocess.run), []

        def nowhere(*_, **__):
            raise urllib.error.URLError(socket.gaierror(-2, 'Name or service not known'))

        def run(argv, **_):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, b'{"results": []}', b'')
        s.urllib.request.urlopen, s.subprocess.run = nowhere, run
        try:
            self.assertEqual(self.real[0]('http://web-search:8080/search?q=a'), {'results': []})
            self.assertRaises(urllib.error.URLError, self.real[0], 'https://knesset.cloud/api/accounts')
        finally:
            s.urllib.request.urlopen, s.subprocess.run = real
        self.assertEqual((len(ran), ran[0][-2]), (1, 'http://127.0.0.1:8080/search?q=a'))

    def test_command(self):
        """הפקודה: תשובה כ-JSON, קריאה מחדש מאחוריה כשהגיע הזמן, ותיקייה שאי אפשר לכתוב בה נאמרת במשפט"""
        self.on_web('תשובה')
        real, started, out = s.subprocess.Popen, [], io.StringIO()
        s.subprocess.Popen = lambda argv, **_: started.append(argv)
        try:
            with contextlib.redirect_stdout(out):
                code = s.main(['שאלה', 'חדשה', '-n', '3', '--json'])
        finally:
            s.subprocess.Popen = real
            for name in s.SOURCES:
                s.said(self.c, name)
        self.assertEqual((code, json.loads(out.getvalue())['q'], started[0][-2:]), (0, 'שאלה חדשה', ['--refresh', '--due']))
        real, sys.stdin = sys.stdin, io.StringIO('מה אמר "צה\'ל" $(id)\n')
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                s.main(['-', '--json'])
        finally:
            sys.stdin = real
        self.assertEqual(json.loads(out.getvalue())['q'], 'מה אמר "צה\'ל" $(id)')
        ran = subprocess.run([sys.executable, s.__file__, '--status'], env={**os.environ, 'KC_SEARCH': '/proc/none', 'PYTHONDONTWRITEBYTECODE': '1'},
                             capture_output=True, text=True)
        self.assertEqual((ran.returncode, ran.stderr.count('\n')), (2, 1))

    def test_no_accounts_is_not_everybody_removed(self):
        """אתר שהחזיר רשימה ריקה הוא תקלה, ולא מוחק את כולם"""
        s.keep(self.c, [doc(1, 'פרסום', kind='knesset', owner='a')])
        self.c.commit()
        self.pages = {'/api/news': {'items': []}, '/api/categories': {'categories': []}, '/api/accounts': []}
        self.assertTrue(s.refresh(self.c))
        self.assertEqual(self.c.execute('SELECT count(*) FROM docs').fetchone()[0], 1)
        self.assertIn('no accounts', self.c.execute("SELECT error FROM sources WHERE name='knesset'").fetchone()[0])

    def test_wanted_grows(self):
        """הנושא המבוקש ביותר נשאל שוב ברענון, ולא יותר מפעם ביממה"""
        self.c.execute("INSERT INTO wanted(q,said,n) VALUES('א','נושא מבוקש',7)")
        self.on_web('נושא מבוקש מאוד')
        s.wanted(self.c, False)
        s.wanted(self.c, False)
        self.assertEqual((len(self.asked), len(s.own(self.c, 'נושא מבוקש', 5))), (1, 1))

    def test_song(self):
        """שם מלא של שיר נענה גם כשיר"""
        m = s.music.db()
        s.music.keep(m, [{'id': 'abcdefghijk', 'title': 'המלך בשדה', 'artist': 'שולי רנד', 'seconds': 9, 'plays': 1}], 'UCx')
        m.commit()
        m.close()
        self.on_web()
        self.assertEqual(s.find('המלך בשדה', c=self.c)['results'][0]['kind'], 'music')
        self.assertEqual(s.songs('המלך'), [])

    def test_odd_words(self):
        """גרשיים, סימנים ומילות חיפוש של המנוע לא שוברים דבר"""
        self.on_web()
        for q in ('צה"ל', '"', 'a AND b OR (', '*', "ח'אן יונס", 'NEAR/3'):
            s.find(q, c=self.c)


if __name__ == '__main__':
    unittest.main()
