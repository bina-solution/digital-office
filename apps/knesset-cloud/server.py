#!/usr/bin/env python3
"""knesset-cloud — «רשת ענן הכנסת» (KNST-14): the network, served by the office, behind the office's sign-in.

  GET  /                        the network (built page; until the first build, a «being built» page)
  GET  /api/accounts            the accounts, one line each
  GET  /api/accounts/<id>       one account: its source card and its posts (as the official feeds give them, with links)
  POST /api/claims              «זה אתה? קח בעלות על החשבון»: a claim request, kept in $KC_DATA/claims.jsonl
  POST /api/removals            «זה אני — הסר את הפרופיל»: kept in removals.jsonl by the account's sources; the API answers
                                404 for it at once, and the page is rebuilt without it (seconds; a minute if a refresh runs)
  GET  /api/state               the last refresh: when, how much, what failed
  POST /api/refresh             refresh now — from inside the container only (the CLI: `dgo knesset-cloud refresh`)
  GET  /.well-known/world.json  its floor in Sky City: a control room, and a room to a kind of content (kc/floor.py)
  GET  /healthz · /robots.txt

Closed for now: the router is `auth: sso` (only people the office signs in), and every answer says noindex
(KNST-14 — until the legal review, KNST-15). Media and comments are never copied here: they load and play from
their sources' own embeds and links. A refresh every $KC_REFRESH_HOURS (6) re-reads the official feeds and rebuilds
the page and the per-account files.
"""
import gzip
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from kc import collect, floor, site

PORT = int(os.environ.get('KC_PORT', '8989'))
DATA = os.environ.get('KC_DATA', '/data')
HOURS = float(os.environ.get('KC_REFRESH_HOURS', '6'))
APP = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(DATA, 'state.json')
ID_RE = re.compile(r'[a-z]+-\d{2}')
NOINDEX = 'noindex, nofollow, noarchive, nosnippet, noimageindex'
CLAIMS_MAX = 5_000_000            # bytes: a claims file larger than this takes no more (a signed-in person can post)
BODY_MAX = 20_000
LOCK = threading.Lock()                 # one refresh or build at a time
REMOVE = threading.Lock()               # one writer of removals.jsonl at a time
REBUILD = threading.Event()             # a removal asks for a build; many asks while one waits are one build
_gz = {}


def read_state():
    try:
        return json.load(open(STATE)) if os.path.exists(STATE) else {}
    except (OSError, ValueError):
        return {}


def state(**kw):
    s = read_state()
    s.update(kw)
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)
    return s


