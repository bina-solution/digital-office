"""Tests for office-identity/portainer_door.py — the office's sign-in opens Portainer for the office's admins (DGO-3484).

    python3 apps/portainer/test_office_identity.py

Three real servers on 127.0.0.1: a provider that answers like forward-auth's /auth/traefik/admins, a stand-in Portainer
(/api/auth with the file's password, /api/users/me with its own cookie, any other path echoing the request it got, a
websocket path that switches protocols and echoes bytes), and the door between them, as the office runs it.
"""
import http.server
import json
import os
import socket
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "office-identity"))
import portainer_door as door_mod  # noqa: E402

PASSWORD = "s3cret-from-the-file"     # no trailing newline, as hooks/prepare writes it
PEOPLE = {
    "dgo_session=owner": {"username": "willi", "email": "w@office.test", "groups": "admins"},
    "dgo_session=ak": {"username": "akadmin", "email": "a@office.test", "groups": "staff"},
    "dgo_session=invited": {"username": "akadmin", "email": "i@office.test", "groups": "admins|people"},
    "dgo_session=staff": {"username": "dana", "email": "d@office.test", "groups": "staff"},
}
ASKED = []          # what the provider was asked
SIGNINS = []        # the bodies Portainer's /api/auth received
STATE = {"tokens": set(), "auth_status": 200, "n": 0}


