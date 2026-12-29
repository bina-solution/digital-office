"""ענן הכנסת · search (DGO-4471): one question, for a person or an agent, over what the office already gathers — and the
web, at once, when that is not enough.

    python3 kc/search.py <words…> [-n 10] [--web] [--json]    the best answers; --web asks the web even with enough of its own;
                                                              `-` for the words: they are read from stdin
    python3 kc/search.py --refresh [--full]                   read the sources again now
    python3 kc/search.py --status                             what is indexed, when each source was read, what was wanted

Its sources, each behind its own door: the posts of ענן הכנסת (its public API), זרימת חדשות (`newsflow`), the music index
(kc/music.py) and, for what they do not hold, «חיפוש ברשת» (`web-search`: several free engines at once, no key).

It grows by what is asked: a question its own index could not answer is answered from the web, what came back is kept, and
the subject is written in `wanted` — each refresh asks the web again for the most wanted ones.

It is not «חיפוש» (the `search` app), which finds the office's own files, documents and tasks: nothing private of the
office is indexed here. What was ASKED is the office's own, so the index lives in $KC_SEARCH (data/knesset-cloud/search),
which the public site's container does not mount.

Stdlib only, as the rest of the app."""
import fcntl
import gzip
import hashlib
import http.client
import json
import math
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import music  # noqa: E402

HOME = os.environ.get('KC_SEARCH') or os.path.join(music.ROOT, 'data', 'knesset-cloud', 'search')
KNESSET = os.environ.get('KC_SITE') or 'https://knesset.cloud'
NEWS = os.environ.get('KC_NEWS') or 'http://newsflow:8991'
WEB = os.environ.get('KC_WEB') or 'http://web-search:8080'
ENOUGH = 5                                          # fewer answers of its own than this, and the web is asked too
WEB_HOLDS = 6 * 3600                                # how long a page the web gave counts as an answer of its own
NEWS_EVERY, POSTS_EVERY, WANTED_EVERY = 1800, 600, 24 * 3600            # posts: read whole only when the site was built again
ACCOUNTS_EVERY, UNSURE = 600, 24 * 3600             # who is still on the site; and how long its posts are shown when it does not say
RANK = {'web': 0, 'news': 1, 'knesset': 2}          # one address from two sources belongs to the higher one
BROKEN = (OSError, ValueError, LookupError, TypeError, AttributeError)     # a source that did not answer, or not in its own shape
#: ו/ה/ב/כ/ל/מ/ש in front of a Hebrew word, one or two of them: «הגיוס» and «בגיוס» are «גיוס»
FRONTS = ('', *'והבכלמש', 'וה', 'וב', 'ול', 'ומ', 'וש', 'שה', 'שב', 'מה', 'כש')


def get(url: str, timeout: int = 15):
    try:
        ask = urllib.request.Request(url, headers={'User-Agent': 'dgo-search/1', 'Accept-Encoding': 'gzip'})
        with urllib.request.urlopen(ask, timeout=timeout) as r:
            body = r.read()
            return json.loads(gzip.decompress(body) if r.headers.get('Content-Encoding') == 'gzip' else body)
    except (http.client.HTTPException, EOFError, zlib.error) as e:      # an answer cut in the middle is a source that did not answer
        raise OSError(f'{type(e).__name__}: {e}') from e
    except urllib.error.URLError as e:
        if not isinstance(e.reason, socket.gaierror) or '.' in (urllib.parse.urlsplit(url).hostname or '.'):
            raise
        return beside(url, timeout)


def beside(url: str, timeout: int):
    """An app of the office asked from the machine itself, where its name means nothing: asked inside its own container."""
    u = urllib.parse.urlsplit(url)
    ask = 'import sys,urllib.request as u;sys.stdout.buffer.write(u.urlopen(sys.argv[1],timeout=int(sys.argv[2])).read())'
    try:
        ran = subprocess.run(['docker', 'exec', f"{u.hostname}-{os.environ.get('DN') or 'bina-deployment'}", 'python3', '-c', ask,
                              u._replace(netloc=f'127.0.0.1:{u.port}').geturl(), str(timeout)], capture_output=True, timeout=timeout + 5)
    except subprocess.TimeoutExpired as e:
        raise OSError(f'{u.hostname}: timed out') from e
    if ran.returncode:
        raise OSError(f"{u.hostname}: {(ran.stderr.decode(errors='replace').strip().splitlines() or ['no answer'])[-1][:120]}")
    return json.loads(ran.stdout)


