"""pipeline — a run of techglob's desk: newsflow's items → stories → their sources read → an article in our own words →
two checks → stored (DGO-2820).

A story is written only from text that was read from its sources, never from a headline alone, and it is published
only when two mechanical checks pass:
  - `copied`: no run of COPY_RUN words of the article is also a run in any source (no copied text);
  - `invented`: every number in the article is in a source (the model wrote no figure of its own).
The list of sources under an article is the pipeline's, not the model's: it is every source that was read.

Everything that left the office or came back is in the run's row (`runs`), so a run that wrote fewer than it was
asked for says how many and why.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
import re
import socket
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser

DATA = os.environ.get("TECHGLOB_DATA", "/data")
DB = os.path.join(DATA, "techglob.db")
NEWSFLOW = os.environ.get("NEWSFLOW_URL", "http://newsflow:8991").rstrip("/")
DEEPSEEK = os.environ.get("TECHGLOB_LLM_URL", "https://api.deepseek.com/chat/completions")
MODEL = os.environ.get("TECHGLOB_MODEL", "deepseek-chat")
# the site's own domain: its canonical, sitemap and robots name it, so Google indexes techglob.co.il, not staging (msg 5835)
BASE = os.environ.get("TECHGLOB_BASE_URL", "https://techglob.co.il").rstrip("/")
UA = f"Mozilla/5.0 (compatible; techglob/1.0; +{BASE}/about.html)"

#: newsflow's categories that are technology news, and the site section each one suggests
CATEGORIES = {"tech": "tech", "ai": "ai", "models": "ai", "local-models": "ai", "private-ai": "ai",
              "benchmarks": "ai", "speech": "ai", "vision": "ai", "hardware": "hardware", "cyber": "cyber",
              "cloud": "cloud", "oss": "cloud", "startups": "startups"}
SECTION_IDS = ("ai", "tech", "hardware", "cyber", "cloud", "startups")
FRESH_H = float(os.environ.get("TECHGLOB_FRESH_HOURS", "36"))   # how old an item may be to be news
COPY_RUN = 8                    # words in a row shared with a source = copied
MIN_TEXT = 500                  # characters of article text a source must give to count as read
MAX_SOURCE_CHARS = 7000         # of each source, to the writer
MAX_SOURCES = 3                 # read per story


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), msg, flush=True)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the store ----------------------------------------------------------------------------------------------------

def db() -> sqlite3.Connection:
    os.makedirs(DATA, exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript("""
    create table if not exists articles(
      slug text primary key, headline text not null, dek text not null, body text not null, section text not null,
      tags text not null default '[]', sources text not null, published_at text not null, modified_at text,
      run_id integer, model text, story_key text);
    create table if not exists used(url text primary key, slug text, used_at text);
    create table if not exists runs(
      id integer primary key autoincrement, started_at text, ended_at text, trigger text, wanted integer,
      written integer default 0, report text default '{}', delivered text default '');
    """)
    return c


def articles() -> list[dict]:
    with db() as c:
        rows = [dict(r) for r in c.execute("select * from articles order by published_at desc")]
    for r in rows:
        r["body"], r["tags"], r["sources"] = json.loads(r["body"]), json.loads(r["tags"]), json.loads(r["sources"])
    return rows


def _used(c: sqlite3.Connection) -> set[str]:
    return {r[0] for r in c.execute("select url from used")}


# --- picking stories ----------------------------------------------------------------------------------------------

def _get_json(url: str, timeout: float = 30):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"accept": "application/json"}),
                                timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


WORD = re.compile(r"[\w֐-׿]+", re.UNICODE)
STOP = set("the a an of to in on for and or with is are by from at as its it new how why what this that will "
           "של את על עם זה זו הוא היא גם כל לא יותר אחרי לפני בין כי מה איך למה".split())


def _words(s: str) -> set[str]:
    return {w for w in (x.lower() for x in WORD.findall(s or "")) if len(w) > 2 and w not in STOP}


def items(now: dt.datetime | None = None) -> list[dict]:
    """newsflow's technology items of the last FRESH_H hours, one per URL."""
    now = now or dt.datetime.now(dt.timezone.utc)
    seen, out = set(), []
    for cat in CATEGORIES:
        try:
            got = _get_json(f"{NEWSFLOW}/api/news?category={urllib.parse.quote(cat)}&limit=120")
        except Exception as e:  # noqa: BLE001 — one category that does not answer is a line in the report
            log(f"newsflow {cat}: {type(e).__name__}: {e}")
            continue
        for it in got.get("items") or []:
            url = (it.get("url") or "").strip()
            found = it.get("found_at") or ""
            if not url.lower().startswith(("https://", "http://")) or url in seen or not found:
                continue
            try:
                t = dt.datetime.fromisoformat(found.replace("Z", "+00:00"))
                t = t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
            except ValueError:
                continue
            if now - t > dt.timedelta(hours=FRESH_H):
                continue
            seen.add(url)
            out.append({"url": url, "title": it.get("title") or "", "source": it.get("source") or "",
                        "category": it.get("category") or cat, "found_at": t.isoformat()})
    return out


