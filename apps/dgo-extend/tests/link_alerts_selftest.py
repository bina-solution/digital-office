"""A link that falls is SAID (`app._alert_link_drops`) — once per outage, and its return too.

Run inside the app's image (it imports the app): `python3 tests/link_alerts_selftest.py` from
`apps/dgo-extend`. Exit code 0 = every check held. No notifications service is called: the sender is
handed in, so what would have been told is what the test reads.

Written 2026-10-19, after three links fell and were found by the owner days later while every pass
of this app had measured them.
"""
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
STATE = tempfile.mkdtemp(prefix="alert-state-")
os.environ["DGO_STATE_DIR"] = STATE
os.environ["DGO_TUNNEL_DIR"] = tempfile.mkdtemp(prefix="alert-tunnel-")
os.environ.pop("DGO_LINK_ALERT_AFTER", None)
# a herd file of the test's own (DGO-922): vps1 declares five minutes, the HP nothing — so the checks below that use
# the HP keep the default, whatever herd file the image happens to carry
HERD = Path(tempfile.mkdtemp(prefix="alert-herd-")) / "herd.yaml"
HERD.write_text("offices:\n  hp-laptop: {label: HP}\n  vps1: {label: vps1, alert_after_s: 300}\n"
                "  dell: {aliases: [portable-ubuntu], alert_after_s: bad}\n  hub2: {alert_after_s: 300}\n"
                "  odd: just-a-string\n", encoding="utf-8")
os.environ["DGO_HERD_FILE"] = str(HERD)

import app  # noqa: E402

app.STATE_DIR = Path(STATE)
sent = []
every = []                                              # all that was told, never cleared


def told(sid, title, body, level, en=None):            # en: the English twin (DGO-3313)
    sent.append({"sid": sid, "title": title, "body": body, "level": level, "en": en})
    every.append(sent[-1])
    return True


def refused(*_a, **_k):
    return False


def item(ok, office="hp-laptop", label="HP", why="הקישור הזה עובר בנתיב TCP"):
    return [{"office": office, "label": label, "verdict": {"ok": ok, "hop": "" if ok else "carry", "why": why}}]


T0, AFTER = 1_800_000_000, int(app.LINK_ALERT_AFTER)
problems = []

app._alert_link_drops(item(False), now=T0, notify=told)
if sent:
    problems.append("the first sighting of a fall starts the clock and tells nobody")
app._alert_link_drops(item(False), now=T0 + AFTER - 1, notify=told)
if sent:
    problems.append("a fall shorter than LINK_ALERT_AFTER is not news")
app._alert_link_drops(item(False), now=T0 + AFTER, notify=refused)
app._alert_link_drops(item(False), now=T0 + AFTER + 60, notify=told)
if len(sent) != 1 or sent[0]["level"] != "error" or "HP" not in sent[0]["title"]:
    problems.append(f"a fall that lasts is told once, as an error, by name — and a delivery that failed "
                    f"is tried again the next pass; got {sent}")
elif (sent[0]["en"] or ("", ""))[0] != "The link to HP is down" or not sent[0]["en"][1].endswith(app._HOP_EN["carry"]):
    problems.append(f"a fall's English twin names the link and says its hop's reason in English (DGO-3313); got {sent[0]}")
app._alert_link_drops(item(False), now=T0 + 5 * AFTER, notify=told)
if len(sent) != 1:
    problems.append("an outage is told ONCE, not on every pass")
app._alert_link_drops(item(None), now=T0 + 6 * AFTER, notify=told)
app._alert_link_drops(item(True), now=T0 + 6 * AFTER, notify=told)
if len(sent) != 2 or sent[1]["level"] != "info" or sent[1]["sid"] == sent[0]["sid"]:
    problems.append(f"the return of a told outage is told too, apart from it; got {sent}")
if f"{6 * AFTER // 60}" not in sent[1]["body"]:
    problems.append(f"the return says how long it lasted, got {sent[1]['body']!r}")
sent.clear()
app._alert_link_drops(item(False), now=T0 + 10 * AFTER, notify=told)
app._alert_link_drops(item(True), now=T0 + 10 * AFTER + 30, notify=told)
if sent:
    problems.append(f"a blip that never reached the threshold is not told on its return either; got {sent}")
app._alert_link_drops(item(False), now=T0 + 20 * AFTER, notify=told)
app._alert_link_drops(item(False), now=T0 + 21 * AFTER, notify=told)
if len(sent) != 1 or sent[0]["sid"].split("-")[-1] != str(T0 + 20 * AFTER):
    problems.append(f"a new outage is a new notification, named by when it began; got {sent}")

