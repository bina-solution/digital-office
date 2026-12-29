"""digest — the owner's daily account of the office's door, in words (harvested from Exampleu's office,
EXU-91; 0.4 v040-103).

The owner of Exampleu's office, 2026-11-22: «תאפשר כניסות מכל הכתובות בישראל פשוט שיהיה סיכום ברור מה קרה
כל יום». An alert for each stranger was noise (17 in one day); what he wants is one message a day that
says what happened and what, if anything, needs him. This module reads the store and says it; app.py
decides when (once a day, SECURITY_DIGEST_AT in the office's time zone) and sends it.

    facts = collect(store, since, is_public, place, home=codes, home_open={code: ts})  # numbers and names
    title, body = render(facts, day)                    # the message, in Hebrew
    title, body = render(facts, day, counted=True)      # the same, counted: what may leave the office
    title, body = render_en(facts, day, counted=True)   # its English twin (DGO-3313)

Who counts as «outside»: an address on the internet (`is_public`). The office's own machines, its
containers and the linked offices' tunnel are the office talking to itself, and are left out.

What changed from Exampleu's file (the 0.4 harvest): the «home» countries are the office's setting
(SECURITY_CLOSED_COUNTRIES), not «IL» in the code, and when each was opened is a stored time, not a match
on an event's Hebrew title; country names are the line's countries.py, not a second table; and the
account that leaves the office (`counted`) carries counts and countries — no account names, no addresses.
"""
from __future__ import annotations

import json
from collections import Counter

import countries
import english


def _he(cc: str) -> str:
    if "-" in (cc or ""):                  # a home region (`US-TX`): its country and itself, without the flag
        country, region = countries.split(cc)
        if region:
            return f"{_he(country)} — {countries.REGIONS_HE.get(cc.upper(), region)}"
    return countries.HE.get((cc or "").upper(), cc or "לא ידוע") if cc else "לא ידוע"


def _some(names: list, n: int = 3) -> str:
    """The first `n`, and how many more — three of seven places must not read as all of them."""
    return ", ".join(names[:n]) + (f" ועוד {len(names) - n}" if len(names) > n else "")


def chapters(use_rows, app_of, gate_counts, use_measured: bool, gate_measured: bool,
             public_rows=None, public_measured: bool = False, health=None) -> dict:
    """The 0.4 chapters of the account (v040-118): the office's use by person and app (forward-auth's use lines,
    v040-117), what the address gate said (v040-106/108), the public apps' visits (the edge's own lines: sites,
    signatures, meetings, shared files, forms and webhooks, published doors — whatever answers without a sign-in) and
    the account's own health (which sources it read). None = not measured — said as such, never as 0."""
    use = None
    if use_measured:
        by_app, by_person = Counter(), Counter()
        for r in use_rows or []:
            by_app[app_of(r["host"])] += int(r["minutes"] or 0)
            by_person[r["user"]] += int(r["minutes"] or 0)
        use = {"people": len(by_person), "minutes": sum(by_app.values()),
               "apps": dict(by_app.most_common()), "persons": dict(by_person.most_common())}
    gate = dict(gate_counts or {}) if gate_measured else None
    public = None
    if public_measured:
        public = [{"app": r["app"], "kind": r["kind"], "visits": int(r["n"] or 0), "addrs": int(r["addrs"] or 0)}
                  for r in public_rows or []]
    return {"use": use, "gate": gate, "public": public, "health": health}


