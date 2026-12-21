"""sites — a site's «down» and «back» notices are written in both languages, whatever the office's language (DGO-3678).

Before, each was written in the office's language of the moment (`pick`) and in it alone. On EXW, «האתר „…” חזר
לענות» and «200 תוך 43ms» stayed Hebrew after the office went English (msg 4658). Now the notice carries its own
words in the office's language, as before, and their twin in the other (`title_<code>`, `body_<code>`, with `lang`),
and the notifications board shows the one in the office's language whenever it is read. This proves, against a real
store in a temporary directory and a recorder in place of the notifications service, in a Hebrew office and in an
English one, with samples shaped as uptime.probe() writes them:

  * «back»: its words in the office's language, their twin in the other, with no letter of the wrong script;
  * «down» on an HTTP status: the same, its reason included (uptime.py says it again in each language);
  * «down» on a connection's own reason (DNS, TLS: checks/http.py writes it in the office's language when it probes):
    the title in each language; the twin's body is the probe's reason as it was written, the notice's own body again,
    and the board does not show a twin that repeats the notice's own words (notifications/push.py words_in; pinned
    in platform-base/notifications/test_language.py).

    python3 apps/sites/test_uptime_notice_languages.py
"""
import json
import os
import re
import sys
import tempfile
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["SITES_STATE_DIR"] = tempfile.mkdtemp()
os.environ["SITES_PUBLIC_DIR"] = tempfile.mkdtemp()
os.environ["SITES_SCHEDULER"] = "0"
LOCALE = os.path.join(tempfile.mkdtemp(), "locale.json")
os.environ["OFFICE_LOCALE_FILE"] = LOCALE
import scheduler  # noqa: E402
import store  # noqa: E402
from checks import uptime  # noqa: E402
from checks.lang import pick  # noqa: E402

HEBREW = re.compile(r"[א-ת]")
SENT = []
sys.modules["requests"] = types.SimpleNamespace(post=lambda url, json=None, timeout=None: SENT.append(json))
scheduler.NOTIFY_ENABLED = True
store.init()
OTHER = {"he": "en", "en": "he"}


def office(lang):
    with open(LOCALE, "w", encoding="utf-8") as f:
        json.dump({"active": lang}, f)


def flip(site_id, samples):
    """The probe answers each sample in turn: the site's state flips at each."""
    real = scheduler.uptime.probe
    it = iter(samples)
    scheduler.uptime.probe = lambda site, **k: next(it)
    try:
        for _ in samples:
            scheduler.check_uptime(store.get_site(site_id))
    finally:
        scheduler.uptime.probe = real


def in_script(text, lang):
    return bool(HEBREW.search(text)) == (lang == "he")


URL = "https://e.co.il/"
for lang in ("he", "en"):
    office(lang)
    SENT.clear()
    up = {"ok": True, "url": URL, "status": 200, "ms": 43}
    # as probe() writes them while the office is in `lang`
    http_down = {"ok": False, "url": URL, "status": 503, "ms": 80, "error": uptime._returned(503)}
    dns_down = {"ok": False, "url": URL, "status": None, "ms": None,
                "error": pick("השם אינו נפתר ב-DNS", "The name does not resolve in DNS")}
    store.upsert_site({"id": f"s-{lang}", "label": "Example", "hosts": ["e.co.il"], "monitor": True})
    flip(f"s-{lang}", [up, http_down, up, dns_down])
    assert [n["level"] for n in SENT] == ["error", "info", "error"], SENT
    other = OTHER[lang]
    for n in SENT:
        assert n["lang"] == lang and in_script(n["title"], lang) and in_script(n["body"], lang), (lang, n)
        assert in_script(n[f"title_{other}"], other) and f"title_{lang}" not in n, (lang, n)
    gone, back, dns = SENT
    words = {"he": ("האתר „Example” חזר לענות", "200 תוך 43ms",
                    "האתר „Example” לא עונה", f"האתר החזיר 503 · {URL}"),
             "en": ("The site “Example” is back", "200 in 43ms",
                    "The site “Example” does not answer", f"The site returned 503 · {URL}")}
    for code in ("he", "en"):
        suffix = "" if code == lang else f"_{code}"
        assert (back["title" + suffix], back["body" + suffix]) == words[code][:2], (lang, code, back)
        assert (gone["title" + suffix], gone["body" + suffix]) == words[code][2:], (lang, code, gone)
    assert dns["body"] == f"{dns_down['error']} · {URL}" == dns[f"body_{other}"], dns   # the probe's own reason

print("uptime notice languages: ok — «down» and «back» carry the office's words and the other language's twin, in a "
      "Hebrew office and in an English one; a connection's reason stays as the probe wrote it")
