"""«Is this session signed in?» on a portal that moves a signed-out tab to its sign-in page by itself: the navigation comes
back net::ERR_ABORTED, and the answer is «signed out», never «cannot open» (InterNIC, 2026-12-29).

  python3 -m unittest test_signed_out_state
"""
import json
import unittest

import browser_session as bs

ORIGIN = "https://portal.internic.co.il"
ABORTED = "### Error\nError: browserBackend.callTool: net::ERR_ABORTED at " + ORIGIN + "/"


def session(at: str, error: str, page: dict | None = None):
    """A session whose tab stands at `at` and whose every navigation fails with `error`."""
    s = bs.Session.__new__(bs.Session)

    def call(tool, args=None, **_):
        if tool == "browser_navigate":
            return {"text": error, "is_error": True}
        if args.get("function") == bs.JS_PROBE:
            return {"text": "### Result\n" + json.dumps({"url": at, "len": 400, **(page or {})}), "is_error": False}
        return {"text": '### Result\n"' + at + '"', "is_error": False}

    s.call = call
    return s


class SignedOut(unittest.TestCase):
    def setUp(self):
        self.sleep, bs.time.sleep = bs.time.sleep, lambda _s: None

    def tearDown(self):
        bs.time.sleep = self.sleep

    def test_aborted_onto_its_own_sign_in_page_is_signed_out(self):
        st = session(ORIGIN + "/user/login", ABORTED, {"password_fields": 1}).state(ORIGIN)
        self.assertEqual((st["state"], st["authenticated"]), ("needs_human_login", False))

    def test_aborted_and_still_on_another_page_of_the_site_stays_an_error(self):
        st = session(ORIGIN + "/zone/5", ABORTED).state(ORIGIN)
        self.assertEqual(st["state"], "unknown_error")
        self.assertIn("ERR_ABORTED", st["detail"])

    def test_aborted_on_another_sites_sign_in_page_stays_an_error(self):
        self.assertEqual(session("https://accounts.example.com/login", ABORTED).state(ORIGIN)["state"], "unknown_error")

    def test_a_portal_that_is_down_stays_an_error(self):
        st = session(ORIGIN + "/user/login", "### Error\nnet::ERR_CONNECTION_TIMED_OUT").state(ORIGIN)
        self.assertEqual(st["state"], "unknown_error")


if __name__ == "__main__":
    unittest.main()
