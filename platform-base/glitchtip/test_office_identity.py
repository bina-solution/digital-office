"""Tests for office-identity/ — the office's sign-in opens GlitchTip (DGO-3333, msg 4696).

    python3 platform-base/glitchtip/test_office_identity.py

The provider is a real HTTP server on 127.0.0.1 that answers like forward-auth's /auth/traefik/admins; GlitchTip is a
stub get_response that records the request it was given; GlitchTip's own pieces (is the request signed in, the active
account of an e-mail, Django's login()) are stand-ins. settings.py is loaded with a stand-in glitchtip.settings, and the
compose is read as the compiler reads it.
"""
import asyncio
import http.server
import importlib
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
DOOR_DIR = os.path.join(HERE, "office-identity")
sys.path.insert(0, DOOR_DIR)
import middleware as oi  # noqa: E402

HOST = "glitchtip.office.test"
MAIN_EMAIL = "admin@office.test"
PEOPLE = {
    "dgo_session=owner": {"username": "willi", "email": "w@office.test", "groups": "admins"},
    "dgo_session=ak": {"username": "akadmin", "email": "a@office.test", "groups": "staff"},
    "dgo_session=invited": {"username": "akadmin", "email": "i@office.test", "groups": "admins|people"},
    "dgo_session=staff": {"username": "dana", "email": "d@office.test", "groups": "staff"},
}
ASKED = []