def stories(its: list[dict], used: set[str]) -> list[list[dict]]:
    """Items about the same story, together: titles that share at least 40% of their words (and 3 or more).
    Ordered by how many sources tell it, then by how fresh it is."""
    its = [i for i in its if i["url"] not in used]
    groups: list[list[dict]] = []
    for it in sorted(its, key=lambda i: i["found_at"], reverse=True):
        w = _words(it["title"])
        for g in groups:
            gw = _words(g[0]["title"])
            common = len(w & gw)
            if common >= 3 and common / max(1, min(len(w), len(gw))) >= 0.4 and \
                    it["source"] not in {x["source"] for x in g}:
                g.append(it)
                break
        else:
            groups.append([it])
    return sorted(groups, key=lambda g: (len(g), not company_blog(g[0]["url"]), g[0]["found_at"]), reverse=True)


def host(url: str) -> str:
    h = urllib.parse.urlsplit(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def company_blog(url: str) -> bool:
    """A company's own announcements (blogs.nvidia.com, openai.com/blog…): a source, but news only after the news
    outlets — measured on the first dry run (2026-12-03), five of six picks were one vendor's blog."""
    u = urllib.parse.urlsplit(url)
    return u.netloc.lower().startswith(("blog.", "blogs.", "shop.")) or \
        u.path.lower().startswith(("/blog/", "/blogs/", "/news/blog"))


# --- reading a source ---------------------------------------------------------------------------------------------

class _Text(HTMLParser):
    """The paragraphs of an article page, without its menus, footers, scripts or forms."""
    SKIP = {"script", "style", "nav", "footer", "aside", "form", "noscript", "header", "figure", "button", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.in_p = 0
        self.buf: list[str] = []
        self.paras: list[str] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = a.get("property") or a.get("name") or ""
            if k in ("og:title", "description", "og:description", "article:published_time") and a.get("content"):
                self.meta.setdefault(k, a["content"])
        if tag in self.SKIP:
            self.depth += 1
        elif tag in ("p", "li", "h2", "h3") and not self.depth:
            self.in_p += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1
        elif tag in ("p", "li", "h2", "h3") and self.in_p:
            self.in_p -= 1
            t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
            self.buf = []
            if len(t) >= 40:
                self.paras.append(t)

    def handle_data(self, data):
        if self.in_p and not self.depth:
            self.buf.append(data)


def public_web(url: str) -> str:
    """'' when `url` is a public web address; otherwise why not. A source's link comes from a third party's page, and
    it is fetched from inside the office network: an office name (`http://computers:8977/…`), a private, loopback or
    link-local address, or another scheme must never be read and rewritten onto the public site (the second reader)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return "not a web address"
    if "." not in u.hostname:
        return "a single-label host"
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))}
    except OSError:
        return "does not resolve"
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if not ip.is_global:
            return f"not a public address ({ip})"
    return ""


class _Public(urllib.request.HTTPRedirectHandler):
    """Every redirect target passes the same check as the first address."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        why = public_web(newurl)
        if why:
            raise urllib.error.URLError(f"redirect to {newurl[:80]}: {why}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_open = urllib.request.build_opener(_Public()).open
ROBOTS_S = 24 * 3600
_robots: dict[str, tuple[float, urllib.robotparser.RobotFileParser | bool]] = {}


def allowed(url: str) -> bool:
    """robots.txt as RFC 9309 reads it: a 4xx is «no rules», an unreachable one or a 5xx is «nothing allowed»."""
    host = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))
    at, rp = _robots.get(host, (0.0, False))
    if time.time() - at > ROBOTS_S:
        try:
            with _open(urllib.request.Request(host + "/robots.txt", headers={"user-agent": UA}), timeout=15) as r:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(r.read().decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            rp = 400 <= e.code < 500                   # True = no rules, False = nothing allowed
        except Exception:  # noqa: BLE001 — unreachable: nothing is allowed
            rp = False
        _robots[host] = (time.time(), rp)
    return rp if isinstance(rp, bool) else rp.can_fetch("techglob", url)


def about(text: str, title: str) -> bool:
    """The page's text is about its headline: most of the title's words are in it. A cookie wall, a paywall notice or
    a list of other headlines is 500 characters too, and the model would then write from the title alone."""
    w = _words(title)
    return not w or len(w & _words(text)) / len(w) >= 0.5


def read(url: str, title: str = "") -> dict:
    """{ok, text, title, published, why}: the article's own paragraphs, or why there are none."""
    why = public_web(url)
    if why:
        return {"ok": False, "why": why}
    if not allowed(url):
        return {"ok": False, "why": "robots.txt"}
    try:
        req = urllib.request.Request(url, headers={"user-agent": UA, "accept-language": "he,en;q=0.8"})
        with _open(req, timeout=25) as r:
            if "html" not in (r.headers.get("content-type") or ""):
                return {"ok": False, "why": "not html"}
            raw = r.read(3_000_000)
            charset = r.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        # the site's refusal in its own words (a challenge page, a paywall's line): the why, not just the status (G66)
        try:
            said = " ".join(e.read(2000).decode("utf-8", "replace").split())[:80]
        except Exception:  # noqa: BLE001 — a body that stalls (a tarpit) or breaks off: the status alone, never a raise
            said = ""
        return {"ok": False, "why": f"HTTP {e.code}" + (f": {said}" if said else "")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "why": f"{type(e).__name__}: {str(e)[:80]}"}
    p = _Text()
    try:
        p.feed(raw.decode(charset, "replace"))
    except Exception as e:  # noqa: BLE001 — a page html.parser cannot finish still gave what it read
        log(f"parse {url}: {type(e).__name__}")
    # the article body is the longest run of paragraphs; menus give short lines and are dropped above
    text = "\n".join(dict.fromkeys(p.paras))
    if len(text) < MIN_TEXT:
        return {"ok": False, "why": f"{len(text)} chars of text"}
    if not about(text, title):
        return {"ok": False, "why": "the page's text is not about its headline"}
    return {"ok": True, "text": text[:MAX_SOURCE_CHARS], "title": p.meta.get("og:title", ""),
            "published": p.meta.get("article:published_time", "")}


# --- the two checks -----------------------------------------------------------------------------------------------

def _tokens(s: str) -> list[str]:
    return [w.lower() for w in WORD.findall(re.sub(r"[֑-ׇ]", "", s or ""))]


def copied(article_text: str, sources: list[str], run: int = COPY_RUN) -> str:
    """The first run of `run` words the article shares with a source ('' when none)."""
    seen = set()
    for s in sources:
        t = _tokens(s)
        seen.update(tuple(t[i:i + run]) for i in range(len(t) - run + 1))
    a = _tokens(article_text)
    for i in range(len(a) - run + 1):
        if tuple(a[i:i + run]) in seen:
            return " ".join(a[i:i + run])
    return ""


NUM = re.compile(r"\d+(?:[.,]\d+)*")
#: a scale after a number, in the sources' languages and in ours: «57 billion» = «57 מיליארד», never «57 מיליון»
SCALE = {"thousand": "k", "אלף": "k", "million": "m", "millions": "m", "מיליון": "m", "מיליוני": "m", "billion": "b",
         "billions": "b", "מיליארד": "b", "מיליארדי": "b", "trillion": "t", "טריליון": "t"}
SHORT_SCALE = {"k": "k", "m": "m", "mn": "m", "b": "b", "bn": "b", "t": "t", "tn": "t"}
#: what turns a small number into a fact: «3» is a word, «3 מיליארד דולר» or «3%» is a figure
UNITS = set(SCALE) | {"%", "אחוז", "אחוזים", "percent", "דולר", "דולרים", "שקל", "שקלים", "יורו", "ננומטר", "nm",
                      "gb", "tb", "mb", "ghz", "mhz", "watt", "וואט", "qubits", "קיוביטים"}
HE_NUMBER_WORDS = re.compile(r"(?<![א-ת])[ובלכהמש]{0,2}(עשרים|שלושים|ארבעים|חמישים|שישים|שבעים|שמונים|תשעים|"
                             r"מאה|מאות|אלפים|אלפי|רבבות)(?![א-ת])")


def _norm(n: str) -> str:
    n = n.replace(",", "")
    return n.rstrip("0").rstrip(".") if "." in n else n


def _nums(s: str) -> set[str]:
    return {_norm(n) for n in NUM.findall(s or "")}


def _figures(s: str) -> list[tuple[str, str]]:
    """(number, the word after it) for every number in `s`; a currency sign before it counts as its unit."""
    out = []
    for m in re.finditer(r"([$€₪]?)\s*(\d+(?:[.,]\d+)*)\s*-?\s*(%|[^\W\d_]+)?", s or ""):
        out.append((_norm(m.group(2)), (m.group(3) or m.group(1) or "").lower()))
    return out


def _scaled(s: str) -> set[tuple[str, str]]:
    out = {(n, SCALE[w]) for n, w in _figures(s) if w in SCALE}
    out |= {(_norm(m.group(1)), SHORT_SCALE[m.group(2).lower()])
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s?(bn|mn|tn|b|m|k|t)\b", s or "", re.I)}
    return out


def invented(article_text: str, sources: list[str], allow: set[str] | None = None) -> list[str]:
    """What the article states as a figure and no source does: a number in no source (0–10 pass only as words, with
    no unit after them), a number with a scale the sources do not give it, and a Hebrew number word no source has."""
    known = set().union(*(_nums(s) for s in sources)) if sources else set()
    scaled = set().union(*(_scaled(s) for s in sources)) if sources else set()
    allow = allow or set()
    small = {str(i) for i in range(0, 11)}
    out = set()
    for n, unit in _figures(article_text):
        if n in known or n in allow or (n in small and unit not in UNITS):
            continue
        out.add(n)
    for n, sc in _scaled(article_text):
        if (n, sc) not in scaled and n not in allow:
            out.add(f"{n} {sc}")
    every = " ".join(sources)
    for m in HE_NUMBER_WORDS.finditer(article_text or ""):
        if m.group(1) not in every:
            out.add(m.group(1))
    return sorted(out)


# --- writing ------------------------------------------------------------------------------------------------------

SYSTEM = """You are the news desk of טכנוגלוב (techglob), a Hebrew technology news site of BINA Solutions.
Write ONE original news article in Hebrew from the source texts the user gives you. Rules — every one is checked:
1. Facts only from the sources. Do not add a number, name, date, price, quote or claim that is not in them. If the
   sources disagree, say so.
2. Our own words. Do not copy or closely translate sentences. Never reuse more than five words in a row from a source.
   No direct quotes.
3. Attribute: say who reported what (for example «לפי TechCrunch», «כך דיווח אתר Geektime»). Name each SOURCE site
   you were given at least once by its own name; when a source itself cites another outlet, say both («לפי X, שמצטט
   את Y»).
4. Shape: a factual headline (at most 90 characters, no clickbait, no question), a dek of one or two sentences (at most
   220 characters), and a body of 4–7 paragraphs, 250–450 words, plain text. One paragraph explains why it matters,
   from the sources' own facts. Never write a number that is not in a source, in digits or in words; write every
   figure in digits, exactly as a source has it (with the same million or billion).
5. Natural modern Hebrew, the register of a serious news site. Keep product and company names in their usual form.
6. section: one of ai, tech, hardware, cyber, cloud, startups.
Answer with JSON only: {"headline": str, "dek": str, "body": [str, ...], "section": str,
"slug": "english-lowercase-words-with-hyphens (at most 6 words)", "tags": [3-5 short Hebrew tags]}"""


def _key() -> str:
    k = os.environ.get("DEEPSEEK_API_KEY") or ""
    if not k:
        raise RuntimeError("no DEEPSEEK_API_KEY (the vault's deepseek-key is not granted to techglob)")
    return k


def ask(messages: list[dict], timeout: float = 180) -> dict:
    body = {"model": MODEL, "messages": messages, "temperature": 0.5, "max_tokens": 2500,
            "response_format": {"type": "json_object"}}
    req = urllib.request.Request(DEEPSEEK, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "authorization": f"Bearer {_key()}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        got = json.loads(r.read().decode("utf-8"))
    text = got["choices"][0]["message"]["content"]
    return json.loads(text[text.index("{"):text.rindex("}") + 1])


def _prompt(story: list[dict], texts: list[str], hint: str) -> str:
    parts = [f"Suggested section: {hint}. Today: {dt.date.today().isoformat()}.", ""]
    for i, (it, t) in enumerate(zip(story, texts), 1):
        parts += [f"=== SOURCE {i}: {it['source']} — {it['title']}", f"URL: {it['url']}", t, ""]
    return "\n".join(parts)


def _slug(s: str, taken: set[str]) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:60].strip("-") or "story"
    s = f"{dt.date.today():%Y-%m-%d}-{s}"
    out, n = s, 2
    while out in taken:
        out, n = f"{s}-{n}", n + 1
    return out


EDITOR = """You are the editor of טכנוגלוב, a Hebrew technology news site for Israeli readers.
From the numbered candidate headlines, choose the stories that are real technology news: launches, results, research,
security incidents, outages, funding and deals between companies, regulation, major product and platform news.
Leave out: shopping deals and coupons, how-to and buying guides, reviews, opinion, listicles, a company's marketing
or case studies with no news in them, game rumours, and anything that is not technology.
When several candidates tell the same story (also in different languages), put their numbers together in one pick.
Never pick a story the site has ALREADY PUBLISHED (listed after the candidates), even from another outlet.
Answer with JSON only: {"picks": [[n, n], [n], ...]} — the best story first, at most %d picks."""


def edit(groups: list[list[dict]], want: int, published: list[str] | None = None) -> list[list[dict]]:
    """The editor's order of the stories (one model call); the heuristic order when the call fails. `published`: the
    headlines of the last two days, so a later run does not tell a story again from new URLs (the second reader, 5)."""
    pool = groups[:90]
    flat = [it for g in pool for it in g]
    lines = [f"{i}. [{it['source']}] {it['title']}" for i, it in enumerate(flat)]
    if published:
        lines += ["", "ALREADY PUBLISHED (skip these stories):"] + [f"- {h}" for h in published[:80]]
    try:
        got = ask([{"role": "system", "content": EDITOR % (want * 5)},
                   {"role": "user", "content": "\n".join(lines)}], timeout=120)
        picks, seen = [], set()
        for p in got.get("picks") or []:
            ids = [n for n in (p if isinstance(p, list) else [p]) if isinstance(n, int) and 0 <= n < len(flat)
                   and n not in seen]
            seen.update(ids)
            g = []
            for n in ids:
                if flat[n]["source"] not in {x["source"] for x in g}:
                    g.append(flat[n])
            if g:
                picks.append(g)
        if picks:
            return picks
    except Exception as e:  # noqa: BLE001 — the run goes on in the heuristic order, and says so
        log(f"editor: {type(e).__name__}: {str(e)[:120]}")
    return groups


class WriterDown(RuntimeError):
    """The model did not answer (no key, out of balance, an outage): not the story's fault. The run stops here and
    marks nothing used, so the day's stories are still there for the next run (the second reader, blocker 2)."""


CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(s) -> str:
    """A model's string field, or '' when it is not one; no control character (it makes the feeds bad XML)."""
    return CONTROL.sub("", s).strip() if isinstance(s, str) else ""


def write(story: list[dict], texts: list[str], taken: set[str]) -> tuple[dict | None, str]:
    """(article, '') or (None, why). One rewrite when a check fails, then the story is dropped. Raises WriterDown
    when the model does not answer at all."""
    hint = CATEGORIES.get(story[0]["category"], "tech")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _prompt(story, texts, hint)}]
    # the titles too: the writer sees them, so a title copied whole is copied text (the second reader, 11)
    corpus = texts + [i["title"] for i in story]
    why = ""
    for attempt in (1, 2):
        try:
            a = ask(messages)
        except (urllib.error.URLError, OSError, RuntimeError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code not in (401, 402, 403, 429):
                return None, f"writer: HTTP {e.code}"
            raise WriterDown(f"{type(e).__name__}: {str(e)[:160]}") from e
        except (ValueError, KeyError, IndexError, TypeError) as e:     # an answer that is not the JSON asked for
            why = f"the writer's answer is not JSON ({type(e).__name__})"
            continue
        if not isinstance(a, dict) or not isinstance(a.get("body"), list):
            why = "the writer's body is not a list of paragraphs"
            continue
        body = [_clean(p) for p in a["body"] if _clean(p)]
        headline, dek = _clean(a.get("headline")), _clean(a.get("dek"))
        if not headline or not dek or len(body) < 3 or min(len(p) for p in body) < 40:
            why = "the writer gave no full article"
            continue
        full = "\n".join([headline, dek, *body])
        run, nums = copied(full, corpus), invented(full, corpus, {str(dt.date.today().year)})
        if not run and not nums:
            section = a.get("section") if a.get("section") in SECTION_IDS else hint
            return {"headline": headline[:120], "dek": dek[:300], "body": body, "section": section,
                    "tags": [_clean(t) for t in (a.get("tags") or []) if _clean(t)][:5] if isinstance(a.get("tags"), list)
                    else [], "slug": _slug(_clean(a.get("slug")), taken)}, ""
        why = (f"copied «{run}»" if run else "") + ("; " if run and nums else "") + \
              (f"numbers in no source: {', '.join(nums[:6])}" if nums else "")
        messages += [{"role": "assistant", "content": json.dumps(a, ensure_ascii=False)},
                     {"role": "user", "content": f"This failed the check: {why}. Rewrite the whole article: no run of "
                                                 "five words from a source, and only numbers that are in a source. "
                                                 "Same JSON shape."}]
    return None, why


# --- a run --------------------------------------------------------------------------------------------------------

def run(want: int = 6, trigger: str = "manual", dry: bool = False) -> dict:
    """Write up to `want` articles. `dry`: pick and read only, nothing is written or stored."""
    started = now_iso()
    with db() as c:
        cur = c.execute("insert into runs(started_at,trigger,wanted) values (?,?,?)", (started, trigger, want))
        rid = cur.lastrowid
        used = _used(c)
        taken = {r[0] for r in c.execute("select slug from articles")}
    report: dict = {"items": 0, "stories": 0, "skipped": [], "written": []}
    its = items()
    report["items"] = len(its)
    groups = stories(its, used)
    report["stories"] = len(groups)
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=48)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db() as c:
        recent = [r[0] for r in c.execute("select headline from articles where published_at>=? "
                                          "order by published_at desc", (since,))]
    groups = edit(groups, want, recent)
    report["picked"] = len(groups)
    per_section: dict[str, int] = {}
    per_host: set[str] = set()
    written = 0
    for g in groups:
        if written >= want:
            break
        hint = CATEGORIES.get(g[0]["category"], "tech")
        if per_section.get(hint, 0) >= max(2, want // 2):      # no run is one section only
            continue
        if host(g[0]["url"]) in per_host:                       # nor one source's: a story per site per run
            continue
        read_ok, texts = [], []
        for it in g[:MAX_SOURCES]:
            got = read(it["url"], it["title"])
            if got["ok"]:
                read_ok.append(it)
                texts.append(got["text"])
            else:
                report["skipped"].append({"url": it["url"], "why": got["why"]})
        if not read_ok:
            if not dry:           # a story none of whose sources reads is not tried again on every run
                with db() as c:
                    c.executemany("insert or ignore into used(url,slug,used_at) values (?,?,?)",
                                  [(it["url"], "", now_iso()) for it in g])
            continue
        if dry:
            per_host.add(host(g[0]["url"]))
            report["written"].append({"dry": True, "sources": [i["url"] for i in read_ok]})
            written += 1
            continue
        try:
            art, why = write(read_ok, texts, taken)
        except WriterDown as e:
            report["aborted"] = f"the writer does not answer: {e}"
            log(f"run {rid}: stopped — {report['aborted']}")
            break
        with db() as c:
            c.executemany("insert or ignore into used(url,slug,used_at) values (?,?,?)",
                          [(it["url"], art["slug"] if art else "", now_iso()) for it in g])
        if not art:
            report["skipped"].append({"url": read_ok[0]["url"], "why": why})
            log(f"run {rid}: dropped {read_ok[0]['url']}: {why}")
            continue
        art["sources"] = [{"url": i["url"], "title": i["title"], "source": i["source"]} for i in read_ok]
        art["published_at"] = now_iso()
        with db() as c:
            c.execute("insert into articles(slug,headline,dek,body,section,tags,sources,published_at,run_id,model,"
                      "story_key) values (?,?,?,?,?,?,?,?,?,?,?)",
                      (art["slug"], art["headline"], art["dek"], json.dumps(art["body"], ensure_ascii=False),
                       art["section"], json.dumps(art["tags"], ensure_ascii=False),
                       json.dumps(art["sources"], ensure_ascii=False), art["published_at"], rid, MODEL,
                       read_ok[0]["url"]))
        taken.add(art["slug"])
        per_section[hint] = per_section.get(hint, 0) + 1
        per_host.add(host(g[0]["url"]))           # counted when written: a dropped story leaves its site open
        written += 1
        report["written"].append({"slug": art["slug"], "headline": art["headline"], "sources": len(read_ok)})
        log(f"run {rid}: wrote {art['slug']} ({len(read_ok)} sources)")
    with db() as c:
        c.execute("update runs set ended_at=?, written=?, report=? where id=?",
                  (now_iso(), 0 if dry else written, json.dumps(report, ensure_ascii=False), rid))
    return {"run": rid, "wanted": want, "written": written, "dry": dry, **report}


def last_runs(n: int = 10) -> list[dict]:
    with db() as c:
        rows = [dict(r) for r in c.execute("select * from runs order by id desc limit ?", (n,))]
    for r in rows:
        r["report"] = json.loads(r["report"] or "{}")
    return rows


def mark_delivered(rid: int | None, what: str) -> None:
    with db() as c:
        if rid:
            c.execute("update runs set delivered=? where id=?", (what[:500], rid))
