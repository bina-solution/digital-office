"""floor — the floor of «ענן הכנסת» in Sky City, and the things it gives to build with there (DGO-4700, msg 9269).

`GET /.well-known/world.json` (apps/skycity/giving.py says what it is). Its far half is the network's control room: a wall of
screens, two rows of stations, and on each a hall of the network. The half by the lift is whoever reads: a room to a kind of
content — music, podcasts, radio, columns, and a room of newspapers with sofas, where a paper that is touched opens. When the
network's client is an app of its own, those rooms are its floor (`rooms`).

What a thing shows is a page of the network, by its address there. Only halls and outlets have their name here (a paper, a
station), never a person: a world keeps what it was told for hours, and a person who asked to be removed is gone at once. An
outlet that is not in the network now, or was removed, has no paper on the table. No media and no post is copied (AGENT.md).

Lengths are metres from the floor's middle: x to the lift, z to the south; t is where a face looks, 0 south, 90 east.
"""
import math

WELL_KNOWN, SCHEMA = '/.well-known/world.json', 'world.v1'
HALLS = {'news': 'חדשות', 'politics': 'פוליטיקה', 'journalists': 'עיתונאים ופרשנים', 'economy': 'כלכלה ועסקים', 'music': 'מוזיקה', 'podcasts': 'פודקאסטים',
         'torah': 'תורה ויהדות', 'entertainment': 'בידור וקומדיה', 'nature': 'טבע וטיולים', 'science': 'מדע וטכנולוגיה', 'sport': 'ספורט'}
PAPERS = ('ישראל היום', 'הארץ', 'מעריב', 'גלובס', 'כלכליסט', 'TheMarker', 'ynet', 'כיכר השבת')      # what one leafs through, by the name the network has it
STATIONS = ('לקוח לדוגמה', 'כאן חדשות', 'בוקר חדש – eco99fm', 'ספורט 107.5 רדיו חיפה')                 # who broadcasts on the radio


def hall(k):
    return {'path': f'/#/m/{k}', 'name': HALLS[k]}


def _monitor(x, z, turn, bars):
    """One of a station's screens: lines of a list and a graph, as the network's own page has them, lit."""
    out = [['box', 'black', x, 0.86, z, 0.66, 0.4, 0.03, turn], ['box', 'black', x, 0.76, z, 0.05, 0.12, 0.05, turn]]
    c, s = math.cos(turn), math.sin(turn)
    at = lambda u, f: (round(x + u * c + f * s, 3), round(z - u * s + f * c, 3))
    for i, w in enumerate(bars):
        px, pz = at(0.27 - w / 2, 0.018)
        out.append(['box', ('daylight', 'book2', 'book1')[i % 3], px, round(1.17 - i * 0.055, 3), pz, w, 0.026, 0.006, turn])
    return out


def _paper(x, y, z, turn=0, tilt=0.0):
    """A folded newspaper: its head and its columns."""
    return [['box', 'paper', x, y, z, 0.3, 0.018, 0.4, turn, 0, tilt]]


