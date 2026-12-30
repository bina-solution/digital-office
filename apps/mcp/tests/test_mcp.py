#!/usr/bin/env python3
""": test_mcp — what this app promises, checked without a network or a running office.

Run it anywhere python 3.10+ is:  python3 apps/mcp/tests/test_mcp.py

It covers the parts where being wrong is silent: the PKCE check (a connector whose verifier is
accepted for the wrong challenge is a token for anyone), which redirect URIs are allowed, that a
write tool REFUSES without `confirm` (the whole safety story), the schema refusals a model meets,
and that the state store never keeps a token in the clear.
"""
import base64
import hashlib
import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

_TMP = tempfile.mkdtemp(prefix="mcp-test-")
os.environ["MCP_DATA_DIR"] = _TMP

import mcp          # noqa: E402
import oauth        # noqa: E402
import store        # noqa: E402


class ConsentLanguageTest(unittest.TestCase):
    """The approval page is in the DGO's language, whole (DGO-3868: EXW's English DGO asked its client in Hebrew)."""

    def page(self, lang, client="Claude {x} <b>"):
        before = os.environ.get("DGO_LANGUAGE")
        os.environ["DGO_LANGUAGE"] = lang
        try:
            return oauth.consent_page("https://x/oauth/authorize", "rid1", client, "Dana", "https://claude.ai/cb")
        finally:
            os.environ.pop("DGO_LANGUAGE") if before is None else os.environ.update(DGO_LANGUAGE=before)

    def test_an_english_dgo_shows_no_hebrew(self):
        for client in ("Claude {x} <b>", ""):
            page = self.page("en", client)
            self.assertNotRegex(page, "[\u0590-\u05ff]")
            self.assertIn('<html lang="en" dir="ltr">', page)

    def test_a_hebrew_dgo_stays_hebrew(self):
        page = self.page("he")
        self.assertIn('<html lang="he" dir="rtl">', page)
        self.assertRegex(page, "<h1>[\u0590-\u05ff]")

    def test_the_apps_name_is_escaped_and_kept_and_the_form_is_whole(self):
        for lang in ("he", "en"):
            page = self.page(lang)
            self.assertEqual(page.count("Claude {x} &lt;b&gt;"), 2)
            for part in ('name="request_id" value="rid1"', 'name="decision" value="deny"', 'name="decision" value="allow"',
                         'action="https://x/oauth/authorize"', "https://claude.ai/cb", "Dana"):
                self.assertIn(part, page)


class PkceTest(unittest.TestCase):
    #: the RFC 7636 appendix B pair — if this ever fails, the connector cannot connect to anything
    VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

    def test_challenge_matches_the_rfc(self):
        self.assertEqual(oauth.pkce_challenge(self.VERIFIER), self.CHALLENGE)

    def test_right_verifier_is_accepted(self):
        self.assertEqual(oauth.pkce_problem(self.CHALLENGE, "S256", self.VERIFIER), "")

    def test_wrong_verifier_is_refused(self):
        other = "x" * 43
        self.assertIn("does not answer", oauth.pkce_problem(self.CHALLENGE, "S256", other))

    def test_plain_is_refused(self):
        self.assertIn("S256", oauth.pkce_problem(self.VERIFIER, "plain", self.VERIFIER))

    def test_missing_challenge_is_refused(self):
        self.assertIn("required", oauth.pkce_problem("", "S256", self.VERIFIER))

    def test_short_verifier_is_refused(self):
        self.assertIn("43", oauth.pkce_problem("abc", "S256", "short"))


class RedirectTest(unittest.TestCase):
    def test_loopback_and_https_are_fine(self):
        for uri in ("http://127.0.0.1:33418/callback", "http://localhost/cb",
                    "https://claude.ai/api/mcp/auth_callback"):
            self.assertEqual(oauth.redirect_problem(uri), "", uri)

    def test_the_rest_is_refused(self):
        for uri in ("http://evil.example/cb", "javascript:alert(1)", "https://ok/cb#frag",
                    "http://192.168.1.5/cb", ""):
            self.assertTrue(oauth.redirect_problem(uri), uri)