def collect(store, since: float, is_public, place, title=lambda app: app, home=(), home_open=None,
            home_of=None) -> dict:
    """The last window's door, as facts. `place(ip)` -> (cc, city) for an address the store has not
    placed yet (a fresh address has no location row: that is how a first knock went unreported);
    `title(app)` -> the name the owner knows an app by. `home`: the countries let through the closed
    office (SECURITY_CLOSED_COUNTRIES) — one of them turned away AFTER it was opened (`home_open[cc]`,
    a time) needs the owner; the rest of the world turned away is the background, counted. A home may be a
    region (`US-TX`, DGO-2619): `home_of(ip)` -> the home code an address of that region's country is in, or
    '' (app.home_of); its addresses are counted under the region's code, never as abroad."""
    home = {str(c).upper() for c in (home or ())}
    home_open = home_open or {}
    regional = {countries.split(c)[0] for c in home if "-" in c} - {""}
    def where(ip: str, cc: str, city: str):
        if cc is None:                     # no row at all: ask the database now
            cc, city = place(ip)
        return cc or "", city or ""

    # who came in, through the edge: a person with a session, or an address with none (a meeting's
    # guest, a public page)
    people: dict = {}
    guests: dict = {}
    for r in store.q("SELECT d.ip, d.app, d.users, a.cc, a.city FROM hit_day d LEFT JOIN addr a ON a.ip=d.ip "
                     "WHERE d.last>=? AND d.kind IN ('public','auth','door')", (since,)):
        if not is_public(r["ip"]):
            continue
        cc, city = where(r["ip"], r["cc"], r["city"])
        users = [u for u in json.loads(r["users"] or "[]") if u]
        for u in users:
            p = people.setdefault(u, {"addrs": set(), "places": set(), "apps": set()})
            p["addrs"].add(r["ip"])
            p["places"].add(city or _he(cc))
            if r["app"]:
                p["apps"].add(title(r["app"]) or r["app"])
        if not users:
            g = guests.setdefault(r["ip"], {"place": city or _he(cc), "apps": set()})
            if r["app"]:
                g["apps"].add(title(r["app"]) or r["app"])
    for g_ip in [ip for ip in guests if any(ip in p["addrs"] for p in people.values())]:
        del guests[g_ip]                   # an address that also came with a session is that person's

    # sign-ins: the office's own form (SSO) and SSH from outside — SSH by key and place, since a linked
    # office's computers app signs in thousands of times a day with one key from one address
    sso = Counter()
    sso_fail_addrs: set = set()
    # The places of the sign-ins and of the attempts are kept apart: one probe from abroad listed beside
    # thousands of key sign-ins read as «signed in from Myanmar» (23.11, EXU-92).
    ssh_out: dict = {"ok": 0, "fail": 0, "nokey": 0, "keys": set(), "places": set(), "fail_places": set()}
    for r in store.q("SELECT s.ip, s.src, s.verdict, s.user, s.fp, a.cc, a.city FROM signin s "
                     "LEFT JOIN addr a ON a.ip=s.ip WHERE s.ts>=?", (since,)):
        if r["src"] == "ssh":
            if is_public(r["ip"]):
                ok = r["verdict"] == "ok"
                ssh_out["ok" if ok else "fail"] += 1
                if ok and r["fp"]:
                    ssh_out["keys"].add(r["fp"])
                elif ok:
                    ssh_out["nokey"] += 1              # a password: said in so many words, not «by 0 keys»
                cc, city = where(r["ip"], r["cc"], r["city"])
                ssh_out["places" if ok else "fail_places"].add(city or _he(cc))
            continue
        sso[r["verdict"]] += 1
        if r["verdict"] != "ok":
            sso_fail_addrs.add(r["ip"])

    # turned away: an address on the internet that sent packets and got not one back
    away = Counter()
    away_home: list = []
    # An address from a home country turned away BEFORE that country was opened is the past, not something
    # that needs the owner: the day Israel was opened in Exampleu's office, the account listed four people who
    # had knocked that morning, every one of them already let in (EXU-91). The FIRST opening counts (app.py
    # keeps it per country in `countries_open_at`; a later refresh of the database does not move it).
    for r in store.q("SELECT v.ip, SUM(v.pin) pin, SUM(v.pout) pout, MAX(v.last) last, a.cc, a.city FROM vol v "
                     "LEFT JOIN addr a ON a.ip=v.ip WHERE v.last>=? GROUP BY v.ip", (since,)):
        if (r["pout"] or 0) > 0 or not (r["pin"] or 0) or not is_public(r["ip"]):
            continue
        cc, city = where(r["ip"], r["cc"], r["city"])
        code = cc if cc in home else (home_of(r["ip"]) or "") if home_of and cc in regional else ""
        away[code or cc] += 1
        # never opened yet (its networks not loaded): every refusal of a home address needs the owner
        if code and (r["last"] or 0) > float(home_open.get(code) or 0):
            away_home.append(f"{r['ip']} ({city or _he(code)})")

    bans = Counter()
    for r in store.q("SELECT action, mode FROM ban_log WHERE ts>=?", (since,)):
        if r["action"] == "ban":
            bans["ban" if r["mode"] == "enforce" else "would"] += 1

    changes = [r["title"] for r in store.q("SELECT title FROM event WHERE ts>=? AND kind IN ('rule','closed','mode') "
                                           "ORDER BY ts", (since,))]
    errors = list(dict.fromkeys(r["title"] for r in store.q("SELECT title FROM event WHERE ts>=? AND level='error' "
                                                            "ORDER BY ts DESC", (since,))))
    return {"people": {u: {k: sorted(v) for k, v in p.items()} for u, p in sorted(people.items())},
            "guests": {ip: {"place": g["place"], "apps": sorted(g["apps"])} for ip, g in guests.items()},
            "sso": dict(sso), "sso_fail_addrs": len(sso_fail_addrs),
            "ssh_out": {"ok": ssh_out["ok"], "fail": ssh_out["fail"], "nokey": ssh_out["nokey"],
                        "keys": len(ssh_out["keys"]),
                        "places": sorted(ssh_out["places"]), "fail_places": sorted(ssh_out["fail_places"])}
            if ssh_out["ok"] or ssh_out["fail"] else {},
            "away": dict(away), "away_home": away_home, "home": sorted(home),
            "bans": dict(bans), "changes": changes, "errors": errors}


