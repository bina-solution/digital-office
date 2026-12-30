#!/usr/bin/env python3
"""Stop hook — refuse to end a turn while there is mechanically-detectable work left.

Registered as a `Stop` hook in .claude/settings.json, so it runs when the agent is about to
finish responding. Exit 2 blocks the stop and hands stderr back to the agent as the reason to
keep going; exit 0 lets it stop.

WHY. Work in this repo is delivered by pushing it and by finishing what a session started. The
two ways a session silently ends short are a commit that never left the machine, and a red lane
nobody wrote down. Both are checkable in under a second, so neither should depend on the agent
remembering.

WHAT IT CHECKS
  1. commits on the current branch that are not on `origin` — or on any other repository that
     already has this branch (a mirror). A commit only on this laptop is not delivered. Remotes that
     name the same repository (GitHub straight, and through the office's git proxy) are one.
  2. staged changes with no commit — work in flight that a session end would strand.
     Checks 1–2 read the checkout's git state, which every session in it shares, so they name only what this session
     made: a commit whose subject it wrote, a file it edited or staged (`own_git`, DGO-4356, DGO-4730). Another
     session's commits hold nobody; with no readable transcript they hold as before.
  3. unchecked `- [ ]` items in context/private/agents/WORKLEFT.md, the session's own worklist.
  4. OPT-IN, per checkout — the office's own task list. When the file `context/private/agents/until-done` exists
     (untracked; one line, the Plane project's identifier, e.g. `DGO`), the office's Plane is asked,
     through the app's own verb (`dgo project-pln tasks list --json`), for the work items that are
     still open and are not the owner's (label `בעלים`). While there are any, the turn does not end.
     The owner's order of 2026-10-06: "until all the work and every open task of the project is
     complete". Delete the file to turn it off.
  5. ALWAYS, once per stop — the owner's reports of a STUPID STOP. Every work item in the herd's
     Plane (project DGO) labelled `עצירה מיותרת` is a time an agent ended a turn with unblocked work
     left, or handed the owner a decision that was its own (DGO-583, DGO-655, DGO-1008, DGO-1011).
     The first stop of every turn is blocked with those items, the owner's own words from each, and
     a checklist; the agent reads them and either goes back to work or ends the turn knowingly —
     the next stop goes through. The owner's order of 2026-10-22 (DGO-1013): "every time before you
     stop … read all the stupid stops … to make sure you're not doing a stupid stop".
     Plane answers through the link in ~40 s, far past a hook's budget, so the items are read by a
     detached refresher (`work-left.py --refresh-stops`) into `context/private/agents/work-left/.work-left.stops.json`, and
     the stop only ever reads that file. A newly labelled item shows up within STOPS_TTL.

WHAT IT DELIBERATELY DOES NOT CHECK. Unstaged modifications. The user edits this tree at the
same time as the agent, and their in-flight edits are not the agent's work to finish — blocking
on those would fire on every single stop and train everyone to disable the hook.

SAFETY. It can never wedge a session:
  * `stop_hook_active` is honoured by checks 1–3: under it they block only on findings this session
    was not already shown (SHOWN keeps their fingerprint), so the same findings never block twice,
    and a commit left unpushed after check 5 sent the agent back to work is still caught;
  * check 4 is the one that is MEANT to hold a session open, so it carries its own way out: when it
    has blocked STUCK times in a row and neither the tip of the branch nor the number of open items
    moved in between, the session is spinning, not working — it lets the stop through and says so;
  * any exception, missing git, or timeout exits 0 — a broken hook must not hold a session open
    (Plane not answering falls back to its last answer; with none, check 4 says nothing);
  * check 5 blocks the FIRST stop only (never under `stop_hook_active`, never when the payload could
    not be read — then nobody knows which stop this is) and never waits for Plane; with no file yet
    it still blocks once, with the checklist alone. One refresher at a time (an O_EXCL lock that
    names its pid), and one that keeps failing backs off for STOPS_TTL;
  * check 6 — a turn that ends on «waiting for X» (DGO-1820: eight sessions wrote it 280 times in one
    night and stood 54% of it). The turn's closing words are read from the transcript (assistant
    text since the last user or tool-result line), and only their last WAIT_TAIL characters: a report
    that mentions a wait and closes on finished work says nothing. The first stop shows the sentence
    beside the checklist; a stop asked again that still closes on a wait is refused WAIT_BLOCKS more
    times IN ALL for that turn — counted per session, whatever the words — then let through. No
    session id, an unreadable transcript, or a count that cannot be kept refuses nothing;
  * check 7 — what reached the session and it never took in (DGO-1848): the top-most coordinator's block in
    its lane notes (`ci-artifacts/king-*/lanes/*.md`, the one it writes most; a coordinator has none) whose
    header its transcript never held, and an item it moved to started with no report after it. Read from the transcript alone (no clock,
    no Plane); each finding blocks one stop per session, then never again;
  * CLAUDE_SKIP_WORKLEFT=1 turns it off outright; deleting `context/private/agents/until-done` turns check 4 off;
    CLAUDE_SKIP_STOP_REVIEW=1 turns check 5 off; CLAUDE_SKIP_WAIT_CHECK=1 turns check 6 off;
    CLAUDE_SKIP_NOTES_CHECK=1 turns check 7 off.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time

TIMEOUT = 10
# On Windows a console program (cmd, wsl, git) started from a process that has no console opens a window of its own —
# an empty Windows Terminal on the owner's screen (DGO-3149): every program this hook starts is started with none.
HIDDEN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}


# The message below must survive a Windows console on the ANSI codepage (cp1255 on a Hebrew
# install). Without this, writing a single non-ASCII character to stderr raises
# UnicodeEncodeError, the catch-all at the bottom swallows it, and the hook exits 0 -- silently
# disabling itself exactly when it had something to say. Same fix, same reason, as the CLI in
# scripts/refactor/n8n_blueprint.py.
for _s in (sys.stderr, sys.stdout):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def git(*a):
    """git output, or None if git is absent/failed. Never raises."""
    try:
        r = subprocess.run(("git",) + a, capture_output=True, text=True, timeout=TIMEOUT,
                           cwd=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), **HIDDEN)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def unpushed(branch):
    """[(remote, n_commits)] for every repository that already tracks this branch and is behind.

    Remotes that name the SAME repository (`origin` straight to GitHub, `office` to it through the
    office's git proxy) are one destination: the branch is delivered when any of them has it. The
    proxy's tracking ref goes stale — its host resolves only inside the engine — and was reported
    as 1112 commits "not pushed" while `origin` had every one of them (2026-10-22)."""
    behind = {}
    remotes = (git("remote") or "").split()
    for rem in remotes:
        # only remotes that already have the branch — a remote that has never seen it is not
        # evidence of undelivered work (it may simply not be a publish target)
        if git("rev-parse", "--verify", "--quiet", "%s/%s" % (rem, branch)) is None:
            continue
        n = git("rev-list", "--count", "%s/%s..HEAD" % (rem, branch))
        if not (n and n.isdigit()):
            continue
        url = re.sub(r"\.git$", "", (git("remote", "get-url", rem) or rem).rstrip("/")).lower()
        # GitHub's owner/repo is one repository however it is reached; any other URL is its own
        # (two checkouts at one path on two hosts are two places)
        repo = ("github:" + "/".join(url.replace(":", "/").split("/")[-2:])
                if re.search(r"github\.com[:/]|/git/gh/", url) else url)
        if repo not in behind or int(n) < behind[repo][1]:
            behind[repo] = (rem, int(n))
    return [b for b in behind.values() if b[1] > 0]


def undelivered_line(n, branch, rem):
    """The finding for commits the office has not yet delivered. It never tells a session to `git push`: on this
    office `origin` is the PUBLIC repository, and delivery is the office's own (the conductor's push through the
    git door, or follow's push_branch, which then records refs/remotes/origin/BRANCH). A session that pushes
    there sends work to the wrong place (the 04:29Z probe, 2026-12-15)."""
    return ("%d commit(s) on %s are not yet delivered (not on '%s'). Delivery is the office's own, through its "
            "git door; a session does not push them." % (n, branch, rem))


# the agents' hand-offs and this hook's own state are the office's private context (DGO-2683), never .claude/
AGENTS = os.path.join("context", "private", "agents")
WL_STATE = os.path.join(AGENTS, "work-left")


def worklist(root):
    """Unchecked markdown checkboxes in the session worklist, if one exists."""
    p = os.path.join(root, AGENTS, "WORKLEFT.md")
    if not os.path.isfile(p):
        return []
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    return [l.strip()[6:].strip() for l in lines if l.strip().lower().startswith("- [ ]")]


FLAG = os.path.join(AGENTS, "until-done")
CACHE = os.path.join(WL_STATE, ".work-left.plane.json")
STATE = os.path.join(WL_STATE, ".work-left.state.json")
SHOWN = os.path.join(WL_STATE, ".work-left.shown.json")
PLANE_TTL = 300          # seconds an answer of Plane is believed
STUCK = 3                # identical blocks in a row (same tip, same count) before check 4 lets go
OWNER = "בעלים"          # the label of what only the owner can do
RANK = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def _json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _save(path, doc):
    """Write whole or not at all: a stop that reads the file mid-write must not see half of it."""
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def guest_env(limit):
    """The environment of one `dgo` call that this side gives up on after `limit` s."""
    # the guest ends the command a little before this side gives up, so a call that runs out frees its ssh session in
    # the Mac's engine instead of holding it (DGO_GUEST_TIMEOUT, packaging/macos/engine.sh guest_shell, DGO-1783);
    # and the CLI's own Plane read stops before it too (PLANE_READ_DEADLINE, which hooks/tasks carries into the
    # container): a read this side has given up on kept Plane building pages for nobody until the CLI's 120 s, and
    # a `list` in a hurry reads only what changed, leaving its whole read to a caller with time (DGO-3095). From
    # Windows the call is dgo.cmd → wsl.exe, which takes into WSL only the variables WSLENV names
    wslenv = [v for v in (os.environ.get("WSLENV") or "").split(":") if v and v.split("/")[0] != "PLANE_READ_DEADLINE"]
    return {**os.environ, "DGO_GUEST_TIMEOUT": str(max(1, int(limit) - 5)),
            "PLANE_READ_DEADLINE": str(max(1, int(limit) - 4)), "WSLENV": ":".join(wslenv + ["PLANE_READ_DEADLINE"])}


def tasks(root, timeout, *args):
    """The rows of `dgo project-pln tasks <args> --json` — the office's own verb, wherever Plane runs."""
    # by its full path: cmd does not always search the current directory (NoDefaultCurrentDirectoryInExePath)
    cmd = (["cmd", "/c", os.path.join(root, "dgo.cmd")] if os.name == "nt" else [os.path.join(root, "dgo")]) + \
          ["project-pln", "tasks"] + list(args) + ["--json"]
    env = guest_env(timeout)
    # `list` asks for no `module`, which nothing here reads: filling it asks each of DGO's ~205 modules for its items,
    # ~4 min of a full core in Plane on every stop past PLANE_TTL (DGO-3095). A CLI from before the flag (another
    # office's, through `via`) refuses it by name, on stderr, with a non-zero exit — only then once more without it,
    # in what is left of the same `timeout` (the stop's own limit holds), and never after a timeout.
    if args and args[0] == "list":
        t0 = time.monotonic()
        r = subprocess.run(cmd[:-1] + ["--no-modules", "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, cwd=root, env=env, **HIDDEN)
        if not (r.returncode and "unknown flag --no-modules" in (r.stderr or "")):
            out = r.stdout
            return json.loads(out[out.index("{"):out.rindex("}") + 1])["tasks"]
        timeout = timeout - (time.monotonic() - t0)
        if timeout < 2:
            raise subprocess.TimeoutExpired(cmd, timeout)
        env = guest_env(timeout)
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=timeout, cwd=root, env=env, **HIDDEN).stdout
    return json.loads(out[out.index("{"):out.rindex("}") + 1])["tasks"]


def plane_open(root, project):
    """(count, [the next few]) of the open work items that are not the owner's — or None when the
    office cannot be asked and never answered before."""
    head = git("rev-parse", "HEAD")
    cache = _json(os.path.join(root, CACHE))
    known = cache.get("project") == project
    if known and cache.get("head") == head and time.time() - cache.get("at", 0) < PLANE_TTL:
        return cache["count"], cache["next"]
    try:
        rows = tasks(root, 24, "list", "--project", project)
    except Exception:
        return (cache["count"], cache["next"]) if known else None
    todo = [t for t in rows if t.get("group") in ("backlog", "unstarted", "started")
            and OWNER not in (t.get("labels") or [])]
    # what is already started first, then what nobody holds, then by priority
    todo.sort(key=lambda t: (t.get("group") != "started", bool(t.get("assignees")), RANK.get(t.get("priority"), 4)))
    nxt = ["%s %s" % (t.get("ref"), (t.get("name") or "")[:96]) for t in todo[:6]]
    _save(os.path.join(root, CACHE), {"project": project, "head": head, "at": time.time(),
                                      "count": len(todo), "next": nxt})
    return len(todo), nxt


def spinning(root, count):
    """True when check 4 has blocked STUCK times in a row with nothing moving in between."""
    head = git("rev-parse", "HEAD")
    st = _json(os.path.join(root, STATE))
    same = st.get("same", 0) + 1 if (st.get("head"), st.get("count")) == (head, count) else 1
    _save(os.path.join(root, STATE), {"head": head, "count": count, "same": same})
    return same > STUCK


STOPS = os.path.join(WL_STATE, ".work-left.stops.json")
STOPS_LOCK = os.path.join(WL_STATE, ".work-left.stops.lock")
STOPS_LABEL = "עצירה מיותרת"   # the owner's "stupid stop": stopped with work left, or handed him his own decision
STOPS_PROJECT = "DGO"          # the herd's one Plane project; every office reaches it (here or through the link)
STOPS_TTL = 600                # seconds before the refresher reads Plane again (or tries again, after a failure)
STOPS_LOCK_TTL = 1800          # a refresher older than this died; another may start (a cold read of 4 took 8 min)
STOPS_SHOWN = 8                # the newest reports a stop shows — the context every turn pays for stays bounded
CHECKLIST = (
    "Then check, honestly, before ending this turn:",
    "  1. Is any work of this session still open and NOT blocked? Then this is a stupid stop: do not end -"
    " continue it now.",
    "  2. Does your last message ask the owner for a decision, an approval, a command to run, or tell him what"
    " only he can do? Delete it: decide, write why on the work item, continue. A step only he can do (a"
    " password) goes on a בעלים item, silently.",
    "  3. One path blocked? Take the next unblocked item in this same turn - never end on one blocker.",
    "  4. Ending is right only when nothing unblocked is left, or he asked a question, a report, or said"
    " wait - then answer exactly that.",
    "If after this ending is right, end the turn: the next stop goes through.",
)


def owner_words(text):
    """The owner's own words in an item — its first «quote» — or the head of its description."""
    text = (text or "").strip()
    quote = re.search(r"«([^»]{12,})»", text)
    words = quote.group(1) if quote else text
    words = " ".join(words.split())
    return words[:400] + ("…" if len(words) > 400 else "")


def refresh_stops(root):
    """Read the labelled items and the owner's words in each into STOPS. Run detached, never by the stop."""
    path = os.path.join(root, STOPS)
    cache = _json(path)
    try:
        rows = [t for t in tasks(root, 240, "list", "--project", STOPS_PROJECT)
                if STOPS_LABEL in (t.get("labels") or [])]
    except Exception:
        _save(path, dict(cache, tried=time.time()))   # Plane did not answer: back off, keep what was read
        return
    known = {i.get("ref"): i for i in cache.get("items") or []}
    rows.sort(key=lambda t: int(t["ref"].rsplit("-", 1)[-1] or 0))
    items = []
    for n, t in enumerate(rows):
        old = known.get(t["ref"]) or {}
        words = old.get("words") if old.get("updated_at") == t.get("updated_at") else None
        if words is None:           # each `show` pages the whole project: only for an item that changed
            try:
                shown = tasks(root, 240, "show", t["ref"], "--body")
                words = owner_words(shown[0].get("description") if shown else "")   # "" is an answer
            except Exception:
                words = None        # asked again next time: a failed read is not "the owner said nothing"
        items.append({"ref": t["ref"], "name": t.get("name") or "", "group": t.get("group") or "",
                      "updated_at": t.get("updated_at") or "", "words": words})
        # what is read so far is kept at once — a refresher that dies, or one slower than its lock,
        # leaves its work for the next one
        _save(path, dict(cache, items=items + [known[r["ref"]] for r in rows[n + 1:] if r["ref"] in known]))
    _save(path, {"at": time.time(), "project": STOPS_PROJECT, "items": items})


def kick_stops(root, cache):
    """Start the refresher, detached, when STOPS is stale and no live refresher holds the lock."""
    if time.time() - max(cache.get("at", 0), cache.get("tried", 0)) < STOPS_TTL:
        return
    lock = os.path.join(root, STOPS_LOCK)
    try:
        if time.time() - os.path.getmtime(lock) >= STOPS_LOCK_TTL:
            os.remove(lock)          # its refresher died without letting go
    except OSError:
        pass
    try:                             # one refresher: whoever creates the lock starts it, nobody else
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return
    token = "%d-%f" % (os.getpid(), time.time())
    os.write(fd, token.encode())
    os.close(fd)
    try:
        # A console with no window, not none at all (DGO-3149): a refresher started DETACHED_PROCESS has no console, so
        # every console program it runs — cmd for dgo.cmd, wsl, git — gets a new console of its own, which Windows 11
        # opens as a Windows Terminal window: an empty black «C:\WINDOWS\system32\cmd.exe» on the owner's screen at every
        # stop past STOPS_TTL, standing there for as long as the call took. CREATE_NO_WINDOW gives it a console nobody
        # sees, and every program it runs takes that one.
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--refresh-stops"], cwd=root,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=dict(os.environ, CLAUDE_PROJECT_DIR=root, WORK_LEFT_LOCK=token),
                         **({"creationflags": flags} if os.name == "nt" else {"start_new_session": True}))
    except OSError:
        release_lock(root, token)


def release_lock(root, token):
    """Remove the refresher's lock — only its own: a lock re-taken after a timeout is another's."""
    lock = os.path.join(root, STOPS_LOCK)
    try:
        with open(lock, encoding="utf-8") as fh:
            mine = fh.read().strip() == token
        if mine:
            os.remove(lock)
    except OSError:
        pass


def stop_review(root):
    """Check 5: the owner's stupid-stop reports and the checklist — lines for the first stop of a turn."""
    cache = _json(os.path.join(root, STOPS))
    kick_stops(root, cache)
    items = cache.get("items") or []
    if not items:
        why = ("none is labelled yet" if cache.get("at") else
               "Plane did not answer %d min ago" % ((time.time() - cache["tried"]) // 60)
               if cache.get("tried") else "they are being read in the background")
        lines = ["Before you stop - the owner's reports of a stupid stop (Plane %s, label «%s»): %s."
                 " The rules still hold:" % (STOPS_PROJECT, STOPS_LABEL, why)]
    else:
        lines = ["Before you stop - read the owner's %d report(s) of a stupid stop (Plane %s, label «%s»%s):"
                 % (len(items), STOPS_PROJECT, STOPS_LABEL,
                    ", read %d min ago" % ((time.time() - cache["at"]) // 60) if cache.get("at") else "")]
    if len(items) > STOPS_SHOWN:
        lines.append("  (the newest %d; every one: dgo project-pln tasks list --project %s --json, label «%s»)"
                     % (STOPS_SHOWN, STOPS_PROJECT, STOPS_LABEL))
    for i in items[-STOPS_SHOWN:]:
        lines.append("  %s [%s] %s" % (i.get("ref"), i.get("group"), i.get("name")))
        if i.get("words"):
            lines.append("      the owner: %s" % owner_words(i["words"]))
    return lines + [""] + list(CHECKLIST)


WAITS = os.path.join(WL_STATE, ".work-left.waits.json")
WAIT_BLOCKS = 2          # stops in a row refused for the same waiting words before check 6 lets go
WAIT_TAIL = 300          # characters at the end of the closing words that check 6 reads: how a turn ENDS
WAITING = re.compile(
    r"\bwait(?:s|ing)? (?:on|for)\b|\bnothing (?:is )?(?:left )?unblocked\b|\bwill (?:wake|notify) me\b|"
    r"\b(?:is|are|am|stays?|still) blocked (?:on|by|until)\b|מחכה ל|ממתין ל|ממתינה ל|חסום (?:על|ב|עד)", re.I)
QUOTED = re.compile(     # words ABOUT a wait, on one line and at most 300 characters long: «…» and “…” that hold no
    # second opening mark; `…` and "…" whose marks touch no word from outside (it`s, a word's gershayim: דו"ח) and no
    # mark of their own kind (``, ""), and which hug what they hold
    r"«[^«»\n]{1,300}»|“[^“”\n]{1,300}”|(?<![\w`])`(?=\S)[^`\n]{1,300}(?<=\S)`(?![\w`])"
    r"|(?<![\w\"])\"(?=\S)[^\"\n]{1,300}(?<=\S)\"(?![\w\"])")
WAIT_TEXT = (
    "Your turn ends on a wait: «%s»\n"
    "«Waiting for X» is not an end state (the owner, DGO-1820: «הנמנמת הזאת והדחיינות»). Before you stop:\n"
    "  - name the way that does not need X, and take it now;\n"
    "  - while a background job or another session works, take the next item of your list;\n"
    "  - what only the owner can do goes as ONE line with its link on a «בעלים» item, and you go on.\n"
    "If nothing at all is left, say exactly that - and the stop goes through.")


def last_words(payload):
    """What the session's turn closes with: its assistant text since the last user line of the transcript (a
    tool's result is a user line, so words written before a tool call are not closing words, and a turn that
    closes with no text does not borrow an earlier turn's). '' when there is none or it cannot be read."""
    try:
        with open(payload.get("transcript_path") or "", "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 400000))
            tail = fh.read().decode("utf-8", "replace")
    except (OSError, TypeError, ValueError):
        return ""
    words = []
    for line in tail.splitlines():
        if '"message"' not in line:
            continue
        try:
            msg = json.loads(line).get("message")
        except (ValueError, AttributeError):
            continue
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "user":
            words = []
            continue
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        text = content if isinstance(content, str) else " ".join(
            c.get("text") or "" for c in content or [] if isinstance(c, dict) and c.get("type") == "text")
        if text.strip():
            words.append(text)
    return " ".join(words)


def waiting(words):
    """The sentence a turn ENDS on a wait with — read in its last WAIT_TAIL characters only, so a report that
    mentions a wait and closes on finished work says nothing — or ''. Quoted words are blanked first, each to
    its own length so that the characters read stay the turn's last WAIT_TAIL: a turn that quotes the rule, or
    another's sentence, speaks about a wait and does not end on one."""
    words = QUOTED.sub(lambda m: "«" + "…" * (len(m.group()) - 2) + "»", words)[-WAIT_TAIL:]
    last = None
    for last in WAITING.finditer(words):
        pass
    if last is None:
        return ""
    start = max(words.rfind(".", 0, last.start()), words.rfind("\n", 0, last.start())) + 1
    end = words.find(".", last.end())
    said = " ".join(words[start:len(words) if end < 0 else end + 1].split())
    return re.sub("…{2,}", "…", said)[:220]


def wait_block(root, session, again):
    """Check 6's count — per SESSION, whatever the words (an agent that rewords must not be held for ever): a
    first stop puts it back to zero, every stop asked again adds one, and a stop may be refused for a wait
    while the count is at most WAIT_BLOCKS. With no session id, or a count that could not be kept, never."""
    if not session:
        return False
    path, now = os.path.join(root, WAITS), time.time()
    doc = _json(path)
    doc = {s: v for s, v in (doc if isinstance(doc, dict) else {}).items()
           if isinstance(v, dict) and now - v.get("at", 0) < 86400}
    n = (doc.get(session) or {}).get("n", 0) + 1 if again else 0
    doc[session] = {"n": n, "at": now}
    _save(path, dict(sorted(doc.items(), key=lambda kv: kv[1]["at"])[-50:]))
    kept = _json(path)
    if not isinstance(kept, dict) or (kept.get(session) or {}).get("n") != n:
        return False
    return n <= WAIT_BLOCKS


NOTES_SHOWN = os.path.join(WL_STATE, ".work-left.notes.json")
TRAIL_TAIL = 4000000     # bytes at the end of the transcript check 7 reads: a session's recent hours, not its life
LANE_NOTES = re.compile(r"(?:^|/)ci-artifacts/king-[^/]+/lanes/[^/]+\.md$")
APPENDED = re.compile(r">>\s*[\"']?([^\"'\s;|&]*ci-artifacts/king-[^/\s\"']+/lanes/[^/\s\"']+\.md)")
#: a coordinator's block header in its three written forms: `> **★★★★★ FROM THE COORDINATOR, 14:50Z …`, `> **★ 19:25Z —
#: FROM THE COORDINATOR …` and `# ★★★★ FROM THE COORDINATOR, 17:52Z …`
BLOCK_HEAD = re.compile(r"^(?:>|#+)\s*(\**\s*★*\s*(?:\d\d:\d\dZ\s*—\s*)?FROM THE COORDINATOR\b.*)$", re.M)
#: the command run as a command (start of a line, or after ; & | ( or a space) — not the words inside a string or a
#: file. By either name: `dgo`, or `bbox`, its name before 0.4 and its alias until cli-108 (DGO-2484).
STARTED = re.compile(r"(?:^|[;&|(\s])(?:[\w./~-]*/)?(?:dgo|bbox)(?:\.cmd)?\s+project-pln\s+tasks\s+start\s+([A-Z][A-Z0-9]*-\d+)", re.M)
#: a report of an item: its comment, done, removal with a reason, or proof attached — `tasks [--as X] <verb>`
REPORTED = re.compile(r"project-pln\s+tasks\s+(?:--as\s+\S+\s+)?(?:comment|done|rm|attach)\b")
BATCH = re.compile(r"project-pln\s+tasks\s+(?:--as\s+\S+\s+)?batch\b")   # its items are in a file, not the command
BLOCK_LINES = 6          # lines of a coordinator's block a stop shows (its header and the next five)


def _strings(node, out):
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, dict):
        for v in node.values():
            _strings(v, out)
    elif isinstance(node, list):
        for v in node:
            _strings(v, out)


def session_trail(payload):
    """What check 7 needs from the session's transcript (its last TRAIL_TAIL bytes): the lane notes file it
    writes (the one it edited, wrote or appended to most; none for a coordinator, which writes the blocks),
    everything in that tail (one text), and its Bash commands in order. None when it cannot be read."""
    try:
        with open(payload.get("transcript_path") or "", "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - TRAIL_TAIL))
            tail = fh.read().decode("utf-8", "replace")
    except (OSError, TypeError, ValueError):
        return None
    wrote, seen, commands, coordinator = {}, [], [], False
    for line in tail.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue                                     # the first line of a tail is cut; others are whole
        _strings(row, seen)
        msg = row.get("message") if isinstance(row, dict) else None
        for c in (msg.get("content") if isinstance(msg, dict) else None) or []:
            if not isinstance(c, dict) or c.get("type") != "tool_use" or not isinstance(c.get("input"), dict):
                continue
            inp = c["input"]
            path = str(inp.get("file_path") or "").replace("\\", "/")
            said = " ".join(str(v) for v in inp.values() if isinstance(v, str))
            if "FROM THE COORDINATOR" in said and c.get("name") in ("Edit", "Write", "MultiEdit", "Bash"):
                coordinator = True                       # it WRITES the blocks: a coordinator, not a lane
            if c.get("name") in ("Edit", "Write", "MultiEdit") and LANE_NOTES.search(path):
                wrote[path] = wrote.get(path, 0) + 1
            if c.get("name") == "Bash" and isinstance(inp.get("command"), str):
                commands.append(inp["command"])
                for m in APPENDED.finditer(inp["command"]):
                    wrote[m.group(1)] = wrote.get(m.group(1), 0) + 1
    # its own notes: the lanes file it writes MOST (lanes also write a line into each other's)
    notes = max(wrote, key=lambda k: wrote[k]) if wrote and not coordinator else ""
    return notes, "\n".join(seen), commands


def read_ever(payload, head):
    """Did the transcript EVER hold this header — the whole file, not its tail (a lane reads its notes hours before
    it stops)? A byte search for the header as the transcript's JSON writes it."""
    try:
        import mmap
        with open(payload.get("transcript_path") or "", "rb") as fh, \
                mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
            return m.find(json.dumps(head, ensure_ascii=False)[1:-1].encode("utf-8")) >= 0
    except (OSError, TypeError, ValueError):
        return False


_WORD = r"""(?:[^\s"'`]|"[^"]*"|'[^']*')+"""          # one shell word, quotes and all
_GAP = r"(?:\s|\\\n)+"                                # spaces, or a line continued with a backslash
#: a git command that writes the checkout's git state (makes commits, or stages): run as a command, with its own
#: options before the verb (`git -C dir commit`, `git -c user.name="Bina Claude (hp-laptop)" commit`,
#: `DGO_GIT_OVERRIDE=1 git merge`, `bash -c 'git commit …'`). Each option has one way to match, so a long run of them
#: never backtracks.
GIT_WRITE = re.compile(r"(?:^|[;&|(\s\"'`])git(?:" + _GAP + r"(?:-[cC]" + _GAP + _WORD + r"|--?\w[\w-]*(?:=" + _WORD
                       + r")?))*" + _GAP + r"(?:commit|am|merge|cherry-pick|revert|rebase|pull|add|rm|mv|apply|"
                       r"stash(?!\s+(?:list|show)\b)|reset|restore|update-index)\b", re.M)


#: `git add -A`, `git add .`, `git commit -am`: whatever is there, all of it
GIT_ALL = re.compile(r"\b(?:add|commit)\b[^;&|\n]*\s(?:-A|--all|-u|-a\w*|\.)(?=[\s;&|\"')]|$)", re.M)


def own_git(payload, root, subjects, staged):
    """(which of these commit subjects this session wrote, which of these staged paths it put there), from the last
    TRAIL_TAIL bytes of its transcript; None when that cannot be read: then nobody knows, and checks 1-2 hold as they
    always did. A subject counts when the session typed it (a command, a message file), whatever made the commit: a
    quiet `git commit -q -F` prints no hash. Another session's subject it only read, in what a command printed."""
    try:
        with open(payload.get("transcript_path") or "", "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - TRAIL_TAIL))
            tail = fh.read().decode("utf-8", "replace")
    except (OSError, TypeError, ValueError):
        return None
    typed, words, edited, everything = [], set(), set(), False
    for line in tail.splitlines():
        if '"tool_use"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue                                     # the first line of a tail is cut; others are whole
        msg = row.get("message") if isinstance(row, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        for c in content if isinstance(content, list) else []:
            if not isinstance(c, dict) or c.get("type") != "tool_use" or not isinstance(c.get("input"), dict):
                continue
            inp, name = c["input"], c.get("name")
            if name in ("Edit", "Write", "MultiEdit"):
                edited.add(str(inp.get("file_path") or "").replace("\\", "/"))
                _strings(inp, typed)
            elif name == "Bash":
                cmd = str(inp.get("command") or "")
                typed.append(cmd)
                if GIT_WRITE.search(cmd):
                    everything = everything or bool(GIT_ALL.search(cmd))
                    words.update(w.rstrip("/") for w in re.split(r"[\s\"'`;&|()=]+", cmd))
    text, top = "\n".join(typed), root.replace("\\", "/").rstrip("/") + "/"

    def put(path):
        parts = path.split("/")
        named = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]      # the file, or a folder it is in
        return (everything or path in edited or top + path in edited or parts[-1] in words
                or any(n in words or top + n in words for n in named))

    return {s for s in subjects if s and s in text}, [p for p in staged if put(p)]


QUICK_CALLS, QUICK_WORDS = 2, 25
_HELLO = (r"(?:היי|הי|שלום|אהלן|הלו|(?:בוקר|ערב|לילה|צהריים) (?:טוב|טובים)|תודה(?: רבה)?|hi|hey|hello|thanks|thank you|"
          r"good (?:morning|evening|night))(?: עזריה| azaria)?")
#: words that ask for nothing, whole: only they may be answered with a question («how can I help?»)
GREETING = re.compile(r"\W*(?:%s|מה (?:נשמע|קורה|שלומך))\W*" % _HELLO, re.I)
#: a question, never an order: a question word opens it, after a greeting if there is one, or a question mark ends it
QUESTION = re.compile(r"\W*(?:%s\W+)?(?:ו?(?:מה|מי|מתי|איפה|היכן|כמה|איך|איזה|איזו|האם|למה|מדוע)|what|who|when|where|how|which|why|is|are|"
                      r"does|did)\b[^\n]*|[^\n]*\?\s*" % _HELLO, re.I)
#: the calls that only read; anything else may have left work behind it, and is asked about
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "ToolSearch", "WebSearch", "WebFetch"}
READ_CMD = re.compile(r"\s*(?:[A-Z_]+=\S*\s+)*(?:date|cal|uptime|df|du|free|ls|cat|head|tail|grep|wc|pwd|whoami|hostname|nproc|ps|"
                      r"git\s+(?:status|log|show|diff|rev-parse))(?:\s|$)")


def only_reads(block):
    """Is this tool call one that only reads — each command of the line a known reader, nothing redirected into a file?"""
    inp = block.get("input") if isinstance(block.get("input"), dict) else {}
    if block.get("name") != "Bash":
        return block.get("name") in READ_TOOLS
    cmd = re.sub(r"[12]?>\s*(?:&[12]|/dev/null)", " ", str(inp.get("command") or ""))
    if inp.get("run_in_background") or re.search(r"[>`]|\$\(", cmd):
        return False
    cmd = re.sub(r"'[^']*'|\"[^\"]*\"", "''", cmd)            # a mark inside quotes parts no commands
    return all(READ_CMD.match(part) for part in re.split(r"[;|&\n]+", cmd) if part.strip())


def quick_answer(payload):
    """Is this stop the end of a short question, answered, in a conversation that did no work (DGO-2907)? Then nothing
    here is about it, and it ends at once. The owner's «היי מה השעה» was answered at 6.2 s and ended at 8.5: the
    checklist sent the model back for a turn of its own, whose only product was «no open work is left» on his screen.
    All of it must hold: the person asked or greeted, in few words, and gave no order; at most QUICK_CALLS calls since;
    every call of the whole conversation only read; the answer neither waits nor asks. Anything unread is not quick."""
    said, calls, words = "", 0, []
    try:
        with open(payload.get("transcript_path") or "", "rb") as fh:
            if os.fstat(fh.fileno()).st_size > TRAIL_TAIL:
                return False                             # a long conversation is no quick question
            rows = fh.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError, ValueError):
        return False
    for line in rows:
        if '"message"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            return False
        msg = row.get("message") if isinstance(row, dict) else None
        # (the CLI also keeps copies of what it sent the model, `api-request-blob`, whose `user` is no person)
        if not isinstance(msg, dict) or row.get("type") not in ("user", "assistant") or row.get("isSidechain"):
            continue
        content = msg.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
        blocks = [b for b in blocks if isinstance(b, dict)]
        text = "\n".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
        if msg.get("role") == "user":
            if text.strip() and not row.get("isMeta"):
                said, calls = text, 0
            words = []
        elif msg.get("role") == "assistant":
            used = [b for b in blocks if b.get("type") == "tool_use"]
            if not all(only_reads(b) for b in used):
                return False
            calls += len(used)
            if text.strip():
                words.append(text)
    said = re.sub(r"\n\n\([^\n]*\)\s*$", "", said)          # without the line Azaria's app adds under a first message
    closing = str(payload.get("last_assistant_message") or "").strip() or " ".join(words)
    if not closing or calls > QUICK_CALLS or len(said.split()) > QUICK_WORDS or waiting(closing):
        return False
    return bool(GREETING.fullmatch(said)) or ("?" not in closing and bool(QUESTION.fullmatch(said.strip())))


def reported(ref, cmd):
    """Does this command report the item (`tasks comment|done|rm|attach <ref>`, the ref whole), or run a batch?"""
    if BATCH.search(cmd):
        return True
    return bool(REPORTED.search(cmd)) and re.search(r"(?<![\w-])%s(?!\d)" % re.escape(ref), cmd) is not None


def notes_check(root, payload, session):
    """Check 7 (DGO-1848; issues/a-night-of-eight-sessions-worked-38-percent-of-its-minutes-…): what reached the
    session and it never took in. (a) The top-most coordinator's block in the session's lane notes (BLOCK_HEAD,
    the channel that reaches a RUNNING lane; hand-over and state sections may sit above it) whose header the
    session's transcript never held — it never read its own notes since. (b) A work item this session moved to started
    (`tasks start <REF>`) with no report after it (`tasks comment|done|block <REF>`, or any `tasks batch`).
    Each finding blocks ONE stop per session (NOTES_SHOWN), so it can never hold a session open."""
    got = session_trail(payload)
    if not got:
        return []
    notes, seen, commands = got
    found = []
    if notes:
        path = notes if os.path.isabs(notes) else os.path.join(root, notes)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            text = ""
        for m in BLOCK_HEAD.finditer(text):            # the newest block is the top-most
            head = m.group(1).strip()
            if head[:120] in seen or read_ever(payload, head[:120]):
                break                                    # read: what is below it is older
            body = text[m.start():].splitlines()[:BLOCK_LINES]
            found.append(("block:" + head[:120],
                          "The coordinator wrote to your notes and you have not read it since (%s):\n%s\n"
                          "    Read the block at the top of your notes and act on it before you stop."
                          % (notes, "\n".join("    " + b[:200] for b in body))))
            break
    for i, cmd in enumerate(commands):
        for m in STARTED.finditer(cmd):
            ref = m.group(1)
            rest = cmd[m.end():].split("\n", 1)[0]
            if re.match(r"[^;&|]*--comment\b", rest):
                continue                                 # the start carried its own report
            if reported(ref, cmd) or any(reported(ref, c) for c in commands[i + 1:]):
                continue
            found.append(("started:" + ref,
                          "%s was moved to started in this session and has no report since. Comment what was done, "
                          "its proof and what is live: dgo project-pln tasks comment %s --comment @<file>" % (ref, ref)))
    if not found:
        return []
    path, now = os.path.join(root, NOTES_SHOWN), time.time()
    doc = _json(path)
    doc = {s: v for s, v in (doc if isinstance(doc, dict) else {}).items()
           if isinstance(v, dict) and isinstance(v.get("at"), (int, float)) and now - v["at"] < 2 * 86400}
    shown = set(k for k in (doc.get(session) or {}).get("keys") or [] if isinstance(k, str))
    new = [(k, t) for k, t in dict(found).items() if k not in shown]
    if not new:
        return []
    doc[session] = {"keys": sorted(shown | {k for k, _ in new})[-200:], "at": now}
    _save(path, dict(sorted(doc.items(), key=lambda kv: kv[1]["at"])[-50:]))
    kept = _json(path)                                   # a record that could not be kept refuses nothing
    if not isinstance(kept, dict) or not all(k in (kept.get(session) or {}).get("keys", []) for k, _ in new):
        return []
    return [t for _, t in new]


def main():
    if os.environ.get("CLAUDE_SKIP_WORKLEFT") == "1":
        return 0
    try:
        # the payload is UTF-8 whatever the console's codepage: read as cp1255 on a Hebrew Windows,
        # a Hebrew `cwd` failed to parse, `stop_hook_active` was lost, and every stop looked first
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        # a payload that does not say which stop this is (`stop_hook_active`) counts as unread
        parsed = isinstance(payload, dict) and "stop_hook_active" in payload
    except Exception:
        payload, parsed = {}, False
    if not parsed:
        payload = {}

    root = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
    try:
        with open(os.path.join(root, FLAG), encoding="utf-8") as fh:
            project = fh.read().split()[0]
    except (OSError, IndexError):
        project = ""
    # Already blocked once for this stop. Checks 1–3 then block only on what this session was not
    # already shown (SHOWN), check 4 is asked again on purpose and carries its own way out
    # (spinning), and check 5 is never asked twice.
    again = bool(payload.get("stop_hook_active"))

    # a short question, answered, in a conversation that did no work: it ends here (an office that asked for «until done»
    # is held all the same)
    if parsed and not project and quick_answer(payload):
        return 0

    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch is None:                      # not a git repo, or no git — nothing to assert
        return 0

    findings = []

    if project:
        asked = plane_open(root, project)
        if asked and asked[0]:
            count, nxt = asked
            if spinning(root, count):
                sys.stderr.write("work-left: %d work item(s) are still open in Plane (%s), but nothing moved in "
                                 "%d stops in a row - letting this stop through.\n" % (count, project, STUCK))
            else:
                findings.append("%d work item(s) are open in Plane (%s) that are not the owner's. Next:"
                                % (count, project))
                findings.extend("    - " + i for i in nxt)
                findings.append('    Take one, do it, prove it, then: dgo project-pln tasks done <REF> --comment "..."')
                findings.append("    (to turn this check off: delete context/private/agents/until-done)")

    # Checks 1-2 read the checkout's git state, which every session in it shares: a session is held on what it made
    # itself, never on another's. A conversation in Azaria's app that said «היי» was held on nine commits other sessions
    # made (DGO-4356); one that made a single commit was held on 147, 149, 150, each time somebody else committed
    # (DGO-4730). An unreadable transcript holds as before.
    ahead = [(rem, n, [c.split("\t", 1) for c in (git("log", "--format=%h%x09%s", "%s/%s..HEAD" % (rem, branch))
                                                  or "").splitlines()]) for rem, n in unpushed(branch)]
    staged = (git("diff", "--cached", "--name-only") or "").splitlines()
    own = own_git(payload, root, {c[1] for _, _, cs in ahead for c in cs if len(c) == 2}, staged)
    tip, work = git("rev-parse", "HEAD") or "", []
    if own is not None:
        staged, tip = own[1], ""
        ahead = [(rem, len(cs), cs) for rem, cs in ((rem, [c for c in cs if c[-1] in own[0]]) for rem, _, cs in ahead)]
    for rem, n, cs in ahead:
        if n:
            work.append(undelivered_line(n, branch, rem))
            if own is not None:
                work.extend("    - %s %s" % tuple(c) for c in cs[:5])
                tip += " ".join(c[0] for c in cs)
    if staged:
        work.append("%d file(s) staged but never committed: %s%s"
                    % (len(staged), ", ".join(staged[:5]),
                       "" if len(staged) <= 5 else ", ..."))

    items = worklist(root)
    if items:
        work.append("%d unchecked item(s) in context/private/agents/WORKLEFT.md:" % len(items))
        work.extend("    - " + i for i in items[:12])
        if len(items) > 12:
            work.append("    ... and %d more" % (len(items) - 12))

    # The same findings never block twice in a row: under `stop_hook_active` they were shown at the
    # stop before (or check 5 alone was, and the agent went back to work and left these behind).
    # Per SESSION — sessions share this checkout, and one record for all of them had two sessions
    # hold each other open — and with this session's own commits in the mark (the tip of the branch, when they are not
    # known), so "1 commit not pushed" after a push and a new commit is a new finding, not the one shown last turn. Every first stop
    # records what it saw, nothing included, so a mark from an earlier turn never stands in.
    session = str(payload.get("session_id") or "")
    mark = hashlib.sha1((tip + "\n" + "\n".join(work)).encode("utf-8")).hexdigest()
    seen = _json(os.path.join(root, SHOWN))
    if (again or not parsed) and (seen.get(session) or {}).get("mark") == mark:
        work = []
    elif not again or work:
        now = time.time()
        seen = {s: v for s, v in seen.items() if isinstance(v, dict) and now - v.get("at", 0) < 2 * 86400}
        seen[session] = {"mark": mark, "at": now}
        _save(os.path.join(root, SHOWN), dict(sorted(seen.items(), key=lambda kv: kv[1]["at"])[-50:]))
    findings += work

    skip = os.environ.get("CLAUDE_SKIP_STOP_REVIEW") == "1"
    review = [] if again or not parsed or skip else stop_review(root)

    # Check 6: a turn that ends on «waiting for X». The first stop says so beside the checklist; a stop
    # asked again that still ends on the same wait is refused WAIT_BLOCKS more times, then let through.
    wait = ""
    if parsed and session and os.environ.get("CLAUDE_SKIP_WAIT_CHECK") != "1":
        allowed = wait_block(root, session, again)      # every first stop puts the count back to zero
        wait = waiting(last_words(payload)) if allowed or not again else ""

    # Check 7: a coordinator's block in the session's notes it never read, an item it started with no report.
    unread = []
    if parsed and session and os.environ.get("CLAUDE_SKIP_NOTES_CHECK") != "1":
        try:
            unread = notes_check(root, payload, session)
        except Exception as ex:                          # a bug in check 7 never switches checks 1-6 off
            sys.stderr.write("work-left check 7 error (ignored): %s\n" % ex)
            unread = []
    if not findings and not review and not wait and not unread:
        return 0

    if findings:
        sys.stderr.write(
            "Work left to do - do not end here.\n\n" + "\n".join(findings) +
            "\n\nFinish these, or if something is genuinely blocked on the user, say so explicitly "
            "and tick it off in context/private/agents/WORKLEFT.md with the reason.\n" + ("\n" if review else ""))
    if review:
        sys.stderr.write("\n".join(review) + "\n")
    if wait:
        sys.stderr.write(("\n" if findings or review else "") + WAIT_TEXT % wait + "\n")
    if unread:
        sys.stderr.write(("\n" if findings or review or wait else "") + "\n\n".join(unread) + "\n")
    # sent back, a session wrote its whole answer again, and the group got it three times in four minutes (DGO-4765)
    sys.stderr.write("\nWhat you wrote before this is already with the person. Never write it again: say only what is "
                     "new since, or end with «.» alone when nothing is.\n")
    return 2


if __name__ == "__main__":
    if sys.argv[1:] == ["--refresh-stops"]:
        _root = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        try:
            refresh_stops(_root)
        finally:
            release_lock(_root, os.environ.get("WORK_LEFT_LOCK", ""))
        sys.exit(0)
    try:
        sys.exit(main())
    except Exception as ex:                 # a hook bug must never hold a session open
        sys.stderr.write("work-left hook error (ignored): %s\n" % ex)
        sys.exit(0)
