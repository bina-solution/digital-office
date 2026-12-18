#!/usr/bin/env python3
"""test_caddy_visitor_host.py — a work item's file opens on the host the visitor uses (DGO-3628, msg 5683).

    python3 apps/project-pln/test_caddy_visitor_host.py

Why: with USE_MINIO=1 Plane signs a file's link for the host its request carries, and a linked office's door hands a
request on under this app's own authority — through the owner's console every file was signed for
`https://plane.localhost/uploads/…` (measured 2026-12-18 00:55Z). The Caddyfile asks a READ of a file (/api/assets/*,
/uploads/*: GET and HEAD) under X-Forwarded-Host — the host the link is then signed for and MinIO checks — and leaves
every write as it was (the door rewrites a write's Origin to this authority; Django's CSRF compares the two).

What is held, on the Caddyfile as Caddy itself adapts it (`caddy adapt`, in the app's own image — skipped without
docker or the image): /api/assets/* is matched before /api/*; in it and in /uploads/*, GET/HEAD set Host to
{visitor_host} and nothing else does; {visitor_host} is X-Forwarded-Host's first host, else the request's own.
"""
import json
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE = os.environ.get("PROJECT_PLN_IMAGE", "ghcr.io/bina-solution/digital-office/project-pln:latest")


def adapted():
    with open(os.environ.get("CADDYFILE") or os.path.join(HERE, "Caddyfile"), "rb") as f:
        text = f.read()
    try:
        out = subprocess.run(["docker", "run", "--rm", "-i", "--entrypoint", "caddy", "-e", "FILE_SIZE_LIMIT=5242880",
                              IMAGE, "adapt", "--config", "/dev/stdin", "--adapter", "caddyfile"],
                             input=text, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise unittest.SkipTest("no docker to adapt the Caddyfile with (%s)" % e)
    if out.returncode != 0:
        if any(s in out.stderr for s in (b"Unable to find image", b"No such image", b"pull access denied")):
            raise unittest.SkipTest("the image %s is not here" % IMAGE)
        raise AssertionError("caddy adapt refused the Caddyfile: %s" % out.stderr.decode()[-400:])
    return json.loads(out.stdout)


def routes(cfg):
    return next(iter(cfg["apps"]["http"]["servers"].values()))["routes"]


def flat(rs, path=None, method=None):
    """(path, method, upstream, Host set) for every reverse_proxy, in the order Caddy tries them."""
    for r in rs:
        m = (r.get("match") or [{}])[0]
        p, me = (m.get("path") or [path])[0], (m.get("method") or method)
        for h in r.get("handle", []):
            if h.get("handler") == "subroute":
                yield from flat(h["routes"], p, me)
            elif h.get("handler") == "reverse_proxy":
                yield p, tuple(me or ()), h["upstreams"][0]["dial"], ((h.get("headers") or {}).get("request") or {}).get("set", {}).get("Host")


class AFileIsReadUnderTheVisitorsHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = adapted()
        cls.rows = list(flat(routes(cls.cfg)))

    def test_assets_are_matched_before_the_rest_of_the_api(self):
        paths = [p for p, _, _, _ in self.rows]
        self.assertLess(paths.index("/api/assets/*"), paths.index("/api/*"))

    def test_a_read_carries_the_visitors_host_and_a_write_does_not(self):
        for path, up in (("/api/assets/*", "localhost:3004"), ("/uploads/*", "plane-minio:9000")):
            got = [(m, host) for p, m, u, host in self.rows if p == path and u == up]
            self.assertEqual(got, [(("GET", "HEAD"), ["{visitor_host}"]), ((), None)], path)

    def test_nothing_else_rewrites_the_host(self):
        others = [(p, h) for p, _, _, h in self.rows if h and p not in ("/api/assets/*", "/uploads/*")]
        self.assertEqual(others, [])

    def test_the_visitors_host_is_the_first_forwarded_one_else_the_requests_own(self):
        maps = [h for h in _handlers(routes(self.cfg))
                if h.get("handler") == "map" and h.get("destinations") == ["{visitor_host}"]]
        self.assertEqual(len(maps), 1)
        m = maps[0]
        self.assertEqual(m["source"], "{http.request.header.X-Forwarded-Host}")
        self.assertEqual(m["defaults"], ["{http.request.hostport}"])
        self.assertEqual([x["input_regexp"] for x in m["mappings"]], [r"^([^,\s]+)"])


def _handlers(rs):
    for r in rs:
        for h in r.get("handle", []):
            yield h
            if h.get("handler") == "subroute":
                yield from _handlers(h["routes"])


if __name__ == "__main__":
    unittest.main()
