#!/usr/bin/env python3
"""second_person.py — a person who is only INVITED gets an account in every app that keeps accounts (msg 4823, DGO-3520).

    cd <the office's folder> && python3 scripts/ci/second_person.py [--apps mail,project-pln] [--edge 127.0.0.1:80]

The owner: «כל חשבון חדש תמיד מקבל חשבונות בכל היישומים שצריך ושאף פעם לא נצטרך לעשות את זה ידנית». G135 reads that an
app DECLARES a bridge to the office's accounts; this is the same promise on a running office, as the person meets it.
fresh-install.yml runs it on every public version, on an office installed minutes before by the site's own command.

It mints one invitation (the service's own `-invite`, what `dgo forward-auth invite` runs), accepts it as a browser
would, and with that session alone opens each app. Nobody creates an account in an app here, and nothing may ask for one:
  mail         /api/account names <person>@…, the account list shows that one mailbox, the office's mail management
               answers 403, and the mailbox itself is read (the address alone is an entry, not a mailbox that works);
  project-pln  /api/users/me/ is the person (not the owner), a member of a workspace.
FOR A THROWAWAY OFFICE: it leaves the person and their accounts behind. Exit 0 when every app passed, 1 with what each
one answered. The invitation, the password and the cookies are never printed.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.parse

if hasattr(sys.stdout, "reconfigure"):   # its answers are Hebrew: Windows' python would die printing them
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

#: app → the name its address starts with (its compose file's router rule)
HOSTS = {"mail": "mail", "project-pln": "plane"}


class Failed(Exception):
    pass


class Browser:
    """One person's browser: every name is the edge of this machine, and a cookie goes back to the domain that set it."""

    def __init__(self, edge: str):
        self.edge, self.jar = edge, {}

    def ask(self, host: str, path: str, form: dict | None = None):
        """(status, address it ended at, body). A page asked for is followed as a browser follows it: a name of the
        office that has no cookie yet sends the browser to the sign-in and back, which is how it gets one."""
        for _ in range(9):
            status, where, text = self.one(host, path, form)
            if form is not None or status not in (301, 302, 303, 307, 308) or not where:
                break
            to = urllib.parse.urlsplit(urllib.parse.urljoin(f"http://{host}{path}", where))
            host, path = to.hostname or host, (to.path or "/") + (f"?{to.query}" if to.query else "")
        return status, host + path.split("?")[0], text

    def one(self, host: str, path: str, form: dict | None = None):
        cookies = "; ".join(f"{k}={v}" for (d, k), v in self.jar.items() if host == d or host.endswith("." + d))
        head = {"Host": host, "Accept": "application/json, text/html", "Accept-Language": "he"}
        if cookies:
            head["Cookie"] = cookies
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form)
            head |= {"Content-Type": "application/x-www-form-urlencoded", "Origin": f"http://{host}"}
        conn = http.client.HTTPConnection(self.edge, timeout=90)
        try:
            conn.request("GET" if form is None else "POST", path, body, head)
            r = conn.getresponse()
            data = r.read()
        except OSError as exc:
            return 0, "", str(exc)
        finally:
            conn.close()
        for line in r.headers.get_all("Set-Cookie") or []:
            first, _, rest = line.partition(";")
            name, _, value = first.partition("=")
            domain = re.search(r"(?i)\bdomain=\.?([^;\s]+)", rest)
            self.jar[(domain.group(1) if domain else host, name.strip())] = value.strip()
        return r.status, r.headers.get("Location") or "", data.decode("utf-8", "replace")

    def json(self, host: str, path: str, seconds: int, what: str):
        """The JSON a path answers. A first open makes the account, and an app may still be starting: asked again
        until `seconds` are over; a page in its place is a sign-in form, which is what must never be met."""
        end, said = time.monotonic() + seconds, ""
        while True:
            status, at, text = self.ask(host, path)
            if status == 200:
                try:
                    return json.loads(text)
                except ValueError:
                    said = f"a page at {at} and not the person's account"
            else:
                said = f"{status or 'no answer'} at {at}: {text[:160]}"
            if time.monotonic() >= end:
                raise Failed(f"{what}: GET {host}{path} — {said}")
            time.sleep(5)


