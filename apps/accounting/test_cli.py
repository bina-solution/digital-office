"""test_cli — the accounting verbs: the books' own, over the real service, and the issuer's, over a made-up DGO (DGO-4051).

    python3 apps/accounting/test_cli.py        (standard library, bash)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ.update({"ACCOUNTING_DATA": TMP, "DOCUMENTS_URL": "http://127.0.0.1:9", "BRAND_URL": "", "ACCOUNTING_SYNC": "0"})
sys.path.insert(0, os.path.join(HERE, "core", "server"))
import app  # noqa: E402


class Books(unittest.TestCase):
    """cli.py as the hooks run it — piped into python — against the service itself."""

    @classmethod
    def setUpClass(cls):
        app.BOOK.post({"date": "2026-11-05", "memo": "מכירה", "source": "test", "source_ref": "1", "lines": [
            {"account": "1100", "side": "debit", "amount": 118}, {"account": "4010", "side": "credit", "amount": 100}, {"account": "2100", "side": "credit", "amount": 18}]})
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(TMP, ignore_errors=True)

    def run_cli(self, *args, port=None):
        code = open(os.path.join(HERE, "cli.py"), encoding="utf-8").read().replace("http://127.0.0.1:8982", f"http://127.0.0.1:{port or self.srv.server_port}")
        r = subprocess.run([sys.executable, "-", *args], input=code, capture_output=True, text=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        return r.returncode, r.stdout, r.stderr

    def test_every_verb_answers_a_person_and_a_program(self):
        for args, word in ((["books"], "1 entries"), (["journal", "--from", "2026-11-01"], "118.00 ₪"), (["trial-balance"], "balanced"), (["profit-loss", "--to", "2026-12-31"], "result 100.00 ₪"), (["vat", "2026-11"], "2026-11")):
            code, out, err = self.run_cli(*args)
            self.assertEqual((code, word in out), (0, True), (args, out, err))
            self.assertTrue(json.loads(self.run_cli(*args, "--json")[1])["ok"])

    def test_refusals_have_their_own_exit(self):
        for args in ([], ["nope"], ["journal", "--colour", "x"], ["journal", "--from"], ["vat", "11.2026"], ["books", "extra"]):
            self.assertEqual(self.run_cli(*args)[0], 2, args)
        self.assertEqual(self.run_cli("sync", "--dry")[0], 3)              # «מסמכים» is away: the books say so and stay as they are
        self.assertEqual(self.run_cli("books", port=9)[0], 3)


class Issuer(unittest.TestCase):
    """The hooks of the issuer, in a DGO made of a folder: which app they hand the verb to, and when they refuse."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        for d in ("scripts", "apps/accounting"):
            os.makedirs(os.path.join(self.root, d))
        shutil.copytree(os.path.join(HERE, "hooks"), os.path.join(self.root, "apps/accounting/hooks"))
        shutil.copy(os.path.join(HERE, "issuer.sh"), os.path.join(self.root, "apps/accounting"))
        self.write("scripts/lib.sh", 'cn() { case " ${UP:-} " in *" $1 "*) echo "$1-x" ;; esac; }\nread_env_value() { printf %s "${ISSUER:-}"; }\n')
        self.write("dgo", '#!/usr/bin/env bash\necho "dgo $*"\n', 0o755)
        for a in ("docs-one", "docs-two"):
            self.write(f"apps/{a}/app.json", json.dumps({"id": a, "capabilities": [{"interface": "docs-provider.v1"}]}))
        self.write("apps/other/app.json", json.dumps({"id": "other", "capabilities": [{"interface": "sms.v1"}]}))

    def write(self, p, text, mode=0o644):
        p = os.path.join(self.root, p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(p, mode)

    def hook(self, verb, *args, up="", chosen=""):
        r = subprocess.run(["bash", os.path.join(self.root, "apps/accounting/hooks", verb), *args], capture_output=True, text=True, env={**os.environ, "UP": up, "ISSUER": chosen})
        return r.returncode, r.stdout.strip(), r.stderr.strip()

    def test_the_only_one_is_the_one(self):
        self.assertEqual(self.hook("draft", "--type", "INVOICE", "--client", "א ב", up="docs-one other"), (0, "dgo docs-one draft --type INVOICE --client א ב", ""))
        self.assertEqual(self.hook("issue", "p1", "--code", "c", up="docs-one")[1], "dgo docs-one issue p1 --code c")

    def test_none_and_two_are_said_and_never_guessed(self):
        code, out, err = self.hook("issue", "p1", up="other")
        self.assertEqual((code, out, "no service" in err), (3, "", True))
        code, out, err = self.hook("issue", "p1", up="docs-one docs-two")
        self.assertEqual((code, out, "ACCOUNTING_ISSUER" in err), (1, "", True))
        self.assertEqual(self.hook("issue", "p1", up="docs-one docs-two", chosen="docs-two")[1], "dgo docs-two issue p1")
        self.assertEqual(self.hook("issue", "p1", up="docs-one", chosen="docs-two")[0], 3)            # chosen and not running: never another

    def test_issuers(self):
        self.assertEqual(json.loads(self.hook("issuers", "--json", up="docs-one docs-two")[1])["data"], {"in_use": None, "rows": ["docs-one", "docs-two"]})
        self.assertEqual(json.loads(self.hook("issuers", "--json", up="docs-one")[1])["data"], {"in_use": "docs-one", "rows": ["docs-one"]})
        self.assertIn("in use", self.hook("issuers", up="docs-one docs-two", chosen="docs-one")[1])

    def test_no_verb_is_a_name_the_platform_runs_by_itself(self):
        """`dgo run` calls every enabled app's `prepare`, the baseline its `verify`: with no issuer both would fail there."""
        for d in ("accounting", "docs-morning-api-client"):
            self.assertFalse(set(os.listdir(os.path.join(os.path.dirname(HERE), d, "hooks"))) & {"prepare", "onboard", "uninstall", "backup", "restore", "migrate", "update", "self-update", "verify", "state"}, d)

    def test_every_verb_has_its_help(self):
        for v in sorted(os.listdir(os.path.join(HERE, "hooks"))):
            code, out, _ = self.hook(v, "--help")
            self.assertEqual((code, out.startswith(v)), (0, True), v)


if __name__ == "__main__":
    unittest.main()
