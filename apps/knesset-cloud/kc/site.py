"""knesset-cloud — the network's page, and its data organised per account (KNST-14).

build() reads $KC_DATA/data.json (and removals.jsonl) and writes:
  $KC_DATA/site/index.html                 the network: one page, its data inlined (fast, works from one request)
  $KC_DATA/accounts/<id>/profile.json      a source card: the account as its sources describe it, in their own words
                                           (name, their description, their subscriber counts, the photo's link, the
                                           sources) — not claimed by its owner yet
  $KC_DATA/accounts/<id>/posts.json        what it published in the window, as its official feeds give it, each with
                                           its link (media are never copied: they play from the source's own embed)
  $KC_DATA/accounts/index.json             the accounts, one line each
Comments are not copied (KNST-15): they are read at the source, through its own widget or link.
An account removed at its owner's request (removals.jsonl, by its sources) is in none of them, from the build that
follows the request.
Every file is written beside its final name and renamed into place, so the server never serves half of one.
"""
import json
import os
import re
import shutil
import urllib.parse

from . import collect

DATA = collect.DATA
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(APP, 'site')


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)


def _dump(o):
    return json.dumps(o, ensure_ascii=False, separators=(',', ':'))


def _js(o):
    """JSON to inline in a <script>: no `<` (so no `<!--`, `<script`, `</script>` a source wrote can end or derail the
    script) and no `/` (so no `/*…*/` a source wrote can pass for one of the page's placeholders). Still valid JSON."""
    return _dump(o).replace('<', '\\u003c').replace('/', '\\/')


_WEB = re.compile(r'https?://', re.I)


def _url(u):
    """A link or a media address from a source, only when it is http(s): a `javascript:` or a `file:` never reaches the page."""
    return u if isinstance(u, str) and _WEB.match(u) else None


def _clean_post(x):
    for k in ('u', 'cu', 'au', 'th'):
        if k in x:
            x[k] = _url(x[k])
    if x.get('im'):
        x['im'] = [u for u in x['im'] if _url(u)]
    if x.get('v'):
        x['v'] = [[_url(v[0]), _url(v[1]), v[2] if len(v) > 2 else None] for v in x['v'] if isinstance(v, list) and v]
    if x.get('ln'):
        ln = x['ln']
        if not _url(ln.get('u')):
            x.pop('ln')
        else:
            ln['im'] = _url(ln.get('im'))
    return x


PROFILE = ('id', 'cat', 'rank', 'name', 'kind', 'sources', 'about', 'subs', 'avatar', 'fresh', 'n')
# what a post may carry, per source (KNST-15, report A) — whatever an older collection left in data.json (a Telegram
# post's full text, photos, polls, link cards, comment links…) never reaches the page
POST = {'tg': ('id', 'p', 't', 'k', 'tx', 'u'),
        'yt': ('id', 'p', 't', 'k', 'yt', 'ti', 'tx', 'vw', 'u'),
        'pod': ('id', 'p', 't', 'k', 'ti', 'tx', 'th', 'au', 'd', 'u'),
        'rss': ('id', 'p', 't', 'k', 'ti', 'tx', 'th', 'au', 'd', 'u')}


def _post(x):
    kind = x['id'].split(':', 1)[0]
    x = {k: x[k] for k in POST.get(kind, ()) if k in x}
    if kind == 'tg' and x.get('tx'):
        x['tx'] = collect.cut(x['tx'].split('\n', 1)[0], 120)
    return _clean_post(x)


def build():
    data = json.load(open(os.path.join(DATA, 'data.json'), encoding='utf-8'))
    rows = collect.removed()                        # raises on a broken file: the page already served stays
    gone = collect.gone_sources(rows)
    # what the page needs of an account, in its sources' words: nothing the research wrote about a person (its bio,
    # its popularity line), no follower count of ours (KNST-15, report B); `rank` only orders, it is never shown
    every = len(data['profiles'])
    data['profiles'] = [{k: p.get(k) for k in PROFILE} for p in data['profiles'] if not collect.is_removed(collect.src_keys(p), rows, p.get('name'))]
    for p in data['profiles']:
        p['claimed'] = False                        # no account is claimed by its owner yet: no ✓ anywhere (KNST-14)
        p['avatar'] = _url(p.get('avatar'))
    shown = {p['id'] for p in data['profiles']}
    # a post whose source was removed (a feed shared with someone who left) goes with it
    data['posts'] = [y for y in (_post(x) for x in data['posts'] if x.get('p') in shown and isinstance(x.get('id'), str)
                                 and x.get('s') not in gone) if y.get('p')]

    # per account
    by = {}
    for x in data['posts']:
        by.setdefault(x['p'], []).append(x)
    acc_root = os.path.join(DATA, 'accounts')
    staging = acc_root + '.new'
    shutil.rmtree(staging, ignore_errors=True)
    index = []
    for p in data['profiles']:
        posts = by.get(p['id'], [])
        _write(os.path.join(staging, p['id'], 'profile.json'), json.dumps(p, ensure_ascii=False, indent=1))
        _write(os.path.join(staging, p['id'], 'posts.json'), _dump(posts))
        index.append({'id': p['id'], 'name': p['name'], 'hall': p['cat'], 'sources': sorted(collect.src_keys(p)),
                      'subscribers_at_source': p.get('subs'), 'posts': len(posts), 'claimed': False})
    _write(os.path.join(staging, 'index.json'), json.dumps(index, ensure_ascii=False, indent=0))
    old = acc_root + '.old'
    shutil.rmtree(old, ignore_errors=True)
    if os.path.exists(acc_root):
        os.replace(acc_root, old)
    os.replace(staging, acc_root)
    shutil.rmtree(old, ignore_errors=True)

    # the page
    html = open(os.path.join(SITE, 'app.html'), encoding='utf-8').read()
    logo = open(os.path.join(SITE, 'logo.svg'), encoding='utf-8').read().replace('<svg ', '<svg aria-hidden="true" ', 1)
    fav = urllib.parse.quote(open(os.path.join(SITE, 'favicon.svg'), encoding='utf-8').read())
    # one pass over the template, so nothing a source wrote is ever read as a placeholder; two copies of the mark
    # (the phone's bar, the side), each with its own ids, or the hidden one's gradient is the one the visible one
    # points at, and it paints nothing
    logos = iter([logo, logo.replace('-l-', '-l2-')])
    fill = {'/*DATA*/': lambda: _js(data), '{{FAVICON}}': lambda: fav, '{{LOGO}}': lambda: next(logos, logo)}
    html = re.sub(r'/\*DATA\*/|\{\{FAVICON\}\}|\{\{LOGO\}\}', lambda m: fill[m.group(0)](), html)
    _write(os.path.join(DATA, 'site', 'index.html'), html)
    return {'profiles': len(data['profiles']), 'posts': len(data['posts']), 'hidden': every - len(data['profiles']),
            'generated': data['generated'], 'bytes': len(html.encode('utf-8'))}