# DGO-922: the herd file says how long each office may be silent — the always-on vps1 300 s, the HP the default
if (app._link_alert_after("vps1"), app._link_alert_after("hp-laptop")) != (300.0, float(AFTER)):
    problems.append(f"vps1 declares 300 s, the HP nothing; got {app._link_alert_after('vps1')}, "
                    f"{app._link_alert_after('hp-laptop')}")
if app._link_alert_after("portable-ubuntu") != float(AFTER):
    problems.append("a value that is not a number (the Dell's `bad`, found by its alias) is the default")
if app._link_alert_after("nobody") != float(AFTER):
    problems.append("an office the herd file does not name keeps the default")
if app._link_alert_after("odd") != float(AFTER):
    problems.append("an entry that is not a mapping keeps the default (and stops nothing)")
if app._link_alert_after("vps1", home="hub2") != 300.0:
    problems.append("two always-on ends: five minutes")
if app._link_alert_after("vps1", home="hp-laptop") != float(AFTER):
    problems.append("a pair with an end that declares nothing (a laptop) keeps ten minutes — the larger of the two")
sent.clear()
v = [{"office": "vps1", "label": "vps1", "verdict": {"ok": False, "hop": "tunnel", "why": "x"}}]
app._alert_link_drops(v, now=T0 + 30 * AFTER, notify=told)
app._alert_link_drops(v, now=T0 + 30 * AFTER + 299, notify=told)
if sent:
    problems.append("vps1 silent 299 s is not news yet")
app._alert_link_drops(v, now=T0 + 30 * AFTER + 300, notify=told)
if len(sent) != 1 or "vps1" not in sent[0]["title"]:
    problems.append(f"vps1 silent 300 s is told — its own five minutes, not the default ten; got {sent}")
app._LINK_ALERT_ENV, keep = True, app.LINK_ALERT_AFTER
app.LINK_ALERT_AFTER = 120.0
if app._link_alert_after("vps1") != 120.0:
    problems.append("an office's own DGO_LINK_ALERT_AFTER wins over the herd file")
app._LINK_ALERT_ENV, app.LINK_ALERT_AFTER = False, keep

# DGO-1782: a tunnel that answers while the office's catalog check does not (`hop: office`) is CONNECTED — told
# as a warning in those words, never «נפל»; and its return says the check answers again, not «הקישור חזר»
app._alert_link_drops(item(True), now=T0 + 39 * AFTER, notify=told)     # the earlier outage ends first
sent.clear()
slow = [{"office": "hp-laptop", "label": "HP", "verdict": {"ok": False, "hop": "office", "why": "x"}}]
app._alert_link_drops(slow, now=T0 + 40 * AFTER, notify=told)
app._alert_link_drops(slow, now=T0 + 41 * AFTER, notify=told)
# «יש חיבור», not «מחוברת»: an office's name is masculine (המחשב הלבן, הדל), so no state agrees with it (msg 2882)
if (len(sent) != 1 or sent[0]["level"] != "warning" or "נפל" in sent[0]["title"] or "יש חיבור" not in sent[0]["title"]
        or not sent[0]["sid"].startswith("link-slow-")):
    problems.append(f"a live tunnel whose check did not answer is told as connected (a warning), never «נפל»; got {sent}")
app._alert_link_drops(item(True), now=T0 + 42 * AFTER, notify=told)
if len(sent) != 2 or "עונה שוב" not in sent[1]["title"] or "חזר" in sent[1]["title"]:
    problems.append(f"its return says the check answers again, not that the link came back; got {sent[1:]}")
sent.clear()
mixed = [{"office": "hp-laptop", "label": "HP", "verdict": {"ok": False, "hop": "tunnel", "why": "x"}}]
app._alert_link_drops(slow, now=T0 + 50 * AFTER, notify=told)
app._alert_link_drops(mixed, now=T0 + 51 * AFTER, notify=told)
if len(sent) != 1 or sent[0]["level"] != "error" or "נפל" not in sent[0]["title"]:
    problems.append(f"an outage whose tunnel is dead by the time it is told is a real fall (an error); got {sent}")

# …and one told as connected whose tunnel then dies IS told as a fall, once, and its return as the link coming back
app._alert_link_drops(item(True), now=T0 + 59 * AFTER, notify=told)
sent.clear()
app._alert_link_drops(slow, now=T0 + 60 * AFTER, notify=told)
app._alert_link_drops(slow, now=T0 + 61 * AFTER, notify=told)
app._alert_link_drops(mixed, now=T0 + 62 * AFTER, notify=told)
app._alert_link_drops(mixed, now=T0 + 63 * AFTER, notify=told)
app._alert_link_drops(item(True), now=T0 + 64 * AFTER, notify=told)
if ([s["level"] for s in sent] != ["warning", "error", "info"] or "נפל" not in sent[1]["title"]
        or "חזר" not in sent[2]["title"]):
    problems.append(f"connected-but-slow, then the tunnel dies: warning, then ONE «נפל», then «חזר»; got {sent}")

