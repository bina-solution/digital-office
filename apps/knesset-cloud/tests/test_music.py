"""The music index (DGO-4471), with no network: what is asked, what is found, what is learned.
    python3 apps/knesset-cloud/tests/test_music.py"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'kc'))
import music as m  # noqa: E402

ZUSHA, OTHER = 'UCzusha', 'UCother'


def song(id, title, artist, by=(), plays=0):
    return {'id': id, 'title': title, 'artist': artist, 'by': list(by), 'seconds': 180, 'plays': plays}


class Music(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        m.HOME, self.live, self.asked = self.dir.name, m.live, []
        self.c = m.db()
        self.c.execute("INSERT INTO artists(id,name,also,audience,ours,read_at) VALUES(?,?,?,?,1,9)",
                       (ZUSHA, 'זושא', 'זושא|Zusha', 339000))

    def tearDown(self):
        m.live = self.live
        self.c.close()
        self.dir.cleanup()

    def answers(self, *songs):
        def live(q):
            self.asked.append(q)
            return list(songs)
        m.live = live

    def test_same_question(self):
        """אותה בקשה בכל סדר מילים, עם «תנגן את השיר» ו«של» ובלעדיהם"""
        same = ('הנני זושא', 'זושא הנני', 'תנגן את השיר הנני של זושא', 'תשים לי את הנני של זושא', 'השיר הנני של זושא')
        self.assertEqual({m.key(m.bare(q)) for q in same}, {m.key('הנני זושא')})
        self.assertEqual([m.bare(q) for q in ('שים שלום', 'השיר שלנו', 'את', 'Stand by Me')], ['שים שלום', 'השיר שלנו', 'את', 'Stand by Me'])
        self.assertEqual(m.norm('מֶלֶךְ «בשדה» — מע"מ'), 'מלכ בשדה מעמ')

    def test_numbers(self):
        """קהל ואורך נקראים בעברית ובאנגלית"""
        self.assertEqual(m.number('קהל של \u202b339K\u200f\u202c צופים בחודש'), 339000)
        self.assertEqual(m.number('1.2M monthly audience'), 1200000)
        self.assertEqual((m.seconds('3:08'), m.seconds('1:02:03'), m.seconds('Zusha')), (188, 3723, 0))

    def test_learned(self):
        """שיר שנמצא בחיפוש החי נענה בפעם הבאה מהזיכרון, ומה שהיה חסר נרשם"""
        self.answers(song('own', "Don't Leave Me On My Own", 'Zusha', [ZUSHA]))
        first, again = m.find('הנני זושא', self.c), m.find('תנגן את השיר הנני של זושא', self.c)
        self.assertEqual((first['how'], first['id'], again['how'], again['id']), ('live', 'own', 'asked', 'own'))
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.c.execute('SELECT q FROM wanted').fetchall()[0][0], 'הנני זושא')

    def test_play_every_way(self):
        """ניגון שולח לטלפון את מזהה השיר, גם כשהוא חי, גם כשהוא מהזיכרון וגם כשהוא מהאינדקס"""
        sent, real = [], m.subprocess.run
        m.subprocess.run = lambda argv, **k: sent.append(argv[-4:]) or m.subprocess.CompletedProcess(argv, 0, '', '')
        try:
            self.answers(song('own', "Don't Leave Me On My Own", 'Zusha', [ZUSHA]))
            m.keep(self.c, [song('a', 'Brighter', 'Zusha')], ZUSHA, 'זושא|Zusha')
            self.c.commit()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual([m.play(q) for q in ('הנני זושא', 'זושא הנני', 'brighter זושא')], [0, 0, 0])
        finally:
            m.subprocess.run = real
        self.assertEqual(sent, [['use', 'music', 'video', i] for i in ('own', 'own', 'a')])

    def test_singer_by_id(self):
        """«זושא» ו־Zusha הם אותו זמר: השיר הראשון נשאר ראשון ולא מוחלף בהופעה חיה"""
        self.answers(song('own', "Don't Leave Me On My Own", 'Zusha', [ZUSHA]), song('live', 'Live', 'זושא', [ZUSHA]))
        self.assertEqual(m.find('הנני זושא', self.c)['id'], 'own')

    def test_doubt(self):
        """שיר של זמר אחר מזה שביקשו: התוצאה מסומנת כלא בטוחה ולא נלמדת"""
        self.answers(song('x', 'לב טהור', 'מישהו אחר', [OTHER]))
        got = m.find('לב טהור זושא', self.c)
        self.assertFalse(got['sure'])
        self.assertFalse(m.find('לב טהור פלוני אלמוני', self.c)['sure'])
        self.answers(song('x', 'לב טהור', 'מישהו אחר', [OTHER]), song('y', 'Miracles', 'Zusha', [ZUSHA]))
        got = m.find('לב נקי זושא', self.c)
        self.assertEqual((got['id'], got['sure']), ('y', False))
        self.assertIsNone(self.c.execute('SELECT 1 FROM asked').fetchone())

    def test_singer_inside_a_title(self):
        """«רבי עקיבא» הוא שם של שיר: שיר אחר של הזמר עקיבא לא עולה מעליו"""
        self.c.execute("INSERT INTO artists(id,name,ours,read_at) VALUES('UCak','עקיבא',1,9)")
        self.answers(song('right', 'רבי עקיבא', 'מישהו', [OTHER]), song('wrong', 'משהו אחר', 'עקיבא', ['UCak']))
        got = m.find('רבי עקיבא', self.c)
        self.assertEqual((got['id'], got['sure']), ('right', True))

    def test_forget(self):
        """תשובה שנלמדה בטעות נשכחת, והחיפוש יוצא שוב"""
        self.answers(song('own', 'Hineni', 'Zusha', [ZUSHA]))
        m.find('הנני זושא', self.c)
        self.assertEqual((m.forget(self.c, 'תנגן את השיר הנני של זושא'), m.find('הנני זושא', self.c)['how']), (1, 'live'))

    def test_nearest_title(self):
        """בין מאות שירים שמתחילים באותה מילה עולה השם המדויק, גם אם שיר אחר הושמע"""
        m.keep(self.c, [song(f's{i}', f'אהבה ראשונה {i}', 'מישהו', plays=i) for i in range(300)] + [song('exact', 'אהבה', 'מישהו', plays=9)])
        self.c.execute("UPDATE songs SET heard=5 WHERE id='s7'")
        self.assertEqual(m.find('אהבה', self.c)['id'], 'exact')

    def test_kept_song_of_a_known_singer(self):
        """שיר שנשמר מחיפוש חי, בלי מזהה אומן, שייך לזמר גם כשמבקשים אותו בשמו"""
        m.keep(self.c, [song('a', 'Miracles', 'Zusha')])
        self.assertTrue(m.find('Miracles Zusha', self.c)['sure'])

    def test_locked(self):
        """חיפוש עונה גם כשהמפה נכתבת באותו רגע, ורק הלמידה נדחית"""
        self.c.commit()
        self.answers(song('own', 'Hineni', 'Zusha', [ZUSHA]))
        other = m.sqlite3.connect(os.path.join(m.HOME, 'music.db'))
        other.execute('BEGIN IMMEDIATE')
        try:
            self.assertEqual(m.find('הנני זושא', self.c)['id'], 'own')
        finally:
            other.rollback()
            other.close()

    def test_lost_network(self):
        """אומן שהרשת איבדה נשאר לריצה הבאה; עמוד שאינו קיים לא נשאל שוב"""
        def page(aid):
            raise m.urllib.error.HTTPError('', 404, '', {}, None) if aid == 'UCgone' else OSError('down')
        real = m.artist_page, m.wikidata
        m.artist_page, m.wikidata = page, dict
        try:
            self.c.executemany('INSERT INTO artists(id) VALUES(?)', [('UCgone',), ('UClost',)])
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                m.grow(self.c, 500, m.time.time() + 5)
        finally:
            m.artist_page, m.wikidata = real
        self.assertEqual(dict(self.c.execute("SELECT id, read_at FROM artists WHERE id<>?", (ZUSHA,)).fetchall()), {'UCgone': 1, 'UClost': 0})

    def test_index_first(self):
        """שיר שכבר באינדקס נמצא בלי לצאת לרשת, גם בשם העברי של זמר שכתוב באנגלית"""
        self.answers()
        m.keep(self.c, [song('a', 'Brighter', 'Zusha', plays=930000), song('b', 'Brighter (Live)', 'Zusha', plays=5)], ZUSHA, 'זושא|Zusha')
        got = m.find('brighter זושא', self.c)
        self.assertEqual((got['how'], got['id'], got['sure'], self.asked), ('index', 'a', True, []))

    def test_history(self):
        """היסטוריית יוטיוב: כל שורה נשמרת פעם אחת, והאומן שהושמע עולה לראש"""
        path = os.path.join(self.dir.name, 'watch-history.json')
        line = {'header': 'YouTube Music', 'title': 'Watched Brighter', 'titleUrl': 'https://music.youtube.com/watch?v=abcdefghijk',
                'time': '2024-01-01T00:00:00Z', 'subtitles': [{'name': 'Zusha - Topic', 'url': f'https://www.youtube.com/channel/{ZUSHA}'}]}
        with open(path, 'w') as f:
            json.dump([line, line, {**line, 'time': '2020-05-05T00:00:00Z'}, {'title': 'an ad'}], f)
        self.c.execute("INSERT INTO artists(id,name,audience,ours,read_at) VALUES('UCbig','גדול',9000000,1,9)")
        self.assertEqual(m.history(self.c, path), {'lines': 2, 'music': 2, 'since': '2020'})
        self.assertEqual(m.history(self.c, path)['lines'], 2)
        self.assertEqual([r['name'] for r in m.leading(self.c, 2)], ['זושא', 'גדול'])

    def test_history_page_in_a_zip(self):
        """הקובץ של גוגל כמו שהוא מגיע: zip, ובתוכו דף HTML"""
        cell = ('<div class="outer-cell mdl-cell"><p class="mdl-typography--title">YouTube Music<br></p><div class="content-cell">'
                'Watched\xa0<a href="https://music.youtube.com/watch?v=abcdefghijk">Rock &amp; Roll</a><br><a href="https://www.'
                f'youtube.com/channel/{ZUSHA}">Zusha - Topic</a><br>Jan 1, 2020, 4:56:09 PM IST<br></div></div>')
        path = os.path.join(self.dir.name, 'takeout.zip')
        with m.zipfile.ZipFile(path, 'w') as z:
            z.writestr('Takeout/YouTube and YouTube Music/history/watch-history.html', '<body>' + cell + cell + '</body>')
        self.assertEqual(m.history(self.c, path)['music'], 1)
        self.assertEqual(tuple(self.c.execute('SELECT id,title,at FROM heard').fetchone()),
                         ('abcdefghijk', 'Rock & Roll', '2020-01-01T14:56:09Z'))
        self.assertEqual(m.leading(self.c, 1)[0]['heard'], 1)

    def test_history_lines_as_google_writes_them(self):
        """סרטון בלי ערוץ שומר על השעה שלו, ופרסומת היא לא צפייה, גם בדף וגם ב-JSON"""
        cell = lambda after, notes='': (
            '<div class="outer-cell"><p class="mdl-typography--title">YouTube<br></p><div class="content-cell">'
            f'Watched\xa0<a href="https://www.youtube.com/watch?v=abcdefghijk">A 2024 mix</a><br>{after}<br></div>'
            f'<div class="mdl-typography--caption">{notes}<a href="https://myaccount.google.com">here</a></div></div>')
        page = os.path.join(self.dir.name, 'watch-history.html')
        with open(page, 'w', encoding='utf-8') as f:
            f.write(cell('Gone<br>14 Dec 2026, 02:39:18 IST') + cell('Gone<br>13 Dec 2026, 02:39:18 IST')
                    + cell('12 Dec 2026, 02:39:18 IST', '&emsp;From Google Ads<br>'))
        self.assertEqual(m.history(self.c, page)['lines'], 2)
        self.assertEqual([tuple(r) for r in self.c.execute('SELECT at,channel FROM heard ORDER BY at')],
                         [('2026-12-13T00:39:18Z', ''), ('2026-12-14T00:39:18Z', '')])
        line = {'title': 'Watched x', 'titleUrl': 'https://www.youtube.com/watch?v=abcdefghijk', 'time': '2024-01-01T00:00:00Z'}
        with open(page[:-4] + 'json', 'w') as f:
            json.dump([line, {**line, 'time': '2024-01-02T00:00:00Z', 'details': [{'name': 'From Google Ads'}]}], f)
        self.assertEqual(m.history(self.c, page[:-4] + 'json')['lines'], 1)

    def test_hours_sort(self):
        """השעה נשמרת כך שהראשונה היא הראשונה, בקיץ ובחורף; מה שלא הובן נשאר כמו שנכתב"""
        said = ['1 Apr 2024, 21:23:47 IST', '5 Feb 2024, 14:20:21 IST', '9 Sept 2025, 22:20:26 IST', 'Jan 1, 2020, 12:05:09\u202fAM IST', '3 May 2024, 10:00:00 UTC']
        self.assertEqual([m.hour(x) for x in said], ['2024-04-01T18:23:47Z', '2024-02-05T12:20:21Z', '2025-09-09T19:20:26Z', '2019-12-31T22:05:09Z',
                                                     '2024-05-03T10:00:00Z'])
        for x in ('', '20 במאי 2026, 17:38:14 IST', '20 May 2026, 17:38:14 PST', '31 Feb 2026, 17:38:14 IST'):
            self.assertEqual(m.hour(x), x)

    def test_a_channel_of_a_known_artist(self):
        """הערוץ ביוטיוב נקרא אחרת מהאומן: שמו בשתי שפות, «הערוץ הרשמי», VEVO. ערוץ של מישהו אחר לא נספר לו"""
        names = {m.norm(n): i for n, i in (('נועם בתן', 'n'), ('Noam Bettan', 'n'), ('אודיה', 'o'), ('Shakira', 's'),
                                           ('אביגיל', 'a'))}
        for channel, who in (('נועם בתן - Noam Bettan', 'n'), ('אודיה - הערוץ הרשמי', 'o'), ('shakiraVEVO', 's'),
                             ('Shakira Official Channel', 's'), ('\u200fנועם בתן', 'n'), ('אביגיל - מתכונים', None),
                             ('נועם בתן - אודיה', None), ('הערוץ הרשמי', None), ('', None)):
            self.assertEqual(m.whose(channel, names), who, channel)

    def test_map_is_public_only(self):
        """המפה שעוברת בין לשכות לא נושאת מה נשמע ומה נשאל, ובלשכה שמקבלת מה שנשמע נשאר"""
        m.keep(self.c, [song('a', 'Brighter', 'Zusha')], ZUSHA, 'זושא|Zusha')
        self.c.execute("UPDATE artists SET heard=77")
        self.c.execute("UPDATE songs SET heard=55")
        self.c.execute("INSERT INTO asked(q,id,at) VALUES('סוד','a',1)")
        self.c.execute("INSERT INTO heard VALUES('a','2020','Brighter','Zusha',?,1)", (ZUSHA,))
        self.answers(song('private', 'שיר שרק חיפשו', 'מישהו'))
        m.find('שיר שרק חיפשו', self.c)
        path = os.path.join(self.dir.name, 'map.json.gz')
        self.assertEqual(m.give(self.c, path), {'artists': 1, 'songs': 1})
        with m.gzip.open(path, 'rt', encoding='utf-8') as f:
            said = json.load(f)
        self.assertEqual(set(said), {'artists', 'songs'})
        self.assertFalse({55, 77, 'סוד', 'private'} & {v for rows in said.values() for r in rows for v in r})
        self.c.execute('DELETE FROM artists')
        m.take(self.c, path)
        self.assertEqual(tuple(self.c.execute('SELECT heard FROM artists').fetchone()), (1,))


if __name__ == '__main__':
    unittest.main()
