"""./dgo web-search — the DGO's web search from a shell (DGO-4351).

Runs INSIDE the web-search container (hooks/cli pipes this file to its python3), so it asks SearXNG at 127.0.0.1
and needs nothing on the host. Standard library only: the image's own python3.

    find <words…> [-n N] [--json]   one search: results (url, title, snippet) and the engines that did not answer
    engines [--json]                which engines are on, and the last errors of each (blocked, suspended, timeout)

Exit 0 answered · 1 nothing usable (the line says which engines refused and why) · 2 usage.
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8080"


def get(path: str, timeout: float = 15.0):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def refusals(data: dict) -> str:
    """`unresponsive_engines` ([[engine, why], …]) as one line: «duckduckgo: CAPTCHA; bing: timeout»."""
    pairs = data.get("unresponsive_engines") or []
    return "; ".join(f"{p[0]}: {p[1]}" for p in pairs if isinstance(p, (list, tuple)) and len(p) >= 2)


def find(argv: list) -> int:
    n, as_json, words = 10, False, []
    it = iter(argv)
    for a in it:
        if a in ("-n", "--limit"):
            try:
                n = max(1, min(50, int(next(it, "10") or 10)))
            except ValueError:
                print("usage: -n takes a number (1–50)", file=sys.stderr)
                return 2
        elif a == "--json":
            as_json = True
        else:
            words.append(a)
    q = " ".join(words).strip()
    if not q:
        print("usage: ./dgo web-search find <words…> [-n N] [--json]", file=sys.stderr)
        return 2
    t = time.time()
    try:
        data = get("/search?" + urllib.parse.urlencode({"q": q, "format": "json"}))
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"[web-search] the search engine did not answer: {e}", file=sys.stderr)
        return 1
    ms = int((time.time() - t) * 1000)
    rows = [{"url": r.get("url"), "title": r.get("title") or "", "snippet": r.get("content") or "",
             "engines": r.get("engines") or []} for r in data.get("results") or [] if r.get("url")]
    why = refusals(data)
    if as_json:
        print(json.dumps({"q": q, "took_ms": ms, "total": len(rows), "results": rows[:n],
                          "unresponsive": data.get("unresponsive_engines") or []}, ensure_ascii=False, indent=1))
    else:
        engines = sorted({e for r in rows for e in r["engines"]})
        print(f"«{q}» — {len(rows)} results in {ms} ms from {', '.join(engines) or 'no engine'}"
              + (f" · did not answer: {why}" if why else ""))
        for i, r in enumerate(rows[:n], 1):
            print(f"{i:2}. {r['title'][:90]}\n    {r['url']}")
            if r["snippet"]:
                print(f"    {r['snippet'][:160]}")
    if not rows:
        print(f"[web-search] no results: {why or 'the engines answered with nothing'}", file=sys.stderr)
        return 1
    return 0


def engines(argv: list) -> int:
    try:
        conf = get("/config")
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"[web-search] the search engine did not answer (starting?): {e}", file=sys.stderr)
        return 1
    on = sorted(e["name"] for e in conf.get("engines") or [] if e.get("enabled") and "general" in (e.get("categories") or []))
    try:
        errors = get("/stats/errors")
    except (urllib.error.URLError, OSError, ValueError):
        errors = {}
    last = {name: "; ".join(" ".join(x.get("log_parameters") or [x.get("exception_classname", "")]) for x in rows)[:160]
            for name, rows in (errors or {}).items()}
    if "--json" in argv:
        print(json.dumps({"enabled": on, "errors": last}, ensure_ascii=False, indent=1))
        return 0
    for name in on:
        print(f"{name:14} {'· ' + last[name] if name in last else 'ok'}")
    return 0


def main(argv: list) -> int:
    verb, rest = (argv[0], argv[1:]) if argv else ("help", [])
    if verb == "find":
        return find(rest)
    if verb == "engines":
        return engines(rest)
    asked = verb in ("help", "-h", "--help")
    print("usage: ./dgo web-search find <words…> [-n N] [--json] | engines [--json]",
          file=sys.stdout if asked else sys.stderr)
    return 0 if asked else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