def invite(person: str) -> str:
    """One invitation's code, from the service itself; what it answered is never shown when it may hold a code."""
    r = subprocess.run(["./scripts/dc", "run", "--rm", "--no-deps", "-T", "forward-auth", "-invite"], text=True,
                       input=f"{person} {person}@office.test {person}\n", capture_output=True, timeout=300)
    last = (r.stdout.strip().splitlines() or [""])[-1].strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,}", last):
        raise Failed(f"no invitation (exit {r.returncode}): {(r.stderr.strip().splitlines() or ['no reason given'])[-1][:200]}")
    return last


def enter(b: Browser, signin: str, code: str) -> None:
    word = secrets.token_urlsafe(24)
    status, _, text = b.ask(signin, "/invite", {"code": code, "password": word, "again": word})
    if status != 303 or not b.jar:
        raise Failed(f"the invitation's form answered {status}, {len(b.jar)} cookie(s): "
                     + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))[:200])


def mail(b: Browser, host: str, person: str) -> str:
    got = b.json(host, "/api/account", 240, "mail")
    address = str(got.get("user") or "")
    if not address.startswith(person + "@"):
        raise Failed(f"mail opened {address or 'no mailbox'} for {person}, not their own")
    listed = b.json(host, "/api/connections", 60, "mail's account list")
    rows = listed if isinstance(listed, list) else listed.get("connections") or listed.get("instances") or []
    if len(rows) != 1:
        raise Failed(f"mail lists {len(rows)} mailbox(es) to {person}, not their own alone")
    status, _, _ = b.ask(host, "/api/mailboxes")
    if status != 403:
        raise Failed(f"the office's mail management answered {status} to {person}, not 403")
    b.json(host, "/api/messages", 120, f"the messages of {address}")
    return f"{address}, made on the first open and read"


def projects(b: Browser, host: str, person: str) -> str:
    b.ask(host, "/")                                       # a page first, as a browser: its answer signs the person in
    me = b.json(host, "/api/users/me/", 240, "projects")
    email = str(me.get("email") or "")
    if not email.startswith(person + "@"):
        raise Failed(f"projects opened as {email or 'nobody'}, not as {person}")
    spaces = b.json(host, "/api/users/me/workspaces/", 60, "projects' workspaces")
    if not spaces:
        raise Failed(f"{email} is a member of no workspace")
    return f"{email}, a member of {len(spaces)} workspace(s)"


CHECKS = {"mail": mail, "project-pln": projects}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="an invited person's accounts, on a running throwaway office")
    ap.add_argument("--apps", default="mail", help=f"comma-separated, of: {', '.join(CHECKS)}")
    ap.add_argument("--edge", default="127.0.0.1:80", help="where this office's edge listens")
    ap.add_argument("--domain", default=os.environ.get("DGO_DOMAIN", "localhost"))
    ap.add_argument("--person", default="dana")
    a = ap.parse_args(argv)
    apps = [x for x in a.apps.split(",") if x]
    if not apps or set(apps) - set(CHECKS):
        ap.error(f"--apps is a list of: {', '.join(CHECKS)}")
    b, bad = Browser(a.edge), 0
    try:
        enter(b, f"signin.{a.domain}", invite(a.person))
    except Failed as e:
        print(f"FAIL  {a.person} did not get in: {e}")
        return 1
    print(f"PASS  {a.person} came in by the invitation alone")
    for app in apps:
        try:
            print(f"PASS  {app}: {CHECKS[app](b, f'{HOSTS[app]}.{a.domain}', a.person)}")
        except Failed as e:
            bad += 1
            print(f"FAIL  {app}: {e}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
