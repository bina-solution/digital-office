"""Who sits in the café: whoever asked our sites, apps or doors for anything, as a person or a robot, with what he holds and his address."""
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import guests  # noqa: E402

NOW = 1_800_000_000.0


def hit(path="/", ago=30, **kw):
    return {"ts": NOW - ago, "kind": "public", "app": "site:x", "title": "x", "host": "www.example.co.il", "method": "GET", "status": 200, "path": path, "ua": "", **kw}


class Guest(unittest.TestCase):
    row = {"ip": "203.0.113.7", "city": "Haifa", "cc": "IL", "org": "Bezeq International", "users": [], "local": ""}

    def test_a_person_with_the_pages_he_opened_the_newest_first(self):
        g = guests.guest(self.row, [hit("/projects/?a=1", 20), hit("/logo.png", 21), hit("/", 90)], NOW)
        self.assertEqual([(p["site"], p["path"]) for p in g["pages"]], [("example.co.il", "/projects/"), ("example.co.il", "/")])
        self.assertEqual((g["robot"], g["sure"], g["last"]), (False, True, 20))

    def test_he_is_tied_to_his_address(self):
        self.assertEqual(guests.guest(self.row, [hit()], NOW)["ip"], "203.0.113.7", "msg 9509; only the DGO's admins open this app")
        self.assertNotIn("203.0.113.7", guests.guest(self.row, [hit()], NOW)["id"])

    def test_a_key_in_an_address_is_never_shown(self):
        for path in ("/share/f3Ab91kZq0LmX27pQrT", "/s/0f8fad5b-d9cb-469f-a165-70867728950e", "/x%3Ftoken=abc", "/x?token=abc"):
            got = json.dumps(guests.guest(self.row, [hit(path)], NOW)["pages"], ensure_ascii=False)
            self.assertFalse(any(s in got for s in ("f3Ab91", "0f8fad5b", "token")), got)
        self.assertEqual(guests.guest(self.row, [hit("/n8n/en/10-best-practices/")], NOW)["pages"][0]["path"], "/n8n/en/10-best-practices/")
        self.assertEqual(guests.guest(self.row, [hit("/hook/abc", app="dgo-public-hooks", title="hooks", host="")], NOW)["pages"], [{"did": "page", "site": "hooks", "path": "", "ago": 30}])

    def test_robots(self):
        self.assertTrue(guests.guest({**self.row, "org": "DigitalOcean, LLC"}, [hit()], NOW)["robot"])
        self.assertTrue(guests.guest(self.row, [hit(ua="Mozilla/5.0 (compatible; Googlebot/2.1)")], NOW)["robot"])
        self.assertTrue(guests.guest(self.row, [hit(ago=60 * i) for i in range(5)], NOW)["robot"], "one page, again and again")
        self.assertTrue(guests.guest(self.row, [hit()], NOW)["robot"], "a page with none of its files")
        self.assertFalse(guests.guest(self.row, [hit("/"), hit("/about/", 40)], NOW)["robot"], "a browser that kept the files from before")

    def test_a_signed_in_person_is_a_person_wherever_he_connects_from(self):
        g = guests.guest({**self.row, "org": "Google LLC", "users": ["dana"]}, [hit("/a/mail/", kind="private", app="mail", title="דואר")], NOW)
        self.assertEqual((g["robot"], g["who"], g["pages"][0]["site"]), (False, "dana", "דואר"))

    def test_every_request_of_a_stranger_is_somebody(self):
        login = "/login?rd=https%3A%2F%2Fvoice.portable-ubuntu.console.example.co.il%2F"
        for h, did, door, site, path in ((hit(status=404), "knock", "", "example.co.il", "/"), (hit("/style.css"), "file", "", "example.co.il", "/style.css"), (hit("/api/me"), "file", "", "example.co.il", "/api/me"),
                                         (hit("/contact/", method="POST"), "file", "", "example.co.il", "/contact/"), (hit("/.env", kind="none", app="", title="", host="", status=404), "knock", "edge", "", "/.env"),
                                         (hit(kind="private", app="dgo-port80-own", status=308), "knock", "edge", "", "/"), (hit(login, kind="auth", app="forward-auth", status=403), "knock", "signin", "", "voice"),
                                         (hit(kind="remote", app="voice", title="קול", office="dell", status=302), "knock", "", "קול", ""), (hit(kind="door", app="dgo-extend-link-door", status=403), "knock", "link", "", ""),
                                         (hit(kind="private", app="mail", title="דואר", status=304), "page", "", "דואר", "")):
            g = guests.guest(self.row, [h], NOW)
            self.assertEqual((g["did"] if "did" in g else g["pages"][0]["did"], g["pages"][0].get("door", ""), g["pages"][0]["site"], g["pages"][0]["path"]), (did, door, site, path), h)

    def test_an_app_of_another_dgo_is_told_with_its_dgo(self):
        g = guests.guest(self.row, [hit(kind="remote", app="voice", title="קול", office="dell", status=302)], NOW, "vps1")
        self.assertEqual((g["app"], g["of"]), ("voice", "dell"))

    def test_the_page_that_opened_says_where_he_is_and_a_file_only_when_nothing_else_does(self):
        g = guests.guest(self.row, [hit("/wp-login.php", 5, status=404), hit("/logo.png", 6), hit("/", 40)], NOW)
        self.assertEqual([(p["did"], p["path"]) for p in g["pages"]], [("page", "/"), ("knock", "/wp-login.php")])
        self.assertEqual(g["last"], 5)

    def test_whoever_only_knocks_and_draws_nothing_is_a_robot(self):
        self.assertTrue(guests.guest(self.row, [hit("/.env", status=404), hit("/x.js", status=404)], NOW)["robot"])
        self.assertFalse(guests.guest(self.row, [hit("/login", kind="auth", app="forward-auth"), hit("/wall.svg", kind="auth", app="forward-auth")], NOW)["robot"], "a browser that drew the sign-in page")

    def test_nobody(self):
        for rows, hits in (({}, [hit("/", 4000)]), ({"local": "this machine"}, [hit()]), ({}, [hit(kind="link")]), ({}, [hit(kind="acme", app="acme")]), ({}, [hit(kind="door", status=0)]), ({}, [hit(app="skycity")])):
            self.assertIsNone(guests.guest({**self.row, **rows}, hits, NOW), (rows, hits))