# DGO-3095: one told as connected that STAYS connected and silent (the HP's hung VM, 2026-12-07: its kernel answered
# WireGuard for 15 hours while vps1 had told only the warning, which reaches neither the group nor a phone) is told,
# past LINK_SLOW_IS_DOWN, as an office that does not answer: once, an error, a `link-down-` the group's rule takes, its
# body «מאז HH:MM» as the relay reads it — a tunnel that dies after adds no second fall, and the return is «חזר»
app._alert_link_drops(item(True), now=T0 + 69 * AFTER, notify=told)
sent.clear()
S0, STUCK = T0 + 70 * AFTER, int(app.LINK_SLOW_IS_DOWN)
if STUCK < 2 * AFTER:
    problems.append(f"LINK_SLOW_IS_DOWN ({STUCK} s) is at least twice the alert time by default")
for dt in (0, AFTER, 2 * AFTER, STUCK - 1):
    app._alert_link_drops(slow, now=S0 + dt, notify=told)
if [s["level"] for s in sent] != ["warning"]:
    problems.append(f"connected and silent for less than LINK_SLOW_IS_DOWN: the warning only; got {sent}")
app._alert_link_drops(slow, now=S0 + STUCK, notify=told)            # the first look past it: seen, not yet told
if len(sent) != 1:
    problems.append(f"one look past LINK_SLOW_IS_DOWN is not enough (a restart's first pass): got {sent}")
app._alert_link_drops(slow, now=S0 + STUCK + 60, notify=refused)
app._alert_link_drops(slow, now=S0 + STUCK + 120, notify=told)
app._alert_link_drops(slow, now=S0 + 3 * STUCK, notify=told)
app._alert_link_drops(mixed, now=S0 + 3 * STUCK + 60, notify=told)
app._alert_link_drops(mixed, now=S0 + 4 * STUCK, notify=told)
app._alert_link_drops(item(True), now=S0 + 4 * STUCK + 60, notify=told)
if ([s["level"] for s in sent] != ["warning", "error", "info"] or not sent[1]["sid"].startswith("link-down-")
        or "לא עונה" not in sent[1]["title"] or not re.match(r"^מאז \d{1,2}:\d\d\. ", sent[1]["body"])
        or "עונה שוב" not in sent[2]["title"] or not sent[2]["sid"].startswith("link-up-")):
    problems.append(f"connected and silent past LINK_SLOW_IS_DOWN: warning, then ONE «לא עונה» (an error, link-down-, "
                    f"«מאז HH:MM.» as the relay reads it, tried again after a failed delivery), then «עונה שוב»; got {sent}")

# …and never sooner than twice the pair's own alert time: an office that declares 20 minutes is told stuck at 40
keep = (app._LINK_ALERT_ENV, app.LINK_ALERT_AFTER)
app._LINK_ALERT_ENV, app.LINK_ALERT_AFTER = True, 1200.0
sent.clear()
S1 = S0 + 10 * STUCK
for dt in (0, 1200, STUCK + 60, STUCK + 120, 2400 - 1):
    app._alert_link_drops(slow, now=S1 + dt, notify=told)
early = [s["level"] for s in sent]
app._alert_link_drops(slow, now=S1 + 2400, notify=told)
app._alert_link_drops(slow, now=S1 + 2460, notify=told)
if early != ["warning"] or [s["level"] for s in sent] != ["warning", "error"]:
    problems.append(f"an alert time of 1200 s: stuck is told at 2400 s, not at LINK_SLOW_IS_DOWN; got {sent}")
app._alert_link_drops(item(True), now=S1 + 2520, notify=told)
app._LINK_ALERT_ENV, app.LINK_ALERT_AFTER = keep

# DGO-4045 (the owner's msg 7401): how critical the office is says what its silence is — «other» is told to nobody,
# however long; «extra» is one warning on the board that neither the group's link rule (`link-down-`) nor a phone takes,
# and its return ends it; «base», and an office with no tier (a client's), is told as before
def tiered(tier, ok=False, hop="tunnel"):
    return [{"office": "mac", "label": "MacBook", "tier": tier, "verdict": {"ok": ok, "hop": "" if ok else hop, "why": "x"}}]