def render(facts: dict, day: str, counted: bool = False) -> tuple:
    """(title, body): what happened at the door, and what needs the owner — «nothing» said in so many
    words, so a quiet day reads as quiet and not as a message that lost its end. `counted`: the version
    that leaves the office (Telegram, the notice) — people, addresses and places as numbers; the turned-away
    counted by country; app names stay (they are the office's own, not a person's)."""
    lines = []
    people = facts.get("people") or {}
    if people and counted:
        lines.append(f"נכנסו עם חשבון: {len(people)} אנשים מבחוץ")
    elif people:
        lines.append("נכנסו עם חשבון: " + " · ".join(
            f"{u} ({', '.join(p['places'][:3])})" for u, p in people.items()))
    else:
        lines.append("נכנסו עם חשבון: אף אחד מבחוץ")
    guests = facts.get("guests") or {}
    if guests and counted:
        apps = sorted({a for g in guests.values() for a in g["apps"]})
        lines.append(f"בלי חשבון ({', '.join(apps[:4]) or 'דפים ציבוריים'}): {len(guests)} כתובות")
    elif guests:
        places = Counter(g["place"] for g in guests.values())
        apps = sorted({a for g in guests.values() for a in g["apps"]})
        lines.append(f"בלי חשבון ({', '.join(apps[:4]) or 'דפים ציבוריים'}): {len(guests)} כתובות — "
                     + " · ".join(f"{p}" + (f" ×{n}" if n > 1 else "") for p, n in places.most_common(5)))
    sso = facts.get("sso") or {}
    fails = sum(n for v, n in sso.items() if v != "ok")
    lines.append(f"כניסות שנכשלו: {fails} מ-{facts.get('sso_fail_addrs', 0)} כתובות" if fails else "כניסות שנכשלו: אין")
    ssh = facts.get("ssh_out") or {}
    if ssh:
        k, nk = ssh["keys"], ssh.get("nokey", 0)
        keys = ("במפתח אחד" if k == 1 else f"ב-{k} מפתחות") if k else "בלי מפתח"
        if k and nk:
            keys += f" ({nk} מהן בלי מפתח)"
        fail_from = "" if counted else _some([p for p in ssh.get("fail_places", []) if p])
        where = "" if counted else f", מ-{_some(ssh['places'])}"
        lines.append("SSH מבחוץ: "
                     + (f"{ssh['ok']} כניסות {keys}{where}" if ssh["ok"] else "אף כניסה")
                     + (f"; {ssh['fail']} ניסיונות לא נכנסו" + (f" (מ-{fail_from})" if fail_from else "")
                        if ssh["fail"] else ""))
    away = facts.get("away") or {}
    total = sum(away.values())
    home = set(facts.get("home") or [])
    abroad = {cc: n for cc, n in away.items() if cc not in home}
    if total:
        top = sorted(abroad.items(), key=lambda kv: -kv[1])[:5]
        outside = f"מחוץ ל{'/'.join(_he(c) for c in sorted(home))}" if home else "מבחוץ"
        why = " (הלשכה סגורה לזרים)" if facts.get("closed") else ""
        lines.append(f"לא קיבלו תשובה{why}: {sum(abroad.values())} כתובות {outside}"
                     + (" — " + " · ".join(f"{_he(cc)} {n}" for cc, n in top) if top else ""))
    else:
        lines.append("לא קיבלו תשובה: אף כתובת")
    bans = facts.get("bans") or {}
    if bans.get("ban") or bans.get("would"):
        lines.append(f"חסימות: {bans.get('ban', 0)} נחסמו" + (f", {bans['would']} היו נחסמות (מצב צפייה)" if bans.get("would") else ""))
    else:
        lines.append("חסימות: אין")
    if "use" in facts:
        use = facts["use"]
        if use is None:
            lines.append("שימוש בלשכה: לא נמדד")
        elif not use["people"]:
            lines.append("שימוש בלשכה: אף אחד")
        else:
            apps = " · ".join(f"{a} {m} דק׳" for a, m in list(use["apps"].items())[:5])
            line = f"שימוש בלשכה: {use['people']} אנשים, {use['minutes']} דקות" + (f" — {apps}" if apps else "")
            if not counted:
                line += "; לפי אדם: " + " · ".join(f"{u} {m} דק׳" for u, m in list(use["persons"].items())[:5])
            lines.append(line)
    if "gate" in facts:
        g = facts["gate"]
        if g is None:
            lines.append("שער הכתובות: לא נמדד")
        else:
            lines.append(f"שער הכתובות: {g.get('refused', 0)} נדחו, {g.get('would', 0)} היו נדחים (צפייה), "
                         f"{g.get('requests', 0)} ביקשו אישור")
    if "public" in facts:
        pub = facts["public"]
        if pub is None:
            lines.append("יישומים ציבוריים: לא נמדד")
        elif not pub:
            lines.append("יישומים ציבוריים: אף בקשה מבחוץ")
        else:
            lines.append("יישומים ציבוריים: " + " · ".join(
                f"{p['app']} {p['visits']} בקשות מ-{p['addrs']} כתובות"
                for p in pub[:6]) + (f" ועוד {len(pub) - 6}" if len(pub) > 6 else ""))
    if facts.get("health") is not None:
        bad = [name for name, ok in facts["health"].items() if ok is False]
        unknown = [name for name, ok in facts["health"].items() if ok is None]
        lines.append("בריאות: " + ("הכול נקרא ✓" if not bad and not unknown else
                                   "; ".join(x for x in (("לא עובד: " + ", ".join(bad)) if bad else "",
                                                         ("לא ידוע: " + ", ".join(unknown)) if unknown else "") if x)))
    changes = facts.get("changes") or []
    if changes and counted:
        lines.append(f"שינויים: {len(changes)} — הפירוט במסך האבטחה")
    elif changes:
        lines.append("שינויים: " + " · ".join(changes[:5]) + (f" ועוד {len(changes) - 5}" if len(changes) > 5 else ""))

    need = []
    away_home = facts.get("away_home") or []
    if away_home and counted:
        need.append(f"{len(away_home)} כתובות מ{'/'.join(_he(c) for c in sorted(home))} לא נכנסו — הפירוט במסך האבטחה")
    elif away_home:
        need.append(f"מ{'/'.join(_he(c) for c in sorted(home))} ולא נכנסו: {', '.join(away_home[:5])}")
    if fails >= 10:
        need.append(f"{fails} כניסות שנכשלו — כדאי לבדוק מי מנסה")
    need += (facts.get("errors") or [])[:5]
    lines.append("דורש אותך: " + (" · ".join(need) if need else "כלום ✓"))
    return f"סיכום הכניסה ללשכה · {day}", "\n".join(lines)