class Doors(unittest.TestCase):
    def test_a_clients_dgo_is_never_read(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "herd.offices.json").write_text(json.dumps({"offices": {"vps1": {}, "dell": {"aliases": ["portable"]}, "macbook": {}}}))
            for o in ("vps1", "portable", "client"):
                Path(d, f"remote.{o}.security.json").write_text(json.dumps({"door": {"base": f"http://security.{o}:9", "host": "security.localhost"}, "remote": {"office": o}}))
            self.assertEqual([b for b, _h in guests.doors(Path(d), "http://own", "")], ["http://own", "http://security.vps1:9"])
            self.assertEqual([b for b, _h in guests.doors(Path(d), "http://own", "portable")], ["http://own", "http://security.portable:9", "http://security.vps1:9"], "the one whose people work here, by the name the settings give")
            self.assertEqual([b for b, _h in guests.doors(Path(d), "http://own", "client")], ["http://own", "http://security.vps1:9"], "and never one the herd's list does not know")


class Ssh(unittest.TestCase):
    def test_who_failed_at_the_machines_own_door_is_a_guest_and_its_keeper_is_not(self):
        now = time.time()
        signins = [{"src": "ssh", "verdict": "fail", "ip": "198.51.100.9" if i else "8.8.4.4", "ts": now - 9, "city": "Kyiv", "cc": "UA", "org": "X"} for i in range(2)]
        signins += [{"src": "ssh", "verdict": "ok", "ip": "8.8.8.8", "ts": now - 9}, {"src": "ssh", "verdict": "fail", "ip": "172.18.0.30", "ts": now - 9}, {"src": "sso", "verdict": "fail", "ip": "1.1.1.1", "ts": now - 9}, {"broken": 1}]
        g = guests.Guests(lambda: [("http://edge", "")], lambda url, host="": {"rows": signins if "/api/signins" in url else []})
        self.assertEqual([(x["ip"], x["door"] if "door" in x else x["pages"][0]["door"], x["robot"]) for x in g.now()], [("8.8.4.4", "ssh", True)])