def db() -> sqlite3.Connection:
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    c = sqlite3.connect(os.path.join(HOME, 'search.db'), timeout=20)
    c.row_factory = sqlite3.Row
    c.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS docs(url TEXT PRIMARY KEY, title TEXT, snippet TEXT, source TEXT, kind TEXT, owner TEXT, at INT);
        CREATE INDEX IF NOT EXISTS docs_owner ON docs(kind, owner);
        CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(title, body, prefix='2 3');
        CREATE TABLE IF NOT EXISTS wanted(q TEXT PRIMARY KEY, said TEXT, n INT DEFAULT 1, at INT, read_at INT DEFAULT 0);
        CREATE TABLE IF NOT EXISTS gone(mark TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS built(id TEXT);
        CREATE TABLE IF NOT EXISTS voices(id TEXT PRIMARY KEY, marks TEXT, here INT);
        CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, at INT DEFAULT 0, ok_at INT DEFAULT 0, error TEXT DEFAULT '');
    """)
    return c


def keep(c, docs):
    """Each page once, by its address, with what its source says of it now. A page of the web never takes the place of a
    post or of news; and the index is taken for writing before it is read, so two writers never add one address twice."""
    if not c.in_transaction:
        c.execute('BEGIN IMMEDIATE')
    for d in docs:
        if not str(d['url']).startswith(('http://', 'https://')) or not d['title'] or d['kind'] == 'web' and is_gone(c, d['url']):
            continue
        new = (d['title'], d['snippet'], d['source'], d['kind'], d.get('owner', ''), d['at'])
        old = c.execute('SELECT rowid, title, snippet, source, kind, owner, at FROM docs WHERE url=?', (d['url'],)).fetchone()
        if old and (RANK[d['kind']] < RANK[old['kind']] or new == tuple(old)[1:]):
            continue
        if old:
            row = old['rowid']
            c.execute('UPDATE docs SET title=?, snippet=?, source=?, kind=?, owner=?, at=? WHERE rowid=?', (*new, row))
            if new[:3] == tuple(old)[1:4]:
                continue
            c.execute('DELETE FROM words WHERE rowid=?', (row,))
        else:
            row = c.execute('INSERT INTO docs(title,snippet,source,kind,owner,at,url) VALUES(?,?,?,?,?,?,?)', (*new, d['url'])).lastrowid
        c.execute('INSERT INTO words(rowid,title,body) VALUES(?,?,?)',
                  (row, music.norm(d['title']), music.norm(f"{d['snippet']} {d['source']}")))


def drop(c, where: str, args=()):
    c.execute(f'DELETE FROM words WHERE rowid IN (SELECT rowid FROM docs WHERE {where})', args)
    c.execute(f'DELETE FROM docs WHERE {where}', args)


def split(url: str):
    try:
        return urllib.parse.urlsplit(url)
    except ValueError:                                      # not an address: one bad line of a source is not the source's end
        return urllib.parse.urlsplit('')


def marks(url: str) -> set[str]:
    """What a page of a removed person is known by, so that the web does not bring it back: its address and, on Telegram,
    its channel. Hashed: the list of the removed names nobody."""
    u = split(url.lower())
    host, path = u.netloc.removeprefix('www.'), [x for x in u.path.split('/') if x and x != 's']
    names = [f"{host}/{'/'.join(path)}?{u.query}" if host else url] + ([f'{host}/{path[0]}'] if host == 't.me' and path else [])
    return {hashlib.sha256(x.encode()).hexdigest()[:24] for x in names}


def channels(account: dict) -> str:
    """The marks of an account's own channels, known also when no post of it is here."""
    at = {'telegram': 'https://t.me/', 'youtube': 'https://www.youtube.com/channel/'}
    kinds = (str(x).partition(':') for x in account.get('sources') or [])
    return ' '.join(sorted(m for kind, _, x in kinds if kind in at for m in marks(at[kind] + x)))


def is_gone(c, url: str) -> bool:
    return any(c.execute('SELECT 1 FROM gone WHERE mark=?', (m,)).fetchone() for m in marks(url))


