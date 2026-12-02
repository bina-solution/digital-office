"""The agent's sign-in, for EVERY site — from the vault, with the value never in an argument.

`dgo b42 task login <slug> <site>` used to work for exactly one site: `LOGIN_FLOWS` held `facebook`
and every other answer was `unknown_login_site`. The owner named four (Facebook, Google, Ostrander,
Claude) and asked for the general case, so the flow is now DERIVED from the card in
«חיבורים ומפתחות» instead of written per site.

What these cases pin, in the order they cost:
  * THE VALUE IS NOT AN ARGUMENT. The arity guard already refuses a fourth word; these prove the
    address, the user name and the password all come from the LEASE, and that the page's URL comes
    from the card — so a caller cannot smuggle a credential in, and the address is fixed by the owner
    once rather than typed per run.
  * A PAGE WHERE NOTHING RESOLVES FAILS LOUDLY with the list it tried. Inventing a box to type a
    password into is the one unrecoverable mistake; a hand-written flow still wins where one exists.
  * NO ADDRESS IS NOT A LOGIN. A row with a password and no address refuses, by name, and says what
    to fill — instead of guessing a host.
"""
import importlib.util
import pathlib
import unittest

SPEC = importlib.util.spec_from_file_location(
    "browser42_login_flows", pathlib.Path(__file__).with_name("login_flows.py"))
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class TheFlowIsDerivedFromTheCard(unittest.TestCase):
    ENV = {"BROWSER_LOGIN_INTERNIC_USER": "me@example.com",
           "BROWSER_LOGIN_INTERNIC_PASSWORD": "s3cret",
           "BROWSER_LOGIN_INTERNIC_URL": "https://internic.co.il/login"}

    def test_address_user_and_password_come_from_the_card(self):
        flow, user, password = MODULE.credential_for("internic", lease=lambda cid: dict(self.ENV))
        self.assertEqual(flow["url"], "https://internic.co.il/login")
        self.assertEqual(user, "me@example.com")
        self.assertEqual(password, "s3cret")
        self.assertTrue(flow["user"] and flow["pass"] and flow["submit"])

    def test_the_selectors_prefer_the_html_standard(self):
        """`autocomplete=username` / `current-password` are what the standard says a login form uses;
        they are tried before any name heuristic, so a page that follows the standard needs no code."""
        flow, _, _ = MODULE.credential_for("internic", lease=lambda cid: dict(self.ENV))
        self.assertEqual(flow["user"][0], "input[autocomplete=username]")
        self.assertEqual(flow["pass"][0], "input[autocomplete=current-password]")
        self.assertIn("input[type=password]", flow["pass"])

    def test_a_hand_written_flow_still_wins(self):
        flow, _, _ = MODULE.credential_for("facebook", lease=lambda cid: {
            "BROWSER42_LOGIN_FACEBOOK_USER": "me@example.com",
            "BROWSER42_LOGIN_FACEBOOK_PASSWORD": "s3cret"})
        self.assertEqual(flow["url"], "https://www.facebook.com/login")
        self.assertIn("input#email", flow["user"])               # facebook's own, not the generic list

    def test_a_password_with_no_address_refuses_by_name(self):
        with self.assertRaises(MODULE.LoginError) as caught:
            MODULE.credential_for("nowhere", lease=lambda cid: {
                "BROWSER_LOGIN_NOWHERE_USER": "me", "BROWSER_LOGIN_NOWHERE_PASSWORD": "s3cret"})
        self.assertEqual(caught.exception.code, "credential_no_address")
        self.assertIn("סודות", str(caught.exception))          # the app's name since DGO-2757

    def test_no_password_refuses_and_names_the_row_to_fill(self):
        with self.assertRaises(MODULE.LoginError) as caught:
            MODULE.credential_for("nowhere", lease=lambda cid: {})
        self.assertEqual(caught.exception.code, "credential_not_configured")

    def test_the_site_is_the_only_thing_in_the_call(self):
        """`login <slug> <site>` and nothing else — the guard is the arity, and the credential id is
        derived from the site. A caller who tries to pass a value is refused before anything runs."""
        self.assertEqual(MODULE.credential_id_for("internic"), "browser42-login-internic")
        self.assertEqual(MODULE.credential_id_for("InterNIC ".strip()), "browser42-login-internic")
        # and the id the lease is asked for is derived, never passed: the test's lease records it
        asked = []
        MODULE.credential_for("internic", lease=lambda cid: asked.append(cid) or dict(self.ENV))
        self.assertEqual(asked, ["browser42-login-internic"])