class Reading(unittest.TestCase):
    def test_a_door_that_answers_nonsense_leaves_the_others(self):
        self.assertEqual(guests.Guests(lambda: [("http://list", "")], lambda url, host="": ["what"]).now(), [])

    def test_a_door_that_is_down_leaves_the_others(self):
        now = time.time()

        def read(url, host=""):
            if "down" in url:
                raise OSError("refused")
            if "?hours" in url:
                return {"rows": [{**Guest.row, "kinds": ["public"], "last": now - 9}]}
            return {"hits": [{**hit(), "ts": now - 9}]}
        got = guests.Guests(lambda: [("http://down", ""), ("http://up", "h")], read).now()
        self.assertEqual([g["city"] for g in got], ["Haifa"])

    def test_hundreds_are_read_once_and_whoever_moved_again(self):
        now, asked = time.time(), []
        people = {f"198.51.{i // 200}.{i % 200}": now - 5 - i / 10 for i in range(300)}

        def read(url, host=""):
            if "?hours" in url:
                return {"rows": [{**Guest.row, "ip": ip, "kinds": ["public"], "last": at, "n": 2, "org": "OVH" if int(ip.split(".")[3]) % 10 == 0 else "Bezeq"} for ip, at in people.items()]}
            asked.append(url)
            return {"hits": [{**hit("/a/", ua="Mozilla/5.0 (iPhone; CPU iPhone OS 19_0) Mobile/15E148"), "ts": now - 9}, {**hit("/logo.png"), "ts": now - 9}]}
        g = guests.Guests(lambda: [("http://edge", "")], read)
        got = g.now()
        self.assertEqual((len(asked), g.count), (300, {"people": 270, "robots": 30, "more": 0}), "the number is that of the log, seated or not")
        self.assertEqual((len(got), sum(x["robot"] for x in got), {x["on"] for x in got}), (guests.MOST, 30, {"phone"}))
        asked.clear()
        g.now()
        self.assertEqual(asked, [], "nobody moved: nothing is asked again")
        people["93.184.216.16"] = now - 1
        del people["93.184.216.17"]
        g.now()
        self.assertEqual([u.rsplit("/", 1)[1] for u in asked], ["93.184.216.16"])
        self.assertEqual(len(g.seen), 299, "whoever left is not held")

    def test_beyond_those_read_they_are_still_counted(self):
        now = time.time()

        def read(url, host=""):
            return {"rows": [{**Guest.row, "ip": f"198.51.{i // 200}.{i % 200}", "kinds": ["public"], "last": now - 5 - i / 10, "n": 1} for i in range(guests.READ + 50)]} if "?hours" in url else {"hits": [{**hit(), "ts": now - 9}, {**hit("/x.png"), "ts": now - 9}]}
        g = guests.Guests(lambda: [("http://edge", "")], read)
        g.now()
        self.assertEqual(g.count, {"people": guests.READ, "robots": 0, "more": 50})

    def test_one_who_is_signed_in_on_two_dgos_is_one_and_his_address_without_a_name_is_another(self):
        now = time.time()

        def read(url, host=""):
            if "?hours" in url:
                return {"rows": [{**Guest.row, "ip": "203.0.113.9" if "c" in url[7:8] else "203.0.113.7", "users": [] if "b" in url[7:8] else ["dana"], "kinds": ["private"], "last": now - 9}]}
            return {"hits": [{**hit(), "ts": now - 9}, {**hit("/x.png"), "ts": now - 9}]}
        got = guests.Guests(lambda: [("http://a", ""), ("http://b", ""), ("http://c", "")], read).now()
        self.assertEqual((len(got), len({x["id"] for x in got}), sorted(x["who"] for x in got)), (2, 2, ["", "dana"]))

    def test_a_slow_dgo_holds_nobody_elses_guests_back(self):
        now, free = time.time(), threading.Event()

        def read(url, host=""):
            if "slow" in url:
                free.wait(20)
                return {"rows": []}
            return {"rows": [{**Guest.row, "kinds": ["public"], "last": now - 9, "n": 1}]} if "?hours" in url and "inbound" in url else {"hits": [{**hit(), "ts": now + 5}]}
        g = guests.Guests(lambda: [("http://slow", ""), ("http://edge", "")], read)
        g.look()
        for _ in range(100):
            if g.list:
                break
            time.sleep(0.05)
        self.assertEqual([x["last"] for x in g.list], [0], "seen while the other is still asked; and a clock ahead of ours is now, not before it")
        self.assertEqual(g.busy, {"http://slow"})
        free.set()

    def test_a_door_that_misses_one_call_does_not_empty_the_terrace(self):
        now, up = time.time(), [True]

        def read(url, host=""):
            if not up[0]:
                raise OSError("502")
            return {"rows": [{**Guest.row, "kinds": ["public"], "last": now - 9, "n": 1}]} if "?hours" in url else {"hits": [{**hit(), "ts": now - 9}]}
        g = guests.Guests(lambda: [("http://edge", "")], read)
        self.assertEqual(len(g.now()), 1)
        up[0] = False
        self.assertEqual((len(g.now()), len(g.seen)), (1, 1))
        g.held["http://edge"] = (now - guests.HOLD - 1, g.held["http://edge"][1])
        self.assertEqual((len(g.now()), len(g.seen)), (0, 0), "and one that is gone for long does")