def forget(c, owner: str):
    """Someone who is not on the site any more: the posts go, with every page of theirs the web gave, and stay gone. What
    cannot be told is a page of theirs elsewhere that was never here."""
    known = c.execute('SELECT marks FROM voices WHERE id=?', (owner,)).fetchone()
    theirs = set(known['marks'].split()) if known else set()
    for (url,) in c.execute("SELECT url FROM docs WHERE kind='knesset' AND owner=?", (owner,)).fetchall():
        theirs |= marks(url)
    c.executemany('INSERT OR IGNORE INTO gone VALUES(?)', [(m,) for m in theirs])
    c.execute('DELETE FROM built')                          # the site is read whole next time: a list that lost them for a moment gives them back
    c.execute("INSERT INTO voices(id,marks,here) VALUES(?,'',0) ON CONFLICT(id) DO UPDATE SET here=0", (owner,))
    drop(c, "kind='knesset' AND owner=?", (owner,))
    for (url,) in c.execute("SELECT url FROM docs WHERE kind='web'").fetchall():
        if is_gone(c, url):
            drop(c, 'url=?', (url,))


def stamp(text) -> int:
    try:
        return int(time.mktime(time.strptime(str(text)[:19], '%Y-%m-%dT%H:%M:%S')) - time.timezone)
    except ValueError:
        return int(time.time())


# ── the sources ──────────────────────────────────────────────────────────────────────────────────────────────────
def news(c, full: bool):
    asks = [f'{NEWS}/api/news?limit=500']
    if full or not c.execute("SELECT 1 FROM docs WHERE kind='news' LIMIT 1").fetchone():
        asks += [f"{NEWS}/api/news?limit=500&category={urllib.parse.quote(x['id'])}" for x in get(f'{NEWS}/api/categories')['categories']]
    for url in asks:
        rows = get(url, 30)['items']
        keep(c, [{'url': r['url'], 'title': r['title'], 'snippet': r.get('category_he') or '', 'source': r['source'], 'kind': 'news',
                  'at': stamp(r['found_at'])} for r in rows])
        c.commit()


def who(wait: float = 60) -> dict[str, dict]:
    """Who is on the site now. It is waited for `wait` seconds in all: the socket's own timeout is for each address of the
    site, one after another."""
    came = {}

    def ask():
        try:
            came['listed'] = {a['id']: a for a in get(f'{KNESSET}/api/accounts')}
        except BROKEN as e:
            came['error'] = e
    asker = threading.Thread(target=ask, daemon=True)
    asker.start()
    asker.join(wait)
    if 'listed' not in came:
        raise came.get('error') or OSError('the site did not answer in time')
    if not came['listed']:
        raise ValueError('the site gave no accounts')
    return came['listed']


def settle(c, listed: dict) -> dict:
    """One who is not on the site any more goes from here at once: removed there is removed here. `voices` keeps who is
    here, so a reading of the feed that began before a removal does not write the removed back."""
    known = {r['id']: r for r in c.execute('SELECT * FROM voices')}
    for (owner,) in c.execute("SELECT owner FROM docs WHERE kind='knesset' UNION SELECT id FROM voices WHERE here").fetchall():
        if owner not in listed:
            forget(c, owner)
    for i, a in listed.items():
        if i not in known or not known[i]['here'] or known[i]['marks'] != channels(a):
            c.execute('INSERT OR REPLACE INTO voices(id,marks,here) VALUES(?,?,1)', (i, channels(a)))
            c.executemany('DELETE FROM gone WHERE mark=?', [(m,) for m in channels(a).split()])
    return listed


def posts(c, full: bool):
    """Every post of ענן הכנסת, from its feed, 500 a page. The site is asked often and read whole only when it was built
    again since, or other people are on it; a page of another build in the middle is the end of this reading, and nothing
    is taken for gone by it."""
    listed = settle(c, who())
    reading = f'reading {time.time_ns()}'                   # a removal in the middle takes this line away, and the reading is not «whole»
    c.execute("DELETE FROM built WHERE id LIKE 'reading %'")
    c.execute('INSERT INTO built VALUES(?)', (reading,))
    c.commit()
    page, there = get(f'{KNESSET}/api/feed?n=500', 30), {}
    build = page['build']
    seen = f"{build} {hashlib.sha256(' '.join(sorted(listed)).encode()).hexdigest()[:24]}"
    if not full and c.execute('SELECT 1 FROM built WHERE id=?', (seen,)).fetchone():
        return
    while True:
        for p in page['posts']:
            if p.get('u') and p['p'] in listed:             # shared by two accounts: said once, by the first
                there.setdefault(p['u'], {
                    'url': p['u'], 'title': (p.get('ti') or p.get('tx') or '')[:200], 'snippet': (p.get('tx') or '')[:400],
                    'source': listed[p['p']]['name'], 'kind': 'knesset', 'owner': p['p'], 'at': int(p.get('t') or 0)})
        if not page['more']:
            break
        page = get(f"{KNESSET}/api/feed?{urllib.parse.urlencode({'n': 500, **page['next']})}", 30)
        if page['build'] != build:
            raise OSError('the site was built again while it was read')
    if not there:
        raise ValueError('the site gave no posts')
    for (url,) in c.execute("SELECT url FROM docs WHERE kind='knesset'").fetchall():
        if url not in there:
            drop(c, 'url=?', (url,))
    c.commit()
    docs = list(there.values())
    for i in range(0, len(docs), 500):                      # a little at a time: a question writes between them
        c.execute('BEGIN IMMEDIATE')
        here = {r['id'] for r in c.execute('SELECT id FROM voices WHERE here')}     # as it is now, not as it was when the reading began
        batch = [d for d in docs[i:i + 500] if d['owner'] in here]
        keep(c, batch)
        c.executemany('DELETE FROM gone WHERE mark=?', [(m,) for d in batch for m in marks(d['url'])])      # who came back, came back
        c.commit()
    if c.execute('UPDATE built SET id=? WHERE id=?', (seen, reading)).rowcount:
        c.execute('DELETE FROM built WHERE id<>?', (seen,))
    c.commit()