# ── the English twin (DGO-3313): the same account, for an English office's notices ─────────────────────
#: the account's own sources (app.digest_facts names them in Hebrew), in English
HEALTH_EN = {"החיישן": "sensor", "יומן הקצה": "edge log", "יומן הכניסה": "sign-in log",
             "שירות ההתראות": "notifications service", "רשימת הגישה": "access list", "שער הכתובות": "address gate"}


def _en(cc: str) -> str:
    """`_he` in English: a country's (or a home region's) English name, without the flag."""
    if "-" in (cc or ""):
        country, region = countries.split(cc)
        if region:
            return f"{_en(country)} — {countries.REGIONS_EN.get(cc.upper(), region)}"
    return countries.EN.get((cc or "").upper(), cc or "unknown") if cc else "unknown"


def _place_en(p: str) -> str:
    """A place `collect` wrote — a city (the location database's, English already) or `_he` of a country — in English."""
    if p == "לא ידוע":
        return "unknown"
    if " — " in p:
        country, region = p.split(" — ", 1)
        regions = {he: countries.REGIONS_EN.get(code, he) for code, he in countries.REGIONS_HE.items()}
        return f"{_place_en(country)} — {regions.get(region, region)}"
    for code, he in countries.HE.items():
        if he == p:
            return countries.EN.get(code, p)
    return p