class MetadataTest(unittest.TestCase):
    def test_protected_resource_points_at_the_mcp_endpoint(self):
        doc = oauth.protected_resource_metadata("http://mcp.localhost")
        self.assertEqual(doc["resource"], "http://mcp.localhost/mcp")
        self.assertEqual(doc["authorization_servers"], ["http://mcp.localhost"])

    def test_the_consoles_address_names_itself_and_the_apps_own_sign_in(self):
        doc = oauth.protected_resource_metadata("https://console.a.example", "https://mcp.a.example")
        self.assertEqual(doc["resource"], "https://console.a.example/mcp")
        self.assertEqual(doc["authorization_servers"], ["https://mcp.a.example"])

    def test_the_screen_never_gives_the_consoles_address(self):
        """DGO-4825: the screen inside the console gave `console.<domain>/mcp`, which answered a login page."""
        public, local = oauth.home("", "a.example"), oauth.home("", "localhost")
        self.assertEqual((public, local), ("https://mcp.a.example", "http://mcp.localhost:8080"))
        for at, console, home, want in (
                ("https://console.a.example", "console.a.example", public, "https://mcp.a.example"),
                ("https://mcp.a.example", "console.a.example", public, "https://mcp.a.example"),
                ("https://desk.a.example", "desk.a.example", public, "https://mcp.a.example"),
                ("http://console.localhost:8080", "console.localhost:8080", local, "http://mcp.localhost:8080"),
                ("http://console.localhost:8080", "console.a.example", public, "http://mcp.localhost:8080"),
                ("https://console.other.example", "console.localhost", local, local)):   # a linked DGO's console
            self.assertEqual(oauth.own_base(at, console, home), want, at)
        # a laptop's console showing this DGO's screen through the link: this DGO's address, not the laptop's
        self.assertEqual(oauth.own_base("http://console.localhost:8080", "console.a.example", public, linked=True), public)

    def test_a_bare_host_in_env_gets_its_scheme(self):
        self.assertEqual(oauth.home("mcp.b.example", "a.example"), "https://mcp.b.example")
        self.assertEqual(oauth.home("mcp.localhost:8080", "localhost"), "http://mcp.localhost:8080")
        self.assertEqual(oauth.home("https://mcp.b.example/", ""), "https://mcp.b.example")

    def test_authorization_server_advertises_s256(self):
        doc = oauth.authorization_server_metadata("https://mcp.example")
        self.assertEqual(doc["issuer"], "https://mcp.example")
        self.assertEqual(doc["code_challenge_methods_supported"], ["S256"])
        for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
            self.assertTrue(doc[key].startswith("https://mcp.example/"), key)