def web(c, q: str, timeout: int = 8) -> list[dict]:
    d = get(f"{WEB}/search?{urllib.parse.urlencode({'q': q, 'format': 'json'})}", timeout)
    refused = ', '.join(f'{x[0]} {x[1]}' for x in d.get('unresponsive_engines') or [])
    if refused and not d.get('results'):
        raise OSError(f'no engine answered: {refused}')     # which is not «there is nothing about it»
    return [{'url': r['url'], 'title': music.html.unescape(r.get('title') or ''), 'snippet': music.html.unescape(r.get('content') or '')[:400],
             'source': split(r['url']).hostname or '', 'kind': 'web', 'at': int(time.time())}
            for r in d.get('results', []) if r.get('url') and not is_gone(c, r['url'])]


def wanted(c, full: bool):
    """What people asked for and the index did not hold, the most asked first: asked of the web again, a few at a time. One
    that fails is asked again next time and does not hold the others; three that fail are the web itself being down."""
    now, failed = int(time.time()), []
    for r in c.execute('SELECT q, said FROM wanted WHERE read_at<? ORDER BY n DESC, at DESC LIMIT 10', (now - WANTED_EVERY,)).fetchall():
        try:
            keep(c, web(c, r['said'], 15))
            c.execute('UPDATE wanted SET read_at=? WHERE q=?', (now, r['q']))
            c.commit()
        except BROKEN as e:
            failed.append(e)
            if len(failed) == 3:
                break
        time.sleep(2)                                       # free engines: asked gently, or they stop answering
    if failed:
        raise failed[-1]


SOURCES = {'accounts': (lambda c, full: settle(c, who()), ACCOUNTS_EVERY), 'news': (news, NEWS_EVERY),
           'knesset': (posts, POSTS_EVERY), 'wanted': (wanted, NEWS_EVERY)}


def said(c, name: str, error: str = ''):
    now = int(time.time())
    c.execute('INSERT INTO sources(name,at,ok_at,error) VALUES(?,?,?,?) ON CONFLICT(name) DO UPDATE SET at=excluded.at, '
              "ok_at=iif(excluded.error='',excluded.at,ok_at), error=excluded.error", (name, now, 0 if error else now, error))
    c.commit()