def _some_en(names: list, n: int = 3) -> str:
    return ", ".join(names[:n]) + (f" and {len(names) - n} more" if len(names) > n else "")


def render_en(facts: dict, day: str, counted: bool = False) -> tuple:
    """`render` in English, line for line: the same facts, numbers and names. App names stay the office's
    titles; the event titles under «changes» and «needs you» go through english.py, as every answer does."""
    lines = []
    people = facts.get("people") or {}
    if people and counted:
        lines.append(f"Came in with an account: {_many(len(people), 'person', 'people')} from outside")
    elif people:
        lines.append("Came in with an account: " + " · ".join(
            f"{u} ({', '.join(_place_en(x) for x in p['places'][:3])})" for u, p in people.items()))
    else:
        lines.append("Came in with an account: nobody from outside")
    guests = facts.get("guests") or {}
    if guests and counted:
        apps = sorted({a for g in guests.values() for a in g["apps"]})
        lines.append(f"Without an account ({', '.join(apps[:4]) or 'public pages'}): {_many(len(guests), 'address', 'addresses')}")
    elif guests:
        places = Counter(g["place"] for g in guests.values())
        apps = sorted({a for g in guests.values() for a in g["apps"]})
        lines.append(f"Without an account ({', '.join(apps[:4]) or 'public pages'}): {_many(len(guests), 'address', 'addresses')} — "
                     + " · ".join(f"{_place_en(p)}" + (f" ×{n}" if n > 1 else "") for p, n in places.most_common(5)))
    sso = facts.get("sso") or {}
    fails = sum(n for v, n in sso.items() if v != "ok")
    lines.append(f"Failed sign-ins: {fails} from {_many(facts.get('sso_fail_addrs', 0), 'address', 'addresses')}" if fails
                 else "Failed sign-ins: none")
    ssh = facts.get("ssh_out") or {}
    if ssh:
        k, nk = ssh["keys"], ssh.get("nokey", 0)
        keys = ("with one key" if k == 1 else f"with {k} keys") if k else "without a key"
        if k and nk:
            keys += f" ({nk} of them without a key)"
        fail_from = "" if counted else _some_en([_place_en(p) for p in ssh.get("fail_places", []) if p])
        where = "" if counted else f", from {_some_en([_place_en(p) for p in ssh['places']])}"
        lines.append("SSH from outside: "
                     + (f"{ssh['ok']} sign-ins {keys}{where}" if ssh["ok"] else "no sign-in")
                     + (f"; {ssh['fail']} attempts did not get in" + (f" (from {fail_from})" if fail_from else "")
                        if ssh["fail"] else ""))
    away = facts.get("away") or {}
    total = sum(away.values())
    home = set(facts.get("home") or [])
    abroad = {cc: n for cc, n in away.items() if cc not in home}
    if total:
        top = sorted(abroad.items(), key=lambda kv: -kv[1])[:5]
        outside = f"outside {'/'.join(_en(c) for c in sorted(home))}" if home else "from outside"
        why = " (the office is closed to strangers)" if facts.get("closed") else ""
        lines.append(f"Got no answer{why}: {_many(sum(abroad.values()), 'address', 'addresses')} {outside}"
                     + (" — " + " · ".join(f"{_en(cc)} {n}" for cc, n in top) if top else ""))
    else:
        lines.append("Got no answer: no address")
    bans = facts.get("bans") or {}
    if bans.get("ban") or bans.get("would"):
        lines.append(f"Bans: {bans.get('ban', 0)} banned"
                     + (f", {bans['would']} would have been banned (watch mode)" if bans.get("would") else ""))
    else:
        lines.append("Bans: none")
    if "use" in facts:
        use = facts["use"]
        if use is None:
            lines.append("Use of the office: not measured")
        elif not use["people"]:
            lines.append("Use of the office: nobody")
        else:
            apps = " · ".join(f"{a} {m} min" for a, m in list(use["apps"].items())[:5])
            line = f"Use of the office: {use['people']} people, {use['minutes']} minutes" + (f" — {apps}" if apps else "")
            if not counted:
                line += "; by person: " + " · ".join(f"{u} {m} min" for u, m in list(use["persons"].items())[:5])
            lines.append(line)
    if "gate" in facts:
        g = facts["gate"]
        if g is None:
            lines.append("Address gate: not measured")
        else:
            lines.append(f"Address gate: {g.get('refused', 0)} refused, {g.get('would', 0)} would have been refused "
                         f"(watch), {g.get('requests', 0)} asked for approval")
    if "public" in facts:
        pub = facts["public"]
        if pub is None:
            lines.append("Public apps: not measured")
        elif not pub:
            lines.append("Public apps: no request from outside")
        else:
            lines.append("Public apps: " + " · ".join(
                f"{p['app']} {_many(p['visits'], 'request', 'requests')} from {_many(p['addrs'], 'address', 'addresses')}"
                for p in pub[:6]) + (f" and {len(pub) - 6} more" if len(pub) > 6 else ""))
    if facts.get("health") is not None:
        bad = [HEALTH_EN.get(name, name) for name, ok in facts["health"].items() if ok is False]
        unknown = [HEALTH_EN.get(name, name) for name, ok in facts["health"].items() if ok is None]
        lines.append("Health: " + ("everything read ✓" if not bad and not unknown else
                                   "; ".join(x for x in (("not working: " + ", ".join(bad)) if bad else "",
                                                         ("unknown: " + ", ".join(unknown)) if unknown else "") if x)))
    changes = [english.english(str(c)) for c in facts.get("changes") or []]
    if changes and counted:
        lines.append(f"Changes: {len(changes)} — the details are on the security screen")
    elif changes:
        lines.append("Changes: " + " · ".join(changes[:5]) + (f" and {len(changes) - 5} more" if len(changes) > 5 else ""))

    need = []
    away_home = facts.get("away_home") or []
    homes = "/".join(_en(c) for c in sorted(home))
    if away_home and counted:
        need.append(f"{_many(len(away_home), 'address', 'addresses')} from {homes} did not get in — the details are on the security screen")
    elif away_home:
        said = []
        for a in away_home[:5]:                  # «ip (place)», as collect wrote it
            ip, _, place = a.partition(" (")
            said.append(f"{ip} ({_place_en(place[:-1])})" if place.endswith(")") else a)
        need.append(f"From {homes} and did not get in: {', '.join(said)}")
    if fails >= 10:
        need.append(f"{fails} failed sign-ins — worth checking who is trying")
    # the day's error events are titled in the office's Hebrew (store.event): one english.py does not know is counted
    # here, and named on the security screen
    errors = [english.english(str(e)) for e in (facts.get("errors") or [])[:5]]
    plain = [e for e in errors if not any("א" <= ch <= "ת" for ch in str(e))]
    need += plain
    if len(errors) > len(plain):
        n = len(errors) - len(plain)
        need.append(f"{_many(n, 'error', 'errors')} — the details are on the security screen")
    lines.append("Needs you: " + (" · ".join(need) if need else "nothing ✓"))
    return f"DGO entry summary · {day}", "\n".join(lines)


def _many(n: int, one: str, many: str) -> str:
    """«1 address», «3 addresses» — the English digest counts as English does (render_en)."""
    return f"{n} {one if n == 1 else many}"
