"""cli — «פגישות לשכה» for agents and for the person at the server's shell.

Runs INSIDE the meet-start container (the hooks call `dcx exec -T meet-start python /app/cli.py …`)
and reuses server.py's own functions — importing it starts nothing: its doors and threads start only
under `__main__`. It reads the recordings volume and prints; only `approve` changes anything.

    new                  a room nobody guesses, the host's link (signs the opener in as its host)
                         and the guests' link
    recordings [N]       the newest N recordings (default 10): when, room, who was there, done or not
    meetings [N]         the newest N meetings that have a meet-flow page (default 10)
    approve ROOM         «קדימה» for one meeting: every decision and task of its page still waiting, approved
                         now (server.approve_meeting, touched): a task is ONE item in this office's Plane
"""
import re
import sys
from urllib.parse import quote

# Before server.py is compiled — most of this helper's 28.8 MB — it asks to be the one the kernel takes if the
# container's memory cap is passed, never the server it shares the cap with (EXU-20). server.py does it too, later.
try:
    with open("/proc/self/oom_score_adj", "w") as _adj:
        _adj.write("1000")
except OSError:                                           # (no /proc: a Mac, Windows)
    pass

import server  # noqa: E402


def flat(v):
    """A guest's name, a room's name and a meeting's title are what people typed: one line each, with
    no direction marks (server.py's own `_BIDI`), so they forge no line and reorder none."""
    return re.sub(r"\s+", " ", server._BIDI.sub("", str(v or ""))).strip()[:120]


def new():
    room = server.new_room()
    guests = f"{server.meet_base()[0]}/{quote(room, safe='')}"
    host = f"{server.CONSOLE_URL}/a/meet/r/{quote(room, safe='')}" if server.CONSOLE_URL else None
    print(f"room:   {room}")
    # /r/<room> mints the opener's own host token (server.py's people's door): a link for a SIGNED-IN
    # person of this office, never for a guest — a guest waits in the room until a host is in.
    print(f"host:   {host or '(MEET_CONSOLE_URL is not set — open /r/' + room + ' on meet-start)'}")
    print(f"guests: {guests}")


def recordings(n):
    rows = server.recordings(limit=n)
    if not rows:
        print("no recordings")
    for r in rows:
        people = ", ".join(flat(p) for p in r["people"] if p) or "-"
        state = "done" if r["done"] else "recording"
        print(f"{r['started']}  {flat(r['room'])}  [{state}]  {people}  {r['session']}/{r['file']}")


def meetings(n):
    rows = server.flows()[:n]
    if not rows:
        print("no meetings with a meet-flow page")
    recs = {r["session"]: r for r in server.recordings(limit=300)}
    for m in rows:
        title = flat(m.get("title"))
        key = server.flow_key(m, recs)              # a room used again: «<room>~<day>» for its later days (DGO-3853)
        page = f"{server.CONSOLE_URL}/a/meet/flow/{quote(key, safe='')}/" if server.CONSOLE_URL else ""
        print(f"{m.get('started') or '-'}  {flat(key)}  {title}  {page}".rstrip())


def approve(args):
    """A process of its own, like tools/flow/link_tasks.py: the server's store lock does not cover it, so an edit made
    in the page at that very moment can be lost."""
    if len(args) != 1 or not server.MEETING_KEY_RE.fullmatch(args[0].lower()):
        sys.exit("meet: approve ROOM (or ROOM~YYYY-MM-DD, a later day of a room used again)")
    room = server.canonical(args[0].lower())     # its first day under a dated address: one meeting, one Plane key
    if not server.flow_file(room, "flow.json")[0]:
        sys.exit(f"meet: {room} has no meet-flow page here")
    got = server.approve_meeting(room, {"name": "«קדימה»", "username": "kadima"}, touched=True)
    items = server.items_of(room, strict=True, fresh=True)
    for key in got["approved"]:
        link = (items.get(key) or {}).get("plane") or {}
        print(f"{key}  approved" + (f"  {link.get('key') or ''}  {link.get('url') or ''}".rstrip() if link else ""))
    for why in got["failed"]:
        print(f"{why}  NOT approved")
    if not server.PLANE_API:
        print("this office has no Plane (MEET_PLANE_API_URL): its tasks are left")
    print(f"{room}: {len(got['approved'])} approved, {len(got['failed'])} failed")
    sys.exit(1 if got["failed"] else 0)


def count(args, default=10):
    try:
        return max(1, int(args[0])) if args else default
    except ValueError:
        sys.exit(f"meet: a count is a number, not {args[0]!r}")


def main(argv):
    verb, args = (argv[0] if argv else ""), argv[1:]
    if verb == "new":
        new()
    elif verb == "recordings":
        recordings(count(args))
    elif verb == "meetings":
        meetings(count(args))
    elif verb == "approve":
        approve(args)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