def refresh(c, full: bool = False, force: bool = True) -> bool:
    """Read every source whose time has come, one reader at a time. A source that fails keeps what it gave before, and says why."""
    with open(os.path.join(HOME, 'refresh.lock'), 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        for name, (read, every) in SOURCES.items():
            last = c.execute('SELECT at FROM sources WHERE name=?', (name,)).fetchone()
            if not force and last and time.time() - last['at'] < every:
                continue
            try:
                read(c, full)
                said(c, name)
            except BROKEN as e:
                c.rollback()
                said(c, name, f'{type(e).__name__}: {e}'[:200])
    return True


def due(c) -> bool:
    last = {r['name']: r['at'] for r in c.execute('SELECT name, at FROM sources')}
    return any(time.time() - last.get(name, 0) >= every for name, (_, every) in SOURCES.items())


# ── the question ─────────────────────────────────────────────────────────────────────────────────────────────────
def confirm(c) -> set[str]:
    """Before an answer, and at most every ten minutes: who is still on the site. Gives the accounts whose posts are not
    shown now. A site too slow for that is read behind the answer (`accounts` is a source as well); one that has not said
    for a day hides them all — one of them may be of somebody who asked to be removed since."""
    have = {r['owner'] for r in c.execute("SELECT DISTINCT owner FROM docs WHERE kind='knesset'")}
    if not have:
        return set()
    if not c.execute("SELECT 1 FROM sources WHERE name='accounts' AND at>?", (time.time() - ACCOUNTS_EVERY,)).fetchone():
        try:
            listed = who(1.5)
        except BROKEN:
            pass
        else:
            try:
                settle(c, listed)
                said(c, 'accounts')
                return set()
            except sqlite3.OperationalError:                # the index is being written: they go at the next question, and are hidden now
                c.rollback()
                return have - set(listed)
    last = c.execute("SELECT ok_at FROM sources WHERE name='accounts'").fetchone()
    return set() if last and time.time() - last['ok_at'] < UNSURE else have


def forms(w: str) -> tuple[set[str], set[str], set[str]]:
    """The ways a word asked may stand in a text: as itself; whole, with its prefix letters; and as the beginning of a
    longer word. A short word has fewer: «שר» is not «משרד», and «בשר» is not the minister, so it stands after him. A word
    asked with ה is found without it too: «התקציב» is «תקציב», a little after itself."""
    fronts = FRONTS if music.HEB.search(w) else ('',)
    whole = {f + w for f in fronts}
    best, starts = ({w, 'ה' + w}, set()) if len(w) < 3 else (whole, {w} if len(w) == 3 else whole)
    if w[0] == 'ה' and len(w) > 3:
        bare = {f + w[1:] for f in fronts} if len(w) > 4 else {w[1:]}
        whole, starts = whole | bare, starts | (bare if len(w) > 4 else set())
    return best, whole, starts


def own(c, q: str, n: int, hide=frozenset()) -> list[dict]:
    """The index's own answers: every word asked is there. A word that stands whole weighs more than the beginning of
    another, the title more than the body, and between two alike the newer comes first."""
    asked = [w for w in music.norm(q).split() if len(w) > 1 or w.isdigit()][:8]
    if not asked:
        return []
    ways = [forms(w) for w in asked]
    match = ' AND '.join('(' + ' OR '.join([f'"{x}"' for x in sorted(whole)] + [f'"{x}"*' for x in sorted(starts)]) + ')'
                         for _, whole, starts in ways)
    # of a word that is everywhere, the newest pages are the ones weighed
    rows = c.execute('SELECT d.*, words.title wt, words.body wb, bm25(words, 6.0, 1.0) r FROM words JOIN docs d ON d.rowid=words.rowid '
                     'WHERE words MATCH ? ORDER BY d.at DESC LIMIT 2000', (match,)).fetchall()
    now = time.time()

    def weigh(r):
        title, body, sum_ = set(r['wt'].split()), set(r['wb'].split()), 0
        for best, whole, starts in ways:
            sum_ += (4 if title & best else 2.5 if title & whole else 2 if any(x.startswith(tuple(starts)) for x in title) else
                     1.5 if body & whole else 1)
        return -sum_ * (1 + math.exp(-max(now - r['at'], 0) / 86400 / 14) if r['kind'] != 'web' else 1), r['r']
    once = {}                                               # one story is one: from a site and its channel, or one headline in two papers
    for r in sorted((r for r in rows if r['kind'] != 'knesset' or r['owner'] not in hide), key=weigh):
        title = music.norm(r['title'])
        once.setdefault(title if len(title.split()) > 4 else (r['source'], title), shown(r))
    return list(once.values())[:n]


def shown(r) -> dict:
    return {k: r[k] for k in ('title', 'url', 'snippet', 'source', 'kind', 'at')}


def songs(q: str) -> list[dict]:
    """A song of the music index, when the words are its whole name — with its singer or without."""
    if not os.path.exists(os.path.join(music.HOME, 'music.db')):
        return []
    c = None
    try:
        c = music.db()
        asked = set(music.norm(music.bare(q)).split())
        hits = [h for h in music.local(c, music.bare(q)) if asked <= set(h['text'].split()) and
                set(music.norm(h['title']).split()) <= asked]
        return [{'title': f"{h['title']} — {h['artist']}", 'url': f"https://music.youtube.com/watch?v={h['id']}", 'snippet': '',
                 'source': 'מיוזיק', 'kind': 'music', 'at': 0} for h in hits[:2]]
    except sqlite3.Error:                                   # the music's file is broken or taken: the question is answered without it
        return []
    finally:
        if c:
            c.close()


def find(q: str, n: int = 10, ask_web: bool = False, c=None) -> dict:
    t, c = time.time(), c or db()
    c.execute('PRAGMA busy_timeout=300')
    song, held = songs(q), own(c, q, max(n, ENOUGH), confirm(c))
    # a page the web gave is an answer for a few hours: «שער הדולר היום» of yesterday is asked again, and stands last
    mine = [r for r in held if r['kind'] != 'web' or t - r['at'] < WEB_HOLDS]
    out, error, asked = song + mine, '', False
    if ask_web or len(mine) < ENOUGH:
        asked = True
        try:
            found = web(c, q)
        except BROKEN as e:
            found, error = [], f'{type(e).__name__}: {e}'[:160]
        have = {r['url'] for r in out}
        new = [shown(r) for r in found if r['url'] not in have]
        if ask_web:                                         # asked for by name: the web has half the answer, however much is here
            out = out[:n - min(len(new), (n + 1) // 2)]
        out += new
        try:
            keep(c, found)
            if len(mine) < ENOUGH:
                c.execute('INSERT INTO wanted(q,said,at,read_at) VALUES(?,?,?,?) ON CONFLICT(q) DO UPDATE SET n=n+1, at=excluded.at',
                          (' '.join(sorted(music.norm(q).split())), q, int(t), int(t) if found else 0))
            c.commit()
        except sqlite3.OperationalError:                    # the index is being written: the answer does not wait for it
            c.rollback()
        have = {r['url'] for r in out}
        out += [r for r in song + held if r['url'] not in have]
    return {'q': q, 'ms': round((time.time() - t) * 1000), 'own': len(mine), 'asked_web': asked, 'web_error': error, 'results': out[:n]}


def status(c) -> dict:
    return {'docs': dict(c.execute('SELECT kind, count(*) FROM docs GROUP BY kind').fetchall()),
            'sources': [dict(r) for r in c.execute('SELECT * FROM sources')],
            'wanted': [dict(r) for r in c.execute('SELECT said, n FROM wanted ORDER BY n DESC, at DESC LIMIT 10')],
            'mb': round(os.path.getsize(os.path.join(HOME, 'search.db')) / 1e6, 1)}


KINDS = {'news': 'חדשות', 'knesset': 'ענן הכנסת', 'web': 'מהרשת', 'music': 'מוזיקה'}


def main(argv: list[str]) -> int:
    c = db()
    if argv[:1] == ['--status']:
        print(json.dumps(status(c), ensure_ascii=False, indent=1))
        return 0
    if argv[:1] == ['--refresh']:
        ran = refresh(c, full='--full' in argv, force='--due' not in argv)
        print(json.dumps(status(c), ensure_ascii=False) if ran else 'קריאת המקורות כבר רצה')
        return 0
    n, words, it = 10, [], iter(a for a in argv if a not in ('--web', '--json'))
    for a in it:
        if a == '-n':
            n = max(1, min(int(next(it, '10')), 50))
        else:
            words.append(a)
    if words == ['-']:                                      # as a person said it, quotes and all
        words = sys.stdin.read().split()
    if not words:
        print(__doc__)
        return 2
    got = find(' '.join(words), n, '--web' in argv, c)
    if due(c):                                              # it answers from what it has, and reads again behind the answer
        subprocess.Popen([sys.executable, os.path.abspath(__file__), '--refresh', '--due'], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if '--json' in argv:
        print(json.dumps(got, ensure_ascii=False))
    else:
        for i, r in enumerate(got['results'], 1):
            day = f" · {time.strftime('%d/%m/%Y', time.localtime(r['at']))}" if r['at'] and r['kind'] in ('news', 'knesset') else ''
            print(f"{i:2} {' '.join(r['title'].split())[:140]}\n   {KINDS[r['kind']]} · {r['source']}{day}\n   {r['url']}")
        many = len(got['results'])
        print(f"\n{'תוצאה אחת' if many == 1 else f'{many} תוצאות'} · {got['ms']} ms" + (' · נשאלה גם הרשת' if got['asked_web'] else '')
              + (f" · הרשת לא ענתה ({got['web_error']})" if got['web_error'] else ''))
    return 0 if got['results'] else 3 if got['web_error'] else 1


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError, sqlite3.Error) as e:
        print(f'dgo knesset-cloud search: {e}', file=sys.stderr)
        sys.exit(2)
