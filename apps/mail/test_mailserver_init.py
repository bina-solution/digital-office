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
                                           "bogus@other.test:admin x@example.test:out@elsewhere.test noseparator")
        self.assertEqual(block(self.i.file("postfix-virtual.cf"), "aliases"), [
            "admin@example.test admin@staging.example.test",
            "hello@example.test hello@example.test,admin@staging.example.test,user2@staging.example.test",
        ])
        self.assertIn("bogus@other.test — other.test is not served here", out)
        self.assertIn("x@example.test -> out@elsewhere.test — elsewhere.test is not served here", out)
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


class DKIMSelectors(unittest.TestCase):
    """EXW's shape (DGO-3189): its own domain signed under `example`, two more domains under `mail`, one account
    on each extra domain. Each keeps its accounts and its own selector, no key is generated, and a second run
    writes the same tables."""

    PRIMARY, EXTRA = "exw.example.test", ("cpq.test", "llc.cpq.test")

    def setUp(self):
        self.i = Init()
        keys = {self.PRIMARY: "example", self.EXTRA[0]: "mail", self.EXTRA[1]: "mail"}
        for dom, sel in keys.items():
            kd = os.path.join(self.i.cfg, "opendkim", "keys", dom)
            os.makedirs(kd)
            for ext in ("private", "txt"):
                with open(os.path.join(kd, "%s.%s" % (sel, ext)), "w") as f:
                    f.write("existing\n")
        self.i.write("postfix-accounts.cf", "cpq@cpq.test|{SHA512-CRYPT}$6$a\nllc@llc.cpq.test|{SHA512-CRYPT}$6$b\n")

    def tearDown(self):
        self.i.tmp.cleanup()

    def env(self, **kw):
        return {"MAIL_DOMAIN": self.PRIMARY, "MAIL_DOMAINS": ",".join(self.EXTRA), "MAIL_DKIM_SELECTOR": "example", **kw}

    def test_two_extra_domains_keep_accounts_and_selectors(self):
        out = self.i.run(**self.env())
        self.assertNotIn("generated DKIM key", out)
        kt = self.i.file("opendkim/KeyTable")
        self.assertEqual(sorted(kt.splitlines()), sorted([
            "example._domainkey.exw.example.test exw.example.test:example:"
            "/etc/opendkim/keys/exw.example.test/example.private",
            "mail._domainkey.cpq.test cpq.test:mail:/etc/opendkim/keys/cpq.test/mail.private",
            "mail._domainkey.llc.cpq.test llc.cpq.test:mail:/etc/opendkim/keys/llc.cpq.test/mail.private",
        ]))
        st = self.i.file("opendkim/SigningTable")
        self.assertIn("*@cpq.test mail._domainkey.cpq.test\n", st)
        self.assertIn("*@llc.cpq.test mail._domainkey.llc.cpq.test\n", st)
        for dom in self.EXTRA:
            self.assertFalse(os.path.exists(os.path.join(self.i.cfg, "opendkim", "keys", dom, "example.private")))
        accounts = self.i.file("postfix-accounts.cf")
        self.assertIn("cpq@cpq.test|", accounts)
        self.assertIn("llc@llc.cpq.test|", accounts)
        # a second run: the same tables, still nothing generated
        out2 = self.i.run(**self.env())
        self.assertNotIn("generated DKIM key", out2)
        self.assertEqual(self.i.file("opendkim/KeyTable"), kt)
        self.assertEqual(self.i.file("opendkim/SigningTable"), st)

    def test_the_keytable_names_the_key_when_a_domain_has_two(self):
        # cpq.test also holds a key under the deployment's selector; the KeyTable said `mail`, and DNS publishes that
        kd = os.path.join(self.i.cfg, "opendkim", "keys", "cpq.test")
        with open(os.path.join(kd, "example.private"), "w") as f:
            f.write("other\n")
        self.i.write("opendkim/KeyTable", "mail._domainkey.cpq.test cpq.test:mail:/etc/opendkim/keys/cpq.test/mail.private\n")
        self.i.run(**self.env())
        self.assertIn("*@cpq.test mail._domainkey.cpq.test\n", self.i.file("opendkim/SigningTable"))

    def test_several_keys_and_no_keytable_line_take_the_first_non_empty_and_say_it(self):
        kd = os.path.join(self.i.cfg, "opendkim", "keys", "llc.cpq.test")
        open(os.path.join(kd, "aaa.private"), "w").close()          # empty: no key
        with open(os.path.join(kd, "zed.private"), "w") as f:
            f.write("key\n")
        out = self.i.run(**self.env())
        self.assertIn("llc.cpq.test has several DKIM keys (mail zed) and no KeyTable line — signing with mail", out)
        self.assertIn("*@llc.cpq.test mail._domainkey.llc.cpq.test\n", self.i.file("opendkim/SigningTable"))

    def test_a_new_domain_gets_the_deployment_selector(self):
        out = self.i.run(**self.env(MAIL_DOMAINS="cpq.test,llc.cpq.test,new.test"))
        self.assertIn("generated DKIM key for new.test (selector example)", out)
        self.assertIn("*@new.test example._domainkey.new.test\n", self.i.file("opendkim/SigningTable"))

    def test_an_undeclared_keyed_domain_is_said(self):
        out = self.i.run(**self.env(MAIL_DOMAINS="cpq.test"))
        self.assertIn("removing llc@llc.cpq.test", out)
        self.assertIn("WARNING llc.cpq.test holds a DKIM key here but is not in MAIL_DOMAINS", out)
        # a domain with no key here was never this server's: removed without the warning
        self.i.write("postfix-accounts.cf", "old@gone.test|{SHA512-CRYPT}$6$c\n")
        out = self.i.run(**self.env())
        self.assertIn("removing old@gone.test", out)
        self.assertNotIn("WARNING gone.test", out)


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
