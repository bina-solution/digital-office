#!/usr/bin/env python3
"""knesset-cloud (KNST-12, KNST-14) — what the profiles published, from their official feeds only (KNST-15, report A).

  python3 -m kc.collect [--days 7] [--music-days 120] [--only <cat>[,<cat>]] [--refresh]

Window: the last 7 days; the music hall: the last ~4 months (the owner: «כל השירים … שעלו בחודשים האחרונים»).

Sources — feeds the sources publish to be read, never a web page scraped, never a signed-in account:
  YouTube   the channel's RSS feeds (UULF long videos, UUSH shorts; else the channel feed): title, date, the feed's
            description, views. Each video plays through YouTube's own embed. No channel page is read, so the bio,
            the subscribers and the banner stay empty until the office has a YouTube Data API key.
  Telegram  t.me/s/<channel> (Telegram's public preview; it has no feed — flagged for the legal review): per post only
            its id, date, kind, link and first line; the page shows the post through Telegram's official widget.
            The channel's own title, description, subscribers and photo link.
  Podcast   the show's RSS: each episode's original audio URL, duration, artwork, a short summary. A feed or an
            episode that asks not to be listed (itunes:block) is skipped.
  Site RSS  headline + the feed's own summary + link (+ the feed's own image). The article itself is never fetched.
Media are never copied: each post links its media at the source and carries the link to where it was published.

Reads $KC_SEED/profiles.json (the accounts and their sources) and $KC_DATA/removals.jsonl (the accounts removed at
their owners' request, by their sources — never collected again); writes $KC_DATA/data.json; caches each source's
result in $KC_DATA/cache (3 h). In the app: /app/seed and /data.
"""
import concurrent.futures as cf
import datetime as dt
import email.utils
import glob
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
import zoneinfo

DATA = os.environ.get('KC_DATA', '/data')
SEED = os.environ.get('KC_SEED', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'seed'))
CACHE = os.path.join(DATA, 'cache')
CACHE_TTL = 3 * 3600
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36'
NS = {'a': 'http://www.w3.org/2005/Atom', 'm': 'http://search.yahoo.com/mrss/', 'y': 'http://www.youtube.com/xml/schemas/2015',
      'itunes': 'http://www.itunes.com/dtds/podcast-1.0.dtd', 'content': 'http://purl.org/rss/1.0/modules/content/'}
NOW = dt.datetime.now(dt.timezone.utc)


CAP = 40_000_000        # bytes: no answer a source sends is read past this (a feed is far smaller)


def get(url, tries=3, timeout=25, cap=CAP):
    if not re.match(r'https?://', url or ''):
        raise ValueError('http(s) only')
    headers = {'User-Agent': UA, 'Accept-Language': 'he,en;q=0.8'}
    err = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                body = r.read(cap)
                # a site may send it packed though it was not asked to (sites.one.co.il, KNST-38)
                return zlib.decompressobj(31).decompress(body, cap) if r.headers.get('Content-Encoding') == 'gzip' else body
        except urllib.error.HTTPError as e:
            err = e
            if e.code in (400, 401, 403, 404, 406, 410):
                break
            time.sleep(2 * (k + 1))
        except Exception as e:                                  # noqa: BLE001 — one source failing is reported, not fatal
            err = e
            time.sleep(2 * (k + 1))
    raise err


def clean(s, limit):
    s = s or ''
    if '<' not in s and re.search(r'&lt;/?[a-zA-Z][^<>]{0,200}&gt;', s):
        s = html.unescape(s)                                # a feed that escaped its HTML twice (inn.co.il: &amp;lt;p&amp;gt;, KNST-30)
    s = re.sub(r'<i class="emoji"[^>]*><b>(.*?)</b></i>', r'\1', s)
    s = re.sub(r'<br\s*/?>', '\n', s, flags=re.I)
    s = re.sub(r'</(p|div|li|h\d)\s*>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s).replace('\xa0', ' ').replace('‏', '').replace('‎', '')
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r' *\n *', '\n', s)
    s = re.sub(r'\n{3,}', '\n\n', s).strip()
    return cut(s, limit)