class StoreTest(unittest.TestCase):
    def test_a_token_is_kept_hashed_and_never_in_the_clear(self):
        minted = store.mint("דנה", "test")
        token = minted["token"]
        with open(store.STATE_PATH, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn(token, raw, "the state file must not hold a usable token")
        self.assertIn(store.sha(token), raw)

    def test_lookup_counts_and_revocation_stops_it(self):
        minted = store.mint("דנה", "count")
        token = minted["token"]
        rec = store.lookup(token)
        self.assertEqual(rec["person"], "דנה")
        self.assertGreaterEqual(store.lookup(token)["calls"], 1)
        self.assertTrue(store.revoke(minted["record"]["id"]))
        self.assertIsNone(store.lookup(token), "a revoked token must not answer")

    def test_short_lived_token_expires(self):
        minted = store.mint("דנה", "ttl", ttl=-1)
        self.assertIsNone(store.lookup(minted["token"]))

    def test_calls_are_appended_and_read_newest_first(self):
        store.add_call({"tool": "office_status", "ok": True, "note": "first"})
        store.add_call({"tool": "apps_list", "ok": True, "note": "second"})
        rows = store.calls(5)
        self.assertEqual(rows[0]["note"], "second")
        self.assertEqual(rows[1]["note"], "first")


class SchemaTest(unittest.TestCase):
    def test_required_argument(self):
        tool = mcp.BY_NAME["app_info"]
        self.assertIn("missing required", mcp._validate(tool["inputSchema"], {}))

    def test_unknown_argument(self):
        tool = mcp.BY_NAME["app_info"]
        self.assertIn("unknown argument", mcp._validate(tool["inputSchema"],
                                                        {"id": "drive", "force": True}))

    def test_integer_is_not_a_string(self):
        tool = mcp.BY_NAME["apps_list"]
        self.assertIn("must be an integer", mcp._validate(tool["inputSchema"], {"layer": "3"}))

    def test_enum(self):
        tool = mcp.BY_NAME["task_move"]
        self.assertIn("must be one of", mcp._validate(tool["inputSchema"],
                                                      {"ref": "DGO-1", "state": "done"}))

    def test_a_good_call_passes(self):
        self.assertEqual(mcp._validate(mcp.BY_NAME["tasks_list"]["inputSchema"],
                                       {"project": "DGO", "limit": 10}), "")

    def test_every_tool_has_the_shape_a_client_needs(self):
        for tool in mcp.wire_tools():
            self.assertTrue(tool["name"])
            self.assertTrue(tool["description"], tool["name"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIs(type(tool["annotations"]["readOnlyHint"]), bool)
        self.assertNotIn("handler", json.dumps(mcp.wire_tools()))


class WebSearchTest(unittest.TestCase):
    """DGO-4351: web_search asks the DGO's own engine (SearXNG) and says who refused; it never answers a bare «nothing»
    while engines refused."""

    CONFIG = {"engines": [{"name": "bing", "enabled": True, "categories": ["general", "web"]},
                          {"name": "yahoo", "enabled": True, "categories": ["general", "web"]},
                          {"name": "duckduckgo", "enabled": True, "categories": ["general", "web"]},
                          {"name": "currency", "enabled": False, "categories": ["general"]}]}

    def _with(self, answer, config=None):
        asked = []

        def fake(method, url, *a, **k):
            asked.append(url)
            if url.endswith("/config"):
                return config if config is not None else self.CONFIG
            if isinstance(answer, Exception):
                raise answer
            return answer

        real = mcp.office._request
        mcp.office._request = fake
        mcp.office._ENGINES.update(at=0.0, names=None)
        try:
            return mcp.call("web_search", {"query": "ענן הכנסת", "limit": 1}, {})[0], asked
        finally:
            mcp.office._request = real

    def test_results_come_from_the_dgos_engine_with_who_refused(self):
        result, asked = self._with({"results": [
            {"url": "https://knesset.cloud/", "title": "ענן הכנסת", "content": "הקולות של ישראל", "engines": ["bing"]},
            {"url": "https://knesset.cloud/", "title": "again"}, {"url": "javascript:x", "title": "no"},
            {"url": "https://knesset.cloud/news", "title": "חדשות"}], "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]})
        self.assertFalse(result["isError"])
        self.assertTrue(asked[0].startswith(mcp.office.WEB_SEARCH + "/search?"))
        self.assertIn("format=json", asked[0])
        text = result["content"][0]["text"]
        self.assertIn("2 result(s)", text)
        self.assertIn("did not answer: duckduckgo: CAPTCHA", text)
        self.assertIn("https://knesset.cloud/", text)
        self.assertEqual(len(result["structuredContent"]["rows"]), 1, "the limit")

    def test_every_engine_refusing_is_an_error_that_names_them(self):
        result, _ = self._with({"results": [], "unresponsive_engines": [
            ["bing", "timeout"], ["duckduckgo", "CAPTCHA"], ["yahoo", "access denied"]]})
        self.assertTrue(result["isError"])
        self.assertIn("every engine refused (bing: timeout; duckduckgo: CAPTCHA; yahoo: access denied)",
                      result["content"][0]["text"])

    def test_nothing_found_while_one_engine_refuses_is_an_answer_not_an_error(self):
        result, asked = self._with({"results": [], "unresponsive_engines": [["duckduckgo", "CAPTCHA"]]})
        self.assertFalse(result["isError"], result["content"][0]["text"])
        self.assertIn("0 result(s)", result["content"][0]["text"])
        self.assertIn("did not answer: duckduckgo: CAPTCHA", result["content"][0]["text"])
        self.assertTrue(asked[-1].endswith("/config"), "the door's engines were asked")

    def test_an_office_without_the_engine_says_which_app_to_bring_up(self):
        result, _ = self._with(mcp.office.OfficeError("web-search did not answer: [Errno -2] Name does not resolve"))
        self.assertTrue(result["isError"])
        self.assertIn("is the app web-search up on this DGO?", result["content"][0]["text"])

    def test_an_http_answer_is_said_as_itself_without_the_hint(self):
        result, _ = self._with(mcp.office.OfficeError("GET /search → HTTP 429: too many"))
        self.assertTrue(result["isError"])
        self.assertIn("HTTP 429", result["content"][0]["text"])
        self.assertNotIn("is the app web-search up", result["content"][0]["text"])


class WriteGuardTest(unittest.TestCase):
    """The promise: a change tool refuses without `confirm`, and says what it did NOT do."""

    def test_disable_without_confirm_changes_nothing(self):
        called = {}

        def boom(*a, **k):
            called["yes"] = True
            raise AssertionError("the office was asked to change without a confirmation")

        real = mcp.office.lifecycle
        mcp.office.lifecycle = boom
        try:
            result, log = mcp.call("app_disable", {"id": "calculator"}, {})
        finally:
            mcp.office.lifecycle = real
        self.assertFalse(called, "lifecycle ran for an unconfirmed call")
        self.assertFalse(result["isError"])
        self.assertIn("Not done", result["content"][0]["text"])
        self.assertIn("confirm", result["content"][0]["text"])

    def test_what_azaria_writes_is_escaped_html_with_its_lines(self):
        """DGO-3786: task_comment and task_open sent the text raw — `<p>` + text + `</p>` — so a `<` became a tag and
        Plane's comment_stripped ran the lines together. Now: escaped, one <p> a line, a newline between them."""
        posted, real = [], (mcp.office._plane, mcp.office.project)
        mcp.office._plane = lambda method, path, body=None, token="": posted.append(body) or {"id": "c1", "sequence_id": 7}
        mcp.office.project = lambda ident: {"id": "p1", "identifier": ident}
        try:
            mcp.office.task_comment({"ref": "DGO-1", "project_id": "p1", "id": "i1"},
                                    "שורה <script>x</script>\nצ'ק \"y\" & z")
            mcp.office.task_open("DGO", "שם", "א\n\nב")
        finally:
            mcp.office._plane, mcp.office.project = real
        self.assertEqual(posted[0]["comment_html"],
                         "<p>שורה &lt;script&gt;x&lt;/script&gt;</p>\n<p>צ'ק \"y\" &amp; z</p>")
        self.assertEqual(posted[1]["description_html"], "<p>א</p>\n<p></p>\n<p>ב</p>")

    def test_words_not_in_the_dgos_language_are_refused_before_plane(self):
        # DGO-3486: what task_open and task_comment keep is in the DGO's language — refused as the door refuses it
        sent = []
        real = (mcp.office.task, mcp.office.task_comment, mcp.office.task_open)
        mcp.office.task = lambda ref: {"ref": ref}
        mcp.office.task_comment = lambda row, text: sent.append(text) or {"ref": row["ref"]}
        mcp.office.task_open = lambda *a: sent.append(a) or {"ref": "DGO-1", "name": a[1]}
        english = "Reproduced: the session fails without effort; the fix is already committed and the helper started"
        saved = os.environ.get("DGO_LANGUAGE")
        os.environ["DGO_LANGUAGE"] = "he"
        try:
            result, _ = mcp.call("task_comment", {"ref": "DGO-1", "text": english, "confirm": True}, {})
            self.assertTrue(result["isError"])
            self.assertIn("Write it again in Hebrew", result["content"][0]["text"])
            result, _ = mcp.call("task_open", {"name": "תיקון המסך", "description": english, "confirm": True}, {})
            self.assertTrue(result["isError"])
            # a long Hebrew name never carries an English description in (the second reader: they were joined)
            result, _ = mcp.call("task_open", {"name": "תיקון המסך הריק של היישום כשהצופה מבקש תצוגה בגודל אפס ואין "
                                                       "שום דבר על המסך", "description": english, "confirm": True}, {})
            self.assertTrue(result["isError"])
            self.assertEqual(sent, [], "nothing reached Plane")
            result, _ = mcp.call("task_comment", {"ref": "DGO-1", "text": "שוחזר, והתיקון כבר ב-commit",
                                                  "confirm": True}, {})
            self.assertFalse(result["isError"], result)
            self.assertEqual(len(sent), 1)
        finally:
            mcp.office.task, mcp.office.task_comment, mcp.office.task_open = real
            if saved is None:
                os.environ.pop("DGO_LANGUAGE", None)
            else:
                os.environ["DGO_LANGUAGE"] = saved

    def test_an_unknown_tool_is_a_tool_error_not_a_crash(self):
        result, _ = mcp.call("nope", {}, {})
        self.assertTrue(result["isError"])
        self.assertIn("no tool named", result["content"][0]["text"])


class ScopeTest(unittest.TestCase):
    """A token's scope (DGO-3062): `no-app-changes` is the token another office's sessions use."""

    APP = {"app_enable", "app_disable", "app_install"}

    def test_every_tool_without_a_scope(self):
        self.assertEqual(len(mcp.wire_tools()), len(mcp.TOOLS))

    def test_no_app_changes_leaves_out_exactly_three(self):
        names = {t["name"] for t in mcp.wire_tools("no-app-changes")}
        self.assertEqual(len(names), len(mcp.TOOLS) - 3)
        self.assertFalse(names & self.APP)
        self.assertIn("task_move", names)

    def test_an_unknown_scope_fails_closed(self):
        names = {t["name"] for t in mcp.wire_tools("made-up")}
        self.assertTrue(all(mcp.BY_NAME[n]["annotations"]["readOnlyHint"] for n in names))

    def test_a_call_outside_the_scope_is_refused_and_runs_nothing(self):
        ran = []
        tool = mcp.BY_NAME["app_disable"]
        real = tool["handler"]
        tool["handler"] = lambda a, c: ran.append(a) or {"content": []}
        try:
            result, log = mcp.call("app_disable", {"id": "x", "confirm": True}, {"scope": "no-app-changes"})
        finally:
            tool["handler"] = real
        self.assertTrue(result["isError"])
        self.assertIn("goes through this office", result["content"][0]["text"])
        self.assertEqual(ran, [])

    def test_the_store_keeps_scope_and_ttl_zero_lives_until_revoked(self):
        minted = store.mint("p", "the Dell", ttl=0, scope="no-app-changes")
        rec = store.lookup(minted["token"], touch=False)
        self.assertEqual(rec["scope"], "no-app-changes")
        self.assertEqual(rec["expires_at"], 0)
        listed = [t for t in store.tokens() if t["id"] == rec["id"]][0]
        self.assertEqual(listed["scope"], "no-app-changes")


try:
    import fastapi  # noqa: F401 — server.py's own import; the app's image has it, a bare python does not
    _HAS_FASTAPI = True
except ImportError:
    _HAS_FASTAPI = False


@unittest.skipUnless(_HAS_FASTAPI, "server.py needs fastapi (run in the app's image)")
class LoopbackTest(unittest.TestCase):
    """The mint and revoke doors are the operator's own loopback (DGO-3062, found by its second reader): no forwarding
    header may make a request look like one, and no peer at all is not loopback."""

    def req(self, host, headers=()):
        from starlette.requests import Request
        return Request({"type": "http", "method": "POST", "path": "/api/local/token", "headers":
                        [(k.encode(), v.encode()) for k, v in headers], "client": (host, 5555) if host else None})

    def test_only_a_bare_loopback_call_is_the_operator(self):
        import server
        self.assertTrue(server._loopback(self.req("127.0.0.1")))
        self.assertFalse(server._loopback(self.req("127.0.0.1", [("x-forwarded-for", "127.0.0.1")])))
        self.assertFalse(server._loopback(self.req("127.0.0.1", [("forwarded", "for=127.0.0.1")])))
        self.assertFalse(server._loopback(self.req("172.18.0.9")))
        self.assertFalse(server._loopback(self.req("")))

    def test_the_image_never_lets_a_header_set_the_peer(self):
        with open(os.path.join(os.path.dirname(_HERE), "Dockerfile"), encoding="utf-8") as f:
            cmd = [ln for ln in f if ln.startswith("CMD")][0]
        self.assertIn("--no-proxy-headers", cmd)
        self.assertNotIn("forwarded-allow-ips", cmd)


def _non_loopback_address():
    """An address of this machine that is not loopback — a caller from it is «another container», not the operator."""
    import socket
    try:
        addr = socket.gethostbyname(socket.gethostname())
    except OSError:
        return ""
    return "" if addr.startswith("127.") else addr


@unittest.skipUnless(_HAS_FASTAPI, "the running app needs fastapi and uvicorn (run in the app's image)")
class SpoofTest(unittest.TestCase):
    """THE APP AS ITS IMAGE RUNS IT (the Dockerfile's own CMD flags), asked from a NON-loopback address of this machine
    with headers that claim loopback or the edge (DGO-3062, found by its second reader). With HEAD's
    `--proxy-headers --forwarded-allow-ips=*`, `X-Forwarded-For: 127.0.0.1` minted an owner token for any caller on the
    office network (measured 2026-12-14 on throwaways: 403 without the header, 200 with it), and the same header made
    a caller the edge, whose X-authentik-username is believed. Both fail here on that HEAD; the operator's own
    loopback call still mints."""

    @classmethod
    def setUpClass(cls):
        import shutil
        import socket
        import subprocess
        import time
        import urllib.request
        cls.addr = _non_loopback_address()
        if not cls.addr or not shutil.which("uvicorn"):
            raise unittest.SkipTest("needs a non-loopback address and uvicorn (run it in the app's image, on a network)")
        with open(os.path.join(os.path.dirname(_HERE), "Dockerfile"), encoding="utf-8") as f:
            cmd = json.loads([ln for ln in f if ln.startswith("CMD")][0][3:].strip())
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cmd = [str(cls.port) if a == "8080" else a for a in cmd]
        env = dict(os.environ, MCP_DATA_DIR=tempfile.mkdtemp(prefix="mcp-spoof-"), PYTHONDONTWRITEBYTECODE="1",
                   MCP_TRUSTED_PROXIES="localhost")       # here the «edge» is loopback: a forged one must not pass
        cls.proc = subprocess.Popen(cmd, cwd=os.path.dirname(_HERE), env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 20
        while time.time() < end:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/healthz", timeout=1).read()
                return
            except OSError:
                time.sleep(0.2)
        cls.proc.terminate()
        raise RuntimeError("the app did not start in 20 s")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def ask(self, host, path, headers, body=None):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(f"http://{host}:{self.port}{path}", data=body, method="POST" if body else "GET",
                                     headers=dict({"Content-Type": "application/json"}, **headers))
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, {}

    def test_a_forwarded_loopback_mints_nothing(self):
        status, body = self.ask(self.addr, "/api/local/token", {"X-Forwarded-For": "127.0.0.1"}, b'{"label":"x"}')
        self.assertEqual(status, 403)
        self.assertNotIn("token", body)

    def test_a_forwarded_edge_is_nobody(self):
        status, _ = self.ask(self.addr, "/api/state", {"X-Forwarded-For": "127.0.0.1",
                                                       "X-authentik-username": "intruder"})
        self.assertIn(status, (401, 403))

    def test_the_operator_still_mints_on_loopback(self):
        status, body = self.ask("127.0.0.1", "/api/local/token", {}, b'{"label":"operator"}')
        self.assertEqual(status, 200)
        self.assertTrue(str(body.get("token") or "").startswith(store.TOKEN_PREFIX))


class LinkedPlaneTest(unittest.TestCase):
    """The work items of a linked office are read through the link's door, which signs the call in: no key is asked
    for or sent. This office's own Plane, and one on a public address, still get the key."""

    def headers_for(self, plane):
        import subprocess
        code = ("import office; seen = {}\n"
                "office.plane_token = lambda: 'the-key'\n"
                "office._request = lambda m, u, b=None, h=None, **k: seen.update(h or {})\n"
                "office._plane('GET', '/projects/')\n"
                "print(seen.get('X-API-Key', 'none'))")
        env = dict(os.environ, PLANE_API_URL=plane)
        return subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(_HERE), env=env, timeout=60,
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_a_linked_plane_gets_no_key(self):
        self.assertEqual(self.headers_for("http://plane.hp-laptop:9003"), "none")

    def test_every_other_plane_gets_the_key(self):
        for plane in ("", "http://project-pln:80", "https://plane.example.com"):
            self.assertEqual(self.headers_for(plane), "the-key", plane)


if __name__ == "__main__":
    unittest.main(verbosity=2)