class Provider(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ASKED.append({k.lower(): v for k, v in self.headers.items()})
        who = PEOPLE.get(self.headers.get("Cookie", ""))
        if not who:
            self.send_response(302)
            self.send_header("Location", "https://auth.office.test/login")
            self.end_headers()
            return
        self.send_response(200)
        for key, value in who.items():
            self.send_header(f"X-Authentik-{key.capitalize()}", value)
        self.send_header("X-Authentik-Uid", f"uid-{who['username']}")
        self.end_headers()

    def log_message(self, *args):
        pass


class Account:
    def __init__(self, email, active=True):
        self.email, self.is_active = email, active


#: the head of GlitchTip 6.2.2's index.html as its index view renders it (measured on the Dell's throwaway)
INDEX = (b'<!doctype html><html lang="en"><head><base href="/"><script nonce="n6akGrxJQ2CbK3Ewxq5VaA">'
         b'window.x=1</script><script src="static/main-3MHHQCPW.js" type="module" nonce="n6akGrxJQ2CbK3Ewxq5VaA">'
         b'</script></head><body><gt-root></gt-root></body></html>')


class Page:
    """What GlitchTip's view answers: an HttpResponse's face, as much as the door reads and writes."""

    def __init__(self, content=INDEX, status=200, content_type="text/html; charset=utf-8", length=True):
        self.content, self.status_code, self.streaming = content, status, False
        self.headers = {"Content-Type": content_type}
        if length:
            self.headers["Content-Length"] = str(len(content))

    def get(self, name, default=None):
        return self.headers.get(name, default)

    def has_header(self, name):
        return name in self.headers

    def __setitem__(self, name, value):
        self.headers[name] = value


class Request:
    def __init__(self, cookie="dgo_session=owner", host=HOST, method="GET", signed_in=False, **headers):
        self.META = {"REQUEST_METHOD": method, "HTTP_HOST": host, "PATH_INFO": "/", "QUERY_STRING": "",
                     "HTTP_ACCEPT": "text/html,application/xhtml+xml"}
        if cookie:
            self.META["HTTP_COOKIE"] = cookie
        self.META.update({f"HTTP_{k.upper()}": v for k, v in headers.items()})
        self.signed_in = signed_in


class Door(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        ASKED.clear()
        self.accounts = {MAIN_EMAIL: Account(MAIN_EMAIL)}
        self.logins = []
        self.cfg = oi.settings({
            "DGO_IDENTITY": "forward-auth",
            "OFFICE_IDENTITY_HOSTS": f"{HOST},glitchtip.localhost",
            "OFFICE_IDENTITY_MAIN": MAIN_EMAIL,
        })
        self.cfg["outpost"] = f"http://127.0.0.1:{self.server.server_address[1]}/auth/traefik/admins"
        self.cfg["groups_count"] = True               # forward-auth's rule, with the provider on loopback

    def deps(self, **over):
        async def offload_run(fn, *args):
            return fn(*args)

        def find(email):
            user = self.accounts.get(email.lower())
            return user if user and user.is_active else None

        deps = {
            "signed_in": lambda request: request.signed_in,
            "find": find,
            "login": lambda request, user: self.logins.append((request, user.email)),
            "offload": lambda fn: (lambda *args: offload_run(fn, *args)),
        }
        deps.update(over)
        return deps

    def run_sync(self, request, page=None, **over):
        seen, page = [], page or Page()
        door = oi.OfficeIdentityMiddleware(lambda r: seen.append(r) or page, self.cfg, self.deps(**over))
        self.assertFalse(door.is_async)
        self.assertIs(door(request), page)
        self.assertEqual(seen, [request], "the request always goes on to GlitchTip")
        self.page = page
        return [email for _, email in self.logins]

    def marked(self, page=None):
        return oi.SIGNED_IN_MARK in (page or self.page).content

    # ── who opens it as whom ──────────────────────────────────────────────────────────────────────────────────────

    def test_an_admin_of_the_office_opens_glitchtip_as_the_main_account(self):
        self.assertEqual(self.run_sync(Request(sec_fetch_mode="navigate", sec_fetch_site="none")), [MAIN_EMAIL])
        self.assertEqual(len(ASKED), 1)
        self.assertTrue(self.marked(), "the page tells the SPA it is signed in")

    # ── the SPA's own mark ────────────────────────────────────────────────────────────────────────────────────────

    def test_the_mark_runs_first_with_the_pages_own_nonce(self):
        html = oi.mark_signed_in(INDEX)
        mark = b'<script nonce="n6akGrxJQ2CbK3Ewxq5VaA">' + oi.SIGNED_IN_MARK + b"</script>"
        self.assertEqual(html.replace(mark, b"", 1), INDEX, "nothing else of the page changes")
        self.assertLess(html.index(mark), html.index(b"window.x=1"), "before GlitchTip's own first script")
        self.assertIsNone(oi.mark_signed_in(b"<html><script>no nonce</script></html>"))
        # only the FIRST script tag's own nonce attribute: never a data-nonce, never text inside a script
        self.assertIsNone(oi.mark_signed_in(b'<script data-nonce="x">s="<script nonce=\\"y\\">"</script>'))
        self.assertIn(b'<script nonce="abc">' + oi.SIGNED_IN_MARK,
                      oi.mark_signed_in(b'<script type="module" data-x="1" nonce="abc" src="a.js"></script>'))

    def test_the_page_of_a_signed_in_browser_is_marked_and_its_length_follows(self):
        self.run_sync(Request(signed_in=True))
        self.assertTrue(self.marked())
        self.assertEqual(self.page.headers["Content-Length"], str(len(self.page.content)))
        self.assertEqual(ASKED, [], "already signed in: the provider is not asked")

    def test_a_page_nobody_signed_in_is_left_as_it_came(self):
        for request in (Request("dgo_session=staff"), Request(cookie=""), Request("dgo_session=invited"),
                        Request(sec_fetch_mode="cors", signed_in=True)):
            self.run_sync(request)
            self.assertEqual(self.page.content, INDEX, request.META)

    def test_only_an_html_page_is_marked(self):
        streamed, compressed = Page(), Page()
        streamed.streaming = True
        compressed["Content-Encoding"] = "gzip"
        for page in (Page(b'{"a": 1}', content_type="application/json"), Page(INDEX, status=302),
                     Page(b"<html><body>no script</body></html>"), streamed, compressed):
            before = page.content
            self.run_sync(Request(), page=page)
            self.assertEqual(page.content, before, page.headers)
        unsized = Page(INDEX, length=False)
        self.run_sync(Request(), page=unsized)
        self.assertTrue(self.marked(unsized))
        self.assertNotIn("Content-Length", unsized.headers, "a length is only corrected, never added")

    def test_a_declared_name_is_asked_before_groups(self):
        self.cfg["groups_count"] = False              # an authentik office: groups are no identity there
        self.assertEqual(self.run_sync(Request("dgo_session=ak")), [MAIN_EMAIL])
        self.assertEqual(self.run_sync(Request("dgo_session=owner")), [MAIN_EMAIL], "names only: willi is not declared")
        self.assertEqual(len(self.logins), 1)

    def test_a_person_the_owner_invited_never_maps(self):
        # in `people`, even when the provider also says `admins` and the name is a declared one
        self.assertEqual(self.run_sync(Request("dgo_session=invited")), [])
        self.assertEqual(len(ASKED), 1)

    def test_an_undeclared_account_keeps_glitchtips_own_form(self):
        self.assertEqual(self.run_sync(Request("dgo_session=staff")), [])

    def test_a_main_account_that_is_missing_or_inactive_keeps_glitchtips_own_form(self):
        self.accounts[MAIN_EMAIL].is_active = False
        self.assertEqual(self.run_sync(Request()), [])
        self.accounts.clear()
        self.assertEqual(self.run_sync(Request()), [])

    def test_an_office_with_no_main_account_named_maps_nobody(self):
        self.cfg["main"] = ""
        self.assertEqual(self.run_sync(Request()), [])

    # ── what it trusts ────────────────────────────────────────────────────────────────────────────────────────────

    def test_a_forged_header_never_signs_in(self):
        forged = {"x_authentik_username": "akadmin", "x_authentik_groups": "admins", "x_authentik_email": MAIN_EMAIL}
        self.assertEqual(self.run_sync(Request(cookie="", **forged)), [])
        self.assertEqual(ASKED, [], "no office cookie: the provider is not even asked")
        self.assertEqual(self.run_sync(Request(cookie="dgo_session=stolen-nothing", **forged)), [])
        self.assertEqual(len(ASKED), 1, "the provider answered «sign in first» and nothing was followed")

    def test_only_the_offices_cookies_go_to_the_provider(self):
        self.run_sync(Request("sessionid=gt; csrftoken=x; dgo_session=owner"))
        self.assertEqual(ASKED[0]["cookie"], "dgo_session=owner")
        self.assertEqual(ASKED[0]["x-forwarded-host"], HOST)
        self.assertEqual(ASKED[0]["x-forwarded-uri"], "/")

    def test_the_provider_down_lets_glitchtips_form_stand(self):
        self.cfg["outpost"] = "http://127.0.0.1:9/auth/traefik/admins"
        self.cfg["timeout"] = 1
        self.assertEqual(self.run_sync(Request()), [])

    # ── where it acts ─────────────────────────────────────────────────────────────────────────────────────────────

    def test_only_a_page_navigation_on_the_offices_host_is_touched(self):
        for request in (Request(method="POST"),
                        Request(host="glitchtip:8000"),
                        Request(host="evil.test"),
                        Request(sec_fetch_site="cross-site", sec_fetch_mode="navigate"),
                        Request(sec_fetch_mode="cors"),
                        Request(sec_fetch_mode="no-cors"),
                        Request(accept="application/json")):        # no Sec-Fetch-*, and not asking for a page
            self.assertEqual(self.run_sync(request), [], request.META)
        self.assertEqual(ASKED, [])
        self.assertEqual(self.run_sync(Request(host="glitchtip.localhost:80", sec_fetch_site="same-origin")),
                         [MAIN_EMAIL], "a browser with no Sec-Fetch-Mode that asks for HTML opens a page")

    def test_the_hosts_are_host_names_however_they_are_written(self):
        hosts = oi.settings({"OFFICE_IDENTITY_HOSTS": "https://GlitchTip.Office.test/, glitchtip.localhost:80,,"})
        self.assertEqual(hosts["hosts"], {HOST, "glitchtip.localhost"})

    def test_a_session_glitchtip_accepts_is_left_alone(self):
        self.assertEqual(self.run_sync(Request(signed_in=True)), [])
        self.assertEqual(ASKED, [])

    def test_nothing_declared_is_no_door(self):
        self.cfg["map_file"] = os.path.join(HERE, "no-such-declaration.json")
        self.assertEqual(self.run_sync(Request()), [])
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            fh.write('["not", "an object"]')
        try:
            self.cfg["map_file"] = fh.name
            self.assertEqual(self.run_sync(Request()), [])
        finally:
            os.unlink(fh.name)
        self.assertEqual(ASKED, [])

    def test_a_setting_it_cannot_read_takes_it_out_of_the_chain(self):
        class MiddlewareNotUsed(Exception):
            pass
        exceptions = types.ModuleType("django.core.exceptions")
        exceptions.MiddlewareNotUsed = MiddlewareNotUsed
        names = ("django", "django.core", "django.core.exceptions")
        saved = {n: sys.modules.get(n) for n in names}
        sys.modules.update({"django": types.ModuleType("django"), "django.core": types.ModuleType("django.core"),
                            "django.core.exceptions": exceptions})
        before = os.environ.get("OFFICE_IDENTITY_TIMEOUT")
        os.environ["OFFICE_IDENTITY_TIMEOUT"] = "four seconds"
        try:
            with self.assertRaises(MiddlewareNotUsed):
                oi.OfficeIdentityMiddleware(lambda r: r, deps=self.deps())
        finally:
            if before is None:
                os.environ.pop("OFFICE_IDENTITY_TIMEOUT", None)
            else:
                os.environ["OFFICE_IDENTITY_TIMEOUT"] = before
            for n, mod in saved.items():
                if mod is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = mod

    def test_a_failure_inside_lets_the_request_go_on(self):
        def broken(request, user):
            raise RuntimeError("the session store is down")
        self.assertEqual(self.run_sync(Request(), login=broken), [])

    # ── GlitchTip's async stack ───────────────────────────────────────────────────────────────────────────────────

    def test_the_async_stack_signs_in_and_goes_on(self):
        seen = []

        async def glitchtip(request):
            seen.append(request)
            return Page()

        door = oi.OfficeIdentityMiddleware(glitchtip, self.cfg, self.deps())
        self.assertTrue(door.is_async)
        # what Django's handler asks of a middleware instance before it awaits it (asgiref's test, where it is there)
        self.assertTrue(oi.iscoroutinefunction(door))
        request = Request()
        self.assertTrue(self.marked(asyncio.run(door(request))))
        self.assertEqual([email for _, email in self.logins], [MAIN_EMAIL])
        self.assertEqual(seen, [request])

        def broken(fn):
            raise RuntimeError("no thread")
        door = oi.OfficeIdentityMiddleware(glitchtip, self.cfg, self.deps(offload=broken))
        self.assertEqual(asyncio.run(door(Request())).content, INDEX, "nothing signed in, nothing marked")

    # ── what ships ────────────────────────────────────────────────────────────────────────────────────────────────

    def test_the_declaration_beside_the_door(self):
        with open(os.path.join(DOOR_DIR, "office-identity.json"), encoding="utf-8") as fh:
            pairs = oi.parse_map(fh.read())
        self.assertEqual(pairs, [{"glitchtip": "main", "office": ["akadmin"], "groups": ["admins"]}])
        self.assertEqual(oi.declared_account(pairs, {"username": "x", "groups": "admins"}, True), oi.MAIN)
        self.assertEqual(oi.declared_account(pairs, {"username": "x", "groups": "admins"}, False), "")
        self.assertEqual(oi.declared_account(pairs, {"username": "akadmin", "groups": "people"}, True), "")
        self.assertEqual(oi.declared_account(pairs, {"username": "AKADMIN", "groups": ""}, False), "",
                         "names are compared exactly")

    def test_the_provider_is_the_edges_admins_gate(self):
        self.assertEqual(oi.settings({"DGO_IDENTITY": "forward-auth"})["outpost"],
                         "http://forward-auth:9078/auth/traefik/admins")
        self.assertTrue(oi.settings({"DGO_IDENTITY": "forward-auth"})["groups_count"])
        self.assertFalse(oi.settings({"DGO_IDENTITY": "authentik"})["groups_count"])

    def load_settings(self, middleware_importable=True):
        glitchtip = types.ModuleType("glitchtip")
        gsettings = types.ModuleType("glitchtip.settings")
        gsettings.MIDDLEWARE = ["django.contrib.sessions.middleware.SessionMiddleware",
                                "django.contrib.auth.middleware.AuthenticationMiddleware"]
        gsettings.SECRET_KEY = "glitchtip's own"
        package = types.ModuleType("office_identity")
        package.__path__ = [DOOR_DIR]
        names = ("glitchtip", "glitchtip.settings", "office_identity", "office_identity.settings",
                 "office_identity.middleware")
        saved = {n: sys.modules.get(n) for n in names}
        sys.modules.update({"glitchtip": glitchtip, "glitchtip.settings": gsettings, "office_identity": package})
        for n in ("office_identity.settings", "office_identity.middleware"):
            sys.modules.pop(n, None)
        if not middleware_importable:
            sys.modules["office_identity.middleware"] = None    # an import of it raises ImportError
        try:
            return importlib.import_module("office_identity.settings"), gsettings
        finally:
            for n, before in saved.items():
                if before is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = before

    def test_the_settings_are_glitchtips_with_the_door_last(self):
        mine, theirs = self.load_settings()
        self.assertEqual(mine.SECRET_KEY, "glitchtip's own")
        self.assertEqual(mine.MIDDLEWARE, theirs.MIDDLEWARE + ["office_identity.middleware.OfficeIdentityMiddleware"])

    def test_a_door_that_cannot_be_imported_leaves_glitchtips_settings(self):
        mine, theirs = self.load_settings(middleware_importable=False)
        self.assertEqual(mine.MIDDLEWARE, theirs.MIDDLEWARE)

    def test_the_compose_loads_the_door_in_the_web_service_only(self):
        with open(os.path.join(HERE, "docker-compose.yml"), encoding="utf-8") as fh:
            services = yaml.safe_load(fh)["services"]
        web = services["glitchtip"]
        self.assertIn("./office-identity:/code/office_identity:ro", web["volumes"])
        self.assertTrue(os.path.isfile(os.path.join(HERE, "office-identity", "settings.py")))
        for name in ("glitchtip-worker", "glitchtip-migrate"):
            env = services[name].get("environment") or []
            self.assertFalse([e for e in env if e.startswith("DJANGO_SETTINGS_MODULE=")], name)
            self.assertNotIn("office_identity", str(services[name].get("command")), name)
        # the door's settings are named by the start command, and only when they are there to read: a mount that came
        # up empty starts GlitchTip on its own settings (the second reader of DGO-3333)
        self.assertFalse([e for e in web["environment"] if e.startswith("DJANGO_SETTINGS_MODULE=")])
        start = web["command"]
        self.assertEqual(start[:2], ["sh", "-c"])
        for mount, settings_module in ((True, "office_identity.settings"), (False, "")):
            with tempfile.TemporaryDirectory() as code:
                if mount:
                    os.makedirs(os.path.join(code, "office_identity"))
                    open(os.path.join(code, "office_identity", "settings.py"), "w").close()
                os.makedirs(os.path.join(code, "bin"))
                with open(os.path.join(code, "bin", "start.sh"), "w") as fh:
                    fh.write('#!/bin/sh\necho "start.sh with ${DJANGO_SETTINGS_MODULE}"\n')
                os.chmod(os.path.join(code, "bin", "start.sh"), 0o755)
                env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
                out = subprocess.run(start, cwd=code, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual((out.returncode, out.stdout.strip()), (0, f"start.sh with {settings_module}".strip()),
                                 mount)


if __name__ == "__main__":
    unittest.main(verbosity=2)