def cut(s, limit):
    return s if len(s) <= limit else s[:limit].rsplit(' ', 1)[0].rstrip('.,;:') + '…'


ISRAEL = zoneinfo.ZoneInfo('Asia/Jerusalem')     # two sites write «20:37:00 IST»: their own clock, summer too (KNST-39)


def when(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
        return (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)
    except ValueError:
        pass
    if re.fullmatch(r'\d{4}/\d\d/\d\d \d\d:\d\d:\d\d', s):     # ice.co.il: its own clock, no zone named
        try:
            return dt.datetime.fromisoformat(s.replace('/', '-')).replace(tzinfo=ISRAEL).astimezone(dt.timezone.utc)
        except ValueError:                      # «2026/13/01»: that one item is left out, not its whole source
            return None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:                        # a zone the mail standard does not name; «-0000» is UTC (RFC 5322)
        d = d.replace(tzinfo=ISRAEL if s.endswith((' IST', ' IDT')) else dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def num(s):
    """'574K' → 574000, '1.15M subscribers' → 1150000, '12,345' → 12345."""
    if s is None:
        return None
    m = re.search(r'([\d.,]+)\s*([KMB])?', str(s).replace(' ', ' '), re.I)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(',', ''))
    except ValueError:
        return None
    return int(v * {'K': 1e3, 'M': 1e6, 'B': 1e9}.get((m.group(2) or '').upper(), 1))


# ── YouTube: its RSS feeds ──────────────────────────────────────────────────────────────────────
def yt_rss(query):
    root = ET.fromstring(get(f'https://www.youtube.com/feeds/videos.xml?{query}'))
    out = {}
    for e in root.findall('a:entry', NS):
        vid = e.findtext('y:videoId', '', NS)
        g = e.find('m:group', NS)
        st = g.find('m:community/m:statistics', NS) if g is not None else None
        rt = g.find('m:community/m:starRating', NS) if g is not None else None
        link = e.find('a:link', NS)
        out[vid] = {'ti': clean(e.findtext('a:title', '', NS), 200), 'tx': clean(g.findtext('m:description', '', NS) if g is not None else '', 600),
                    'when': when(e.findtext('a:published', '', NS)), 'vw': num(st.get('views')) if st is not None else None,
                    'lk': num(rt.get('count')) if rt is not None else None, 'short': '/shorts/' in (link.get('href') if link is not None else '')}
    return out


def youtube(src, since):
    cid = src['channel_id']
    errs = []
    rss_long, rss_short = {}, {}
    for query, into in ((f'playlist_id=UULF{cid[2:]}', rss_long), (f'playlist_id=UUSH{cid[2:]}', rss_short)):
        try:
            into.update(yt_rss(query))
        except Exception:                                       # noqa: BLE001 — a channel without shorts has no UUSH feed
            pass
    if not rss_long and not rss_short:                          # old channels: the plain channel feed
        try:
            for k, v in yt_rss(f'channel_id={cid}').items():
                (rss_short if v['short'] else rss_long)[k] = v
        except Exception as e:                                  # noqa: BLE001
            errs.append(f'rss {type(e).__name__}')
    posts, seen = [], set()
    for vid, r in list(rss_long.items()) + list(rss_short.items()):
        if vid in seen or not r.get('when'):
            continue
        seen.add(vid)
        short = r['short'] or vid in rss_short
        posts.append({'id': 'yt:' + vid, 'k': 'short' if short else 'video', 'yt': vid, 'ti': r['ti'], 'tx': r['tx'], 'vw': r['vw'],
                      'lk': r['lk'], 'when': r['when'], 'u': f"https://www.youtube.com/{'shorts/' + vid if short else 'watch?v=' + vid}"})
    return posts, {}, errs


# ── Telegram public channel ─────────────────────────────────────────────────────────────────────
MSG = re.compile(r'<div class="tgme_widget_message_wrap.*?(?=<div class="tgme_widget_message_wrap|<div class="tgme_widget_messages_helper|\Z)', re.S)


def tg_meta(page):
    t = re.search(r'tgme_channel_info_header_title"><span dir="auto">(.*?)</span>', page, re.S)
    d = re.search(r'tgme_channel_info_description">(.*?)</div>', page, re.S)
    subs = re.search(r'counter_value">([^<]+)</span> <span class="counter_type">subscribers', page)
    ph = re.search(r'tgme_page_photo_image[^>]*>\s*<img src="([^"]+)"', page)
    return {'title': clean(t.group(1), 120) if t else None, 'about': clean(d.group(1), 1200) if d else '',
            'fl': num(subs.group(1)) if subs else None, 'avatar': ph.group(1) if ph else None}


def tg_msg(b):
    """One post: its id, date, kind, link and first line — nothing else is kept (KNST-15, report A). The page shows the
    post itself through Telegram's official widget (data-telegram-post), which Telegram serves."""
    post = re.search(r'data-post="([^"]+)"', b)
    t = re.search(r'<time[^>]*datetime="([^"]+)"', b)
    if not post or not t:
        return None
    txt = re.search(r'<div class="tgme_widget_message_text js-message_text"[^>]*>(.*?)</div>', b, re.S) or \
        re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', b, re.S)
    # a channel's own link to the post's comments on its site ("6 תגובות" → …#comments) is a link, not text
    raw = re.sub(r'<a href="[^"]+#comments"[^>]*>[^<]{1,30}</a>\s*$', '', txt.group(1) if txt else '')
    first = cut(next((ln.strip() for ln in clean(raw, 4000).split('\n') if ln.strip()), ''), 120)
    kind = 'poll' if 'tgme_widget_message_poll' in b else \
        'video' if 'tgme_widget_message_video_player' in b or 'tgme_widget_message_roundvideo' in b else \
        'photo' if 'tgme_widget_message_photo_wrap' in b else 'audio' if '<audio' in b else 'text'
    if not first and kind == 'text' and 'tgme_widget_message_link_preview' not in b:
        return None                                             # a service line («pinned a message»), not a post
    return {'id': 'tg:' + post.group(1), 'k': kind, 'tx': first, 'u': 'https://t.me/' + post.group(1),
            'when': when(t.group(1)), '_n': int(post.group(1).rsplit('/', 1)[1])}


def telegram(src, since):
    name, out, before, meta = src['username'], [], '', {}
    for _ in range(30):                                         # back until the window is covered (≤30 pages ≈ 600 posts)
        page = get(f'https://t.me/s/{name}{before}').decode('utf-8', 'replace')
        if not meta:
            meta = tg_meta(page)
        msgs = [m for m in (tg_msg(b) for b in MSG.findall(page)) if m]
        if not msgs:
            break
        out += msgs
        oldest = min(m['when'] for m in msgs if m['when'])
        first = min(m['_n'] for m in msgs)
        if oldest < since or first <= 1:
            break
        before = f'?before={first}'
    for m in out:
        m.pop('_n', None)
    return out, meta, []


# ── podcast / site RSS ──────────────────────────────────────────────────────────────────────────
def blocked(el):
    """A feed or an episode that asks podcast directories not to list it (<itunes:block>Yes</itunes:block>)."""
    return el is not None and (el.findtext('itunes:block', '', NS) or '').strip().lower() == 'yes'


PREFIXES = {'atom': NS['a'], 'media': NS['m'], 'itunes': NS['itunes'], 'content': NS['content'], 'dc': 'http://purl.org/dc/elements/1.1/'}


def tree(body):
    """A feed's tree. One that uses a prefix and never says what it is (ice.co.il: atom, dc, media) is read as if it did."""
    try:
        return ET.fromstring(body)
    except ET.ParseError as e:
        head = re.search(rb'<(rss|feed)\b[^>]*', body)
        if 'unbound prefix' not in str(e) or not head:
            raise
    said = {x.decode() for x in re.findall(rb'xmlns:([\w.-]+)\s*=', head[0])}
    used = {x.decode() for x in re.findall(rb'<([A-Za-z][\w.-]*):', body)} - said
    more = ''.join(f' xmlns:{x}="{PREFIXES.get(x, "urn:unsaid:" + x)}"' for x in sorted(used))
    return ET.fromstring(body[:head.end()] + more.encode() + body[head.end():])


def rss(src, since, podcast):
    root = tree(get(src['feed'] if podcast else src['url']))
    ch = root.find('channel')
    if blocked(ch):
        return [], {}, ['the feed asks not to be listed (itunes:block)']
    items = ch.findall('item') if ch is not None else root.findall('a:entry', NS)
    meta = {}
    if ch is not None:
        im = ch.find('itunes:image', NS)
        meta = {'title': clean(ch.findtext('title') or '', 120), 'avatar': im.get('href') if im is not None else ch.findtext('image/url'),
                'about': clean(ch.findtext('itunes:summary', '', NS) or ch.findtext('description') or '', 1200)}
    out = []
    for it in items:
        if blocked(it):
            continue
        date = it.findtext('pubDate') or it.findtext('a:published', '', NS) or it.findtext('a:updated', '', NS)
        w = when(date)
        if not w:
            continue
        title = clean(it.findtext('title') or it.findtext('a:title', '', NS), 240)
        # the feed's own summary — never the full text (content:encoded), never the article's page
        desc = it.findtext('description') or it.findtext('a:summary', '', NS) or it.findtext('itunes:summary', '', NS) or ''
        link = (it.findtext('link') or (it.find('a:link', NS).get('href') if it.find('a:link', NS) is not None else '') or '').strip()
        img = None
        for tag in ('itunes:image', 'm:thumbnail', 'm:content'):
            el = it.find(tag, NS)
            if el is not None and (el.get('href') or el.get('url')) and not (el.get('type') or '').startswith(('audio', 'video')):
                img = el.get('href') or el.get('url')
                break
        enc = it.find('enclosure')
        audio = enc.get('url') if enc is not None and (enc.get('type') or '').startswith('audio') else None
        if enc is not None and (enc.get('type') or '').startswith('image'):
            img = img or enc.get('url')
        if not img:
            m = re.search(r'<img[^>]+src="([^"]+)"', desc)
            img = html.unescape(m.group(1)) if m else None
        out.append({'id': ('pod:' if podcast else 'rss:') + (it.findtext('guid') or link or title)[:160], 'k': 'podcast' if podcast and audio else 'article',
                    'ti': title, 'tx': clean(desc, 600 if podcast else 280), 'th': img or (meta.get('avatar') if podcast else None),
                    'au': audio, 'd': it.findtext('itunes:duration', '', NS) or None, 'u': link or None, 'when': w})
    return out, meta, []


# ── one profile ─────────────────────────────────────────────────────────────────────────────────
def src_key(s):
    """One source, as itself: «telegram:ynetalerts», «youtube:uc…», «podcast:https://…»."""
    v = s.get('channel_id') or s.get('username') or s.get('feed') or s.get('url')
    return f"{s.get('type')}:{str(v).strip().lower()}" if v else None


def src_keys(p):
    """What an account IS, across any reshuffle of the seed: its sources — never its id, which is built from its rank
    and changes when the hall is reordered."""
    return {k for k in (src_key(s) for s in p.get('sources') or []) if k}


def removed():
    """The removals at their owners' request («זה אני — הסר את הפרופיל»): $KC_DATA/removals.jsonl, one JSON object a
    line, written by the server, each with the removed account's sources as `keys`. One set of keys per removal.
    Fails CLOSED: a line that does not parse raises, and the run stops — a broken file never brings a removed person
    back. A line still being appended (no newline yet) is waited for, never read half."""
    path = os.path.join(DATA, 'removals.jsonl')
    if not os.path.exists(path):
        return []
    for _ in range(5):
        text = open(path, encoding='utf-8').read()
        if not text or text.endswith('\n'):
            break
        time.sleep(0.4)
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError as e:
            raise ValueError(f'removals.jsonl line {n} does not parse ({e}) — nothing is built until it does') from None
        if not isinstance(r, dict) or not isinstance(r.get('keys'), list) or not r['keys']:
            raise ValueError(f'removals.jsonl line {n}: not a removal with its keys — nothing is built until it is')
        rows.append((frozenset(str(k) for k in r['keys']), str(r.get('profile') or '').strip()))
    return rows


def gone_sources(rows):
    """Every source someone asked to remove: never read again, for any account that shares it."""
    return set().union(*(k for k, _ in rows)) if rows else set()


def is_removed(keys, rows, name=None):
    """An account is removed when it is the one that was removed, by what it is: ALL its sources inside ONE removal
    (itself, or a twin on the same sources), or the same name sharing a source with it (one outlet in two halls, each
    with its own extra feed). Never because it shares one feed with someone else who left: a co-host keeps his
    profile, and only the shared feed stops (gone_sources)."""
    keys, name = set(keys), (name or '').strip()
    return bool(keys) and any(keys <= k or (name and name == n and keys & k) for k, n in rows)


def cached(src, days, fn):
    # 'feeds-1': what a source gives since KNST-15 (official feeds only) — a copy cached before it is never read again
    key = hashlib.sha1(json.dumps(['feeds-1', src, days], sort_keys=True).encode()).hexdigest()[:16]
    path = os.path.join(CACHE, key + '.json')
    refresh = '--refresh' in sys.argv or ('--refresh-type' in sys.argv and src['type'] in sys.argv[sys.argv.index('--refresh-type') + 1].split(','))
    if not refresh and os.path.exists(path) and time.time() - os.path.getmtime(path) < CACHE_TTL:
        c = json.load(open(path, encoding='utf-8'))
        for x in c['posts']:
            x['when'] = when(x['when'])
        return c['posts'], c['meta'], c['errs']
    posts, meta, errs = fn()
    os.makedirs(CACHE, exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:      # a run killed half-way never leaves half a cache
        json.dump({'posts': [{**x, 'when': x['when'].isoformat() if x.get('when') else None} for x in posts], 'meta': meta, 'errs': errs},
                  f, ensure_ascii=False)
    os.replace(path + '.tmp', path)
    return posts, meta, errs


def collect(p, days, gone=frozenset()):
    since = NOW - dt.timedelta(days=days)
    posts, metas, errs = [], [], []
    for s in p['sources']:
        key = src_key(s)
        if key in gone:                                         # someone removed this source: it is never read again
            continue
        fn = {'youtube': lambda s=s: youtube(s, since), 'telegram': lambda s=s: telegram(s, since),
              'podcast': lambda s=s: rss(s, since, True), 'rss': lambda s=s: rss(s, since, False)}[s['type']]
        try:
            got, meta, e = cached(s, days, fn)
            for x in got:
                x['s'] = key                                    # its source: a later removal of it drops the post
            posts += got
            metas.append((s['type'], meta or {}))
            errs += [f"{s['type']}: {x}" for x in e]
        except Exception as e:                                  # noqa: BLE001
            errs.append(f"{s['type']}: {type(e).__name__} {str(e)[:70]}")
    seen, uniq = set(), []
    for x in sorted((x for x in posts if x.get('when')), key=lambda x: x['when'], reverse=True):
        if x['id'] in seen:
            continue
        seen.add(x['id'])
        uniq.append(x)
    week = [x for x in uniq if x['when'] >= since]
    fresh = bool(week)
    if not week:                                                # nothing in the window: their latest, marked as older
        week = uniq[:6 if p['cat'] == 'music' else 3]
    for x in week:
        x['p'] = p['id']
        x['t'] = int(x.pop('when').timestamp())
        for k in [k for k, v in x.items() if v in (None, '', [], 0) and k not in ('t',)]:
            x.pop(k)
    # what the profile says about itself, in its sources' own words — never ours (KNST-15, report B)
    p['about'] = next((m['about'] for _, m in metas if m.get('about')), '')
    subs = {}
    for t, m in metas:                                          # each count where it was counted: «N מנויים בטלגרם»
        if m.get('fl'):
            subs[t] = max(subs.get(t, 0), m['fl'])
    p['subs'] = subs or None
    # the photo as a source links it now (Telegram's links are signed and age); the seed's link to it otherwise
    p['avatar'] = next((m['avatar'] for _, m in metas if m.get('avatar')), None) or p.get('avatar')
    p['fresh'], p['n'], p['errors'] = fresh, len(week), errs
    return week


def main():
    global NOW
    NOW = dt.datetime.now(dt.timezone.utc)
    days = int(sys.argv[sys.argv.index('--days') + 1]) if '--days' in sys.argv else 7
    mdays = int(sys.argv[sys.argv.index('--music-days') + 1]) if '--music-days' in sys.argv else 120
    only = set(sys.argv[sys.argv.index('--only') + 1].split(',')) if '--only' in sys.argv else None
    rows = removed()                                            # raises on a broken file: nothing is collected then
    gone = gone_sources(rows)
    profiles = []
    for p in json.load(open(os.path.join(SEED, 'profiles.json'), encoding='utf-8')):
        if p.get('drop') or (only and p['cat'] not in only):
            continue
        p['id'] = f"{p['cat']}-{p['rank']:02d}"
        if is_removed(src_keys(p), rows, p.get('name')):        # removed at its owner's request: never read again
            continue
        profiles.append(p)
    dup = [i for i in {p['id'] for p in profiles} if sum(q['id'] == i for q in profiles) > 1]
    if dup:
        sys.exit(f'[collect] duplicate ids: {dup}')
    print(f'[collect] {len(profiles)} profiles · window {days} days (music {mdays}) · since {NOW - dt.timedelta(days=days):%Y-%m-%d}', flush=True)
    posts, done, t0 = [], 0, time.time()
    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(collect, p, mdays if p['cat'] == 'music' else days, gone): p for p in profiles}
        for fu in cf.as_completed(futs):
            p = futs[fu]
            done += 1
            try:
                got = fu.result()
            except Exception as e:                              # noqa: BLE001
                got, p['errors'], p['fresh'], p['n'] = [], [f'{type(e).__name__} {e}'], False, 0
            posts += got
            kinds = {}
            for x in got:
                kinds[x['k']] = kinds.get(x['k'], 0) + 1
            print(f"[{done:3d}/{len(profiles)} {time.time() - t0:4.0f}s] {p['id']:<16} {p['name'][:22]:<22} {len(got):4d} "
                  f"{'' if p['fresh'] else '(older) '}{kinds} subs={p.get('subs')} {'; '.join(p['errors'])[:120]}", flush=True)
    out = {'generated': NOW.isoformat(), 'since': (NOW - dt.timedelta(days=days)).isoformat(),
           'music_since': (NOW - dt.timedelta(days=mdays)).isoformat(), 'profiles': profiles,
           'posts': sorted(posts, key=lambda x: x['t'], reverse=True)}
    os.makedirs(DATA, exist_ok=True)
    tmp = os.path.join(DATA, 'data.json.tmp')
    json.dump(out, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, os.path.join(DATA, 'data.json'))       # a reader never sees half a file
    kinds = {}
    for x in posts:
        kinds[x['k']] = kinds.get(x['k'], 0) + 1
    print(f"[collect] done in {time.time() - t0:.0f}s: {len(posts)} posts from {sum(1 for p in profiles if p['n'])} profiles; {kinds}; "
          f"{sum(1 for p in profiles if not p['fresh'])} had nothing in the window; {sum(1 for p in profiles if p['errors'])} with a source error",
          flush=True)


if __name__ == '__main__':
    main()
