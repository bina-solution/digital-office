#!/usr/bin/env python3
"""test_office_accounts — every office account opens the forge as its own Forgejo user (DGO-3333; the bridge, DGO-58).

The forge keeps its own users, and its bridge to the office's accounts is Forgejo's own reverse-proxy sign-in, set in
the `forge` service's environment: the edge has already asked the office who the browser is and sets
X-authentik-username; Forgejo believes that header only from the trusted proxies, and makes the account on the
person's first request. app.json declares it (`accounts`: bridge); gate G135 holds the declaration to this file.

Claims, read from docker-compose.yml as written — before .env fills its variables, so an office that narrows
FORGEJO_TRUSTED_PROXIES in .env is not seen here; the live check is the forge's app.ini (office-accounts.md):
  * reverse-proxy sign-in is on, and it creates the account on first open (no form, nobody makes an account by hand);
  * the header is X-authentik-username, set under [security] — under [service] Forgejo accepts it and ignores it
    (measured 2026-10-01: a second sign-in form with everything healthy);
  * the trusted proxies are set under [security] (the default 127.0.0.0/8 would make the header inert);
  * registration stays off: the office's sign-in is the only door.

  python3 apps/git/tests/test_office_accounts.py        # exit 0 = every claim held
"""
import pathlib
import unittest

import yaml

COMPOSE = pathlib.Path(__file__).resolve().parents[1] / "docker-compose.yml"


def forge_env():
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    env = services["forge"].get("environment") or []
    if isinstance(env, dict):
        return {k: str(v) for k, v in env.items()}
    return dict(line.split("=", 1) for line in env if "=" in line)


class OfficeAccounts(unittest.TestCase):
    def setUp(self):
        self.env = forge_env()

    def test_every_office_account_gets_its_own_user_on_first_open(self):
        self.assertEqual(self.env.get("FORGEJO__service__ENABLE_REVERSE_PROXY_AUTHENTICATION"), "true")
        self.assertEqual(self.env.get("FORGEJO__service__ENABLE_REVERSE_PROXY_AUTO_REGISTRATION"), "true")

    def test_the_header_is_the_edges_and_in_the_section_forgejo_reads(self):
        self.assertEqual(self.env.get("FORGEJO__security__REVERSE_PROXY_AUTHENTICATION_USER"), "X-authentik-username")
        self.assertNotIn("FORGEJO__service__REVERSE_PROXY_AUTHENTICATION_USER", self.env)

    def test_the_header_is_believed_only_from_the_office_network(self):
        trusted = self.env.get("FORGEJO__security__REVERSE_PROXY_TRUSTED_PROXIES", "")
        self.assertTrue(trusted, "no trusted proxies: Forgejo's default 127.0.0.0/8 ignores the edge's header")
        self.assertNotIn("FORGEJO__service__REVERSE_PROXY_TRUSTED_PROXIES", self.env)

    def test_the_office_sign_in_is_the_only_door(self):
        self.assertEqual(self.env.get("FORGEJO__service__DISABLE_REGISTRATION"), "true")


if __name__ == "__main__":
    unittest.main()