class TheLeaseCarriesNoCache(unittest.TestCase):
    def test_each_sign_in_leases_again(self):
        """A value is leased at the moment of typing and not kept: a revoked card must stop the very
        next sign-in, and a cached copy would outlive the revocation."""
        calls = []

        def lease(cid):
            calls.append(cid)
            return {"BROWSER_LOGIN_X_USER": "u", "BROWSER_LOGIN_X_PASSWORD": "p",
                    "BROWSER_LOGIN_X_URL": "https://x.example/login"}

        MODULE.credential_for("x", lease=lease)
        MODULE.credential_for("x", lease=lease)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(c == "browser42-login-x" for c in calls))


class ASlotSignsIn(unittest.TestCase):
    """v04b-305: `task login <slug> <slot id>` — a slot in «סודות» is leased by ITS OWN id, and its password is typed
    only on the host the slot names."""
    SLOT = "browser-login-www-priority-portal-co-il"
    ENV = {"BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_USER": "office.account",
           "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_PASSWORD": "Zq9-slot-test-value",
           "BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_URL": "https://www.priority-portal.co.il/login"}

    def test_a_slot_is_leased_by_its_own_id_and_bound_to_its_host(self):
        asked = []
        flow, user, password = MODULE.credential_for(self.SLOT, lease=lambda cid: asked.append(cid) or dict(self.ENV))
        self.assertEqual(asked, [self.SLOT])                       # never `browser42-login-browser-login-…`
        self.assertEqual(flow["url"], "https://www.priority-portal.co.il/login")
        self.assertEqual(flow["pass_host"], "www.priority-portal.co.il")
        self.assertEqual((user, password), ("office.account", "Zq9-slot-test-value"))

    def test_an_empty_slot_names_itself_as_the_row_to_fill(self):
        with self.assertRaises(MODULE.LoginError) as caught:
            MODULE.credential_for(self.SLOT, lease=lambda cid: {})
        self.assertEqual(caught.exception.code, "credential_not_configured")
        self.assertIn(self.SLOT, str(caught.exception))

    def test_a_card_found_by_its_site_name_is_bound_to_its_host_too(self):
        flow, _, _ = MODULE.credential_for("internic", lease=lambda cid: dict(TheFlowIsDerivedFromTheCard.ENV))
        self.assertEqual(flow["pass_host"], "internic.co.il")

    def test_a_slot_reads_only_its_own_keys(self):
        env = dict(self.ENV, A_HELP_URL="https://help.other.example/", A_PASSWORD="not-this-one")
        flow, user, password = MODULE.credential_for(self.SLOT, lease=lambda cid: env)
        self.assertEqual(flow["pass_host"], "www.priority-portal.co.il")
        self.assertEqual(password, "Zq9-slot-test-value")

    def test_an_address_with_no_site_in_it_is_refused_never_unchecked(self):
        for bad in ("https://:443/login", "https:///login", "mailto:someone"):
            env = dict(self.ENV, BROWSER_LOGIN_WWW_PRIORITY_PORTAL_CO_IL_URL=bad)
            with self.assertRaises(MODULE.LoginError) as caught:
                MODULE.credential_for(self.SLOT, lease=lambda cid, env=env: env)
            self.assertEqual(caught.exception.code, "credential_no_address", bad)

    def test_the_scheme_is_carried_with_the_host(self):
        flow, _, _ = MODULE.credential_for(self.SLOT, lease=lambda cid: dict(self.ENV))
        self.assertEqual(flow["pass_scheme"], "https")


if __name__ == "__main__":
    unittest.main()
