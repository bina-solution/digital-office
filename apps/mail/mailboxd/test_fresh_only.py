"""test_fresh_only — mailboxd never makes an office account's mailbox on a removed mailbox's kept mail (DGO-3561).

    python3 apps/mail/mailboxd/test_fresh_only.py

A removal leaves the maildir on disk (delete_mailbox), so an address made again would open the previous owner's mail.
mailapi asks for an office account's own mailbox with `fresh_only`; this is the one process that sees the maildirs.
Asked of create_mailbox itself, with a throwaway accounts file and maildir root: refused (409, maildir_kept) and the
accounts file untouched where mail is kept; not refused on that ground where none is, or without the flag (an admin
bringing an address back on purpose). Standard library only: every case is decided before a password is hashed.
"""
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="mailboxd-fresh-")
os.environ.update({"MAILBOXD_CFG": os.path.join(TMP, "cfg"), "MAILBOXD_MAILDIR_ROOT": os.path.join(TMP, "mail"),
                   "MAIL_DOMAIN": "office.test", "MAILBOXD_CONFIRM_S": "0"})
os.makedirs(os.path.join(TMP, "cfg"))
os.makedirs(os.path.join(TMP, "mail", "office.test", "dana", "cur"))          # dana's mail, kept after her removal
open(os.path.join(TMP, "cfg", "postfix-accounts.cf"), "w").close()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mailboxd  # noqa: E402

mailboxd._hash = lambda pw: (_ for _ in ()).throw(RuntimeError("hashed"))      # reaching the hash = not refused
FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


body, code = mailboxd.create_mailbox({"address": "dana@office.test", "password": "long-enough-1", "fresh_only": True})
check(code == 409 and body.get("maildir_kept") is True, "an office account's mailbox on kept mail is refused (409)")
check(open(mailboxd.ACCOUNTS).read() == "", "…and the accounts file is untouched")
body, code = mailboxd.create_mailbox({"address": "noa@office.test", "password": "long-enough-1", "fresh_only": True})
check(not body.get("maildir_kept"), "an address with no kept mail is not refused on that ground")
body, code = mailboxd.create_mailbox({"address": "dana@office.test", "password": "long-enough-1"})
check(not body.get("maildir_kept"), "without fresh_only (an admin's act) the kept mail does not refuse it")

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