def log(msg):
    line = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + ' ' + msg
    print(line, flush=True)
    try:
        with open(os.path.join(DATA, 'refresh.log'), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except OSError:
        pass


def _build(reason):
    b = site.build()
    state(**{k: b[k] for k in ('profiles', 'posts', 'hidden', 'generated')})
    log(f"built ({reason}): {b['profiles']} accounts, {b['posts']} posts, {b['hidden']} removed at their request, {b['bytes'] / 1e6:.1f} MB")


def rebuilder():
    """After a removal: the page and the accounts again, without it. One thread; the asks that come while it waits (a
    refresh holds LOCK for about a minute) are one build."""
    while True:
        REBUILD.wait()
        REBUILD.clear()
        with LOCK:
            try:
                _build('removed at their request')
            except Exception as e:                              # noqa: BLE001 — the API already answers 404 for it
                log(f'rebuild after removal failed: {type(e).__name__} {e}')


def removed_now(profile_or_entry, rows):
    """Is this account (a profile.json, or an index line with its `sources`) removed? By its sources, never its id."""
    keys = set(profile_or_entry.get('sources') or []) if 'cat' not in profile_or_entry else collect.src_keys(profile_or_entry)
    return collect.is_removed(keys, rows, profile_or_entry.get('name'))


def removals():
    with REMOVE:                                    # never read while a line is being appended
        return collect.removed()


def accounts():
    """The network's accounts, one line each, without whoever was removed."""
    f = os.path.join(DATA, 'accounts', 'index.json')
    rows = removals()                                           # a broken removals file: 500, never the removed
    return [e for e in (json.load(open(f, encoding='utf-8')) if os.path.exists(f) else []) if not removed_now(e, rows)]


def refresh(reason):
    """Read the sources, rebuild. One at a time; a second ask while one runs is a no-op."""
    if not LOCK.acquire(blocking=False):
        return False
    try:
        t0 = time.time()
        state(refreshing=True, started=t0, reason=reason)
        log(f'refresh ({reason}): collecting')
        r = subprocess.run([sys.executable, '-m', 'kc.collect'], cwd=APP, capture_output=True, text=True, timeout=3600)
        tail = (r.stdout or '').strip().splitlines()[-1:] or ['']
        log('collect: ' + tail[0] + (f' (exit {r.returncode}: {(r.stderr or "")[-300:]})' if r.returncode else ''))
        if r.returncode:
            state(refreshing=False, last_error=f'collect exit {r.returncode}', finished=time.time())
            return True
        _build(reason)
        state(refreshing=False, finished=time.time(), last_error=None, took=round(time.time() - t0))
        return True
    except Exception as e:                                      # noqa: BLE001
        log(f'refresh failed: {type(e).__name__} {e}')
        try:
            state(refreshing=False, last_error=f'{type(e).__name__}: {e}', finished=time.time())
        except Exception:                                       # noqa: BLE001 — a full disk must not kill the thread
            pass
        return True
    finally:
        LOCK.release()


def scheduler():
    """Build what is there at once — when there is no page yet, or the code that builds it is newer than the page (an
    update of the app never serves a page its old code built); then refresh whenever the data is older than HOURS (a
    failed run waits an hour)."""
    page = os.path.join(DATA, 'site', 'index.html')
    code = max(os.path.getmtime(os.path.join(APP, f)) for f in ('site/app.html', 'kc/site.py', 'kc/collect.py'))
    stale_page = not os.path.exists(page) or os.path.getmtime(page) < code
    if os.path.exists(os.path.join(DATA, 'data.json')) and stale_page and LOCK.acquire(blocking=False):
        try:
            _build('the data already in the store' if not os.path.exists(page) else 'the app is newer than its page')
        except Exception as e:                                  # noqa: BLE001
            log(f'first build failed: {type(e).__name__} {e}')
        finally:
            LOCK.release()
    try:
        state(refreshing=False)
    except Exception:                                           # noqa: BLE001
        pass
    while True:
        try:
            dj = os.path.join(DATA, 'data.json')
            age = time.time() - os.path.getmtime(dj) if os.path.exists(dj) else 1e12
            if age >= HOURS * 3600 and time.time() - (read_state().get('started') or 0) >= 3600:
                refresh('schedule' if age < 1e11 else 'first run')
        except Exception:                                       # noqa: BLE001 — the loop outlives any one run
            log('scheduler: ' + traceback.format_exc(limit=2).replace('\n', ' | '))
        time.sleep(300)


class H(BaseHTTPRequestHandler):
    server_version = 'knesset-cloud'

    def log_message(self, *a):                                  # the edge logs requests; ours would only repeat them
        pass

    def send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        elif isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('X-Robots-Tag', NOINDEX)
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def page(self):
        path = os.path.join(DATA, 'site', 'index.html')
        if not os.path.exists(path):
            s = read_state()
            return self.send(503, '<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="robots" content="noindex">'
                             '<meta http-equiv="refresh" content="30"><title>ענן הכנסת</title><body style="font-family:system-ui;padding:40px">'
                             f'<h1>ענן הכנסת נבנה עכשיו</h1><p>קוראים את המקורות של כל הקולות. זה לוקח כמה דקות; העמוד יתרענן לבד.</p>'
                             f'<p style="opacity:.6">{"בעבודה" if s.get("refreshing") else ""}</p></body></html>', 'text/html; charset=utf-8')
        mtime = os.path.getmtime(path)
        if _gz.get('m') != mtime:
            raw = open(path, 'rb').read()
            _gz.update(m=mtime, raw=raw, gz=gzip.compress(raw, 6))
        extra = {'Cache-Control': 'no-cache', 'Vary': 'Accept-Encoding',
                 'Last-Modified': time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(mtime))}
        if 'gzip' in (self.headers.get('Accept-Encoding') or ''):
            extra['Content-Encoding'] = 'gzip'
            return self.send(200, _gz['gz'], 'text/html; charset=utf-8', extra)
        return self.send(200, _gz['raw'], 'text/html; charset=utf-8', extra)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            self.get()
        except Exception as e:                                  # noqa: BLE001 — an answer, never a dropped connection
            self.send(500, {'error': type(e).__name__})

    def get(self):
        p = self.path.split('?', 1)[0]
        if p == '/healthz':
            s = read_state()
            dj = os.path.join(DATA, 'data.json')
            stale = os.path.exists(dj) and time.time() - os.path.getmtime(dj) > 2 * HOURS * 3600 + 3600
            return self.send(200, {'ok': True, 'built': os.path.exists(os.path.join(DATA, 'site', 'index.html')), 'stale': stale,
                                   **{k: s.get(k) for k in ('posts', 'profiles', 'generated', 'refreshing', 'last_error')}})
        if p == '/robots.txt':
            return self.send(200, 'User-agent: *\nDisallow: /\n', 'text/plain; charset=utf-8')
        if p == '/api/state':
            return self.send(200, read_state())
        if p == '/api/accounts':
            return self.send(200, accounts())
        if p == floor.WELL_KNOWN:                               # its floor in Sky City
            return self.send(200, floor.world(accounts()))
        m = re.match(r'^/api/accounts/([^/]+)$', p)
        if m:
            aid = m.group(1)
            d = os.path.join(DATA, 'accounts', aid)
            if not ID_RE.fullmatch(aid) or not os.path.isdir(d):
                return self.send(404, {'error': 'אין חשבון כזה'})
            try:
                acc = {k: json.load(open(os.path.join(d, k + '.json'), encoding='utf-8')) for k in ('profile', 'posts')}
            except (OSError, ValueError):                       # the accounts were being replaced: ask again
                return self.send(503, {'error': 'נבנה עכשיו, נסו שוב'}, extra={'Retry-After': '5'})
            if removed_now(acc['profile'], removals()):         # hidden at once, before the rebuild lands
                return self.send(404, {'error': 'אין חשבון כזה'})
            return self.send(200, acc)
        if p.startswith('/api/'):
            return self.send(404, {'error': 'not found'})
        return self.page()

    def do_POST(self):
        try:
            self.post()
        except Exception as e:                                  # noqa: BLE001
            self.send(500, {'error': type(e).__name__})

    def post(self):
        p = self.path.split('?', 1)[0]
        try:
            n = max(0, min(int(self.headers.get('Content-Length') or 0), BODY_MAX))
        except ValueError:
            return self.send(400, {'error': 'Content-Length'})
        body = self.rfile.read(n) if n else b''
        if p == '/api/refresh':
            # only the CLI, from inside the container (hooks/refresh): a person, signed in or not, never starts one
            if self.client_address[0] not in ('127.0.0.1', '::1'):
                return self.send(403, {'error': 'refresh: the CLI only'})
            last = read_state().get('started') or 0
            if time.time() - last < 3600:
                return self.send(429, {'error': 'refreshed less than an hour ago', 'started': last})
            threading.Thread(target=refresh, args=('asked',), daemon=True).start()
            return self.send(202, {'ok': True, 'refreshing': True})
        if p not in ('/api/claims', '/api/removals'):
            return self.send(404, {'error': 'not found'})
        # a request from the page itself, about an account that exists
        if not (self.headers.get('Content-Type') or '').startswith('application/json'):
            return self.send(415, {'error': 'application/json'})
        if (self.headers.get('Sec-Fetch-Site') or 'same-origin') not in ('same-origin', 'none'):
            return self.send(403, {'error': 'same-origin only'})
        try:
            c = json.loads(body or b'{}')
        except ValueError:
            return self.send(400, {'error': 'JSON'})
        if not isinstance(c, dict):
            return self.send(400, {'error': 'JSON object'})
        aid = str(c.get('account') or '')
        if not ID_RE.fullmatch(aid) or not os.path.isdir(os.path.join(DATA, 'accounts', aid)):
            return self.send(400, {'error': 'אין חשבון כזה'})
        removal = p == '/api/removals'
        cf = os.path.join(DATA, 'removals.jsonl' if removal else 'claims.jsonl')
        row = {'t': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'account': aid,
               'by': self.headers.get('X-authentik-username') or self.headers.get('X-authentik-email') or '',
               **{k: str(c.get(k) or '')[:500] for k in ('name', 'contact', 'proof', 'note')}}
        if not removal:
            if os.path.exists(cf) and os.path.getsize(cf) > CLAIMS_MAX:
                return self.send(507, {'error': 'requests are full; the office reads them first'})
            with open(cf, 'a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
            return self.send(201, {'ok': True})
        # «זה אני — הסר את הפרופיל»: hidden at once, on the word of whoever asks — an unclaimed profile is ours to
        # take down, never theirs to prove (KNST-15, report C). Kept by the account's SOURCES (its id is built from
        # its rank and moves); the office reads removals.jsonl afterwards. To bring one back: its line goes, on its
        # owner's word only.
        try:
            prof = json.load(open(os.path.join(DATA, 'accounts', aid, 'profile.json'), encoding='utf-8'))
        except (OSError, ValueError):                           # the accounts were being replaced: ask again
            return self.send(503, {'error': 'נבנה עכשיו, נסו שוב'}, extra={'Retry-After': '5'})
        keys = sorted(collect.src_keys(prof))
        if not keys:
            return self.send(400, {'error': 'לחשבון אין מקורות'})
        with REMOVE:
            try:
                rows = collect.removed()
            except ValueError as e:                             # a broken earlier line never loses a new request
                rows = None
                log(f'removal: {e} — recording the new request anyway')
            if rows is not None and collect.is_removed(keys, rows, prof.get('name')):
                return self.send(200, {'ok': True, 'hidden': True})   # already removed: no second line, no second build
            size = os.path.getsize(cf) if os.path.exists(cf) else 0
            if size > CLAIMS_MAX:
                return self.send(507, {'error': 'requests are full; the office reads them first'})
            line = json.dumps({**row, 'profile': prof.get('name'), 'keys': keys}, ensure_ascii=False) + '\n'
            try:
                with open(cf, 'a', encoding='utf-8') as f:
                    f.write(line)
            except OSError:                                     # a full disk: never leave half a line behind
                if os.path.exists(cf):
                    with open(cf, 'r+', encoding='utf-8') as f:
                        f.truncate(size)
                raise
        log(f'removal: {aid} ({prof.get("name")}) hidden at its request')
        REBUILD.set()
        return self.send(201, {'ok': True, 'hidden': True})


if __name__ == '__main__':
    os.makedirs(DATA, exist_ok=True)
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=rebuilder, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', PORT), H).serve_forever()
