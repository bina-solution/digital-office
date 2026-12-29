#!/usr/bin/env python3
"""patches/small-spinner.py on a small bundle of the shape Plane's has (DGO-2989).

    python3 -m pytest apps/project-pln/test_small_spinner.py -q

Held: the two marks take the GIFs' place, by a name of their own bytes, wherever the bundle names them, and the page draws
them itself until the app does; a second run changes nothing; and another picture, a second one, one nothing names, or a page
of another shape stops the build with the bundle untouched.
"""
import hashlib
import importlib.util
import json
import pathlib
import re
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
GIFS = {"light": b"GIF89a light", "dark": b"GIF89a dark"}


def patch(web):
    spec = importlib.util.spec_from_file_location("small_spinner", HERE / "patches/small-spinner.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.WEB = web
    m.MADE_FROM = {t: hashlib.sha256(b).hexdigest() for t, b in GIFS.items()}
    return m


PAGE = '<html><head><title>x</title><link rel="stylesheet" href="/assets/g.css"/></head><body><div id="editor-portal"></div><div></div></body></html>'


def bundle(tmp_path, page=PAGE, **files):
    a = tmp_path / "web/assets"
    a.mkdir(parents=True)
    base = {"logo-spinner-light-Dm_-1.gif": GIFS["light"], "logo-spinner-dark-Cc1.gif": GIFS["dark"],
            "logo-spinner-x.js": b"var n=`/assets/logo-spinner-dark-Cc1.gif`,r=`/assets/logo-spinner-light-Dm_-1.gif`;", "other.js": b"1"}
    for name, data in {**base, **{k: v for k, v in files.items()}}.items():
        if data is not None:
            (a / name).write_bytes(data)
    (tmp_path / "web/index.html").write_text(page, encoding="utf-8")
    return tmp_path / "web"


def state(web):
    return {p.name: p.read_bytes() for p in sorted([*(web / "assets").iterdir(), web / "index.html"])}


def refused(web):
    before = state(web)
    try:
        patch(web).main()
    except SystemExit as e:
        return e.code == 1 and state(web) == before
    return False


def test_the_marks_take_the_gifs_place(tmp_path):
    web = bundle(tmp_path)
    assert patch(web).main() == 0
    now = state(web)
    assert not [n for n in now if n.endswith(".gif")]
    for theme in GIFS:
        ours = (HERE / f"patches/spinner/{theme}.webp").read_bytes()
        assert ours[:4] == b"RIFF" and ours[8:12] == b"WEBP" and b"ANIM" in ours[:64] and len(ours) < 110_000
        name = f"logo-spinner-{theme}-{hashlib.sha256(ours).hexdigest()[:8]}.webp"
        assert now[name] == ours and f"`/assets/{name}`".encode() in now["logo-spinner-x.js"]
        ahead, _, after = now["index.html"].decode().partition('<link rel="stylesheet"')
        assert f'"/assets/{name}"' in ahead and f"url(/assets/{name})" in after      # asked for before it, drawn after
    assert now["other.js"] == b"1" and b".gif" not in now["logo-spinner-x.js"]
    assert re.sub(r"<(script|style) data-by.*?</\1>", "", now["index.html"].decode()) == PAGE
    assert patch(web).main() == 0 and state(web) == now


def test_another_picture_stops_the_build(tmp_path):
    assert refused(bundle(tmp_path / "a", **{"logo-spinner-dark-Cc1.gif": b"GIF89a their new mark"}))
    assert refused(bundle(tmp_path / "b", **{"logo-spinner-light-Two.gif": GIFS["light"]}))
    assert refused(bundle(tmp_path / "c", **{"logo-spinner-light-Dm_-1.gif": None}))


def test_a_page_of_another_shape_stops_the_build(tmp_path):
    assert refused(bundle(tmp_path / "a", page=PAGE.replace("<div></div>", "<main></main>")))
    assert refused(bundle(tmp_path / "b", page=PAGE.replace("</head>", "")))
    assert refused(bundle(tmp_path / "c", page=PAGE.replace('rel="stylesheet"', 'rel="icon"')))


def test_the_mark_asked_for_is_the_one_the_app_will_draw(tmp_path):
    node = shutil.which("node")
    if not node:
        return                                                  # the image's gate has it; the text alone proves nothing
    web = bundle(tmp_path)
    patch(web).main()
    script = re.search(r"<script data-by[^>]*>(.*?)</script>", (web / "index.html").read_text(encoding="utf-8")).group(1)
    got = json.loads(subprocess.run([node, "-e", """
const out = [], code = process.argv[1];
for (const [kept, dark] of [[null, false], [null, true], ["system", true], ["light", true], ["dark", false], ["dark-contrast", true]])
  new Function("localStorage", "matchMedia", "document", code)({ getItem: () => kept }, () => ({ matches: dark }),
    { createElement: () => ({}), head: { appendChild: (l) => out.push([l.rel, l.as, l.href.split("-")[2]].join(" ")) } });
console.log(JSON.stringify(out))""", script], capture_output=True, text=True, check=True).stdout)
    assert got == ["preload image " + t for t in ("light", "dark", "dark", "light", "dark", "light")]


def test_a_mark_nothing_names_stops_the_build(tmp_path):
    assert refused(bundle(tmp_path, **{"logo-spinner-x.js": b"var n=`/assets/logo-spinner-dark-Cc1.gif`"}))