class Provider(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ASKED.append(dict(self.headers))
        who = PEOPLE.get(self.headers.get("Cookie", ""))
        if not who:
            self.send_response(302)
            self.send_header("Location", "https://auth.office.test/login")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("X-Authentik-Username", who["username"])
        self.send_header("X-Authentik-Email", who["email"])
        self.send_header("X-Authentik-Uid", "uid-" + who["username"])
        self.send_header("X-Authentik-Groups", who["groups"])
        self.end_headers()

    def log_message(self, *args):
        pass


class Portainer(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _cookie(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "portainer_api_key":
                return v
        return ""

    def _send(self, code, body, extra=()):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=60")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/users/me":
            return self._send(200 if self._cookie() in STATE["tokens"] else 401, {"Username": "admin"})
        if self.path == "/ws":
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.end_headers()
            self.wfile.flush()
            while True:
                chunk = self.connection.recv(1024)
                if not chunk:
                    return
                self.connection.sendall(b"echo:" + chunk)
        self._send(200, {"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if self.path == "/api/auth":
            got = json.loads(body)
            SIGNINS.append(got)
            if STATE["auth_status"] != 200 or got != {"username": "admin", "password": PASSWORD}:
                return self._send(STATE["auth_status"] if STATE["auth_status"] != 200 else 422, {"message": "Invalid credentials"})
            STATE["n"] += 1
            token = f"jwt-{STATE['n']}"
            STATE["tokens"].add(token)
            return self._send(200, {"jwt": token}, [("Set-Cookie", f"portainer_api_key={token}; Path=/; HttpOnly; SameSite=Strict")])
        self._send(200, {"path": self.path, "body": body.decode()})

    def log_message(self, *args):
        pass


def start(handler):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def setUpModule():
    global PROVIDER, PORTAINER, TMP
    PROVIDER, PORTAINER = start(Provider), start(Portainer)
    TMP = tempfile.mkdtemp(prefix="portainer-door-")
    with open(os.path.join(TMP, "portainer_password.txt"), "w") as fh:
        fh.write(PASSWORD)


def tearDownModule():
    PROVIDER.shutdown()
    PORTAINER.shutdown()


def config(**extra):
    cfg = {
        "outpost": f"http://127.0.0.1:{PROVIDER.server_address[1]}/auth/traefik/admins",
        "groups_count": True,
        "map_file": os.path.join(HERE, "office-identity", "office-identity.json"),
        "timeout": 4.0,
        "upstream": ("127.0.0.1", PORTAINER.server_address[1]),
        "listen": 0,
        "account": "admin",
        "password_file": os.path.join(TMP, "portainer_password.txt"),
    }
    cfg.update(extra)
    return cfg


class Running:
    """The door, serving on a free port, for one test."""

    def __init__(self, **extra):
        self.door = door_mod.Door(config(**extra))
        self.server = door_mod.serve(self.door, ("127.0.0.1", 0))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def raw(self, method="GET", path="/", headers=(), body=b""):
        """(status line, {header: [values]}, body) of one request through the door."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        lines = [f"{method} {path} HTTP/1.1", "Host: portainer.office.test"] + [f"{k}: {v}" for k, v in headers]
        if body:
            lines.append(f"Content-Length: {len(body)}")
        s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        s.close()
        head, _, rest = data.partition(b"\r\n\r\n")
        status, *hl = head.decode("latin-1").split("\r\n")
        got = {}
        for line in hl:
            k, _, v = line.partition(":")
            got.setdefault(k.strip().lower(), []).append(v.strip())
        return status, got, rest


#: What a browser sends when the person opens the page at the top of a window (on a secure origin).
NAV = [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document"), ("Sec-Fetch-Site", "same-site"),
       ("X-Forwarded-Proto", "https")]


def reset():
    ASKED.clear()
    SIGNINS.clear()
    STATE["auth_status"] = 200


class Door(unittest.TestCase):
    def setUp(self):
        reset()
        self.d = Running()

    def tearDown(self):
        self.d.close()

    def echo(self, body):
        return json.loads(body)["headers"]

    # ── the admins get in ───────────────────────────────────────────────────────────────────────────────────────
    def test_an_admin_opens_portainer_signed_in_as_its_admin(self):
        status, h, body = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        self.assertIn("200", status)
        self.assertEqual(SIGNINS, [{"username": "admin", "password": PASSWORD}], "the file's password, exactly")
        cookie = [c for c in h.get("set-cookie", []) if c.startswith("portainer_api_key=")]
        self.assertEqual(len(cookie), 1)
        self.assertIn("Max-Age=3600", cookie[0])
        self.assertIn("HttpOnly", cookie[0])
        self.assertIn("Secure", cookie[0])
        self.assertEqual(h.get("cache-control"), ["no-store"], "a signed-in answer is never cached")
        token = cookie[0].split(";", 1)[0].partition("=")[2]
        self.assertIn(token, STATE["tokens"])
        seen = self.echo(body)
        self.assertIn(f"portainer_api_key={token}", seen["cookie"], "this very request is the admin")
        self.assertIn("dgo_session=owner", seen["cookie"], "the browser's own cookies are kept")
        self.assertEqual(ASKED[0]["X-Forwarded-Host"], "portainer.office.test")
        self.assertEqual(ASKED[0]["Cookie"], "dgo_session=owner", "only the office's cookie goes to the provider")

    def test_a_declared_name_maps_on_an_authentik_office_too_where_a_group_does_not(self):
        self.d.close()
        self.d = Running(groups_count=False)
        _, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=ak")])
        self.assertTrue(any(c.startswith("portainer_api_key=") for c in h.get("set-cookie", [])))
        _, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        self.assertFalse(h.get("set-cookie"), "an authentik group named admins is whatever its admin made it")

    def test_a_session_portainer_accepts_is_left_alone(self):
        _, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        token = h["set-cookie"][0].split(";", 1)[0].partition("=")[2]
        reset()
        _, h2, body = self.d.raw(headers=NAV + [("Cookie", f"dgo_session=owner; portainer_api_key={token}")])
        self.assertEqual(SIGNINS, [])
        self.assertEqual(ASKED, [], "the office is not asked while Portainer's own session stands")
        self.assertFalse(h2.get("set-cookie"))
        self.assertEqual(h2.get("cache-control"), ["max-age=60"], "the answer as Portainer gave it")

    def test_a_session_portainer_refuses_is_replaced(self):
        _, h, body = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner; portainer_api_key=expired")])
        new = h["set-cookie"][0].split(";", 1)[0].partition("=")[2]
        self.assertNotEqual(new, "expired")
        cookie = self.echo(body)["cookie"]
        self.assertNotIn("expired", cookie, "the refused session is not sent on beside the new one")
        self.assertIn(f"portainer_api_key={new}", cookie)

    # ── nobody else ─────────────────────────────────────────────────────────────────────────────────────────────
    def test_people_never_map_even_beside_admins(self):
        _, h, body = self.d.raw(headers=NAV + [("Cookie", "dgo_session=invited")])
        self.assertFalse(h.get("set-cookie"))
        self.assertEqual(SIGNINS, [])
        self.assertNotIn("portainer_api_key", self.echo(body).get("cookie", ""))

    def test_an_undeclared_account_gets_portainers_own_form(self):
        _, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=staff")])
        self.assertFalse(h.get("set-cookie"))
        self.assertEqual(SIGNINS, [])

    def test_not_signed_in_at_the_office_nothing_happens(self):
        _, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=nobody")])
        self.assertFalse(h.get("set-cookie"))
        self.assertEqual(len(ASKED), 1, "asked once, and the provider's 302 is a no")
        self.assertEqual(SIGNINS, [])

    def test_a_forged_header_never_signs_in(self):
        forged = [("X-Authentik-Username", "willi"), ("X-Authentik-Groups", "admins"), ("X-Authentik-Uid", "uid-willi")]
        _, h, body = self.d.raw(headers=NAV + forged)
        self.assertFalse(h.get("set-cookie"))
        self.assertEqual(ASKED, [], "with no office cookie the provider is not even asked")
        self.assertEqual(SIGNINS, [])
        _, h, _ = self.d.raw(headers=NAV + forged + [("Cookie", "dgo_session=staff")])
        self.assertFalse(h.get("set-cookie"), "the provider's answer decides, never the request's headers")

    def test_only_a_page_the_person_opens(self):
        for extra in ([("Sec-Fetch-Mode", "cors")], [("Sec-Fetch-Mode", "no-cors")],
                      [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document"), ("Sec-Fetch-Site", "cross-site")],
                      # a frame: another page of the site asking for the admin's session behind the admin's back
                      [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe"), ("Sec-Fetch-Site", "same-site")],
                      [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "iframe"), ("Sec-Fetch-Site", "same-origin")],
                      # no fetch metadata, or only part of it: not a browser's page on a secure origin
                      [], [("Sec-Fetch-Mode", "navigate")], [("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")],
                      [("Sec-Fetch-Dest", "document"), ("Sec-Fetch-Site", "same-site")]):
            reset()
            _, h, _ = self.d.raw(headers=extra + [("Cookie", "dgo_session=owner")])
            self.assertFalse(h.get("set-cookie"), extra)
            self.assertEqual(ASKED, [], extra)
        reset()
        _, h, body = self.d.raw("POST", "/api/stacks", headers=NAV + [("Cookie", "dgo_session=owner")], body=b'{"a":1}')
        self.assertFalse(h.get("set-cookie"), "a POST is never signed in by the door")
        self.assertEqual(json.loads(body)["body"], '{"a":1}', "and its body reaches Portainer intact")

    def test_a_password_portainer_refuses_leaves_its_own_form(self):
        STATE["auth_status"] = 422
        status, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        self.assertIn("200", status, "Portainer still answers")
        self.assertFalse(h.get("set-cookie"))

    def test_a_missing_password_file_leaves_its_own_form(self):
        self.d.close()
        self.d = Running(password_file=os.path.join(TMP, "absent"))
        status, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        self.assertIn("200", status)
        self.assertFalse(h.get("set-cookie"))
        self.assertEqual(SIGNINS, [])

    def test_a_provider_that_is_down_leaves_its_own_form(self):
        self.d.close()
        self.d = Running(outpost="http://127.0.0.1:9/auth/traefik/admins", timeout=1.0)
        status, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        self.assertIn("200", status)
        self.assertFalse(h.get("set-cookie"))

    def test_a_declared_account_the_door_holds_no_password_for(self):
        path = os.path.join(TMP, "map.json")
        with open(path, "w") as fh:
            json.dump({"users": [{"groups": ["admins"], "portainer": "someone-else"}]}, fh)
        self.d.close()
        self.d = Running(map_file=path)
        _, h, _ = self.d.raw(headers=NAV + [("Cookie", "dgo_session=owner")])
        self.assertFalse(h.get("set-cookie"))
        self.assertEqual(SIGNINS, [])

    # ── the proxy itself ────────────────────────────────────────────────────────────────────────────────────────
    def test_one_request_per_connection(self):
        _, h, body = self.d.raw(headers=[("Connection", "keep-alive")])
        self.assertEqual(h.get("connection"), ["close"])
        self.assertEqual(self.echo(body)["connection"], "close")

    def test_a_websocket_is_piped_both_ways(self):
        s = socket.create_connection(("127.0.0.1", self.d.port), timeout=10)
        s.sendall(b"GET /ws HTTP/1.1\r\nHost: portainer.office.test\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
                  b"Cookie: dgo_session=owner\r\n\r\n")
        head = b""
        while b"\r\n\r\n" not in head:
            head += s.recv(1024)
        head, _, rest = head.partition(b"\r\n\r\n")
        self.assertIn(b"101", head.split(b"\r\n")[0])
        self.assertNotIn(b"Connection: close", head)
        s.sendall(b"frame-1")
        got = rest
        while b"echo:frame-1" not in got:
            got += s.recv(1024)
        s.close()
        self.assertEqual(SIGNINS, [], "a websocket is never a sign-in")

    def test_a_websocket_that_claims_to_be_a_page_is_never_signed_in(self):
        reset()
        s = socket.create_connection(("127.0.0.1", self.d.port), timeout=10)
        s.sendall(b"GET /ws HTTP/1.1\r\nHost: portainer.office.test\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
                  b"Sec-Fetch-Mode: navigate\r\nSec-Fetch-Dest: document\r\nSec-Fetch-Site: same-site\r\n"
                  b"Cookie: dgo_session=owner\r\n\r\n")
        head = b""
        while b"\r\n\r\n" not in head:
            head += s.recv(1024)
        s.close()
        self.assertIn(b"101", head.split(b"\r\n")[0])
        self.assertNotIn(b"portainer_api_key", head)
        self.assertEqual((ASKED, SIGNINS), ([], []), "the provider is not asked and nobody is signed in")


class Pieces(unittest.TestCase):
    def test_declared_account(self):
        with open(os.path.join(HERE, "office-identity", "office-identity.json"), encoding="utf-8") as fh:
            pairs = door_mod.parse_map(fh.read())
        self.assertEqual(door_mod.declared_account(pairs, {"username": "x", "groups": "admins"}, True), "admin")
        self.assertEqual(door_mod.declared_account(pairs, {"username": "akadmin", "groups": ""}, False), "admin")
        self.assertEqual(door_mod.declared_account(pairs, {"username": "akadmin", "groups": "people"}, True), "")
        self.assertEqual(door_mod.declared_account(pairs, {"username": "x", "groups": "admins"}, False), "")
        # a name is the sign-in name or the uid — an e-mail a person can change with no proof never maps
        named = [{"office": ["boss@office.test", "uid-boss"], "groups": [], "portainer": "admin"}]
        self.assertEqual(door_mod.declared_account(named, {"username": "x", "email": "boss@office.test"}, True), "")
        self.assertEqual(door_mod.declared_account(named, {"username": "x", "uid": "uid-boss"}, True), "admin")

    def test_settings_follow_the_offices_identity_switch(self):
        fa = door_mod.settings({"DGO_IDENTITY": "forward-auth"})
        self.assertEqual(fa["outpost"], "http://forward-auth:9078/auth/traefik/admins")
        self.assertTrue(fa["groups_count"])
        self.assertFalse(door_mod.settings({})["groups_count"])
        self.assertEqual(door_mod.settings({})["upstream"], ("portainer", 9000))

    def test_the_manifest_routes_through_the_door_and_declares_the_bridge(self):
        with open(os.path.join(HERE, "app.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["people"], "admins", "the edge's admins gate stays in front")
        self.assertEqual(manifest["accounts"]["users"], "bridge")
        for key in ("bridge", "test"):
            self.assertTrue(os.path.exists(os.path.join(HERE, manifest["accounts"][key])), key)
        (route,) = manifest["routing"]
        self.assertEqual(route["service"], "portainer-door")
        self.assertEqual(route["auth"], "sso")

    def test_the_compose_runs_the_door_without_the_engines_socket(self):
        with open(os.path.join(HERE, "docker-compose.yml"), encoding="utf-8") as fh:
            text = fh.read()
        door = text.split("  portainer-door:", 1)[1].split("\nvolumes:", 1)[0]
        self.assertNotIn("docker.sock", door, "the door is not root on the engine")
        self.assertIn("./office-identity:/door:ro", door)
        self.assertIn("./portainer_password.txt:/run/portainer/portainer_password.txt:ro", door)
        self.assertIn("DGO_IDENTITY=", door)


if __name__ == "__main__":
    unittest.main()