for n, (tier, want) in enumerate((("other", []), ("extra", ["warning", "info"]), ("base", ["error", "info"]), ("", ["error", "info"]))):
    sent.clear()
    B = T0 + (500 + 100 * n) * AFTER
    for dt in (0, AFTER - 1, AFTER, 2 * AFTER, 50 * AFTER):
        app._alert_link_drops(tiered(tier), now=B + dt, notify=told)
    app._alert_link_drops(tiered(tier, ok=True), now=B + 51 * AFTER, notify=told)
    if [s["level"] for s in sent] != want:
        problems.append(f"tier {tier!r}: want {want}, got {sent}")
    if tier == "extra" and (not sent[0]["sid"].startswith("link-slow-") or "פחות משאבים" not in sent[0]["body"]
                            or sent[1]["sid"].split("-")[-1] != sent[0]["sid"].split("-")[-1]):
        problems.append(f"an extra office's silence is a board notice of its own episode; got {sent}")
app._alert_link_drops(tiered("other", hop="office"), now=T0 + 990 * AFTER, notify=told)
sent.clear()
app._alert_link_drops(tiered("other", hop="office"), now=T0 + 999 * AFTER, notify=told)
if sent:
    problems.append(f"an office mostly off, its tunnel alive and its check silent: told to nobody; got {sent}")

# …read by KEY on both ends (give.herd_peer): the herd's own MacBook, never a client's machine called the same
key = {c: c * 43 + "=" for c in "ABC"}
doc = {"offices": {"hub2": {"wg_public_key": key["A"], "tier": "base"}, "mac": {"wg_public_key": key["B"], "tier": "other"},
                   "new": {"wg_public_key": key["C"]}}}
me = {"id": "hub2", "identity": {"wg": key["A"]}}
peer = lambda oid, k: {"id": oid, "identity": {"wg": key[k]}}  # noqa: E731
got = [app._link_tier(peer("mac", "B"), (doc, "hub2", me)), app._link_tier(peer("mac", "C"), (doc, "hub2", me)),
       app._link_tier(peer("new", "C"), (doc, "hub2", me)), app._link_tier(peer("client", "B"), (doc, "hub2", me)),
       app._link_tier(peer("mac", "B"), (doc, "", {"id": "hub2", "identity": {"wg": key["C"]}})),
       app._link_tier(peer("mac", "B"), ({}, "", {})),
       app._link_tier(peer("hub2", "A"), (doc, "mac", {"id": "mac", "identity": {"wg": key["B"]}}))]
if got != ["other", "", "other", "", "", None, "other"]:
    problems.append("the tier is by the herd file and the key, and the less critical end's: want other, '', other (none "
                    f"declared), '', '', None (no file read), other (the MacBook's own view of the base); got {got}")

# …it changes while the office is silent (the second reader): days that were nobody's are not an outage the moment the
# tier is another, a herd file that cannot be read changes nothing, and «fewer resources» that became the base is told
def run(tiers, t0):
    sent.clear()
    for dt, tier in tiers:
        app._alert_link_drops(tiered(tier), now=t0 + dt, notify=told)
    app._alert_link_drops(tiered(tiers[-1][1], ok=True), now=t0 + tiers[-1][0] + 1, notify=told)
    return [s["level"] for s in sent]


for n, (tiers, want) in enumerate((
        ([(0, "other"), (400 * AFTER, "other"), (400 * AFTER + 60, None), (402 * AFTER, None), (403 * AFTER, "other")], []),
        ([(0, "other"), (400 * AFTER, "other"), (400 * AFTER + 60, ""), (401 * AFTER, "")], []),
        ([(0, "other"), (400 * AFTER, "base"), (401 * AFTER, "base")], ["error", "info"]),
        ([(0, "extra"), (2 * AFTER, "extra"), (3 * AFTER, "base"), (4 * AFTER, "base")], ["warning", "error", "info"]),
        ([(0, None), (2 * AFTER, None)], ["error", "info"]))):
    got = run(tiers, T0 + (2000 + 1000 * n) * AFTER)
    if got != want:
        problems.append(f"the tier changes during a silence, {tiers}: want {want}, got {got} {sent}")

# every notice told above carries its English twin, with no Hebrew letter in it (DGO-3313)
untwinned = [s for s in every if not (s["en"] and s["en"][0] and not re.search(r"[֐-׿]", s["en"][0] + s["en"][1]))]
if len(every) < 10 or untwinned:
    problems.append(f"a notice told without an English twin, or with Hebrew in it: {untwinned}")

print("link_alerts selftest:", "PASS" if not problems else "FAIL")
for p in problems:
    print("  -", p)
sys.exit(1 if problems else 0)
