#!/usr/bin/env python3
"""test_mailserver_init — the mailserver-init script of apps/mail/docker-compose.yml, run for real in bash against
a temporary config directory: the aliases LOCALMAIL_ALIASES declares, and the TLS split MAIL_SSL_TYPE makes (DGO-87).

The script is taken from the compose file itself and interpolated the way compose does it (`${NAME:-default}`,
`$$` → `$`), so what runs here is what runs on an office. Only the two binaries of the mailserver image are stood in
for: `doveadm` (a password hash) and `opendkim-genkey` (a key file).

What is asked:
- an alias is delivered to its target; one that is also a mailbox keeps itself as a target (an alias adds a copy,
  never takes the mail away); the same alias twice has both targets;
- an alias or a target at a domain this deployment does not serve is skipped and said, and so is a spec that is
  not `alias:target`;
- the aliases are one managed block of postfix-virtual.cf: an operator's own line there stays, a second run leaves
  the same file, and a run with no aliases removes the block (and writes no file where there was none);
- MAIL_SSL_TYPE set: Dovecot keeps plaintext login (`disable_plaintext_auth = no`) and private addresses are not
  offered STARTTLS (postfix-main.cf + the cidr table); unset, all of it is gone and the IPv4 listen block stays;
- the acme.json bind's default is a file in the repo (a missing source would make docker create a directory).

Run: python3 apps/mail/test_mailserver_init.py   (PyYAML + bash)
"""
import os
import re
import subprocess
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
COMPOSE = os.path.join(HERE, "docker-compose.yml")
VAR = re.compile(r"\$\{(\w+)(?::-([^${}]*))?\}")


def interpolate(text, env):
    text = text.replace("$$", "\0")
    while True:
        new = VAR.sub(lambda m: env.get(m.group(1)) or (m.group(2) or ""), text)
        if new == text:
            return new.replace("\0", "$")
        text = new


def services():
    with open(COMPOSE) as f:
        return yaml.safe_load(f)["services"]


STUBS = {
    "doveadm": '#!/bin/sh\necho "{SHA512-CRYPT}\\$6\\$stub"\n',
    "opendkim-genkey": '#!/bin/sh\nwhile [ $# -gt 0 ]; do case "$1" in -s) s=$2; shift;; -D) d=$2; shift;; esac; shift; done\n'
                       'echo key > "$d/$s.private"; echo txt > "$d/$s.txt"\n',
}


class Init:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = os.path.join(self.tmp.name, "cfg")
        os.makedirs(self.cfg)
        bin_ = os.path.join(self.tmp.name, "bin")
        os.makedirs(bin_)
        for name, body in STUBS.items():
            p = os.path.join(bin_, name)
            with open(p, "w") as f:
                f.write(body)
            os.chmod(p, 0o755)
        self.path = bin_ + os.pathsep + os.environ.get("PATH", "")

    def file(self, name):
        p = os.path.join(self.cfg, name)
        if not os.path.exists(p):
            return None
        with open(p) as f:
            return f.read()

    def write(self, name, text):
        with open(os.path.join(self.cfg, name), "w") as f:
            f.write(text)

    def run(self, **env):
        env = {"MAIL_DOMAIN": "staging.example.test", "MAIL_DOMAINS": "example.test", "LOCALMAIL_USER": "admin",
               "MAIL_DKIM_SELECTOR": "t", **env}
        script = interpolate(services()["mailserver-init"]["command"][0], env)
        script = script.replace("/tmp/docker-mailserver", self.cfg).replace("/tmp/mailserver-init.",
                                                                              os.path.join(self.tmp.name, "w."))
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                           env={"PATH": self.path, "HOME": self.tmp.name})
        if r.returncode != 0:
            raise AssertionError("mailserver-init failed (%d):\n%s\n%s" % (r.returncode, r.stdout, r.stderr))
        return r.stdout + r.stderr


def block(text, name):
    m = re.search(r"^# --- mailserver-init: %s.*?\n(.*?)^# --- end mailserver-init: %s" % (name, name), text or "",
                  re.S | re.M)
    return m.group(1).splitlines() if m else None


