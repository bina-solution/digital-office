"""ענן הכנסת · music (DGO-4471): a private index of artists and songs, and one question — «which song is this?».

    python3 kc/music.py map  [--artists 500] [--budget 540]   grow the map of artists, then read their song lists
    python3 kc/music.py find <words…> [--json]                the song's id: the index first, the live search when it has none
    python3 kc/music.py play <words…>                         find it, and start it on the owner's phone by its id
    python3 kc/music.py forget <words…>                       unlearn a wrong answer
    python3 kc/music.py top  [N]                            the leading artists
    python3 kc/music.py size                                  what is indexed, and what the media itself would weigh
    python3 kc/music.py history <file>                        the owner's own listening (Google Takeout: its .zip, .json or .html)
    python3 kc/music.py give|take <map.json.gz>               the public map, from one office to another (never what was heard)

What it keeps: names, titles, lengths, play counts and ids. NEVER a media file, a lyric or a cover: a song is played by
YouTube Music itself, from its id. The names come from Wikidata (CC0) and from YouTube Music's own search and artist
pages, asked with no account, a few at a time.

PRIVATE: the listening history says what one person heard. The database is $KC_MUSIC (data/knesset-cloud/music), which
the public site's container does not mount, and nothing here is served over HTTP.

Stdlib only, as the rest of the app."""
import gzip
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HOME = os.environ.get('KC_MUSIC') or os.path.join(ROOT, 'data', 'knesset-cloud', 'music')
API = 'https://music.youtube.com/youtubei/v1/'
CLIENT = {'clientName': 'WEB_REMIX', 'clientVersion': '1.20261201.01.00', 'gl': 'IL'}
ONLY_ARTISTS = 'EgWKAQIgAWoKEAkQChAFEAMQBA=='      # the search's own «Artists» filter
WORKERS = 4                                         # a few at a time: this is somebody else's server
#: Where the map starts. It grows by itself from each artist's «fans might also like», so this is a door, not the list.
SEEDS = ('זושא|ישי ריבו|אברהם פריד|מרדכי בן דוד|יעקב שוואקי|מוטי שטיינמץ|שולי רנד|עקיבא|חנן בן ארי|נתן גושן|שמואל|'
         'אייל גולן|עומר אדם|שלמה ארצי|אריק איינשטיין|עידן רייכל|אביתר בנאי|אהוד בנאי|מאיר אריאל|שרית חדד|נועה קירל|'
         'זוהר ארגוב|חיים משה|משה פרץ|עדן בן זקן|עדן חסון|טונה|רביד פלוטניק|סטטיק ובן אל תבורי|היהודים|משינה|כוורת|'
         'יהודית רביץ|ריטה|עפרה חזה|יהורם גאון|נעמי שמר|חוה אלברשטיין|דודו טסה|ברי סחרוף|אסף אבידן|שלמה קרליבך|'
         'ביני לנדאו|איציק דדיא|פיני איינהורן|בניה ברבי|אודיה|נס וסטילה|אושר כהן|ששון איפרם שאולוב|פאר טסי|'
         'ליאור נרקיס|קובי פרץ|דודו אהרון|יהודה פוליקר|רמי קליינשטיין|גידי גוב|מתי כספי|יוני רכטר|אתניקס').split('|')

HEB = re.compile('[\u05d0-\u05ea]')
FINALS = str.maketrans('ךםןףץ', 'כמנפצ')