SHAPES = [
    {'id': 'knesset-cloud-station', 'he': 'עמדת בקרה', 'en': 'Control station', 'w': 2.6, 'd': 1.25, 'h': 1.28, 'holds': 'app', 'top': 0.74,
     'make': [['box', 'walnut', 0, 0.7, 0.12, 1.3, 0.04, 0.7], ['box', 'walnut', -0.95, 0.7, 0.26, 0.78, 0.04, 0.66, 0.42], ['box', 'walnut', 0.95, 0.7, 0.26, 0.78, 0.04, 0.66, -0.42],
              ['box', 'black', 0, 0, -0.16, 1.3, 0.7, 0.05], ['box', 'black', -0.98, 0, 0.0, 0.74, 0.7, 0.05, 0.42], ['box', 'black', 0.98, 0, 0.0, 0.74, 0.7, 0.05, -0.42],
              *_monitor(0, -0.08, 0, (0.5, 0.42, 0.46, 0.3, 0.38)), *_monitor(-0.72, 0.08, 0.42, (0.34, 0.5, 0.26, 0.44)), *_monitor(0.72, 0.08, -0.42, (0.48, 0.3, 0.4, 0.22)),
              ['box', 'black', 0, 0.74, 0.28, 0.44, 0.02, 0.15], *[['box', ('glow', 'book1', 'book3')[i % 3], -0.86 + (i % 4) * 0.07, 0.742, 0.34 + (i // 4) * 0.07, 0.04, 0.012, 0.04] for i in range(8)]]},
    {'id': 'knesset-cloud-seat', 'he': 'כיסא מפעיל', 'en': "Operator's chair", 'w': 0.6, 'd': 0.6, 'h': 1.15,
     'make': [*[['beam', 'black', 0, 0.06, 0, x, 0.04, z, 0.05, 0.03] for x, z in ((0.27, 0), (0.08, 0.26), (-0.22, 0.16), (-0.22, -0.16), (0.08, -0.26))], ['tube', 'steel', 0, 0.05, 0, 0, 0.45, 0, 0.03, 10],
              ['box', 'seat', 0, 0.45, 0.02, 0.5, 0.08, 0.48], ['box', 'seat', 0, 0.56, -0.23, 0.46, 0.58, 0.07, 0, 0, -0.12], *[['box', 'black', s * 0.27, 0.66, 0, 0.05, 0.03, 0.3] for s in (-1, 1)], *[['box', 'black', s * 0.27, 0.46, 0.02, 0.03, 0.2, 0.04] for s in (-1, 1)]]},
    {'id': 'knesset-cloud-mic', 'he': 'מיקרופון שולחני', 'en': 'Desk microphone', 'small': True, 'w': 0.2, 'd': 0.2, 'h': 0.42,
     'make': [['tube', 'black', 0, 0, 0, 0, 0.02, 0, 0.08, 20], ['tube', 'steel', 0, 0.02, 0, 0, 0.24, 0, 0.01, 8], ['tube', 'black', 0, 0.23, 0, 0, 0.36, 0.05, 0.035, 14], ['ball', 'steel', 0, 0.38, 0.06, 0.045]]},
    {'id': 'knesset-cloud-headphones', 'he': 'אוזניות', 'en': 'Headphones', 'small': True, 'w': 0.22, 'd': 0.2, 'h': 0.1,
     'make': [*[['tube', 'black', s * 0.075, 0.045, 0, s * 0.1, 0.045, 0, 0.045, 16] for s in (-1, 1)], ['beam', 'black', -0.09, 0.05, 0, -0.05, 0.05, -0.1, 0.02, 0.012], ['beam', 'black', 0.09, 0.05, 0, 0.05, 0.05, -0.1, 0.02, 0.012], ['box', 'black', 0, 0.038, -0.105, 0.12, 0.014, 0.02]]},
    {'id': 'knesset-cloud-onair', 'he': 'שלט שידור', 'en': 'On-air sign', 'holds': 'words', 'w': 0.9, 'd': 0.4, 'h': 2.3, 'face': {'w': 0.78, 'h': 0.26, 'y': 2.12, 'z': 0.045},
     'make': [['tube', 'steel', 0, 0, 0, 0, 0.03, 0, 0.18, 20], ['tube', 'steel', 0, 0.02, 0, 0, 1.96, 0, 0.018, 8], ['box', 'black', 0, 1.95, 0, 0.86, 0.34, 0.08], *[['box', 'book3', 0, y, 0.042, 0.84, 0.012, 0.006] for y in (1.965, 2.265)]]},
    {'id': 'knesset-cloud-radio', 'he': 'רדיו', 'en': 'Radio', 'small': True, 'holds': 'both', 'w': 0.6, 'd': 0.24, 'h': 0.4, 'face': {'w': 0.24, 'h': 0.07, 'y': 0.27, 'z': 0.118},
     'make': [['box', 'walnut', 0, 0.02, 0, 0.58, 0.34, 0.22], ['tube', 'walnut', 0, 0.36, -0.11, 0, 0.36, 0.11, 0.05, 14], *[['box', 'birch', -0.26 + i * 0.025, 0.06, 0.112, 0.01, 0.26, 0.006] for i in range(6)], ['box', 'glow', 0.08, 0.2, 0.111, 0.3, 0.012, 0.006],
              *[['tube', 'duct', x, 0.12, 0.11, x, 0.12, 0.135, 0.032, 18] for x in (0, 0.18)], *[['box', 'black', s * 0.24, 0, 0, 0.04, 0.02, 0.18] for s in (-1, 1)], ['tube', 'steel', 0.24, 0.36, -0.06, 0.34, 0.4, -0.06, 0.006, 6]]},
    {'id': 'knesset-cloud-turntable', 'he': 'פטיפון', 'en': 'Record player', 'holds': 'app', 'w': 1.3, 'd': 0.5, 'h': 0.95,
     'make': [['box', 'walnut', 0, 0.16, 0, 1.26, 0.6, 0.46], *[['box', 'black', x, 0, z, 0.04, 0.16, 0.04] for x in (-0.56, 0.56) for z in (-0.17, 0.17)], ['box', 'birch', 0.3, 0.76, 0, 0.5, 0.07, 0.4], ['tube', 'black', 0.26, 0.83, 0, 0.26, 0.845, 0, 0.165, 34], ['tube', 'book3', 0.26, 0.845, 0, 0.26, 0.848, 0, 0.05, 20],
              ['beam', 'duct', 0.48, 0.87, -0.14, 0.38, 0.86, 0.06, 0.014, 0.014], ['tube', 'duct', 0.48, 0.83, -0.14, 0.48, 0.88, -0.14, 0.022, 12], *[['box', ('book1', 'book2', 'book3', 'book4', 'paper')[(i * 3) % 5], -0.55 + i * 0.028, 0.22, 0.03, 0.02, 0.33, 0.35] for i in range(16)], ['box', 'black', -0.33, 0.21, 0.225, 0.5, 0.36, 0.004]]},
    {'id': 'knesset-cloud-records', 'he': 'מדף תקליטים', 'en': 'Records', 'holds': 'app', 'w': 1.9, 'd': 0.42, 'h': 1.55,
     'make': [*[['box', 'walnut', x, 0, 0, 0.035, 1.55, 0.4] for x in (-0.93, 0, 0.93)], *[['box', 'walnut', 0, y, 0, 1.86, 0.03, 0.4] for y in (0.05, 0.55, 1.05, 1.52)],
              *[['box', ('book1', 'book2', 'book3', 'book4', 'paper', 'black')[(i * 5 + n * 2) % 6], round(-0.88 + (i + (i > 15)) * 0.0545, 3), y, 0.02, 0.04, 0.36, 0.33] for n, y in enumerate((0.08, 0.58, 1.08)) for i in range(32)]]},
    {'id': 'knesset-cloud-rack', 'he': 'מתקן עיתונים', 'en': 'Newspaper stand', 'holds': 'app', 'w': 1.5, 'd': 0.6, 'h': 1.7,
     'make': [*[['box', 'black', s * 0.72, 0, 0, 0.04, 1.7, 0.5] for s in (-1, 1)], *[['box', 'walnut', 0, y, 0.06 - n * 0.07, 1.4, 0.03, 0.2] for n, y in enumerate((0.3, 0.72, 1.14))], ['box', 'black', 0, 1.6, -0.12, 1.4, 0.1, 0.2],
              *[['box', 'paper', -0.48 + i * 0.48, y + 0.03, 0.05 - n * 0.07, 0.4, 0.34, 0.03, 0, 0, -0.3] for n, y in enumerate((0.3, 0.72, 1.14)) for i in range(3)],
              *[['box', 'black', -0.48 + i * 0.48, y + 0.3, 0.012 - n * 0.07 + 0.0, 0.32, 0.03, 0.03, 0, 0, -0.3] for n, y in enumerate((0.3, 0.72, 1.14)) for i in range(3)]]},
    {'id': 'knesset-cloud-paper', 'he': 'עיתון', 'en': 'Newspaper', 'small': True, 'holds': 'both', 'w': 0.32, 'd': 0.42, 'h': 0.05, 'face': {'w': 0.27, 'h': 0.085, 'y': 0.0215, 'z': -0.13, 'lean': -1.5708},
     'make': [*_paper(0, 0, 0), *[['box', 'steel', -0.095 + c * 0.095, 0.0185, -0.045 + r * 0.03, 0.082, 0.001, 0.012] for c in range(3) for r in range(7) if (c, r) not in ((1, 0), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2))], ['box', 'book2', 0.05, 0.0185, -0.015, 0.176, 0.001, 0.085]]},
]

GIVES = [('station', 'knesset-cloud-station', 'news'), ('turntable', 'knesset-cloud-turntable', 'music'), ('records', 'knesset-cloud-records', 'music'), ('rack', 'knesset-cloud-rack', 'news')]


def _at(i, p, x, z, t=0, **more):
    return {'i': i, 'p': p, 'x': x, 'z': z, 't': t, **more}


def control():
    """The network's control room, the far half: the network on the wall, a hall to a screen, and two rows of stations."""
    side = [('economy', -14.2), ('science', -11.6), ('sport', -9.0)], [('torah', -14.2), ('nature', -11.6), ('entertainment', -9.0)]
    rows = [(-11.2, ('news', 'politics', 'journalists')), (-8.0, ('music', 'podcasts', 'economy'))]
    return [
        _at('wall-0', 'mural', -16.6, 0, 90, path='/', name='ענן הכנסת'), _at('wall-n', 'wall', -16.4, -6.8, 90, **hall('politics')), _at('wall-s', 'wall', -16.4, 6.8, 90, **hall('news')),
        *[_at(f'side-n-{k}', 'screen', x, -10.8, 0, **hall(k)) for k, x in side[0]], *[_at(f'side-s-{k}', 'screen', x, 10.8, 180, **hall(k)) for k, x in side[1]],
        *[p for x, halls in rows for k, z in zip(halls, (-3.4, 0, 3.4)) for p in (_at(f'station-{x:.0f}-{k}', 'knesset-cloud-station', x, z, 90, **hall(k)), _at(f'seat-{x:.0f}-{k}', 'knesset-cloud-seat', x + 1.1, z, 270))],
        *[_at(f'glass-{n}', 'glass', -5.6, z, 90) for n, z in enumerate((-10, -7, 7, 10))], _at('control-sign', 'sign', -5.4, -4.6, 90, text='חדר הבקרה'),
    ]


def rooms(outlets):
    """A room to a kind of content. `outlets`: {name: id} of what is in the network now."""
    papers, stations = [(n, outlets[n]) for n in PAPERS if n in outlets], [(n, outlets[n]) for n in STATIONS if n in outlets]
    page = lambda aid: f'/#/p/{aid}'
    out = [
        *[_at(f'between-{n}', 'partition', x, z, 90) for n, (x, z) in enumerate(((9.5, -10), (9.5, -7), (2.3, -10), (2.3, -7)))],
        # music
        _at('music-wall', 'canvas', 13.2, -11.2, 0, **hall('music')), _at('music-player', 'knesset-cloud-turntable', 16.2, -8.4, 270, **hall('music')), _at('music-records', 'knesset-cloud-records', 16.4, -5.8, 270, **hall('music')),
        _at('music-speaker-a', 'speaker', 10.2, -11), _at('music-speaker-b', 'speaker', 16.2, -11), _at('music-rug', 'rug', 13, -8.2), _at('music-sofa', 'sofa', 13, -6.6, 180), _at('music-low', 'low', 13, -8.2), _at('music-sign', 'sign', 10.9, -4.9, 0, text='מוזיקה'),
        # podcasts
        _at('pod-wall', 'canvas', 5.9, -11.2, 0, **hall('podcasts')), _at('pod-table', 'round', 5.9, -8),
        *[_at(f'pod-mic-{n}', 'knesset-cloud-mic', 5.9 + x, -8 + z, t, y=0.75) for n, (x, z, t) in enumerate(((0, 0.42, 0), (0.42, 0, 90), (0, -0.42, 180), (-0.42, 0, 270)))],
        *[_at(f'pod-phones-{n}', 'knesset-cloud-headphones', 5.9 + x, -8 + z, t, y=0.75) for n, (x, z, t) in enumerate(((0.3, 0.36, 40), (-0.3, -0.36, 220)))],
        *[_at(f'pod-chair-{n}', 'armchair', 5.9 + x, -8 + z, t) for n, (x, z, t) in enumerate(((1.6, 0, 270), (-1.6, 0, 90), (0, 1.6, 180)))], _at('pod-sign', 'sign', 3.6, -4.9, 0, text='פודקאסטים'),
        # columns: whoever writes, to read by a lamp
        _at('read-wall', 'canvas', 16.7, 0.8, 270, **hall('journalists')), _at('read-chair', 'armchair', 14, 0, 90), _at('read-lamp', 'lamp', 14, -1.1), _at('read-low', 'low', 14.2, 1.3, 90), _at('read-sign', 'sign', 15.4, -2.7, 270, text='כתבות וטורים'),
    ]
    # radio: a station to a receiver
    out += [_at('radio-table', 'counter', -1.6, -9.6), _at('radio-back-0', 'slats', -3.1, -11.2), _at('radio-back-1', 'slats', -0.1, -11.2), _at('radio-air', 'knesset-cloud-onair', 1.4, -8.4, text='בשידור'), _at('radio-chair-a', 'armchair', -3, -6.8, 160), _at('radio-chair-b', 'armchair', -0.2, -6.8, 200), _at('radio-sign', 'sign', -3.8, -4.9, 0, text='רדיו')]
    out += [_at(f'radio-{n}', 'knesset-cloud-radio', -3.1 + n * 1.0, -9.6, 0, y=0.92, path=page(aid), text=name[:24]) for n, (name, aid) in enumerate(stations)]
    # the newspapers: sofas round the tables, and a paper to a paper
    out += [_at('paper-rug-a', 'rug', -2.6, 7.6), _at('paper-rug-b', 'rug', 1.4, 7.6), _at('paper-sofa-a', 'sofa', -2.6, 9.6, 180), _at('paper-sofa-b', 'sofa', 1.4, 9.6, 180), _at('paper-sofa-c', 'sofa', -4.7, 7.4, 90),
            _at('paper-table-a', 'table', -2.6, 7.6), _at('paper-table-b', 'table', 1.4, 7.6), _at('paper-rack', 'knesset-cloud-rack', -0.6, 11.0, 180, **hall('news')), _at('paper-lamp', 'lamp', -4.8, 9.6), _at('paper-pot', 'pot', 3.4, 10.6), _at('paper-sign', 'sign', -4.4, 5.2, 0, text='עיתונים')]
    out += [_at(f'paper-{n}', 'knesset-cloud-paper', (-2.6 if n < 4 else 1.4) - 0.6 + (n % 4) * 0.4, 7.62, 180, y=0.75, path=page(aid), text=name) for n, (name, aid) in enumerate(papers)]
    return out


def world(accounts):
    """`accounts`: the network's list as its API gives it, whoever was removed already out of it."""
    outlets = {a['name']: a['id'] for a in accounts if isinstance(a, dict) and isinstance(a.get('name'), str) and isinstance(a.get('id'), str) and a['name'] in PAPERS + STATIONS}
    names = {s['id']: s for s in SHAPES}
    pieces = [{'id': i, 'he': names[on]['he'], 'en': names[on]['en'], 'on': on, 'path': hall(k)['path']} for i, on, k in GIVES]
    pieces += [{'id': f'hall-{k}', 'he': he, 'en': k.capitalize(), 'on': 'wall', 'path': hall(k)['path']} for k, he in HALLS.items()]
    return {'schema': SCHEMA, 'shapes': SHAPES, 'pieces': pieces, 'floor': [_at('desk', 'desk', 6.4, 1.6, 90), *control(), *rooms(outlets)]}