class Holds(unittest.TestCase):
    def test_what_he_looks_with_is_what_his_browser_says(self):
        for ua, on in (("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605 Mobile/15E148 Safari", "phone"), ("Mozilla/5.0 (Linux; Android 16; Pixel 9) Chrome/143 Mobile Safari", "phone"),
                       ("Mozilla/5.0 (Linux; Android 15; SM-X910) Chrome/143 Safari", "tablet"), ("Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) Mobile/15E148", "tablet"),
                       ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/143 Safari", "computer"), ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari", "computer"), ("Mozilla/5.0 (X11; Linux x86_64) Firefox/140", "computer"),
                       ("curl/8.5", "server"), ("Mozilla/5.0 (Windows NT 10.0) compatible; Googlebot/2.1", "server"), ("", ""), ("-", "")):
            self.assertEqual(guests.holds(ua), on, ua)

    def test_and_as_the_security_app_shortens_it(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "platform-base/security"))
        from netparse import ua_family
        for ua, on in (("Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36", "phone"), ("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605 Version/19 Mobile/15E148 Safari/604", "phone"),
                       ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/143.0 Safari/537.36 Edg/143", "computer"), ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/19 Safari/605", "computer"),
                       ("Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/143.0 Safari/537.36", "server"), ("curl/8.5", "server"), ("Go-http-client/1.1", "server"), ("python-requests/2.32", "server"), ("zgrab/0.x", "server"), ("-", "")):
            self.assertEqual(guests.holds(ua_family(ua)), on, ua_family(ua))

    def test_a_robot_that_does_not_say_is_drawn_as_a_machine(self):
        self.assertEqual(guests.guest(Guest.row, [hit("/.env", status=404)], NOW)["on"], "server")

    def test_the_sign_is_of_the_page_before_him_now(self):
        pc, tel = "Mozilla/5.0 (Windows NT 10.0) Chrome/143", "Mozilla/5.0 (iPhone) Mobile/15E148"
        g = guests.guest(Guest.row, [hit("/", 5, kind="private", app="mail", title="דואר", office="", ua=pc), hit("/projects/", 40, ua=tel)], NOW, "vps1")
        self.assertEqual((g["on"], g["app"], g["of"]), ("computer", "mail", "vps1"))
        g = guests.guest(Guest.row, [hit("/projects/", 4, ua=tel), hit("/", 50, kind="private", app="mail", title="דואר", office="dell", ua=pc)], NOW, "vps1")
        self.assertEqual((g["on"], g["app"], g["of"]), ("phone", "", ""), "a public site has its own name, and no app's")


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False, argv=["test_guests"]).result.wasSuccessful() else 1)