def norm(text: str) -> str:
    """Words as they are searched: no niqqud, no punctuation, final letters plain, lower case."""
    text = unicodedata.normalize('NFKD', str(text or '')).translate(FINALS).lower()
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[\W_]+', ' ', re.sub(r"['’‘`\"״׳]", '', text)).split())


#: What a person says around a song's name. Sent along, it wins the search: «את השיר לב טהור של ישי ריבו» came back as
#: another singer's «השבעתי אתכם». Each word goes only where it is asking and not the name: «שים שלום» is a song.
ASKING = re.compile(r'^(?:(?:תנגן|נגן|תנגני|תשמיע|השמע|תפעיל|הפעל|play|ת?שים(?=\s+(?:לי|את|השיר)\s))\s+(?:לי\s+)?(?:בבקשה\s+)?'
                    r'(?:את\s+)?(?:השיר\s+|the song\s+|שיר\s+(?=של\s))?|(?:את\s+)?השיר\s+(?=.*\sשל\s))', re.I)


def bare(q: str) -> str:
    """The song's own words: without the asking before them, and without «של» between the name and the singer."""
    return ' '.join(re.sub(r'(?:^|\s)של\s', ' ', ASKING.sub('', q.strip())).split())


def key(q: str) -> str:
    """One request however its words are ordered: «הנני זושא» and «זושא הנני» are the same question."""
    return ' '.join(sorted(norm(q).split()))


def number(text: str) -> int:
    """«339K monthly audience», «‫1.2M‬ צופים» → a count; 0 when none is written."""
    m = re.search(r'(\d[\d.,]*)\s*([KMB]?)', re.sub('[\u200e\u200f\u202a-\u202e]', '', text or ''))
    return int(float(m[1].replace(',', '').rstrip('.')) * {'': 1, 'K': 1e3, 'M': 1e6, 'B': 1e9}[m[2]]) if m else 0


def seconds(text: str) -> int:
    parts = [int(p) for p in (text or '').split(':') if p.isdigit()]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts))) if 2 <= len(parts) <= 3 else 0


# ── YouTube Music, with no account ───────────────────────────────────────────────────────────────────────────────
def ask(endpoint: str, body: dict, hl: str = 'iw', timeout: int = 12, tries: int = 3) -> dict:
    data = json.dumps({'context': {'client': {**CLIENT, 'hl': hl}}, **body}).encode()
    for n in range(tries):
        try:
            req = urllib.request.Request(f'{API}{endpoint}?prettyPrint=false', data=data,
                                         headers={'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0'})
            return json.load(urllib.request.urlopen(req, timeout=timeout))
        except (OSError, ValueError) as e:
            if n == tries - 1 or (isinstance(e, urllib.error.HTTPError) and e.code in (400, 404)):
                raise
            time.sleep(3 * (n + 1) if isinstance(e, urllib.error.HTTPError) else 1)    # it asked us to slow down


def each(o, name):
    if isinstance(o, dict):
        if name in o:
            yield o[name]
        for v in o.values():
            yield from each(v, name)
    elif isinstance(o, list):
        for v in o:
            yield from each(v, name)


def words(o) -> str:
    return ''.join(r.get('text', '') for r in (o or {}).get('runs', []))


def artists_in(o) -> list[str]:
    """The artists a line links to, by id: one artist is «זושא» here and «Zusha» there, and the id is the same."""
    return list(dict.fromkeys(b for b in each(o, 'browseId') if str(b).startswith('UC')))


def row(r: dict) -> dict | None:
    """One line of a list as a song: its id, title, artist, length and plays."""
    cols = [words(c['musicResponsiveListItemFlexColumnRenderer'].get('text')) for c in r.get('flexColumns', [])]
    fixed = [words(c['musicResponsiveListItemFixedColumnRenderer'].get('text')) for c in r.get('fixedColumns', [])]
    vid = (r.get('playlistItemData') or {}).get('videoId') or next(each(r.get('overlay', {}), 'videoId'), None)
    if not vid or not cols or not cols[0]:
        return None
    parts = [p.strip() for c in cols[1:] for p in c.split(' • ')]
    parts = parts[1:] if parts and parts[0] in ('שיר', 'סרטון', 'Song', 'Video') else parts
    return {'id': vid, 'title': cols[0], 'artist': parts[0] if parts else '', 'by': artists_in(r.get('flexColumns')),
            'seconds': next((s for s in map(seconds, fixed + parts) if s), 0),
            'plays': next((number(p) for p in parts if re.search('plays|views|הפעלות|צפיות', p)), 0)}


def live(q: str) -> list[dict]:
    """YouTube Music's own answer to these words, its best guess first. It knows a song by its words too: «הנני זושא»
    is a line of «Don't Leave Me On My Own», which no title in any index says."""
    d, out = ask('search', {'query': q}, timeout=6, tries=2), []
    card = next(each(d, 'musicCardShelfRenderer'), None)
    if card:
        vid = next(each(card.get('title', {}), 'videoId'), None) or next(each(card.get('buttons', []), 'videoId'), None)
        parts = [p.strip() for p in words(card.get('subtitle')).split(' • ')]
        if vid:
            named = parts[1] if len(parts) > 1 and parts[0] in ('שיר', 'סרטון', 'Song', 'Video') else ''
            out.append({'id': vid, 'title': words(card.get('title')), 'artist': named, 'by': artists_in(card.get('subtitle')),
                        'seconds': next((s for s in map(seconds, parts) if s), 0), 'plays': 0})
    for r in each(d, 'musicResponsiveListItemRenderer'):
        song = row(r)
        if song and song['id'] not in [s['id'] for s in out]:
            out.append(song)
    return out


def artist_named(name: str) -> str | None:
    d = ask('search', {'query': name, 'params': ONLY_ARTISTS})
    for r in each(d, 'musicResponsiveListItemRenderer'):
        found = ((r.get('navigationEndpoint') or {}).get('browseEndpoint') or {}).get('browseId')
        if found and found.startswith('UC'):
            return found
    return None


def artist_page(aid: str) -> dict:
    d = ask('browse', {'browseId': aid})
    head = next(each(d, 'musicImmersiveHeaderRenderer'), None) or next(each(d, 'musicVisualHeaderRenderer'), None) or {}
    shelf = next(each(d, 'musicShelfRenderer'), {})
    top = [s for s in map(row, each(shelf.get('contents', []), 'musicResponsiveListItemRenderer')) if s]
    near = []
    for r in each(d, 'musicTwoRowItemRenderer'):
        b = (r.get('navigationEndpoint') or {}).get('browseEndpoint') or {}
        if b.get('browseId', '').startswith('UC') and b['browseId'] != aid:
            near.append((b['browseId'], words(r.get('title'))))
    return {'id': aid, 'name': words(head.get('title')), 'audience': number(words(head.get('monthlyListenerCount'))),
            'list': ((shelf.get('bottomEndpoint') or {}).get('browseEndpoint') or {}).get('browseId', ''),
            'top': top, 'near': near}


def song_list(list_id: str, pages: int = 12) -> list[dict]:
    """Every song of an artist's own list, page after page."""
    d, out, seen = ask('browse', {'browseId': list_id}), [], set()
    for _ in range(pages):
        fresh = [s for s in map(row, each(d, 'musicResponsiveListItemRenderer')) if s and s['id'] not in seen]
        out += fresh
        seen |= {s['id'] for s in fresh}
        token = next((c.get('token') for c in each(d, 'continuationCommand')), None)
        if not fresh or not token:
            break
        d = ask('browse', {'continuation': token})
    return out


#: YouTube Music's «all songs» of an artist stops here, whatever he recorded: past it, the albums are read one by one.
CUT = 140


def discography(aid: str) -> list[dict]:
    """Every song on every album, single and EP of an artist; one recording is kept once however many albums hold it."""
    page, albums = ask('browse', {'browseId': aid}), []
    for shelf in each(page, 'musicCarouselShelfRenderer'):
        more = next(each((shelf.get('header') or {}), 'browseEndpoint'), {})
        grid = ask('browse', {k: more[k] for k in ('browseId', 'params') if more.get(k)}) if str(
            more.get('browseId')).startswith('MPAD') else shelf
        albums += [b for r in each(grid, 'musicTwoRowItemRenderer') for b in each(r.get('navigationEndpoint'), 'browseId')
                   if str(b).startswith('MPREb')]
    out = {}
    for album in dict.fromkeys(albums):
        for s in map(row, each(_quiet(ask, 'browse', {'browseId': album}) or {}, 'musicResponsiveListItemRenderer')):
            if s:
                out.setdefault((norm(s['title']), s['seconds']), s)
    return list(out.values())


# ── the index ────────────────────────────────────────────────────────────────────────────────────────────────────
def db() -> sqlite3.Connection:
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    c = sqlite3.connect(os.path.join(HOME, 'music.db'), timeout=20)
    c.row_factory = sqlite3.Row
    c.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS artists(id TEXT PRIMARY KEY, name TEXT, also TEXT DEFAULT '', audience INT DEFAULT 0,
          list TEXT DEFAULT '', ours INT DEFAULT 0, near TEXT DEFAULT '', heard INT DEFAULT 0, read_at INT DEFAULT 0,
          songs_at INT DEFAULT 0);
        CREATE TABLE IF NOT EXISTS songs(id TEXT PRIMARY KEY, title TEXT, artist TEXT, artist_id TEXT, seconds INT,
          plays INT, heard INT DEFAULT 0);
        CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(id UNINDEXED, title, artist, prefix='2 3');
        CREATE TABLE IF NOT EXISTS asked(q TEXT PRIMARY KEY, id TEXT, title TEXT, artist TEXT, n INT DEFAULT 1, at INT);
        CREATE TABLE IF NOT EXISTS wanted(q TEXT PRIMARY KEY, n INT DEFAULT 1, at INT);
        CREATE TABLE IF NOT EXISTS heard(id TEXT, at TEXT, title TEXT, channel TEXT, channel_id TEXT, music INT,
          PRIMARY KEY(id, at));
    """)
    if 'all_at' not in [r['name'] for r in c.execute('PRAGMA table_info(artists)')]:
        c.execute('ALTER TABLE artists ADD COLUMN all_at INT DEFAULT 0')            # when his albums were read whole
    return c


def keep(c, songs, artist_id='', also=''):
    for s in songs:
        known = c.execute('SELECT 1 FROM songs WHERE id=?', (s['id'],)).fetchone()
        c.execute('INSERT INTO songs(id,title,artist,artist_id,seconds,plays) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO '
                  'UPDATE SET plays=max(plays,excluded.plays), seconds=max(seconds,excluded.seconds), '
                  "artist_id=iif(artist_id='',excluded.artist_id,artist_id)",
                  (s['id'], s['title'], s['artist'], artist_id, s['seconds'], s['plays']))
        if not known:
            c.execute('INSERT INTO words(id,title,artist) VALUES(?,?,?)',
                      (s['id'], norm(s['title']), norm(f"{s['artist']} {also}")))


def local(c, q: str) -> list[dict]:
    """Songs of the index that hold EVERY word asked, at least one of them in the title: the nearest title first, then
    what the owner heard, then the most played. `text` is every word the song is known by."""
    asked = key(q).split()
    if not asked:
        return []
    rows = c.execute('SELECT s.*, w.title t, w.title||" "||w.artist text FROM words w JOIN songs s ON s.id=w.id '
                     'WHERE words MATCH ?', (' AND '.join(f'"{w}"*' for w in asked),)).fetchall()
    named = [r for r in rows if any(t.startswith(w) for w in asked for t in r['t'].split())]
    whole = lambda r: sum(w in r['t'].split() for w in asked) / max(len(r['t'].split()), 1)
    return [dict(r) for r in sorted(named, key=lambda r: (-round(whole(r), 1), -r['heard'], -r['plays']))]


def singers(c) -> list[tuple[str, set]]:
    """Every name of every artist, as its words: [(id, words)]."""
    return [(r['id'], w) for r in c.execute('SELECT id, name, also FROM artists WHERE read_at>1')
            for w in (set(norm(n).split()) for n in (r['name'], *(r['also'] or '').split('|'))) if w]


def singer(names: list, q: str) -> set[str]:
    """The ids of the artist these words name (a whole name, in Hebrew or in English); empty when they name none."""
    asked = set(key(q).split())
    named = [(i, len(w)) for i, w in names if w <= asked]
    longest = max((n for _, n in named), default=0)
    return {i for i, n in named if n == longest}


def note(c, *writes):
    """What a search learns, written if it can be: a search never fails, nor waits, for the map that is being written."""
    try:
        for sql, args in writes:
            c.execute(sql, args)
        c.commit()
    except sqlite3.OperationalError:
        c.rollback()


def find(q: str, c=None) -> dict:
    """The song these words mean. A question answered before is answered from memory; then the index; then the live
    search, whose sure answer is learned — so the same words cost nothing the next time — and what was missing is noted.
    `sure` is false when the song found is not known to be the one asked: it is another singer's than the one named, or
    the words are neither in its title nor in its singer's name. Say so before calling it the song."""
    t, c, now = time.time(), c or db(), int(time.time())
    done = lambda how, s: {'q': q, 'how': how, 'ms': round((time.time() - t) * 1000), **s}
    if not key(q):
        return done('empty', {})
    c.execute('PRAGMA busy_timeout=300')
    hits, how, k = [], 'index', key(bare(q)) or key(q)
    for said in dict.fromkeys((q, bare(q) or q)):           # as it was said first: «שים שלום» is not «שלום»
        r = c.execute('SELECT id,title,artist FROM asked WHERE q=?', (key(said),)).fetchone()
        if r:
            note(c, ('UPDATE asked SET n=n+1, at=? WHERE q=?', (now, key(said))))
            return done('asked', {**dict(r), 'sure': True})             # only a sure answer is ever learned
        hits = local(c, said)
        if hits:
            break
    if not hits:
        how = 'live'
        try:
            hits = live(bare(q) or q)
        except (OSError, ValueError) as e:
            return done('unreachable', {'error': str(e)[:200]})
        note(c, ('INSERT INTO wanted(q,at) VALUES(?,?) ON CONFLICT(q) DO UPDATE SET n=n+1, at=excluded.at', (norm(q), now)))
        try:
            keep(c, hits[:5])
            c.commit()
        except sqlite3.OperationalError:
            c.rollback()
    if not hits:
        return done('none', {})
    asked, names = set(k.split()), singers(c)
    text = lambda h: set((h.get('text') or norm(f"{h['title']} {h['artist']}")).split())
    who, sure = singer(names, k), asked <= text(hits[0])
    if who and not asked <= set(norm(hits[0]['title']).split()):       # «רבי עקיבא» is a title, not the singer עקיבא's
        theirs = [h for h in hits[:20] if who & ({h.get('artist_id'), *h.get('by', ())} | singer(names, h['artist']))]
        # the live search knows a song by its lyrics, so its FIRST answer, by that singer, is the song; one of his that
        # came lower («לב טהור» of ישי ריבו, whom it does not have, gave another song of his) is only the nearest
        sure = hits[0] in theirs if how == 'live' else bool(theirs)
        hits = theirs + [h for h in hits if h not in theirs]
    best = {f: hits[0][f] for f in ('id', 'title', 'artist')}
    if how == 'live' and sure:                              # a doubtful answer is not learned
        note(c, ('INSERT OR REPLACE INTO asked(q,id,title,artist,at) VALUES(?,?,?,?,?)', (k, *best.values(), now)))
    return done(how, {**best, 'sure': sure, 'others': [{f: h[f] for f in ('id', 'title', 'artist')} for h in hits[1:4]]})


def forget(c, q: str) -> int:
    """A wrong answer that was learned, unlearned: the next time these words are searched again."""
    n = c.execute('DELETE FROM asked WHERE q IN (?,?)', (key(q), key(bare(q)))).rowcount
    c.commit()
    return n


# ── the map ──────────────────────────────────────────────────────────────────────────────────────────────────────
def wikidata() -> dict:
    """Israel's singers and bands by name, Hebrew and English: {normal name: every name}. CC0, one question."""
    q = ('SELECT ?a ?he ?en WHERE { { ?a wdt:P106 wd:Q177220; wdt:P27 wd:Q801. } UNION { ?a wdt:P31 wd:Q215380; '
         'wdt:P495 wd:Q801. } OPTIONAL{?a rdfs:label ?he FILTER(lang(?he)="he")} '
         'OPTIONAL{?a rdfs:label ?en FILTER(lang(?en)="en")} } LIMIT 6000')
    req = urllib.request.Request('https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'query': q}),
                                 headers={'Accept': 'application/sparql-results+json', 'User-Agent': 'music-index/0.1'})
    out = {}
    for b in json.load(urllib.request.urlopen(req, timeout=50))['results']['bindings']:
        names = '|'.join(b[k]['value'] for k in ('he', 'en') if k in b)
        for k in ('he', 'en'):
            if k in b:
                out[norm(b[k]['value'])] = names
    return out


def ours(page: dict, names: dict) -> bool:
    """Israeli or Jewish music: Wikidata says so, or a top song is titled in Hebrew."""
    return norm(page['name']) in names or any(HEB.search(s['title']) for s in page['top'])


def grow(c, want: int, until: float):
    """From the seeds outwards, artist by artist, the nearest to the most artists already read first."""
    names = wikidata()
    with ThreadPoolExecutor(WORKERS) as pool:
        gone, later = set(), set()

        def read(aid):
            try:
                return artist_page(aid)
            except (OSError, ValueError, KeyError) as e:
                # a page that is not there is not asked again; one the network lost is, on the next run
                (gone if isinstance(e, urllib.error.HTTPError) and e.code in (400, 404) else later).add(aid)
                print(f'  not read: {aid} ({str(e)[:80]})', file=sys.stderr)
        if not c.execute('SELECT 1 FROM artists LIMIT 1').fetchone():
            for aid in filter(None, pool.map(lambda n: _quiet(artist_named, n), SEEDS)):
                c.execute('INSERT OR IGNORE INTO artists(id,ours) VALUES(?,1)', (aid,))
            c.commit()
        while time.time() < until:
            have = c.execute('SELECT count(*) FROM artists WHERE read_at>0 AND ours=1').fetchone()[0]
            batch = [r['id'] for r in c.execute('SELECT id FROM artists WHERE read_at=0 ORDER BY heard DESC, ours DESC '
                                                'LIMIT ?', (24 + len(later),)) if r['id'] not in later]
            # past the number asked, the rest of the ring is still read: the ranking needs those just outside it too
            if not batch or have >= want * 1.4:
                break
            # the network first, the writing after: a write that waits for the network locks every search out meanwhile
            pages = [p for p in pool.map(read, batch) if p]
            if not pages and later.issuperset(batch):
                print('  the network does not answer: stopped, the next run continues from here', file=sys.stderr)
                break
            for p in pages:
                mine = ours(p, names)
                c.execute('UPDATE artists SET name=?, also=?, audience=?, list=?, ours=?, near=?, read_at=? WHERE id=?',
                          (p['name'], names.get(norm(p['name']), ''), p['audience'], p['list'], int(mine),
                           ' '.join(i for i, _ in p['near']), int(time.time()), p['id']))
                keep(c, p['top'], p['id'], f"{p['name']} {names.get(norm(p['name']), '')}")
                if mine:                                    # a stranger's neighbours are strangers: it is not followed
                    for aid, name in p['near']:
                        c.execute('INSERT INTO artists(id,name,ours) VALUES(?,?,1) ON CONFLICT(id) DO UPDATE SET '
                                  'ours=ours+(read_at=0)', (aid, name))
            c.executemany('UPDATE artists SET read_at=1, ours=0 WHERE id=?', [(i,) for i in gone & set(batch)])
            c.commit()
            print(f'  artists read: {have}/{want}', flush=True)


def _quiet(f, *a):
    try:
        return f(*a)
    except (OSError, ValueError, KeyError):
        return None


def leading(c, n: int):
    """The leading artists: what the owner heard comes first, and then the size of the monthly audience."""
    return c.execute('SELECT * FROM artists WHERE read_at>1 AND (ours>0 OR heard>0) ORDER BY heard DESC, audience DESC '
                     'LIMIT ?', (n,)).fetchall()


def fill(c, n: int, until: float):
    """The whole song list of each leading artist not read yet, the biggest first."""
    todo = [r for r in leading(c, n) if not r['songs_at'] and r['list']]
    with ThreadPoolExecutor(WORKERS) as pool:
        for i in range(0, len(todo), 16):
            if time.time() > until:
                break
            batch = todo[i:i + 16]
            for r, songs in zip(batch, list(pool.map(lambda r: _quiet(song_list, r['list']), batch))):
                if songs is None:
                    continue
                keep(c, songs, r['id'], f"{r['name']} {r['also']}")
                c.execute('UPDATE artists SET songs_at=? WHERE id=?', (int(time.time()), r['id']))
            c.commit()
            print(f'  song lists: {min(i + 16, len(todo))}/{len(todo)}', flush=True)
        count = 'SELECT count(*) FROM songs WHERE artist_id=?'
        cut = [r for r in leading(c, n) if not r['all_at'] and c.execute(count, (r['id'],)).fetchone()[0] >= CUT]
        for i in range(0, len(cut), WORKERS):
            if time.time() > until:
                break
            batch = cut[i:i + WORKERS]
            for r, songs in zip(batch, list(pool.map(lambda r: _quiet(discography, r['id']), batch))):
                if songs is None:
                    continue
                known = {(norm(s['title']), s['seconds']) for s in c.execute('SELECT title, seconds FROM songs WHERE '
                                                                             'artist_id=?', (r['id'],))}
                keep(c, [{**s, 'artist': s['artist'] or r['name']} for s in songs if (norm(s['title']), s['seconds']) not in known],
                     r['id'], f"{r['name']} {r['also']}")
                c.execute('UPDATE artists SET all_at=? WHERE id=?', (int(time.time()), r['id']))
            c.commit()
            print(f'  albums read: {min(i + WORKERS, len(cut))}/{len(cut)} artists', flush=True)


def size(c, n: int = 500) -> dict:
    ids = [r['id'] for r in leading(c, n)]
    marks = ','.join('?' * len(ids))
    songs, secs, timed = c.execute(f'SELECT count(*), coalesce(sum(seconds),0), coalesce(sum(seconds>0),0) FROM songs '
                                   f'WHERE artist_id IN ({marks})', ids).fetchone()
    full = c.execute(f'SELECT count(*) FROM artists WHERE songs_at>0 AND id IN ({marks})', ids).fetchone()[0]
    secs = secs * songs / timed if timed else 0             # a song whose length is not written counts as an average one
    gb = lambda kbps: round(secs * kbps * 1000 / 8 / 1e9)
    return {'artists': len(ids), 'with_all_songs': full, 'songs': songs, 'hours': round(secs / 3600),
            'index_mb': round(os.path.getsize(os.path.join(HOME, 'music.db')) / 1e6, 1),
            'media_gb': {'audio_128k': gb(128), 'audio_256k': gb(256), 'video_720p': gb(2000), 'video_1080p': gb(4500)}}


PUBLIC = {'artists': ('id', 'name', 'also', 'audience', 'list', 'ours', 'near', 'read_at', 'songs_at', 'all_at'),
          'songs': ('id', 'title', 'artist', 'artist_id', 'seconds', 'plays')}


def give(c, path: str) -> dict:
    """The map as one file for another office: what the mapping read, and nothing of what was heard or asked here — a
    song that is known only because somebody searched for it (it has no artist's id) stays home."""
    d = {t: [list(r) for r in c.execute(f'SELECT {",".join(cols)} FROM {t}' + " WHERE artist_id<>''" * (t == 'songs'))]
         for t, cols in PUBLIC.items()}
    with gzip.open(path, 'wt', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)
    return {t: len(rows) for t, rows in d.items()}


#: What a channel's name says beside the artist's (as `norm` writes it): «אודיה - הערוץ הרשמי», «ShakiraVEVO»
OFFICIAL = re.compile(r'\bה?ערוצ ה?רשמי\b|\bofficial( music| artist)?( channel)?\b|vevo$')


def whose(channel: str, names: dict) -> str | None:
    """The artist of a YouTube channel. Its id is not the artist's at YouTube Music and its name is often said twice,
    «נועם בתן - Noam Bettan»: every part of it must be the same artist's, so «אביגיל - מתכונים» is nobody's."""
    if norm(channel) in names:
        return names[norm(channel)]
    parts = [OFFICIAL.sub('', norm(p)).strip() for p in re.split(r'\s[-–|]\s', channel or '')]
    found = {names.get(p) for p in parts if p}
    return found.pop() if len(found) == 1 else None


def rank(c):
    """What was heard, counted on the songs and the artists of the map: after every history and every map."""
    c.execute('UPDATE songs SET heard=0 WHERE heard>0')
    c.executemany('UPDATE songs SET heard=? WHERE id=?', c.execute('SELECT count(*), id FROM heard GROUP BY id').fetchall())
    names, count = {}, {}
    for r in c.execute('SELECT id, name, also FROM artists'):
        names |= {norm(n): r['id'] for n in (r['name'], *(r['also'] or '').split('|')) if norm(n)}
    ids = set(names.values())
    for r in c.execute('SELECT channel, channel_id, count(*) n FROM heard GROUP BY channel, channel_id'):
        aid = r['channel_id'] if r['channel_id'] in ids else whose(r['channel'], names)
        if aid:
            count[aid] = count.get(aid, 0) + r['n']
    c.execute('UPDATE artists SET heard=0 WHERE heard>0')
    c.executemany('UPDATE artists SET heard=? WHERE id=?', [(n, i) for i, n in count.items()])
    c.commit()


def take(c, path: str) -> dict:
    """A map another office gave, laid over this one: the newer reading wins, and what was heard here stays."""
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        d = json.load(f)
    cols = PUBLIC['artists']
    c.executemany(f'INSERT INTO artists({",".join(cols)}) VALUES({",".join("?" * len(cols))}) ON CONFLICT(id) DO UPDATE SET '
                  + ', '.join(f'{x}=excluded.{x}' for x in cols[1:]) + ' WHERE excluded.read_at>=artists.read_at', d['artists'])
    # in one stroke: `keep`, a song at a time, took minutes for 45,000 songs on a machine short of memory
    names, known = {a[0]: f'{a[1]} {a[2]}' for a in d['artists']}, {r[0] for r in c.execute('SELECT id FROM songs')}
    c.executemany('INSERT INTO songs(id,title,artist,artist_id,seconds,plays) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE '
                  "SET plays=max(plays,excluded.plays), artist_id=iif(artist_id='',excluded.artist_id,artist_id)", d['songs'])
    c.executemany('INSERT INTO words(id,title,artist) VALUES(?,?,?)',
                  [(i, norm(t), norm(f'{a} {names.get(aid, "")}')) for i, t, a, aid, *_ in d['songs'] if i not in known])
    rank(c)
    return {t: c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in PUBLIC}


#: The clocks a history of ours is written by. «IST» is Israel's, and Google writes it in the summer too
ZONES = {'IST': 'Asia/Jerusalem', 'IDT': 'Asia/Jerusalem', 'UTC': 'UTC', 'GMT': 'UTC'}


def hour(said: str) -> str:
    """The hour of a line of Google's page, «20 May 2026, 17:38:14 IST» or «Jan 1, 2020, 4:56:09 PM IST», in UTC and as its
    JSON writes it: as text, «1 Apr» stood before «5 Feb» and was taken for the first. What is not understood stays as said."""
    d = re.search(r'(?:(\d{1,2}) ([A-Z][a-z]{2})[a-z]*|([A-Z][a-z]{2})[a-z]* (\d{1,2})),? (20\d\d),? (\d{1,2}:\d\d:\d\d)(?:\s?([AP]M))? (\w+)', said)
    if not d or d[8] not in ZONES:
        return said
    text = f'{d[1] or d[4]} {d[2] or d[3]} {d[5]} {d[6]} {d[7] or ""}'.strip()
    try:
        at = datetime.strptime(text, '%d %b %Y %I:%M:%S %p' if d[7] else '%d %b %Y %H:%M:%S')
    except ValueError:
        return said
    return at.replace(tzinfo=ZoneInfo(ZONES[d[8]])).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def watched(path: str) -> list[dict]:
    """The lines of a YouTube history as Google Takeout gives it: its zip, or watch-history as .json or .html (the page's
    own shape is turned into the JSON's). In the zip the file's name is in the owner's language, so it is known by what it
    holds: the page with the most watched videos. An ad that ran is a line there too («From Google Ads»), and is not one
    here: nobody chose it (1,358 of the owner's 4,813, msg 8801)."""
    if path.endswith('.zip'):
        with zipfile.ZipFile(path) as z:
            pages = {n: z.read(n).decode('utf-8', 'replace') for n in z.namelist() if n.endswith(('.json', '.html'))}
            path = max(pages, key=lambda n: pages[n].count('watch?v='), default='')
            text = pages.get(path, '')
            if 'watch?v=' not in text:
                raise ValueError('אין בקובץ הזה היסטוריית צפייה של יוטיוב')
    else:
        with open(path, encoding='utf-8') as f:
            text = f.read()
    if path.endswith('.json'):
        return [r for r in json.loads(text) if not any('Google Ads' in (d.get('name') or '') for d in r.get('details') or [])]
    out = []
    for cell in text.split('<div class="outer-cell')[1:]:
        cell, _, notes = cell.partition('mdl-typography--caption')      # the notes have links of their own, no channel's
        links = re.findall(r'<a href="([^"]+)">(.*?)</a>', cell)
        if not links or 'watch?v=' not in links[0][0] or 'Google Ads' in notes:
            continue
        # the hour is the last thing said, whatever stands before it: a video that is gone has no channel's link
        when = re.findall(r'>([^<>]*\b20\d\d\b[^<>]*\d:\d\d[^<>]*)<', cell)
        kind = re.search(r'mdl-typography--title">([^<]+)', cell)
        out.append({'header': kind[1].strip() if kind else '', 'title': html.unescape(links[0][1]),
                    'titleUrl': html.unescape(links[0][0]), 'time': hour(when[-1].strip()) if when else '',
                    'subtitles': [{'name': html.unescape(n), 'url': u} for u, n in links[1:2]]})
    return out


def history(c, path: str) -> dict:
    """The owner's own YouTube history, and the artists and songs counted from it. A Takeout is the whole history, so it
    takes the place of the one before: the two formats write the hour differently, and laid together each line counts
    twice — and a line the owner deleted at Google goes from here too."""
    lines = watched(path)
    c.execute('DELETE FROM heard')
    for r in lines:
        vid = re.search(r'[?&]v=([\w-]{11})', r.get('titleUrl') or '')
        if not vid:
            continue
        ch = (r.get('subtitles') or [{}])[0]
        title = re.sub(r'^(Watched|צפית ב[-־]?|צפית בסרטון)\s*', '', r.get('title') or '')
        c.execute('INSERT OR IGNORE INTO heard VALUES(?,?,?,?,?,?)',
                  (vid[1], r.get('time') or '', title, re.sub(' - Topic$', '', ch.get('name') or ''),
                   (ch.get('url') or '').rsplit('/', 1)[-1],
                   int(r.get('header') == 'YouTube Music' or (ch.get('name') or '').endswith(' - Topic'))))
    rank(c)
    total, music = c.execute('SELECT count(*), coalesce(sum(music),0) FROM heard').fetchone()
    years = [y[0] for (at,) in c.execute('SELECT at FROM heard') if (y := re.search(r'\b20\d\d\b', at))]
    return {'lines': total, 'music': music, 'since': min(years, default='')}


def play(q: str) -> int:
    """Asked, understood, started: the song's id from `find`, then the phone's own act that opens a song by its id —
    no search on its screen. Prints what was asked of the phone and how long each part took."""
    got = find(q)
    if not got.get('id'):
        print('החיפוש החי לא ענה' if got['how'] == 'unreachable' else 'לא נמצא שיר כזה')
        return 3 if got['how'] == 'unreachable' else 1
    if not got['sure']:
        print('לא בטוח שזה השיר שביקשת. הכי קרוב:')
    t = time.time()
    # the phone's own door to the shell, which `./dgo phone` opens too: a second `dgo` on the way cost 3 s of the 6
    asked = subprocess.run([os.path.join(ROOT, 'apps', 'phone', 'hooks', 'cli'), 'use', 'music', 'video', got['id']],
                           capture_output=True, text=True)
    phone = round((time.time() - t) * 1000)
    if asked.returncode:
        print((asked.stderr or asked.stdout).strip() or 'הטלפון לא ענה')
        return asked.returncode
    print(f"התבקש בטלפון: {got['title']} — {got['artist']}  (בירור {got['ms']} ms · הפעלה {phone} ms)")
    return 0


def main(argv: list[str]) -> int:
    verb, rest = (argv[0] if argv else ''), argv[1:]
    as_json = '--json' in rest
    opt = lambda name, d: int(rest[rest.index(name) + 1]) if name in rest else d
    if verb == 'play' and rest:                             # «-»: the song on stdin, so a quote in its name breaks nothing
        return play(sys.stdin.read().strip() if rest == ['-'] else ' '.join(rest))
    if verb == 'find' and rest:
        got = find(' '.join(w for w in rest if w != '--json'))
        print(json.dumps(got, ensure_ascii=False) if as_json else
              ('' if got['sure'] else 'לא בטוח: ') + f"{got['title']} — {got['artist']}  ({got['id']}, {got['how']}, {got['ms']} ms)"
              if got.get('id') else
              'החיפוש החי לא ענה' if got['how'] == 'unreachable' else 'לא נמצא שיר כזה')
        return 0 if got.get('id') else 3 if got['how'] == 'unreachable' else 1
    c = db()
    if verb == 'map':
        n, until = opt('--artists', 500), time.time() + opt('--budget', 540)
        grow(c, n, until)
        fill(c, n, until)
        rank(c)
        print(json.dumps(size(c, n), ensure_ascii=False))
    elif verb == 'top':
        for i, r in enumerate(leading(c, int(rest[0]) if rest else 30), 1):
            print(f"{i:4} {r['name']}  ·  קהל חודשי {r['audience']:,}" + (f"  ·  הושמע {r['heard']}" if r['heard'] else ''))
    elif verb == 'size':
        print(json.dumps(size(c), ensure_ascii=False, indent=1))
    elif verb == 'forget' and rest:
        print('נשכח' if forget(c, ' '.join(rest)) else 'לא נלמדה תשובה למילים האלה')
    elif verb in ('history', 'give', 'take') and rest:
        print(json.dumps({'history': history, 'give': give, 'take': take}[verb](c, rest[0]), ensure_ascii=False))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, IndexError, zipfile.BadZipFile, sqlite3.OperationalError) as e:
        print(f'dgo knesset-cloud music: {e}', file=sys.stderr)
        sys.exit(2)