class Aliases(unittest.TestCase):
    def setUp(self):
        self.i = Init()
        # a mailbox somebody made in the UI, at a served domain: kept by the reconcile, and an alias of its own name
        self.i.write("postfix-accounts.cf", "hello@example.test|{SHA512-CRYPT}$6$ui\n")

    def tearDown(self):
        self.i.tmp.cleanup()

    def test_targets_and_refusals(self):
        out = self.i.run(LOCALMAIL_ALIASES="admin@example.test:admin, hello@example.test:admin "
                                           "Hello@Example.test:user2@staging.example.test;"
                                           "bogus@other.test:admin x@example.test:out@gmail.com noseparator")
        self.assertEqual(block(self.i.file("postfix-virtual.cf"), "aliases"), [
            "admin@example.test admin@staging.example.test",
            "hello@example.test hello@example.test,admin@staging.example.test,user2@staging.example.test",
        ])
        self.assertIn("bogus@other.test — other.test is not served here", out)
        self.assertIn("x@example.test -> person41@example.com — gmail.com is not served here", out)
        self.assertIn("'noseparator' is not alias:target", out)
        # the mailboxes themselves are untouched: the primary provisioned, the UI one kept
        accounts = self.i.file("postfix-accounts.cf")
        self.assertIn("admin@staging.example.test|", accounts)
        self.assertIn("hello@example.test|{SHA512-CRYPT}$6$ui", accounts)

    def test_managed_block_keeps_the_operator_and_is_stable(self):
        self.i.write("postfix-virtual.cf", "postmaster@example.test admin@staging.example.test\n")
        self.i.run(LOCALMAIL_ALIASES="admin@example.test:admin")
        first = self.i.file("postfix-virtual.cf")
        self.i.run(LOCALMAIL_ALIASES="admin@example.test:admin")
        self.assertEqual(self.i.file("postfix-virtual.cf"), first)
        self.assertTrue(first.startswith("postmaster@example.test admin@staging.example.test\n"))
        self.assertEqual(first.count("# --- mailserver-init: aliases"), 1)
        self.i.run()
        self.assertEqual(self.i.file("postfix-virtual.cf"), "postmaster@example.test admin@staging.example.test\n")

    def test_no_aliases_writes_no_file(self):
        self.i.run()
        self.assertIsNone(self.i.file("postfix-virtual.cf"))


class TLS(unittest.TestCase):
    def setUp(self):
        self.i = Init()

    def tearDown(self):
        self.i.tmp.cleanup()

    def test_on_then_off(self):
        self.i.run(MAIL_SSL_TYPE="letsencrypt")
        dov = self.i.file("dovecot.cf")
        self.assertIn("ssl = yes\ndisable_plaintext_auth = no\n", dov)
        self.assertIn("listen = *", dov)
        main = self.i.file("postfix-main.cf")
        self.assertIn("smtpd_discard_ehlo_keyword_address_maps = "
                      "cidr:/tmp/docker-mailserver/postfix-internal-ehlo.cidr".replace("/tmp/docker-mailserver",
                                                                                         self.i.cfg), main)
        cidr = self.i.file("postfix-internal-ehlo.cidr")
        for net in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"):
            self.assertIn(net + " starttls", cidr)
        # a second run with TLS leaves one block, not two
        self.i.run(MAIL_SSL_TYPE="letsencrypt")
        self.assertEqual(self.i.file("dovecot.cf").count("mailserver-init: tls"), 2)   # its two markers
        # off: all of it gone, the listen block stays
        self.i.run()
        self.assertNotIn("disable_plaintext_auth", self.i.file("dovecot.cf"))
        self.assertIn("listen = *", self.i.file("dovecot.cf"))
        self.assertNotIn("smtpd_discard_ehlo_keyword_address_maps", self.i.file("postfix-main.cf"))
        self.assertIsNone(self.i.file("postfix-internal-ehlo.cidr"))

    def test_acme_bind_default_exists(self):
        binds = [v for v in services()["mailserver"]["volumes"] if "/etc/letsencrypt/acme.json" in str(v)]
        self.assertEqual(len(binds), 1)
        source = interpolate(binds[0], {}).split(":")[0]
        self.assertTrue(os.path.isfile(os.path.join(HERE, source)), source)
        self.assertTrue(binds[0].endswith(":ro"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
