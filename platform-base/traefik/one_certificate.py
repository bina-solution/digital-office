#!/usr/bin/env python3
"""Take the certificates the office's one certificate already covers out of the edge's store (DGO-3523).

The edge keeps every certificate it ever ordered, renews each on its own, and serves the one with the exact name before
`*.<domain>`, an expired one too. So where the one certificate exists (DGO-2614) the old ones are a trap: an office that is
closed to abroad cannot renew them over port 80, and each address goes back to a warning on the day its own runs out,
with a valid certificate beside it.

    one_certificate.py            says what is covered, changes nothing
    one_certificate.py --apply    stops the edge, keeps a copy, takes them out, starts it, and asks it for each address:
                                  when one is not given the one certificate, they are put back
"""
import base64
import functools
import json
import os
import pathlib
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
STORE = REPO / "platform-base/traefik/config/acme.json"
OLD, ONE = "myresolver", "wild"
EDGE = "traefik-deployment"
SPARE_DAYS = 30                       # the one certificate must outlive its own renewal, or it covers nothing


def names(cert):
    d = cert.get("domain") or {}
    return [n.lower() for n in [d.get("main"), *(d.get("sans") or [])] if n]


def days_left(cert):
    said = subprocess.run(["openssl", "x509", "-noout", "-enddate"], input=base64.b64decode(cert["certificate"]),
                          capture_output=True, timeout=20).stdout.decode()
    end = re.search(r"notAfter=(.+)", said)
    return (ssl.cert_time_to_seconds(end.group(1).strip()) - time.time()) / 86400 if end else 0


def covers(have, name):
    """`*.p` covers one label under p and no more, as a browser reads it."""
    return name in have or ("*." + name.split(".", 1)[1] in have if "." in name and not name.startswith("*.") else False)


def split(store, left=days_left, theirs=()):
    """→ (the store without what the one certificate covers, the certificates taken out). `theirs`: names another reader
    of the store looks up as they are (the mail server, for its STARTTLS): their certificates stay."""
    have = {n for c in (store.get(ONE) or {}).get("Certificates") or [] if left(c) > SPARE_DAYS for n in names(c)}
    old = (store.get(OLD) or {}).get("Certificates") or []
    out = [c for c in old if names(c) and all(covers(have, n) for n in names(c)) and not set(names(c)) & set(theirs)]
    if not out:
        return store, []
    return {**store, OLD: {**store[OLD], "Certificates": [c for c in old if c not in out]}}, out


def put_back(store, out):
    """The store as it is now, with the certificates taken out in it again: what the edge ordered meanwhile stays."""
    old = store.get(OLD) or {}
    now = old.get("Certificates") or []
    return {**store, OLD: {**old, "Certificates": now + [c for c in out if c not in now]}}


def write(path, text):
    """In place: the mail server mounts this one file, and a new file under the name would leave it reading the old one.
    Only while the edge is stopped, which writes the whole store from its memory whenever it saves."""
    with open(path, "r+", encoding="utf-8") as f:
        f.write(text)
        f.truncate()
        f.flush()
        os.fsync(f.fileno())


def dc(*args):
    done = subprocess.run([str(REPO / "scripts/dc"), *args], cwd=REPO, timeout=180, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True)
    if done.returncode:
        said = (done.stderr or done.stdout).strip().splitlines()
        raise OSError(f"dc {args[0]}: " + (said[-1] if said else f"exit {done.returncode}"))
    return done.stdout


class Edge:
    """The running edge: stop, start, where it answers, and who else reads its store."""

    def stop(self):
        dc("stop", "-t", "3", EDGE)          # open connections held it for the whole ten seconds, all addresses down

    def start(self):
        dc("start", EDGE)

    @functools.cached_property
    def address(self):
        """Asked once: `dc` takes over two seconds, and Exampleu's 40 addresses are each checked."""
        host, port = dc("port", EDGE, "443").split()[0].rsplit(":", 1)
        return ("127.0.0.1" if host in ("0.0.0.0", "[::]") else host.strip("[]")), int(port)

    def readers(self):
        """The host names of the other containers that mount the store."""
        ids = subprocess.run(["docker", "ps", "-aq", "--no-trunc", "--filter", f"volume={STORE}"], capture_output=True,
                             text=True, timeout=30, check=True).stdout.split()
        if not ids:
            return []
        said = subprocess.run(["docker", "inspect", "-f", "{{.Config.Hostname}} {{.Config.Domainname}}", *ids],
                              capture_output=True, text=True, timeout=30, check=True).stdout
        return [".".join(line.split()).lower() for line in said.splitlines() if line.strip()]

    def served(self, name):
        """The names on the certificate given for `name`, when a browser takes it; [] when it does not, None: no answer."""
        try:
            with socket.create_connection(self.address, 4) as raw, \
                    ssl.create_default_context().wrap_socket(raw, server_hostname=name) as s:
                return [v.lower() for k, v in s.getpeercert().get("subjectAltName", ()) if k == "DNS"]
        except ssl.SSLError:
            return []
        except OSError:
            return None


def wrong(asked, ask, secs=60, pause=2):
    """The addresses that are not given a certificate with `*.`, after the edge had `secs` to come up."""
    end = time.monotonic() + secs
    while True:
        asked = [n for n in asked if not any(h.startswith("*.") for h in ask(n) or ())]
        if not asked or time.monotonic() >= end:
            return asked
        time.sleep(pause)


def swap(edge, change):
    """Stop the edge, hand `change` the store as it is then, write what it returns, start the edge whatever happened."""
    edge.stop()
    try:
        text = STORE.read_text(encoding="utf-8")
        write(STORE, json.dumps(change(json.loads(text), text), indent=2))
    finally:
        edge.start()


def apply(edge, left, theirs, secs=60):
    """→ (what is wrong, or "", the certificates taken out, the copy)."""
    copy = STORE.with_name(f"acme.json.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    out = []

    def take(store, text):
        fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        kept, gone = split(store, left, theirs)
        out.extend(gone)
        return kept
    try:
        swap(edge, take)
        bad = wrong(sorted({n for c in out for n in names(c) if not n.startswith("*.")}), edge.served, secs)
        said = f"{len(bad)} did not get the one certificate: {', '.join(bad[:5])}" if bad else ""
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        said = f"{type(e).__name__}: {e}"
    if not said:
        return "", out, copy
    try:
        swap(edge, lambda store, _: put_back(store, out))
        return said + " — put back", out, copy
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return f"{said} — and NOT put back ({e}): stop the edge, copy {copy.name} over acme.json, start it", out, copy


def main(argv, edge=None, left=days_left, secs=60):
    edge = edge or Edge()
    try:
        store = json.loads(STORE.read_text(encoding="utf-8") or "{}")
        theirs = edge.readers()
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"the edge's certificates were not read: {e}", file=sys.stderr)
        return 1
    if not (store.get(ONE) or {}).get("Certificates"):
        print("this office has no one certificate yet (TRAEFIK_WILDCARD_ENDPOINT, .env): nothing to take out")
        return 0
    kept, out = split(store, left, theirs)
    print(f"{len(out)} certificates are covered by the office's one, {len((kept.get(OLD) or {}).get('Certificates') or [])} stay")
    for h in sorted({n for c in out for n in names(c)}):
        print("  " + h)
    if not out or "--apply" not in argv:
        print("nothing changed" + (": --apply takes them out; the edge is down for some seconds" if out else ""))
        return 0
    if shutil.disk_usage(STORE.parent).free < 20 * STORE.stat().st_size:
        print("nothing changed: the disk has no room for the copy and for putting it back", file=sys.stderr)
        return 1
    try:
        there = edge.served(names(out[0])[0].replace("*.", "x."))
    except (OSError, subprocess.SubprocessError):
        there = None
    if there is None:
        print("nothing changed: the edge does not answer from here, so the change could not be checked. Run it on the "
              "office's own computer", file=sys.stderr)
        return 1
    said, out, copy = apply(edge, left, theirs, secs)
    if said:
        print(said, file=sys.stderr)
        return 1
    print(f"done: {len(out)} taken out, and each of their addresses is given the one certificate. The copy holds private "
          f"keys, delete it when all is well: {copy.relative_to(REPO) if REPO in copy.parents else copy}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
